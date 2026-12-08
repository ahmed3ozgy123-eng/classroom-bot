"""
test_reminders_all_users.py
===========================
Comprehensive unit test suite verifying that deadline reminders work for ALL users,
not just the bot owner.
Covers:
1. Automatic subscriber registration & persistence across state files.
2. Independent per-user reminder enable/disable toggles.
3. Multi-user delivery: all active subscribers receive deadline alerts in their preferred language.
4. Opted-out users receive zero reminders.
5. Deduplication: no duplicate reminder notifications across repeated check cycles.
6. Late arrival handling: urgent <= 2h window sends only 2h reminder and suppresses stale 24h.
7. Fault isolation: delivery failure to one user does not interrupt other users.
8. Interactive reminders menu & inline button toggling.
"""

import os
import json
import time
import tempfile
import unittest
import datetime as dt
from unittest.mock import patch, MagicMock

import check
import i18n


class TestRemindersAllUsers(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.rem_file = os.path.join(self.temp_dir.name, "test_reminders.json")
        self.rem_tmp_file = os.path.join(self.temp_dir.name, "test_reminders_tmp.json")
        self.state_file = os.path.join(self.temp_dir.name, "test_state.json")

        self.orig_rem_file = check.REMINDERS_FILE
        self.orig_rem_tmp = check.REMINDERS_TMP_FILE
        self.orig_state_file = check.NAV_STATE_FILE
        self.orig_i18n_state = i18n.STATE_FILE
        self.orig_i18n_langs = dict(i18n._user_languages)
        self.orig_chat_id = check.CHAT_ID

        check.REMINDERS_FILE = self.rem_file
        check.REMINDERS_TMP_FILE = self.rem_tmp_file
        check.NAV_STATE_FILE = self.state_file
        i18n.STATE_FILE = self.state_file
        check.CHAT_ID = "owner_999"

        # Pre-populate state file with existing users
        with open(self.state_file, "w", encoding="utf-8") as sf:
            json.dump({
                "user_languages": {
                    "owner_999": "en",
                    "user_ar_101": "ar",
                    "user_en_202": "en"
                },
                "active_menus": {
                    "owner_999": 1001,
                    "user_ar_101": 1002
                }
            }, sf)

        # Clear i18n cache
        i18n.save_user_language("owner_999", "en")
        i18n.save_user_language("user_ar_101", "ar")
        i18n.save_user_language("user_en_202", "en")

    def tearDown(self):
        check.REMINDERS_FILE = self.orig_rem_file
        check.REMINDERS_TMP_FILE = self.orig_rem_tmp
        check.NAV_STATE_FILE = self.orig_state_file
        i18n.STATE_FILE = self.orig_i18n_state
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_i18n_langs)
        check.CHAT_ID = self.orig_chat_id
        self.temp_dir.cleanup()

    # -----------------------------------------------------------------------
    # 1. Subscriber Registration & Persistence
    # -----------------------------------------------------------------------
    def test_01_subscriber_registration_and_auto_seeding(self):
        # Initial load should auto-seed owner and users from state file
        rem = check.load_reminders()
        subs = rem.get("subscribers", {})
        self.assertIn("owner_999", subs)
        self.assertIn("user_ar_101", subs)
        self.assertIn("user_en_202", subs)
        self.assertTrue(subs["owner_999"]["enabled"])
        self.assertTrue(subs["user_ar_101"]["enabled"])

        # New user interacts with bot via command
        check.register_reminder_subscriber("user_new_303", user_id="user_new_303")
        rem2 = check.load_reminders()
        self.assertIn("user_new_303", rem2["subscribers"])
        self.assertTrue(check.is_user_reminders_enabled("user_new_303"))

    # -----------------------------------------------------------------------
    # 2. Independent Per-User Toggles
    # -----------------------------------------------------------------------
    def test_02_per_user_reminders_toggle(self):
        # User 101 turns off reminders
        check.set_user_reminders_enabled("user_ar_101", False)
        self.assertFalse(check.is_user_reminders_enabled("user_ar_101"))

        # User 202 and owner must remain enabled
        self.assertTrue(check.is_user_reminders_enabled("owner_999"))
        self.assertTrue(check.is_user_reminders_enabled("user_en_202"))

        # Check active subscribers list
        rem = check.load_reminders()
        active = check.get_active_reminder_subscribers(rem)
        self.assertIn("owner_999", active)
        self.assertIn("user_en_202", active)
        self.assertNotIn("user_ar_101", active)

        # User 101 turns reminders back on
        check.set_user_reminders_enabled("user_ar_101", True)
        self.assertTrue(check.is_user_reminders_enabled("user_ar_101"))
        rem_after = check.load_reminders()
        active_after = check.get_active_reminder_subscribers(rem_after)
        self.assertIn("user_ar_101", active_after)

    # -----------------------------------------------------------------------
    # 3. Multi-User Delivery Across Languages
    # -----------------------------------------------------------------------
    @patch("check.send")
    def test_03_check_reminders_delivers_to_all_subscribers(self, mock_send):
        now = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)
        deadline = now + dt.timedelta(hours=20)  # Inside 24h window (2.0 < hours_left <= 24.0)

        # Mock Classroom data with an assignment
        item_id = "test_quiz_multi_1"
        classroom_data = [
            (
                {"name": "Pharmacology II"},
                [
                    {
                        "id": "12345",
                        "title": "Antidepressants Midterm Quiz",
                        "dueDate": {"year": deadline.year, "month": deadline.month, "day": deadline.day},
                        "dueTime": {"hours": deadline.hour, "minutes": deadline.minute},
                        "alternateLink": "https://classroom.google.com/test_quiz_1"
                    }
                ],
                []
            )
        ]

        rem_state = check.load_reminders()

        with patch("check.from_calendar", return_value=([], None)):
            check.check_reminders(classroom_data, None, now, rem_state)

        # Verify send was called for ALL active subscribers (owner_999, user_ar_101, user_en_202)
        sent_chats = [call.kwargs.get("chat_id") for call in mock_send.call_args_list]
        self.assertIn("owner_999", sent_chats)
        self.assertIn("user_ar_101", sent_chats)
        self.assertIn("user_en_202", sent_chats)

        # Check language differentiation
        for call in mock_send.call_args_list:
            cid = call.kwargs.get("chat_id")
            msg_text = call.args[0]
            if cid == "user_ar_101":
                self.assertIn("تنبيه", msg_text)
                self.assertIn("المادة", msg_text)
            elif cid in ("owner_999", "user_en_202"):
                self.assertIn("Upcoming", msg_text)
                self.assertIn("Course", msg_text)

        # Verify sent records
        sent_record = rem_state["sent"].get("https://classroom.google.com/test_quiz_1")
        self.assertIsNotNone(sent_record)
        self.assertIn("24h", sent_record["sent_to"]["owner_999"])
        self.assertIn("24h", sent_record["sent_to"]["user_ar_101"])
        self.assertIn("24h", sent_record["sent_to"]["user_en_202"])

    # -----------------------------------------------------------------------
    # 4. Opted-Out User Receives No Reminders
    # -----------------------------------------------------------------------
    @patch("check.send")
    def test_04_disabled_user_receives_no_reminders(self, mock_send):
        # Opt out user_en_202
        check.set_user_reminders_enabled("user_en_202", False)

        now = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)
        deadline = now + dt.timedelta(hours=18)
        classroom_data = [
            (
                {"name": "Microbiology"},
                [
                    {
                        "id": "67890",
                        "title": "Chemotherapy Assignment",
                        "dueDate": {"year": deadline.year, "month": deadline.month, "day": deadline.day},
                        "dueTime": {"hours": deadline.hour, "minutes": deadline.minute},
                        "alternateLink": "https://classroom.google.com/test_assign_2"
                    }
                ],
                []
            )
        ]

        rem_state = check.load_reminders()
        with patch("check.from_calendar", return_value=([], None)):
            check.check_reminders(classroom_data, None, now, rem_state)

        sent_chats = [call.kwargs.get("chat_id") for call in mock_send.call_args_list]
        self.assertIn("owner_999", sent_chats)
        self.assertIn("user_ar_101", sent_chats)
        self.assertNotIn("user_en_202", sent_chats)

    # -----------------------------------------------------------------------
    # 5. Deduplication on Subsequent Check Runs
    # -----------------------------------------------------------------------
    @patch("check.send")
    def test_05_no_duplicate_reminders_sent(self, mock_send):
        now = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)
        deadline = now + dt.timedelta(hours=15)
        classroom_data = [
            (
                {"name": "Parasitology"},
                [
                    {
                        "id": "11111",
                        "title": "Entamoeba Lab Quiz",
                        "dueDate": {"year": deadline.year, "month": deadline.month, "day": deadline.day},
                        "dueTime": {"hours": deadline.hour, "minutes": deadline.minute},
                        "alternateLink": "https://classroom.google.com/test_quiz_dedup"
                    }
                ],
                []
            )
        ]

        rem_state = check.load_reminders()

        # Run 1: Sends to all 3
        with patch("check.from_calendar", return_value=([], None)):
            check.check_reminders(classroom_data, None, now, rem_state)
        self.assertEqual(mock_send.call_count, 3)

        mock_send.reset_mock()

        # Run 2 (5 mins later): Should send 0 duplicate reminders
        now_plus_5 = now + dt.timedelta(minutes=5)
        with patch("check.from_calendar", return_value=([], None)):
            check.check_reminders(classroom_data, None, now_plus_5, rem_state)
        self.assertEqual(mock_send.call_count, 0)

    # -----------------------------------------------------------------------
    # 6. Late Arrival Handling (Urgent 2h only)
    # -----------------------------------------------------------------------
    @patch("check.send")
    def test_06_late_urgent_reminder_only_2h_sent(self, mock_send):
        now = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)
        deadline = now + dt.timedelta(hours=1.2)  # Under 2h window directly
        classroom_data = [
            (
                {"name": "Phytochemistry"},
                [
                    {
                        "id": "22222",
                        "title": "Carbohydrates Flash Quiz",
                        "dueDate": {"year": deadline.year, "month": deadline.month, "day": deadline.day},
                        "dueTime": {"hours": deadline.hour, "minutes": deadline.minute},
                        "alternateLink": "https://classroom.google.com/test_quiz_urgent"
                    }
                ],
                []
            )
        ]

        rem_state = check.load_reminders()
        with patch("check.from_calendar", return_value=([], None)):
            check.check_reminders(classroom_data, None, now, rem_state)

        # 3 messages sent (2h urgent)
        self.assertEqual(mock_send.call_count, 3)
        for call in mock_send.call_args_list:
            msg = call.args[0]
            self.assertIn("🚨", msg)

        # Both 24h and 2h marked so stale 24h is never delivered
        sent_record = rem_state["sent"].get("https://classroom.google.com/test_quiz_urgent")
        for cid in ("owner_999", "user_ar_101", "user_en_202"):
            self.assertIn("2h", sent_record["sent_to"][cid])
            self.assertIn("24h", sent_record["sent_to"][cid])

    # -----------------------------------------------------------------------
    # 7. Fault Isolation Across Users
    # -----------------------------------------------------------------------
    def test_07_fault_isolation_on_user_send_failure(self):
        now = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)
        deadline = now + dt.timedelta(hours=10)
        classroom_data = [
            (
                {"name": "Dosage Forms"},
                [
                    {
                        "id": "33333",
                        "title": "Emulsions Quiz",
                        "dueDate": {"year": deadline.year, "month": deadline.month, "day": deadline.day},
                        "dueTime": {"hours": deadline.hour, "minutes": deadline.minute},
                        "alternateLink": "https://classroom.google.com/test_quiz_err"
                    }
                ],
                []
            )
        ]

        delivered = []

        def mock_failing_send(text, chat_id=None, **kwargs):
            if chat_id == "user_ar_101":
                raise RuntimeError("Telegram 403: bot was blocked by user")
            delivered.append(chat_id)

        rem_state = check.load_reminders()
        with patch("check.send", side_effect=mock_failing_send):
            with patch("check.from_calendar", return_value=([], None)):
                # Must not raise exception
                check.check_reminders(classroom_data, None, now, rem_state)

        # owner_999 and user_en_202 still received their alerts
        self.assertIn("owner_999", delivered)
        self.assertIn("user_en_202", delivered)

    # -----------------------------------------------------------------------
    # 8. Interactive Menu & In-Place Toggle
    # -----------------------------------------------------------------------
    @patch("check.show_screen")
    def test_08_interactive_reminders_menu_and_toggle(self, mock_show_screen):
        # 1. Show reminders menu for enabled user
        check.show_reminders_menu(message_id=555, chat_id="user_en_202", user_id="user_en_202")
        mock_show_screen.assert_called_once()
        text_arg = mock_show_screen.call_args[0][1]
        markup_arg = mock_show_screen.call_args[0][2]
        self.assertIn("Enabled", text_arg)
        btn = markup_arg["inline_keyboard"][0][0]
        self.assertEqual(btn["callback_data"], "reminders:off")
        self.assertIn("Turn Off", btn["text"])

        mock_show_screen.reset_mock()

        # 2. Toggle via callback
        check.dispatch_callback("reminders:off", message_id=555, chat_id="user_en_202", user_id="user_en_202")
        self.assertFalse(check.is_user_reminders_enabled("user_en_202"))

        # Screen re-rendered with new disabled state
        text_arg2 = mock_show_screen.call_args[0][1]
        markup_arg2 = mock_show_screen.call_args[0][2]
        self.assertIn("Disabled", text_arg2)
        btn2 = markup_arg2["inline_keyboard"][0][0]
        self.assertEqual(btn2["callback_data"], "reminders:on")
        self.assertIn("Turn On", btn2["text"])


if __name__ == "__main__":
    unittest.main()
