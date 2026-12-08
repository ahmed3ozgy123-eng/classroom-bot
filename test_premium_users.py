"""
test_premium_users.py
======================
Unit test suite verifying exclusive premium user support:
- Specific Telegram ID (8690074390) is granted unlimited generative AI access.
- Premium users can generate unlimited summaries and Olive Seed images (no 2-uses/6h block).
- Standard users remain strictly limited to 2 uses per 6-hour window.
- Notice formatting displays exclusive premium status in English and Egyptian Arabic.
- Dynamic persistence via state.json and PREMIUM_USER_IDS environment variable.
"""

import os
import json
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import user_allowance_manager
from user_allowance_manager import (
    UserAllowanceManager,
    is_premium_user,
    get_premium_user_ids,
    add_premium_user,
    remove_premium_user,
    format_allowance_notice,
    format_olive_allowance_notice,
    DEFAULT_PREMIUM_USER_IDS,
    MAX_SUMMARY_JOBS_PER_WINDOW,
    OLIVE_SEED_MAX_PER_WINDOW
)
import check
import i18n


class PremiumUsersAllowanceTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_premium.db")
        self.mgr = UserAllowanceManager(db_path=self.db_path)
        self.target_premium_id = "8690074390"
        self.standard_id = "9998887771"
        self.orig_nav = check.NAV_STATE_FILE
        self.orig_rem = check.REMINDERS_FILE
        self.orig_i18n = i18n.STATE_FILE
        self.orig_langs = dict(i18n._user_languages)
        check.NAV_STATE_FILE = os.path.join(self.temp_dir.name, "state.json")
        check.REMINDERS_FILE = os.path.join(self.temp_dir.name, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        del self.mgr
        self.temp_dir.cleanup()

    def test_01_target_id_is_premium_by_default(self):
        """Verify the exact Telegram IDs 8690074390 and 8706208586 are registered as premium by default."""
        self.assertIn("8690074390", DEFAULT_PREMIUM_USER_IDS)
        self.assertIn("8706208586", DEFAULT_PREMIUM_USER_IDS)
        self.assertIn("7613911341", DEFAULT_PREMIUM_USER_IDS)
        self.assertTrue(is_premium_user("8690074390"))
        self.assertTrue(is_premium_user(8690074390))  # int support
        self.assertTrue(is_premium_user("8706208586"))
        self.assertTrue(is_premium_user(8706208586))  # int support
        self.assertTrue(is_premium_user("7613911341"))
        self.assertTrue(is_premium_user(7613911341))  # int support
        self.assertFalse(is_premium_user(self.standard_id))

    def test_02_premium_user_unlimited_summaries(self):
        """Verify premium user can reserve 5+ lecture summaries without being blocked at 2."""
        now = 1729280000.0
        # Make 5 distinct reservations within the same window
        for i in range(5):
            idemp = f"sum_test_lecture_{i}_en"
            ok, res_id, status = self.mgr.reserve_slot(self.target_premium_id, idemp, now=now)
            self.assertTrue(ok, f"Request {i+1} must be allowed for premium user")
            self.assertIsNotNone(res_id)
            self.assertTrue(status.get("is_premium"))
            self.assertEqual(status.get("remaining"), 999999)
            self.assertEqual(status.get("max_per_window"), "unlimited")
            # Mark counted
            self.mgr.mark_counted(res_id, now=now)

        # Allowance status must still show allowed
        st = self.mgr.get_allowance_status(self.target_premium_id, now=now)
        self.assertTrue(st["allowed"])
        self.assertTrue(st["is_premium"])
        self.assertEqual(st["remaining"], 999999)

    def test_03_standard_user_strictly_capped_at_two_summaries(self):
        """Verify standard non-premium user is blocked on the 3rd summary."""
        now = 1729280000.0
        # 1st: allowed
        ok1, res1, _ = self.mgr.reserve_slot(self.standard_id, "sum_lec1", now=now)
        self.assertTrue(ok1)
        self.mgr.mark_counted(res1, now=now)

        # 2nd: allowed
        ok2, res2, _ = self.mgr.reserve_slot(self.standard_id, "sum_lec2", now=now)
        self.assertTrue(ok2)
        self.mgr.mark_counted(res2, now=now)

        # 3rd: BLOCKED
        ok3, res3, st3 = self.mgr.reserve_slot(self.standard_id, "sum_lec3", now=now)
        self.assertFalse(ok3)
        self.assertIsNone(res3)
        self.assertEqual(st3["remaining"], 0)
        self.assertEqual(st3["reason"], "LIMIT_EXCEEDED")
        self.assertFalse(st3.get("is_premium", False))

    def test_04_premium_user_unlimited_olive_seed(self):
        """Verify premium user can generate unlimited Olive Seed visual sheets."""
        now = 1729280000.0
        for i in range(5):
            idemp = f"olive_seed_lec_{i}_en"
            ok, res_id, status = self.mgr.reserve_olive_slot(self.target_premium_id, idemp, now=now)
            self.assertTrue(ok, f"Olive Seed request {i+1} must be allowed for premium user")
            self.assertIsNotNone(res_id)
            self.assertTrue(status.get("is_premium"))
            self.assertEqual(status.get("remaining"), 999999)
            self.assertEqual(status.get("max_per_window"), "unlimited")
            self.mgr.mark_olive_counted(res_id, now=now)

        st = self.mgr.get_olive_allowance_status(self.target_premium_id, now=now)
        self.assertTrue(st["allowed"])
        self.assertTrue(st["is_premium"])
        self.assertEqual(st["remaining"], 999999)

    def test_05_standard_user_strictly_capped_at_two_olive_seeds(self):
        """Verify standard user is blocked on the 3rd Olive Seed generation."""
        now = 1729280000.0
        ok1, ro1, _ = self.mgr.reserve_olive_slot(self.standard_id, "olive_1", now=now)
        self.assertTrue(ok1)
        self.mgr.mark_olive_counted(ro1, now=now)

        ok2, ro2, _ = self.mgr.reserve_olive_slot(self.standard_id, "olive_2", now=now)
        self.assertTrue(ok2)
        self.mgr.mark_olive_counted(ro2, now=now)

        ok3, ro3, st3 = self.mgr.reserve_olive_slot(self.standard_id, "olive_3", now=now)
        self.assertFalse(ok3)
        self.assertIsNone(ro3)
        self.assertEqual(st3["remaining"], 0)
        self.assertEqual(st3["reason"], "LIMIT_EXCEEDED")

    def test_06_bilingual_notice_formatting(self):
        """Verify bilingual notice messages show unlimited premium badge for premium users."""
        # English summary notice
        en_prem = format_allowance_notice(remaining=999999, lang="en", is_premium=True)
        self.assertIn("Exclusive Premium Member: Unlimited AI generations", en_prem)

        # Arabic summary notice
        ar_prem = format_allowance_notice(remaining=999999, lang="ar", is_premium=True)
        self.assertIn("عضوية بريميوم مميزة: استخدام غير محدود", ar_prem)

        # Standard notices show countdown
        en_std = format_allowance_notice(remaining=1, lang="en", is_premium=False)
        self.assertIn("1 of 2 generations left", en_std)

        ar_std = format_allowance_notice(remaining=1, lang="ar", is_premium=False)
        self.assertIn("فاضلك محاولة واحدة من أصل اتنين", ar_std)

        # Olive Seed notices
        en_olive_prem = format_olive_allowance_notice(remaining=999999, lang="en", is_premium=True)
        self.assertIn("Unlimited Olive Seed generations", en_olive_prem)

        ar_olive_prem = format_olive_allowance_notice(remaining=999999, lang="ar", is_premium=True)
        self.assertIn("عضوية بريميوم مميزة: استخدام غير محدود", ar_olive_prem)

    def test_07_environment_variable_override(self):
        """Verify additional premium IDs can be supplied via PREMIUM_USER_IDS env var."""
        with patch.dict(os.environ, {"PREMIUM_USER_IDS": "555123456, 777987654"}):
            self.assertTrue(is_premium_user("555123456"))
            self.assertTrue(is_premium_user("777987654"))
            # Default ID must still be premium
            self.assertTrue(is_premium_user("8690074390"))

    def test_08_premium_command_dispatch(self):
        """Verify /premium command correctly displays premium status."""
        import i18n
        i18n.save_user_language("8690074390", "en")
        i18n.save_user_language("123456789", "en")
        sent_messages = []
        with patch.object(check, "send", side_effect=lambda msg, **kw: sent_messages.append(msg)):
            # Premium user checking their status
            check.dispatch_command("/premium", chat_id="8690074390", user_id="8690074390")
            self.assertTrue(len(sent_messages) > 0)
            self.assertIn("Exclusive Premium Membership", sent_messages[0])
            self.assertIn("Unlimited", sent_messages[0])

            sent_messages.clear()
            # Standard user checking their status
            check.dispatch_command("/premium", chat_id="123456789", user_id="123456789")
            self.assertTrue(len(sent_messages) > 0)
            self.assertIn("Standard Membership", sent_messages[0])


if __name__ == "__main__":
    unittest.main()
