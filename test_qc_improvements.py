"""
test_qc_improvements.py
=======================
Regression and integration tests for QC bug fixes and improvements across:
1. check.run_auto_refresh (UnboundLocalError on premium_drive_manager eliminated)
2. lecture_summarizer.process_subject_lecture (UnboundLocalError on user_allowance_manager eliminated)
3. lecture_summarizer.find_candidate_lectures (grades filtering & multi-PDF title disambiguation)
4. api/index.py webhook non-message / empty chat_id safety
5. check.send & edit_message_text_raw (<a href HTML detection + 400 parse-entity fallback + HTML error escaping)
6. check.dispatch_command & dispatch_callback (@botname stripping, feedback clear on quiz/refresh, safe prem_fp/prem_page, unknown callback ignore)
7. check.format_countdown & format_quiz_date Arabic/English localization
8. ai_resilience & audio_transcriber active Groq models (no dead 404 llama-3.3-70b-versatile, strong 120B/Qwen priority)
9. audio_transcriber.clean_whisper_segments multi-word duplicate & intro hallucination filtering
10. recordings_manager.clean_recording_title topic preservation
11. pdf_generator HTML special char (<, >, &) safety across all builders
"""

import io
import json
import os
import tempfile
import unittest
import urllib.error
import datetime as dt
from unittest.mock import MagicMock, patch

import ai_resilience
import audio_transcriber
import check
import feedback_manager
import i18n
import lecture_summarizer
import pdf_generator
import recordings_manager
import api.index as webhook_index


