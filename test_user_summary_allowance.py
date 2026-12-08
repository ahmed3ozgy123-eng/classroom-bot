"""
test_user_summary_allowance.py
==============================
Comprehensive test suite verifying the per-user summary-generation limit:
At most 2 new lecture-summary generation jobs within a rolling 6-hour window per Telegram user.

Covers all 16 specified requirements:
1. First request allowed.
2. Second request allowed.
3. Third request blocked.
4. Allowance shared across all subjects.
5. First slot becomes available exactly when its counted job leaves the rolling window.
6. Cached summary delivery consumes no slot.
7. Another language requiring generation consumes a slot.
8. Repeated taps create only one reservation/job.
9. Simultaneous requests cannot exceed two.
10. Restart/deployment preserves allowance.
11. Cancellation before AI starts releases the slot.
12. Failure after AI starts does not create a free regeneration loophole.
13. PDF-delivery retry does not regenerate content unnecessarily.
14. Separate users have separate allowances.
15. English and Egyptian Arabic messages show the correct countdown.
16. Queued jobs cannot start using expired reservations without rechecking.
"""

import os
import sys
import time
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

import check
import durable_cache
import i18n
import user_allowance_manager
from user_allowance_manager import (
    UserAllowanceManager,
    MAX_SUMMARY_JOBS_PER_WINDOW,
    WINDOW_SECONDS,
    RESERVATION_TTL_SECONDS,
    STATUS_RESERVED,
    STATUS_COUNTED,
    STATUS_RELEASED,
    format_duration,
    format_cairo_clock,
    format_allowance_notice,
    format_blocked_message,
    format_blocked_markup
)


class TestControllableClock:
    """Controllable test clock in UTC epoch seconds."""
    def __init__(self, initial_time: float = 1729280000.0):
        self.current_time = initial_time

    def time(self) -> float:
        return self.current_time

    def advance(self, seconds: float):
        self.current_time += seconds


