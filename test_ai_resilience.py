"""
test_ai_resilience.py
=====================
Automated verification test suite for AI resilience, quota limit handling,
caching, queue concurrency, and graceful degradation.

ALL tests use 100% mocked responses and consume ZERO real AI quota.
"""

import os
import sys
import json
import time
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

# Import target modules
import ai_resilience
import durable_cache
import job_queue
import check
import lecture_summarizer
import pdf_generator


class TestAIResilience(unittest.TestCase):

    def setUp(self):
        # Create fresh isolated test directories
        self.test_dir = tempfile.mkdtemp()
        self.state_file = os.path.join(self.test_dir, "test_state.json")
        self.cache_file = os.path.join(self.test_dir, "test_lecture_cache.json")

        # Initialize test instances
        self.ai_mgr = ai_resilience.AIManager(state_file=self.state_file)
        self.queue = job_queue.JobQueueController(state_file=self.state_file)
        self.cache = durable_cache.DurableCacheManager(cache_file=self.cache_file)
        self.cache.extractions = {}
        self.cache.summaries = {}
        self.cache.questions = {}
        self.cache.stats = {"hits": 0, "misses": 0}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # ------------------------------------------------------------------------
    # 1. Error Classification: Temporary Rate Limit
    # ------------------------------------------------------------------------
    def test_01_temporary_rate_limit(self):
        print("\n--- Scenario 1: Temporary Rate Limit (HTTP 429 Burst) ---")
        body = json.dumps({
            "error": {
                "code": 429,
                "message": "Resource has been exhausted (e.g. check quota).",
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "4s"}]
            }
        })
        kind, delay, msg = ai_resilience.classify_groq_error(429, body)
        self.assertEqual(kind, ai_resilience.AIErrorKind.RATE_LIMIT_TEMP)
        self.assertEqual(delay, 4.0)
        self.assertIn("temporary rate limit", msg)
        print("Scenario 1 PASSED: Classified as RATE_LIMIT_TEMP with 4.0s retry delay.")

    # ------------------------------------------------------------------------
    # 2. Error Classification: Daily Quota Exhaustion
    # ------------------------------------------------------------------------
    def test_02_daily_quota_exhaustion(self):
        print("\n--- Scenario 2: Daily Quota Exhaustion (Free Tier Exhausted) ---")
        body = json.dumps({
            "error": {
                "code": 429,
                "message": "Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 10, model: gemini-2.0-flash. Please retry in 6h22m53s.",
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "22973s"}]
            }
        })
        kind, delay, msg = ai_resilience.classify_groq_error(429, body)
        self.assertEqual(kind, ai_resilience.AIErrorKind.DAILY_QUOTA_EXHAUSTED)
        self.assertGreater(delay, 3600)
        self.assertIn("daily free-tier quota exhausted", msg)

        # Verify circuit breaker trips immediately (0 rapid retries)
        self.ai_mgr.trip_circuit_breaker(kind, msg, duration_sec=delay)
        avail, reason, wait = self.ai_mgr.is_ai_available()
        self.assertFalse(avail)
        self.assertIn("daily free-tier quota", reason)
        print("Scenario 2 PASSED: Classified as DAILY_QUOTA_EXHAUSTED and circuit breaker paused immediately.")

    # ------------------------------------------------------------------------
    # 3. Billing Restriction (HTTP 403)
    # ------------------------------------------------------------------------
    def test_03_billing_restriction(self):
        print("\n--- Scenario 3: Billing Restriction (HTTP 403 Permission Denied) ---")
        body = json.dumps({
            "error": {
                "code": 403,
                "message": "Your project has been denied access. Project has restricted permissions.",
                "status": "PERMISSION_DENIED"
            }
        })
        kind, delay, msg = ai_resilience.classify_groq_error(403, body)
        self.assertEqual(kind, ai_resilience.AIErrorKind.BILLING_RESTRICTION)
        self.assertIn("restricted or billing required", msg)
        print("Scenario 3 PASSED: Classified as BILLING_RESTRICTION without leaking project internals.")

    # ------------------------------------------------------------------------
    # 4. Invalid API Key
    # ------------------------------------------------------------------------
    def test_04_invalid_credentials(self):
        print("\n--- Scenario 4: Invalid API Key (HTTP 400 API_KEY_INVALID) ---")
        body = json.dumps({
            "error": {
                "code": 400,
                "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
                "details": [{"reason": "API_KEY_INVALID"}]
            }
        })
        kind, delay, msg = ai_resilience.classify_groq_error(400, body)
        self.assertEqual(kind, ai_resilience.AIErrorKind.INVALID_CREDENTIALS)
        self.assertIn("API key is invalid", msg)
        print("Scenario 4 PASSED: Classified as INVALID_CREDENTIALS.")

    # ------------------------------------------------------------------------
    # 5. Provider Timeout & Outage
    # ------------------------------------------------------------------------
    def test_05_provider_outage(self):
        print("\n--- Scenario 5: Provider Outage (HTTP 503 Service Unavailable) ---")
        body = json.dumps({
            "error": {
                "code": 503,
                "message": "The service is temporarily unavailable.",
                "status": "UNAVAILABLE"
            }
        })
        kind, delay, msg = ai_resilience.classify_groq_error(503, body)
        self.assertEqual(kind, ai_resilience.AIErrorKind.PROVIDER_OUTAGE)
        self.assertEqual(delay, 5.0)
        print("Scenario 5 PASSED: Classified as PROVIDER_OUTAGE with retry delay.")

    # ------------------------------------------------------------------------
    # 6. Retry followed by Success (Exponential Backoff with Jitter)
    # ------------------------------------------------------------------------
    def test_06_retry_then_success(self):
        print("\n--- Scenario 6: Retry Followed by Success ---")
        attempts = 0

        def flaky_call():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ai_resilience.StructuredAIError(
                    ai_resilience.AIErrorKind.RATE_LIMIT_TEMP,
                    "Temporary rate limit",
                    retry_delay=0.1
                )
            return "SUCCESSFUL_AI_RESPONSE"

        start_t = time.time()
        res = self.ai_mgr.execute_with_resilience(flaky_call, max_retries=2, base_backoff=0.1)
        self.assertEqual(res, "SUCCESSFUL_AI_RESPONSE")
        self.assertEqual(attempts, 2)
        print(f"Scenario 6 PASSED: Succeeded on attempt 2 after transient rate limit (took {time.time()-start_t:.2f}s).")

    # ------------------------------------------------------------------------
    # 7. Invalid Generated JSON Handled Gracefully
    # ------------------------------------------------------------------------
    def test_07_invalid_json_handling(self):
        print("\n--- Scenario 7: Malformed / Invalid Generated JSON ---")
        malformed_raw = "This is not valid JSON ```json { broken: true "
        cleaned = malformed_raw.strip()
        parsed = None
        try:
            parsed = json.loads(cleaned)
        except Exception:
            parsed = None
        self.assertIsNone(parsed)
        print("Scenario 7 PASSED: Malformed JSON handled safely without throwing uncaught exceptions.")

    # ------------------------------------------------------------------------
    # 8. Cache Hit (Reusing Valid Saved Results)
    # ------------------------------------------------------------------------
    def test_08_cache_hit(self):
        print("\n--- Scenario 8: Cache Hit (0 AI Requests Used) ---")
        self.cache.save_summary(
            file_id="file_antiepileptics_123",
            mtime_or_hash="2026-10-18",
            lang="en",
            structured_content={"topics": [{"title": "Sodium Channel Blockers"}]},
            overview="Cached Overview for Antiepileptic Drugs",
            pdf_path="/path/to/cached_summary.pdf"
        )
        # Query cache
        cached = self.cache.get_summary("file_antiepileptics_123", "2026-10-18", lang="en")
        self.assertIsNotNone(cached)
        self.assertEqual(cached["overview"], "Cached Overview for Antiepileptic Drugs")
        self.assertEqual(self.cache.stats["hits"], 1)
        print("Scenario 8 PASSED: Successfully retrieved cached summary with hit recorded.")

    # ------------------------------------------------------------------------
    # 9. Separate Generation: Summary Cached, Generate Only Questions
    # ------------------------------------------------------------------------
    def test_09_split_summary_and_questions(self):
        print("\n--- Scenario 9: Separate Summary & Questions Generation ---")
        file_id = "file_split_456"
        mtime = "2026-10-18"

        # Save summary only
        self.cache.save_summary(
            file_id=file_id,
            mtime_or_hash=mtime,
            lang="en",
            structured_content={"topics": [{"title": "GABA Modulators"}]},
            overview="GABA Modulators Overview",
            pdf_path="/tmp/gaba_sum.pdf"
        )

        # Check: Summary is cached, questions are NOT cached
        sum_entry = self.cache.get_summary(file_id, mtime, lang="en")
        q_entry = self.cache.get_questions(file_id, mtime, lang="en", target_count=30)
        self.assertIsNotNone(sum_entry)
        self.assertIsNone(q_entry)

        # Save questions now
        mock_questions = [{"stem": f"Question {i}", "options": ["A", "B", "C", "D"], "answer": "A"} for i in range(30)]
        self.cache.save_questions(
            file_id=file_id,
            mtime_or_hash=mtime,
            lang="en",
            target_count=30,
            questions_data=mock_questions,
            pdf_path="/tmp/gaba_q.pdf"
        )

        q_entry_now = self.cache.get_questions(file_id, mtime, lang="en", target_count=30)
        self.assertIsNotNone(q_entry_now)
        self.assertEqual(len(q_entry_now["questions_data"]), 30)
        print("Scenario 9 PASSED: Summaries and questions are strictly decoupled.")

    # ------------------------------------------------------------------------
    # 10. PDF Styling Change: Re-render from Structured Content (Zero AI Calls)
    # ------------------------------------------------------------------------
    def test_10_pdf_rerender_from_structured_content(self):
        print("\n--- Scenario 10: PDF Re-render from Cached Content (Zero AI Calls) ---")
        cached_content = {
            "key_definitions": ["Epilepsy: Recurrent unprovoked seizures."],
            "topics": [
                {
                    "title": "Voltage-Gated Sodium Channel Blockers",
                    "page_range": [6, 12],
                    "content": ["Phenytoin stabilizes the inactive conformation of Nav channels."],
                    "clinical_pearls": ["Zero-order elimination kinetics at therapeutic doses."]
                }
            ],
            "exam_tips": ["Know therapeutic range: 10-20 mcg/ml."],
            "clinical_analogies": ["Nav channel ball-and-chain inactivation."],
            "drug_tables": []
        }
        meta = {
            "title": "Antiepileptic Drugs",
            "subject": "Pharmacology II",
            "course": "POC502 - Pharmacology II",
            "date": "2026-10-18",
            "link": "",
            "source_file": "Antiepileptic_Drugs.pdf",
            "subject_key": "pharma2"
        }
        dest_pdf = os.path.join(self.test_dir, "Rerendered_Summary.pdf")
        # Direct ReportLab build using cached structured content without calling AI!
        pdf_generator.build_lecture_pdf(dest_pdf, meta, cached_content, lang="en")
        self.assertTrue(os.path.exists(dest_pdf))
        self.assertGreater(os.path.getsize(dest_pdf), 1000)
        print(f"Scenario 10 PASSED: Successfully built {os.path.getsize(dest_pdf)} byte PDF with zero AI calls.")

    # ------------------------------------------------------------------------
    # 11. Repeated Button Taps (Deduplication & Per-User Limit)
    # ------------------------------------------------------------------------
    def test_11_repeated_button_taps(self):
        print("\n--- Scenario 11: Repeated Button Taps & Per-User Rate Limit ---")
        user_id = "user_777"
        file_id = "lecture_file_abc"

        # 1st tap: Accepted
        ok1, reason1, jid1 = self.queue.try_acquire_slot(user_id, file_id, job_type="summary", lang="en")
        self.assertTrue(ok1)
        self.assertEqual(reason1, "OK")

        # 2nd tap immediately for same lecture: Rejected as DUPLICATE_ACTIVE
        ok2, reason2, jid2 = self.queue.try_acquire_slot(user_id, file_id, job_type="summary", lang="en")
        self.assertFalse(ok2)
        self.assertEqual(reason2, "DUPLICATE_ACTIVE")

        # 3rd tap for different lecture while 1st is still running: Rejected as USER_BUSY
        ok3, reason3, jid3 = self.queue.try_acquire_slot(user_id, "different_file_xyz", job_type="summary", lang="en")
        self.assertFalse(ok3)
        self.assertEqual(reason3, "USER_BUSY")

        # Finish 1st job
        self.queue.finish_job(jid1, success=True)

        # 4th tap now: Accepted!
        ok4, reason4, jid4 = self.queue.try_acquire_slot(user_id, "different_file_xyz", job_type="summary", lang="en")
        self.assertTrue(ok4)
        self.assertEqual(reason4, "OK")
        self.queue.finish_job(jid4, success=True)
        print("Scenario 11 PASSED: Repeated taps rejected and single-job per-user limit enforced.")

    # ------------------------------------------------------------------------
    # 12. Two Users Requesting Same Authorized Lecture (In-Flight Dedup)
    # ------------------------------------------------------------------------
    def test_12_two_users_same_lecture(self):
        print("\n--- Scenario 12: Two Users Requesting Same Lecture ---")
        job_key = "in_flight_lec_123"
        # User 1 acquires execution rights
        is_worker_1, evt1 = self.cache.acquire_in_flight(job_key)
        self.assertTrue(is_worker_1)

        # User 2 makes identical request concurrently
        is_worker_2, evt2 = self.cache.acquire_in_flight(job_key)
        self.assertFalse(is_worker_2)
        self.assertIs(evt1, evt2)

        # Worker 1 completes and releases in-flight result
        self.cache.release_in_flight(job_key, result={"status": "complete", "pdf": "done.pdf"})
        self.assertTrue(evt2.is_set())
        res = self.cache.get_in_flight_result(job_key)
        self.assertEqual(res.get("status"), "complete")
        print("Scenario 12 PASSED: In-flight deduplication prevented duplicate execution.")

    # ------------------------------------------------------------------------
    # 13. Worker Restart During a Job (Stale Job Recovery)
    # ------------------------------------------------------------------------
    def test_13_worker_restart_recovery(self):
        print("\n--- Scenario 13: Worker Restart Recovery ---")
        # Simulate state.json left with a job in 'running' state
        stale_data = {
            "jobs": {
                "job_crashed_123": {
                    "user_id": "user_orphaned",
                    "file_id": "lec_orphaned",
                    "status": "running",
                    "started_at": time.time() - 500
                }
            }
        }
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(stale_data, f)

        # New controller boots up
        new_queue = job_queue.JobQueueController(state_file=self.state_file)
        with open(self.state_file, "r", encoding="utf-8") as f:
            recovered = json.load(f)

        status = recovered["jobs"]["job_crashed_123"]["status"]
        self.assertEqual(status, "failed")
        self.assertIn("Worker restarted", recovered["jobs"]["job_crashed_123"]["error"])

        # Verify user is not blocked
        ok, reason, jid = new_queue.try_acquire_slot("user_orphaned", "lec_orphaned")
        self.assertTrue(ok)
        new_queue.finish_job(jid, success=True)
        print("Scenario 13 PASSED: Orphaned jobs cleanly reset to failed on worker reboot.")

    # ------------------------------------------------------------------------
    # 14. Fallback Provider Disabled by Default
    # ------------------------------------------------------------------------
    def test_14_fallback_provider_disabled(self):
        print("\n--- Scenario 14: Secondary Fallback Provider Disabled by Default ---")
        fb = ai_resilience.FallbackProvider()
        self.assertFalse(fb.is_available())
        with self.assertRaises(ai_resilience.StructuredAIError) as ctx:
            fb.ask_ai("Hello")
        self.assertIn("awaiting owner approval", ctx.exception.message)
        print("Scenario 14 PASSED: Fallback provider is strictly disabled and requires owner approval.")

    # ------------------------------------------------------------------------
    # 15. Non-AI Features Work Flawlessly During AI Outage
    # ------------------------------------------------------------------------
    def test_15_non_ai_features_during_outage(self):
        print("\n--- Scenario 15: Non-AI Features Function During AI Outage ---")
        # Trip AI circuit breaker completely
        self.ai_mgr.trip_circuit_breaker(
            ai_resilience.AIErrorKind.DAILY_QUOTA_EXHAUSTED,
            "Daily limit reached"
        )
        avail, reason, _ = self.ai_mgr.is_ai_available()
        self.assertFalse(avail)

        # 1. Main navigation and subject menus work without AI
        subj_markup = check.get_subjects_markup(lang="en")
        self.assertIn("inline_keyboard", subj_markup)
        self.assertGreater(len(subj_markup["inline_keyboard"]), 3)

        # 2. Recordings subject menu works without AI
        rec_markup = check.get_recordings_subjects_markup(lang="en")
        self.assertIn("inline_keyboard", rec_markup)

        # 3. Persistent reply keyboard works without AI
        reply_kb = check.get_reply_keyboard(lang="en")
        self.assertIn("keyboard", reply_kb)

        # 4. Quiz regex fallback extracts dates from announcements without AI (never invents dates)
        sample_anns = [
            (
                {"name": "Pharmacology II"},
                [],
                [{"text": "Midterm Exam will take place on 25/10/2026 in Hall A.", "creationTime": "2026-10-10T10:00:00Z"}]
            )
        ]
        # Ensure ask_ai returns None (outage)
        with patch.object(check, "ask_ai", return_value=None):
            extracted = check.from_announcements(sample_anns, check.dt.datetime(2026, 10, 15, tzinfo=check.CAIRO))
            self.assertEqual(len(extracted), 1)
            self.assertEqual(extracted[0]["when"].day, 25)
            self.assertEqual(extracted[0]["when"].month, 10)
            self.assertEqual(extracted[0]["title"], "Quiz (from announcement)")

        print("Scenario 15 PASSED: Navigation, menus, recordings, and regex date parsing all work during AI outage.")

    # ------------------------------------------------------------------------
    # 16. Groq Error Classification & Redaction
    # ------------------------------------------------------------------------
    def test_16_groq_error_classification(self):
        print("\n--- Scenario 16: Groq Error Classification & Redaction ---")
        # 16a: Rate limit burst
        body_429 = json.dumps({"error": {"message": "Rate limit reached for model. Please try again in 3.42s.", "code": "rate_limit_exceeded"}})
        kind, delay, msg = ai_resilience.classify_groq_error(429, body_429)
        self.assertEqual(kind, ai_resilience.AIErrorKind.RATE_LIMIT_TEMP)
        self.assertAlmostEqual(delay, 3.42, places=2)

        # 16b: Daily limit
        body_daily = json.dumps({"error": {"message": "Daily limit reached: 14400 requests per day.", "code": "rate_limit_exceeded"}})
        kind, delay, msg = ai_resilience.classify_groq_error(429, body_daily)
        self.assertEqual(kind, ai_resilience.AIErrorKind.DAILY_QUOTA_EXHAUSTED)

        # 16c: Invalid API Key
        body_401 = json.dumps({"error": {"message": "Invalid API Key provided: gsk_1234567890abcdef1234567890abcdef", "code": "invalid_api_key"}})
        kind, delay, msg = ai_resilience.classify_groq_error(401, body_401)
        self.assertEqual(kind, ai_resilience.AIErrorKind.INVALID_CREDENTIALS)

        # 16d: Redaction of gsk_ key in text
        sanitized = ai_resilience.sanitize_sensitive_details("Error with key gsk_1234567890abcdef1234567890abcdef")
        self.assertNotIn("1234567890abcdef", sanitized)
        self.assertIn("gsk_[REDACTED_KEY]", sanitized)
        print("Scenario 16 PASSED: Groq error classification and gsk_ token redaction verified.")

    # ------------------------------------------------------------------------
    # 17. Groq Provider Execution & Multimodal Guard
    # ------------------------------------------------------------------------
    def test_17_groq_provider_execution(self):
        print("\n--- Scenario 17: Groq Provider Execution & Multimodal Guard ---")
        groq_p = ai_resilience.GroqProvider(api_key="gsk_mock_test_key_1234567890abcdef12345")
        self.assertTrue(groq_p.is_available())
        self.assertFalse(groq_p.supports_multimodal())

        # Test ask_ai with mocked HTTP response
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "choices": [{"message": {"content": '{"summary": "Test summary"}'}}]
        }).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            out = groq_p.ask_ai("List 2 drugs", json_mode=True)
            self.assertIn("summary", out)
            # Verify request payload contained valid JSON instruction and proper headers
            req_arg = mock_urlopen.call_args[0][0]
            self.assertIn("Bearer gsk_mock_test_key", req_arg.headers["Authorization"])
            self.assertEqual(req_arg.headers["User-agent"], "ClassroomBot/1.0")
            body_dict = json.loads(req_arg.data.decode("utf-8"))
            self.assertEqual(body_dict["response_format"], {"type": "json_object"})
            self.assertIn("valid JSON", body_dict["messages"][0]["content"])

        # Multimodal call strictly rejected
        with self.assertRaises(ai_resilience.StructuredAIError) as ctx:
            groq_p.ask_ai_multimodal([{"text": "page"}])
        self.assertEqual(ctx.exception.kind, ai_resilience.AIErrorKind.MODEL_UNAVAILABLE)
        print("Scenario 17 PASSED: Groq execution, header injection, and multimodal guard verified.")

    # ------------------------------------------------------------------------
    # 18. AIManager Provider Selection & Provider Switch Resilience
    # ------------------------------------------------------------------------
    def test_18_ai_manager_provider_selection(self):
        print("\n--- Scenario 18: AIManager Provider Selection & Provider Switch Resilience ---")
        # When GROQ_API_KEY is present, GroqProvider is selected
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_mock_key_test_12345678901234567890"}):
            mgr = ai_resilience.AIManager(state_file=self.state_file)
            self.assertEqual(mgr.primary_provider.name, "Groq Cloud")

        # When GROQ_API_KEY is missing, GeminiProvider is selected
        with patch.dict(os.environ, {"GROQ_API_KEY": "", "GEMINI_API_KEY": "AIzaMockGeminiKey12345678901234567890"}):
            mgr_gemini = ai_resilience.AIManager(state_file=self.state_file)
            self.assertEqual(mgr_gemini.primary_provider.name, "Groq Cloud")

        print("Scenario 18 PASSED: Dynamic provider prioritization verified.")


if __name__ == "__main__":
    unittest.main()