class TestQCImprovements(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_nav_state = check.NAV_STATE_FILE
        self.orig_rem_file = check.REMINDERS_FILE
        self.orig_i18n_state = i18n.STATE_FILE
        self.orig_i18n_langs = dict(i18n._user_languages)
        self.orig_auto_refresh_time = check._last_auto_refresh_time
        self.orig_chat_id = check.CHAT_ID
        check.NAV_STATE_FILE = os.path.join(self.temp_dir.name, "state.json")
        check.REMINDERS_FILE = os.path.join(self.temp_dir.name, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav_state
        check.REMINDERS_FILE = self.orig_rem_file
        check._last_auto_refresh_time = self.orig_auto_refresh_time
        check.CHAT_ID = self.orig_chat_id
        i18n.STATE_FILE = self.orig_i18n_state
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_i18n_langs)
        self.temp_dir.cleanup()

    def test_01_auto_refresh_no_unbound_local_on_premium_drive(self):
        """run_auto_refresh must call premium_drive_manager cleanly without UnboundLocalError."""
        mock_drive = MagicMock()

        def _drive_list(q="", **kwargs):
            m = MagicMock()
            if "f_p1" in (q or ""):
                m.execute.return_value = {
                    "files": [{"id": "prem_f1", "name": "Summary.pdf", "mimeType": "application/pdf", "size": "1024"}]
                }
            else:
                m.execute.return_value = {"files": []}
            return m

        mock_drive.files().list.side_effect = _drive_list
        mock_cls = MagicMock()
        mock_cls.courses().courseWorkMaterials().list().execute.return_value = {}
        mock_cls.courses().announcements().list().execute.return_value = {}
        mock_cls.courses().courseWork().list().execute.return_value = {}

        def _build_side_effect(svc, ver, credentials=None):
            return mock_drive if svc == "drive" else mock_cls

        seen_tmp = os.path.join(self.temp_dir.name, "seen.json")
        with patch.object(check, "SEEN_FILE", seen_tmp), \
             patch.object(check, "load_seen", return_value=[]), \
             patch.object(check, "save_seen"), \
             patch.object(check, "get_credentials", return_value=MagicMock(universe_domain="googleapis.com")), \
             patch.object(check, "build", side_effect=_build_side_effect), \
             patch.object(recordings_manager, "fetch_subject_recordings", return_value=[]), \
             patch.object(check.premium_drive_manager, "get_monitored_drive_folders", return_value=[("f_p1", "Premium Files (Pharma II)")]) as mock_prem, \
             patch.object(check.premium_drive_manager, "fetch_premium_tree", return_value={}) as mock_tree, \
             patch.object(check, "send"):
            res = check.run_auto_refresh(force=True, chat_id="8690074390")
            self.assertEqual(res.get("status"), "ok")
            mock_prem.assert_called_once()
            mock_tree.assert_called_once()

    def test_02_candidate_lectures_excludes_grades_and_disambiguates_parenterals(self):
        """find_candidate_lectures must exclude grade sheets and keep multi-PDF attachment names distinct."""
        mock_cls = MagicMock()
        mock_cls.courses().courseWorkMaterials().list().execute.return_value = {
            "courseWorkMaterial": [
                {
                    "title": "Parenterals",
                    "updateTime": "2026-10-21T10:00:00Z",
                    "materials": [
                        {"driveFile": {"driveFile": {"id": "p1", "title": "Parentrals lecture 1.pdf"}}},
                        {"driveFile": {"driveFile": {"id": "p2", "title": "Parenterals lecture 2.pdf"}}},
                        {"driveFile": {"driveFile": {"id": "p3", "title": "Parentrals lecture 3.pdf"}}},
                    ],
                }
            ]
        }
        mock_cls.courses().announcements().list().execute.return_value = {
            "announcements": [
                {
                    "text": "Dear Students, Kindly find the attached PDF regarding your grades for Quiz 1.",
                    "updateTime": "2026-11-10T10:00:00Z",
                    "materials": [
                        {"driveFile": {"driveFile": {"id": "g1", "title": "POC 502 students grades (2026-2027).pdf"}}},
                    ],
                },
                {
                    "text": "Hypertension Lecture",
                    "updateTime": "2026-11-08T10:00:00Z",
                    "materials": [
                        {"driveFile": {"driveFile": {"id": "htn1", "title": "HTN 2024.pdf"}}},
                    ],
                },
            ]
        }
        cands = lecture_summarizer.find_candidate_lectures(mock_cls, "887499060384", subject_key="ptc505")
        fids = [c["file_id"] for c in cands]
        titles = [lecture_summarizer.clean_display_title(c["title"], c["filename"]) for c in cands]
        self.assertNotIn("g1", fids, "Grades PDF must be filtered from candidate lectures")
        self.assertIn("htn1", fids)
        self.assertEqual(len(set(t for t in titles if "parent" in t.lower())), 3)

    def test_03_webhook_ignores_non_message_and_empty_chat_updates(self):
        """Vercel webhook must never overwrite CHAT_ID with '' on non-message updates."""
        orig_chat = check.CHAT_ID
        try:
            check.CHAT_ID = "8690074390"
            with patch.object(check, "register_reminder_subscriber") as mock_reg, \
                 patch.object(check, "dispatch_command") as mock_cmd, \
                 patch.object(check, "dispatch_callback") as mock_cb, \
                 patch.object(check, "answer_callback_query"):
                webhook_index._process_webhook_update({"update_id": 1, "my_chat_member": {"chat": {"id": 123}}})
                webhook_index._process_webhook_update({"update_id": 2, "edited_message": {"text": "edit", "chat": {"id": 123}}})
                webhook_index._process_webhook_update({"update_id": 3, "callback_query": {"id": "cb1", "data": "nav:main", "from": {"id": 123}}})
                mock_reg.assert_not_called()
                mock_cmd.assert_not_called()
                mock_cb.assert_not_called()
                self.assertEqual(check.CHAT_ID, "8690074390")
        finally:
            check.CHAT_ID = orig_chat

    def test_04_send_html_detection_and_entity_parse_fallback(self):
        """send() must enable HTML for <a> links and retry without parse_mode on 400 entity parse error."""
        self.assertTrue(check._has_html_markup("Open <a href='https://example.com'>Drive</a>"))
        self.assertFalse(check._has_html_markup("5 < 10 and 10 > 5 & x"))
        self.assertEqual(check._safe_err_html("Error <tag> & key gsk_1234567890abcdef1234567890abcdef"), "Error &lt;tag&gt; &amp; key gsk_[REDACTED_KEY]")

        calls = []

        def fake_urlopen(req, timeout=10):
            calls.append(req.data.decode("utf-8"))
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    req.full_url,
                    400,
                    "Bad Request",
                    {},
                    io.BytesIO(b'{"ok":false,"error_code":400,"description":"Bad Request: can\'t parse entities"}'),
                )
            m = MagicMock()
            m.read.return_value = b'{"ok":true,"result":{"message_id":4242}}'
            return m

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            mid = check.send("<b>Title</b> with unescaped <bad> & text", chat_id="123")
            self.assertEqual(mid, 4242)
            self.assertEqual(len(calls), 2)
            self.assertIn("parse_mode=HTML", calls[0])
            self.assertNotIn("parse_mode=", calls[1])

    def test_05_dispatch_command_at_bot_and_unknown_callback_and_prem_guards(self):
        """dispatch_command strips @botusername, clears feedback on persistent buttons, and ignores unknown callbacks."""
        i18n.save_user_language("u_cmd_1", "ar")
        feedback_manager.start_session("u_cmd_1", "suggestion")
        self.assertTrue(feedback_manager.is_in_feedback_session("u_cmd_1"))

        with patch.object(check, "show_help_menu") as mock_help, \
             patch.object(check, "register_reminder_subscriber"):
            check.dispatch_command("/help@ahmed_classroom_alerts_bot", chat_id="u_cmd_1", user_id="u_cmd_1")
            mock_help.assert_called_once()
        self.assertFalse(feedback_manager.is_in_feedback_session("u_cmd_1"))

        feedback_manager.start_session("u_cmd_1", "suggestion")
        with patch.object(check, "send"), \
             patch.object(check, "quiz_reply", return_value=("quiz ok", None)), \
             patch.object(check, "get_credentials", return_value=MagicMock()), \
             patch("googleapiclient.discovery.build"), \
             patch.object(check, "load_classroom", return_value=[]), \
             patch.object(check, "register_reminder_subscriber"):
            check.dispatch_command("📝 أقرب كويز", chat_id="u_cmd_1", user_id="u_cmd_1")
        self.assertFalse(feedback_manager.is_in_feedback_session("u_cmd_1"))

        # Malformed prem callbacks & unknown callback payloads must not crash or route to nearest-command text
        with patch.object(check, "show_premium_drive_menu") as mock_prem, \
             patch.object(check, "dispatch_command") as mock_dc:
            check.dispatch_callback("prem_fp:folder1:notanint", chat_id="u_cmd_1", user_id="u_cmd_1")
            mock_prem.assert_called_with(folder_id="folder1", page=0, message_id=None, chat_id="u_cmd_1", user_id="u_cmd_1", creds=None)
            check.dispatch_callback("prem_page:xyz", chat_id="u_cmd_1", user_id="u_cmd_1")
            mock_prem.assert_called_with(folder_id="root", page=0, message_id=None, chat_id="u_cmd_1", user_id="u_cmd_1", creds=None)
            check.dispatch_callback("legacy_unknown_btn:123", chat_id="u_cmd_1", user_id="u_cmd_1")
            mock_dc.assert_not_called()

    def test_06_arabic_quiz_countdown_and_date(self):
        """format_countdown & format_quiz_date localize cleanly in Arabic while keeping English default."""
        now = dt.datetime(2026, 11, 14, 10, 0, tzinfo=check.CAIRO)
        later_6h = dt.datetime(2026, 11, 14, 16, 0, tzinfo=check.CAIRO)
        tomorrow = dt.datetime(2026, 11, 15, 10, 0, tzinfo=check.CAIRO)
        self.assertEqual(check.format_countdown(later_6h, now), "In 6 hours")
        self.assertEqual(check.format_countdown(later_6h, now, lang="ar"), "بعد 6 ساعات")
        self.assertEqual(check.format_countdown(tomorrow, now, lang="ar"), "بكرة")
        self.assertEqual(check.format_quiz_date(later_6h, now, lang="ar"), "السبت، 14 نوفمبر")

    def test_07_active_groq_models_and_whisper_dedup(self):
        """Removed 404 model llama-3.3-70b-versatile must not be in model chains; strong 120B/Qwen prioritized."""
        gp = ai_resilience.GroqProvider(api_key="gsk_dummy")
        self.assertNotIn("llama-3.3-70b-versatile", gp._VALID_MODELS)
        self.assertEqual(gp._preferred_defaults[:2], ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
        self.assertNotIn("llama-3.3-70b-versatile", audio_transcriber._CLINICAL_MODEL_CHAIN)

        # Multi-word duplicate Whisper intro hallucinations must be collapsed
        segs = [
            {"start": 0.0, "end": 5.0, "text": "أخذت رقصة سرقة من أجل الاستخدام في البرنامج.", "no_speech_prob": 0.2, "avg_logprob": -0.4},
            {"start": 5.0, "end": 10.0, "text": "كلام مكرر ممل طويل جدا من غير فايدة خالص في التسجيل.", "no_speech_prob": 0.1, "avg_logprob": -0.3},
            {"start": 10.0, "end": 15.0, "text": "كلام مكرر ممل طويل جدا من غير فايدة خالص في التسجيل", "no_speech_prob": 0.1, "avg_logprob": -0.3},
        ]
        cleaned = audio_transcriber.clean_whisper_segments(segs)
        self.assertEqual(len(cleaned), 1)
        self.assertIn("كلام مكرر", cleaned[0]["text"])

    def test_08_clean_recording_title_preserves_topics(self):
        """clean_recording_title preserves clinical topics (HTN, Heart Failure) while keeping part numbers clean."""
        self.assertEqual(recordings_manager.clean_recording_title("Pharma 2 L2 pt 1.m4a"), "Lecture 2 (Part 1)")
        self.assertEqual(recordings_manager.clean_recording_title("Community lec 3.m4a"), "Lecture 3")
        self.assertEqual(recordings_manager.clean_recording_title("Ph. Micro L1.m4a"), "Lecture 1")
        self.assertEqual(recordings_manager.clean_recording_title("Pharma 2 L6 HTN.m4a"), "Lecture 6 — HTN")
        self.assertEqual(recordings_manager.clean_recording_title("Pharma 2 L 7 (heart failure).m4a"), "Lecture 7 — Heart Failure")

    def test_09_pdf_generators_escape_special_xml_chars(self):
        """All 3 ReportLab PDF builders must succeed on unescaped <, >, & characters."""
        meta = {
            "title": "Test <Pharmacology> & Therapeutics",
            "subject": "Pharmacology II & <POC502>",
            "date": "2026-11-14",
            "source_file": "Lecture <1> & Notes.pdf",
        }
        p1 = os.path.join(self.temp_dir.name, "lec.pdf")
        p2 = os.path.join(self.temp_dir.name, "quiz.pdf")
        p3 = os.path.join(self.temp_dir.name, "tr.pdf")
        pdf_generator.build_lecture_pdf(p1, meta, {
            "what_is_this_about": "pH < 7.4 & buffer > 24.",
            "topics": [{"topic_title": "Alpha & <Beta> Blockers", "main_idea": "Dose < 50 mg & monitor BP > 90."}],
        }, lang="en")
        pdf_generator.build_practice_questions_pdf(p2, meta, [{
            "q": "1. BP < 90/60 & HR > 110?",
            "options": ["A. Dose < 5 mg", "B. IV Fluids & Pressors", "C. Stop > 10d", "D. Observe"],
            "answer": "B",
            "explanation": "SBP < 90 & HR > 110 indicates shock.",
        }], lang="en")
        pdf_generator.build_transcript_pdf(p3, {"title": "Rec & <Tag>", "subject": "Community & <OTC>"}, {
            "overview": "Covers pH < 7.4 & > 7.0",
            "main_points": ["Dose < 100 mg & avoid if CrCl < 30."],
            "duration_str": "10:00",
        })
        for p in (p1, p2, p3):
            self.assertTrue(os.path.exists(p))
            self.assertGreater(os.path.getsize(p), 5000)

    def test_10_process_subject_lecture_releases_reservation_on_cache_hit(self):
        """process_subject_lecture must release reservation_id cleanly on cached summary hit (no UnboundLocalError)."""
        import durable_cache
        fake_pdf = os.path.join(self.temp_dir.name, "cached.pdf")
        with open(fake_pdf, "wb") as f:
            f.write(b"%PDF-1.4\n%fake")
        orig_pdf = os.path.join(self.temp_dir.name, "orig.pdf")
        with open(orig_pdf, "wb") as f:
            f.write(b"%PDF-1.4\n%orig")

        fake_cand = [{
            "file_id": "cached_fid_10",
            "filename": "Lec1.pdf",
            "title": "Lecture 1",
            "link": "https://drive.google.com/file/d/cached_fid_10/view",
            "date": "2026-10-18",
            "source": "Classwork",
        }]
        fake_cached_sum = {
            "overview": "Cached English overview",
            "structured_content": {"topics": [{"topic_title": "T1", "main_idea": "Valid English explanation over 30 chars."}]},
            "pdf_path": fake_pdf,
            "orig_pdf_path": orig_pdf,
            "pdf_renderer_version": getattr(pdf_generator, "PDF_RENDERER_VERSION", "v2_unicode_glyph_safe"),
            "cached_at": "2026-10-18",
        }
        fake_cache = MagicMock()
        fake_cache.get_summary.return_value = fake_cached_sum
        fake_cache.get_questions.return_value = None
        mock_allow_mgr = MagicMock()

        with patch.object(lecture_summarizer, "find_candidate_lectures", return_value=fake_cand), \
             patch.object(durable_cache, "get_durable_cache", return_value=fake_cache), \
             patch("user_allowance_manager.get_user_allowance_manager", return_value=mock_allow_mgr):
            res = lecture_summarizer.process_subject_lecture(
                MagicMock(), MagicMock(),
                subject_key="pharma2",
                target_file_id="cached_fid_10",
                include_questions=False,
                reservation_id="res_cached_10",
            )
            self.assertTrue(res.get("from_cache"))
            mock_allow_mgr.release_slot.assert_called_once_with("res_cached_10", reason="served_from_cache")


if __name__ == "__main__":
    unittest.main()