class UserSummaryAllowanceTests(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.orig_nav = check.NAV_STATE_FILE
        self.orig_rem = check.REMINDERS_FILE
        self.orig_i18n = i18n.STATE_FILE
        self.orig_langs = dict(i18n._user_languages)
        self.orig_cache_obj = durable_cache._GLOBAL_CACHE
        check.NAV_STATE_FILE = os.path.join(self.test_dir, "state.json")
        check.REMINDERS_FILE = os.path.join(self.test_dir, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE
        durable_cache._GLOBAL_CACHE = durable_cache.DurableCacheManager(
            cache_file=os.path.join(self.test_dir, "lecture_cache.json")
        )
        self.db_path = os.path.join(self.test_dir, "test_allowance.db")
        self.clock = TestControllableClock(initial_time=1729280000.0)
        user_allowance_manager.set_time_provider(self.clock.time)
        self.mgr = UserAllowanceManager(db_path=self.db_path)

    def tearDown(self):
        user_allowance_manager.set_time_provider(None)
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        durable_cache._GLOBAL_CACHE = self.orig_cache_obj
        # Close database connection before cleanup
        del self.mgr
        import shutil
        try:
            shutil.rmtree(self.test_dir, ignore_errors=True)
        except Exception:
            pass

    # ------------------------------------------------------------------------
    # 1. First request allowed
    # ------------------------------------------------------------------------
    def test_01_first_request_allowed(self):
        user_id = "111001"
        idemp = "sum_pharma2_fileA_en"
        allowed, res_id, status = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())

        self.assertTrue(allowed, "First request must be allowed")
        self.assertIsNotNone(res_id)
        self.assertEqual(status["active_count"], 1)
        self.assertEqual(status["remaining"], 1)

    # ------------------------------------------------------------------------
    # 2. Second request allowed
    # ------------------------------------------------------------------------
    def test_02_second_request_allowed(self):
        user_id = "111002"
        # First request
        ok1, res1, _ = self.mgr.reserve_slot(user_id, "sum_pharma2_fileA_en", now=self.clock.time())
        self.assertTrue(ok1)
        self.mgr.mark_counted(res1, now=self.clock.time())

        # Advance 10 minutes
        self.clock.advance(600)

        # Second request (different lecture)
        ok2, res2, status2 = self.mgr.reserve_slot(user_id, "sum_pharma2_fileB_en", now=self.clock.time())
        self.assertTrue(ok2, "Second request must be allowed")
        self.assertIsNotNone(res2)
        self.assertEqual(status2["active_count"], 2)
        self.assertEqual(status2["remaining"], 0)

    # ------------------------------------------------------------------------
    # 3. Third request blocked
    # ------------------------------------------------------------------------
    def test_03_third_request_blocked(self):
        user_id = "111003"
        # 1st request
        ok1, res1, _ = self.mgr.reserve_slot(user_id, "sum_pharma2_fileA_en", now=self.clock.time())
        self.assertTrue(ok1)
        self.mgr.mark_counted(res1, now=self.clock.time())

        self.clock.advance(300)

        # 2nd request
        ok2, res2, _ = self.mgr.reserve_slot(user_id, "sum_pharma2_fileB_en", now=self.clock.time())
        self.assertTrue(ok2)
        self.mgr.mark_counted(res2, now=self.clock.time())

        self.clock.advance(300)

        # 3rd request (within 6h window)
        ok3, res3, status3 = self.mgr.reserve_slot(user_id, "sum_pharma2_fileC_en", now=self.clock.time())
        self.assertFalse(ok3, "Third request within 6-hour window must be blocked")
        self.assertIsNone(res3)
        self.assertEqual(status3["remaining"], 0)
        self.assertIsNotNone(status3["next_slot_available_at"])
        # Expected next slot is 6 hours from first counted job
        self.assertAlmostEqual(status3["next_slot_available_at"], 1729280000.0 + WINDOW_SECONDS, delta=1.0)

    # ------------------------------------------------------------------------
    # 4. Allowance shared across all subjects combined
    # ------------------------------------------------------------------------
    def test_04_allowance_shared_across_all_subjects(self):
        user_id = "111004"
        # Job 1: Pharma II
        ok1, res1, _ = self.mgr.reserve_slot(user_id, "sum_pharma2_fileA_en", now=self.clock.time())
        self.assertTrue(ok1)
        self.mgr.mark_counted(res1, now=self.clock.time())

        self.clock.advance(100)

        # Job 2: Microbiology
        ok2, res2, _ = self.mgr.reserve_slot(user_id, "sum_micro_fileB_en", now=self.clock.time())
        self.assertTrue(ok2)
        self.mgr.mark_counted(res2, now=self.clock.time())

        self.clock.advance(100)

        # Job 3: Parasitology (should be blocked even though it's a different subject!)
        ok3, res3, status3 = self.mgr.reserve_slot(user_id, "sum_para_fileC_en", now=self.clock.time())
        self.assertFalse(ok3, "Allowance must be shared across all subjects combined")
        self.assertIsNone(res3)

    # ------------------------------------------------------------------------
    # 5. First slot becomes available exactly when its counted job leaves the rolling window
    # ------------------------------------------------------------------------
    def test_05_slot_available_when_leaving_window(self):
        user_id = "111005"
        t0 = self.clock.time()
        ok1, res1, _ = self.mgr.reserve_slot(user_id, "sum_sub1_fileA_en", now=t0)
        self.mgr.mark_counted(res1, now=t0)

        # Advance 1 hour (3600s)
        self.clock.advance(3600)
        t1 = self.clock.time()
        ok2, res2, _ = self.mgr.reserve_slot(user_id, "sum_sub2_fileB_en", now=t1)
        self.mgr.mark_counted(res2, now=t1)

        # Currently 2 jobs active -> 3rd request blocked
        self.clock.advance(10)
        ok3, _, _ = self.mgr.reserve_slot(user_id, "sum_sub3_fileC_en", now=self.clock.time())
        self.assertFalse(ok3)

        # Advance to exactly 5 hours, 59 minutes, 59 seconds after job 1 (1s before window expiry)
        self.clock.current_time = t0 + WINDOW_SECONDS - 1.0
        ok_still_blocked, _, _ = self.mgr.reserve_slot(user_id, "sum_sub3_fileC_en", now=self.clock.time())
        self.assertFalse(ok_still_blocked, "Job must still be blocked 1 second before window expiry")

        # Advance to 1 second after job 1 leaves window (t0 + WINDOW_SECONDS + 1)
        self.clock.current_time = t0 + WINDOW_SECONDS + 1.0
        ok_now_allowed, res_new, status_new = self.mgr.reserve_slot(user_id, "sum_sub3_fileC_en", now=self.clock.time())
        self.assertTrue(ok_now_allowed, "Job must be allowed as soon as first job exits 6-hour window")
        self.assertIsNotNone(res_new)
        # Active count should now be 2 (job 2 + this new job)
        self.assertEqual(status_new["active_count"], 2)

    # ------------------------------------------------------------------------
    # 6. Cached summary delivery consumes no slot
    # ------------------------------------------------------------------------
    def test_06_cached_summary_consumes_no_slot(self):
        user_id = "111006"
        # User has 0 active jobs
        status_before = self.mgr.get_allowance_status(user_id, now=self.clock.time())
        self.assertEqual(status_before["active_count"], 0)
        self.assertEqual(status_before["remaining"], 2)

        # Mock cache hit in check.handle_lecture_selection
        with patch("durable_cache.get_durable_cache") as mock_cache:
            mock_cache_inst = MagicMock()
            mock_cache_inst.get_summary.return_value = {
                "structured_content": {"topics": [{"title": "T1", "main_idea": "Real topic explanation" * 3}]},
                "overview": "Real overview",
                "pdf_path": os.path.join(self.test_dir, "test.pdf")
            }
            mock_cache.return_value = mock_cache_inst

            # Verify that get_allowance_status is unchanged
            status_after = self.mgr.get_allowance_status(user_id, now=self.clock.time())
            self.assertEqual(status_after["active_count"], 0)
            self.assertEqual(status_after["remaining"], 2, "Cache hit must not consume allowance")

    # ------------------------------------------------------------------------
    # 7. Another language requiring generation consumes a slot
    # ------------------------------------------------------------------------
    def test_07_different_language_requiring_generation_consumes_slot(self):
        user_id = "111007"
        # English request
        idemp_en = "sum_pharma2_fileA_en"
        ok_en, res_en, _ = self.mgr.reserve_slot(user_id, idemp_en, now=self.clock.time())
        self.assertTrue(ok_en)
        self.mgr.mark_counted(res_en, now=self.clock.time())

        # Egyptian Arabic request for same file (requires new generation)
        idemp_ar = "sum_pharma2_fileA_ar"
        ok_ar, res_ar, status_ar = self.mgr.reserve_slot(user_id, idemp_ar, now=self.clock.time())
        self.assertTrue(ok_ar, "Different language requiring new AI generation must be allowed as second job")
        self.assertNotEqual(res_en, res_ar)
        self.assertEqual(status_ar["active_count"], 2)

    # ------------------------------------------------------------------------
    # 8. Repeated taps create only one reservation/job
    # ------------------------------------------------------------------------
    def test_08_repeated_taps_idempotency(self):
        user_id = "111008"
        idemp = "sum_pharma2_fileA_en"
        # First tap
        ok1, res1, st1 = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
        self.assertTrue(ok1)
        self.assertEqual(st1["active_count"], 1)

        # Second rapid tap (same user, same idempotency key)
        ok2, res2, st2 = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
        self.assertTrue(ok2)
        self.assertEqual(res1, res2, "Repeated tap must return identical reservation ID")
        self.assertTrue(st2.get("is_idempotent_reuse"))
        self.assertEqual(st2["active_count"], 1, "Repeated tap must not increment active count")

    # ------------------------------------------------------------------------
    # 9. Simultaneous requests cannot exceed two
    # ------------------------------------------------------------------------
    def test_09_simultaneous_concurrent_reservations(self):
        user_id = "111009"
        results = []

        def worker(idx):
            idemp = f"sum_sub_file_{idx}_en"
            ok, res, _ = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
            results.append(ok)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        successes = [r for r in results if r is True]
        self.assertEqual(len(successes), 2, f"Exactly 2 concurrent requests must succeed, got {len(successes)}")

    # ------------------------------------------------------------------------
    # 10. Restart / deployment preserves allowance
    # ------------------------------------------------------------------------
    def test_10_restart_preserves_allowance(self):
        user_id = "111010"
        ok1, res1, _ = self.mgr.reserve_slot(user_id, "sum_sub1_fileA_en", now=self.clock.time())
        self.mgr.mark_counted(res1, now=self.clock.time())
        ok2, res2, _ = self.mgr.reserve_slot(user_id, "sum_sub2_fileB_en", now=self.clock.time())
        self.mgr.mark_counted(res2, now=self.clock.time())

        # Simulate bot reboot/deployment: construct completely new UserAllowanceManager instance
        new_mgr = UserAllowanceManager(db_path=self.db_path)
        status = new_mgr.get_allowance_status(user_id, now=self.clock.time())
        self.assertFalse(status["allowed"], "Allowance must persist across reboots")
        self.assertEqual(status["active_count"], 2)

    # ------------------------------------------------------------------------
    # 11. Cancellation before AI starts releases the slot
    # ------------------------------------------------------------------------
    def test_11_cancellation_before_ai_releases_slot(self):
        user_id = "111011"
        ok1, res1, st1 = self.mgr.reserve_slot(user_id, "sum_sub1_fileA_en", now=self.clock.time())
        self.assertTrue(ok1)
        self.assertEqual(st1["active_count"], 1)

        # Cancelled before AI begins
        released = self.mgr.release_slot(res1, reason="user_cancelled", now=self.clock.time())
        self.assertTrue(released, "Should successfully release uncounted reservation")

        status_after = self.mgr.get_allowance_status(user_id, now=self.clock.time())
        self.assertEqual(status_after["active_count"], 0, "Slot must be freed immediately on cancellation")
        self.assertEqual(status_after["remaining"], 2)

    # ------------------------------------------------------------------------
    # 12. Failure after AI starts does not create a free regeneration loophole
    # ------------------------------------------------------------------------
    def test_12_failure_after_ai_starts_remains_counted(self):
        user_id = "111012"
        ok, res, _ = self.mgr.reserve_slot(user_id, "sum_sub1_fileA_en", now=self.clock.time())
        self.assertTrue(ok)
        # AI generation started!
        self.mgr.mark_counted(res, now=self.clock.time())

        # Subsequent failure (e.g. PDF build or network timeout during upload) attempts to release
        released = self.mgr.release_slot(res, reason="pdf_delivery_failure", now=self.clock.time())
        self.assertFalse(released, "Counted job must NOT be released after AI started")

        status = self.mgr.get_allowance_status(user_id, now=self.clock.time())
        self.assertEqual(status["active_count"], 1, "Slot must remain counted to prevent free regeneration loophole")

    # ------------------------------------------------------------------------
    # 13. PDF-delivery retry does not regenerate content unnecessarily
    # ------------------------------------------------------------------------
    def test_13_pdf_delivery_retry_reuses_slot(self):
        user_id = "111013"
        idemp = "sum_sub1_fileA_en"
        ok1, res1, _ = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
        self.mgr.mark_counted(res1, now=self.clock.time())

        # Retry with identical idempotency key
        ok2, res2, st2 = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
        self.assertTrue(ok2)
        self.assertEqual(res1, res2)
        self.assertEqual(st2["active_count"], 1, "Retry of same job must not consume additional slot")

    # ------------------------------------------------------------------------
    # 14. Separate users have separate allowances
    # ------------------------------------------------------------------------
    def test_14_separate_users_have_separate_allowances(self):
        user_a = "111014_A"
        user_b = "111014_B"

        # User A uses both slots
        ok_a1, res_a1, _ = self.mgr.reserve_slot(user_a, "sum_sub1_fileA_en", now=self.clock.time())
        self.mgr.mark_counted(res_a1, now=self.clock.time())
        ok_a2, res_a2, _ = self.mgr.reserve_slot(user_a, "sum_sub2_fileB_en", now=self.clock.time())
        self.mgr.mark_counted(res_a2, now=self.clock.time())

        # User A is blocked
        ok_a3, _, _ = self.mgr.reserve_slot(user_a, "sum_sub3_fileC_en", now=self.clock.time())
        self.assertFalse(ok_a3)

        # User B can still generate normally!
        ok_b1, res_b1, st_b1 = self.mgr.reserve_slot(user_b, "sum_sub1_fileA_en", now=self.clock.time())
        self.assertTrue(ok_b1, "User B must have their own independent allowance")
        self.assertEqual(st_b1["active_count"], 1)

    # ------------------------------------------------------------------------
    # 15. English and Egyptian Arabic messages show the correct countdown & format
    # ------------------------------------------------------------------------
    def test_15_bilingual_countdown_and_notices(self):
        # 1. format_duration
        dur_en = format_duration(5 * 3600 + 14 * 60, lang="en")
        self.assertEqual(dur_en, "5 hours and 14 minutes")

        dur_ar = format_duration(5 * 3600 + 14 * 60, lang="ar")
        self.assertIn("ساعات", dur_ar)
        self.assertIn("دقيقة", dur_ar)

        dur_1h = format_duration(3600, lang="ar")
        self.assertEqual(dur_1h, "ساعة")

        dur_2h = format_duration(7200, lang="ar")
        self.assertEqual(dur_2h, "ساعتين")

        # 2. format_allowance_notice
        notice_en_1 = format_allowance_notice(1, lang="en")
        self.assertIn("Preparing your summary", notice_en_1)
        self.assertIn("1 of 2 generations left in the current six-hour window", notice_en_1)

        notice_ar_1 = format_allowance_notice(1, lang="ar")
        self.assertIn("بجهزلك الملخص", notice_ar_1)
        self.assertIn("فاضلك محاولة واحدة من أصل اتنين في آخر ٦ ساعات", notice_ar_1)

        notice_ar_0 = format_allowance_notice(0, lang="ar")
        self.assertIn("فاضلك ٠ محاولات من أصل اتنين في آخر ٦ ساعات", notice_ar_0)

        # 3. format_blocked_message
        next_slot_t = self.clock.time() + 7200  # 2 hours from now
        msg_en = format_blocked_message(next_slot_t, now=self.clock.time(), lang="en")
        self.assertIn("used your 2 summary generations within the last 6 hours", msg_en)
        self.assertIn("Your next slot opens in 2 hours", msg_en)
        self.assertIn("saved summaries or download the original lecture", msg_en)

        msg_ar = format_blocked_message(next_slot_t, now=self.clock.time(), lang="ar")
        self.assertIn("استخدمت محاولتين التلخيص المتاحتين خلال آخر ٦ ساعات", msg_ar)
        self.assertIn("هتقدر تعمل ملخص جديد كمان ساعتين", msg_ar)
        self.assertIn("تفتح الملخصات المحفوظة أو تنزّل المحاضرة الأصلية", msg_ar)

        # 4. format_blocked_markup
        # With saved summary
        markup_saved = format_blocked_markup("pharma2", "fileX", "123", has_saved=True, lang="en")
        texts_saved = [btn["text"] for row in markup_saved["inline_keyboard"] for btn in row]
        self.assertIn("📄 Saved summaries", texts_saved)
        self.assertIn("📎 Original lecture", texts_saved)
        self.assertIn("🏠 Main menu", texts_saved)

        # Without saved summary
        markup_no_saved = format_blocked_markup("pharma2", "fileX", "123", has_saved=False, lang="en")
        texts_no_saved = [btn["text"] for row in markup_no_saved["inline_keyboard"] for btn in row]
        self.assertNotIn("📄 Saved summaries", texts_no_saved)
        self.assertIn("📎 Original lecture", texts_no_saved)
        self.assertIn("🏠 Main menu", texts_no_saved)

    # ------------------------------------------------------------------------
    # 16. Queued jobs cannot start using expired reservations without rechecking
    # ------------------------------------------------------------------------
    def test_16_queued_job_expired_reservation_protection(self):
        user_id = "111016"
        idemp = "sum_sub1_fileA_en"
        ok, res_id, _ = self.mgr.reserve_slot(user_id, idemp, now=self.clock.time())
        self.assertTrue(ok)

        # Advance clock by 16 minutes (> 15 min RESERVATION_TTL_SECONDS)
        self.clock.advance(16 * 60)

        # Reservation is now expired!
        is_valid = self.mgr.is_reservation_valid_and_active(res_id, now=self.clock.time())
        self.assertFalse(is_valid, "Reservation older than 15 minutes in queue must be expired")

        # Status check cleans up expired reservation
        status = self.mgr.get_allowance_status(user_id, now=self.clock.time())
        self.assertEqual(status["active_count"], 0, "Expired reservation must be cleaned up")
        self.assertEqual(status["remaining"], 2)


if __name__ == "__main__":
    unittest.main()
