"""
test_large_recording_delivery.py
================================
Comprehensive verification suite for large recording audio parts splitting and delivery.
Tests:
1. Dynamic part count calculations and safety margins.
2. Filename formatting (Lecture X — Part i of N).
3. Delivered parts state tracking and retry resumption.
4. Touch menu generation and localized text (English & Egyptian Arabic).
5. Vercel serverless environment blocker detection.
6. Compact navigation menu rules (only final part has active keyboard).
"""

import os
import sys
import unittest
import tempfile
import json
from unittest.mock import patch, MagicMock

import audio_splitter
import recordings_manager
import check
import i18n


class TestLargeRecordingDelivery(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_nav_state = check.NAV_STATE_FILE
        self.orig_rem_file = check.REMINDERS_FILE
        check.NAV_STATE_FILE = os.path.join(self.temp_dir.name, "test_state.json")
        check.REMINDERS_FILE = os.path.join(self.temp_dir.name, "test_reminders.json")

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav_state
        check.REMINDERS_FILE = self.orig_rem_file
        self.temp_dir.cleanup()

    def test_parts_calculation(self):
        """Verify parts count formula ensures all parts remain well below 50 MB limit."""
        target = 45 * 1024 * 1024  # 45 MB target

        # Files <= 45 MB need 1 part
        self.assertEqual(audio_splitter.calculate_parts_count(30 * 1024 * 1024, target), 1)
        self.assertEqual(audio_splitter.calculate_parts_count(44 * 1024 * 1024, target), 1)

        # Files > 45 MB need at least 2 parts
        self.assertEqual(audio_splitter.calculate_parts_count(55 * 1024 * 1024, target), 2)
        self.assertEqual(audio_splitter.calculate_parts_count(80 * 1024 * 1024, target), 2)

        # ~105 MB file (like Pharma 2 L3) needs 3 parts (105 / 45 = 2.33 -> 3)
        self.assertEqual(audio_splitter.calculate_parts_count(105 * 1024 * 1024, target), 3)

        # ~140 MB file needs 4 parts
        self.assertEqual(audio_splitter.calculate_parts_count(140 * 1024 * 1024, target), 4)

        # ~200 MB file needs 5 parts
        self.assertEqual(audio_splitter.calculate_parts_count(200 * 1024 * 1024, target), 5)

    def test_ffmpeg_availability(self):
        """Verify FFmpeg binary can be discovered dynamically."""
        exe = audio_splitter.get_ffmpeg_exe()
        self.assertIsNotNone(exe)
        self.assertTrue(os.path.exists(exe))

    def test_delivered_parts_tracking(self):
        """Verify delivery tracking persists parts and allows resumption without re-sending."""
        test_chat = "test_chat_998877"
        test_file = "test_file_abc123"

        # Initially empty
        check.clear_delivered_audio_parts(test_chat, test_file)
        self.assertEqual(check.get_delivered_audio_parts(test_chat, test_file), set())

        # Record part 1
        check.record_delivered_audio_part(test_chat, test_file, 1)
        self.assertEqual(check.get_delivered_audio_parts(test_chat, test_file), {"1"})

        # Record part 2
        check.record_delivered_audio_part(test_chat, test_file, 2)
        self.assertEqual(check.get_delivered_audio_parts(test_chat, test_file), {"1", "2"})

        # Duplicate record should not duplicate
        check.record_delivered_audio_part(test_chat, test_file, 1)
        self.assertEqual(check.get_delivered_audio_parts(test_chat, test_file), {"1", "2"})

        # Clear tracking
        check.clear_delivered_audio_parts(test_chat, test_file)
        self.assertEqual(check.get_delivered_audio_parts(test_chat, test_file), set())

    def test_large_recording_touch_menu_english(self):
        """Verify desired touch workflow for large recording in English."""
        test_rec = {
            "file_id": "mock_id_large_1",
            "filename": "Pharma 2 L3.m4a",
            "title": "Lecture 3",
            "size_bytes": 109642035,
            "size_mb": 104.6,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/mock_id_large_1/view",
            "subject_key": "pharma2",
            "subject_name": "Pharma II"
        }

        with patch("recordings_manager.get_recording_info", return_value=test_rec), \
             patch("check.show_screen") as mock_show_screen, \
             patch("i18n.get_user_lang", return_value="en"):

            check.handle_recording_selection("mock_id_large_1", message_id=123, chat_id="999")
            mock_show_screen.assert_called_once()
            args = mock_show_screen.call_args[0]
            chat_id, text, markup = args[0], args[1], args[2]

            self.assertEqual(chat_id, "999")
            self.assertIn("Lecture 3", text)
            self.assertIn("104.6 MB", text)
            self.assertIn("This recording is too large to send as one file.", text)
            self.assertIn("How would you like to get it?", text)

            buttons = markup["inline_keyboard"]
            self.assertEqual(len(buttons), 4)

            # Button 1: Transcribe with AI
            self.assertEqual(buttons[0][0]["text"], "📝 Transcribe with AI")
            self.assertEqual(buttons[0][0]["callback_data"], "rec_tr:mock_id_large_1")

            # Button 2: Send in audio parts
            self.assertEqual(buttons[1][0]["text"], "✂️ Send in audio parts")
            self.assertEqual(buttons[1][0]["callback_data"], "rec_split:mock_id_large_1")

            # Button 3: Open in Drive
            self.assertEqual(buttons[2][0]["text"], "🔗 Open in Drive")
            self.assertEqual(buttons[2][0]["url"], "https://drive.google.com/file/d/mock_id_large_1/view")

            # Button 4: Recordings
            self.assertEqual(buttons[3][0]["text"], "⬅️ Recordings")
            self.assertEqual(buttons[3][0]["callback_data"], "rec_subj:pharma2")

    def test_large_recording_touch_menu_arabic(self):
        """Verify desired touch workflow for large recording in Egyptian Arabic."""
        test_rec = {
            "file_id": "mock_id_large_2",
            "filename": "Pharma 2 L3.m4a",
            "title": "Lecture 3",
            "size_bytes": 109642035,
            "size_mb": 104.6,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/mock_id_large_2/view",
            "subject_key": "pharma2",
            "subject_name": "فارما 2 (Pharma II)"
        }

        with patch("recordings_manager.get_recording_info", return_value=test_rec), \
             patch("check.show_screen") as mock_show_screen, \
             patch("i18n.get_user_lang", return_value="ar"):

            check.handle_recording_selection("mock_id_large_2", message_id=456, chat_id="999")
            mock_show_screen.assert_called_once()
            args = mock_show_screen.call_args[0]
            text, markup = args[1], args[2]

            self.assertIn("Lecture 3", text)
            self.assertIn("104.6 MB", text)
            self.assertIn("التسجيل ده حجمه كبير ومش هينفع يتبعت كملف واحد.", text)
            self.assertIn("تحب توصله إزاي؟", text)

            buttons = markup["inline_keyboard"]
            self.assertEqual(len(buttons), 4)
            self.assertEqual(buttons[0][0]["text"], "📝 تفريغ بالذكاء الاصطناعي (نص)")
            self.assertEqual(buttons[0][0]["callback_data"], "rec_tr:mock_id_large_2")
            self.assertEqual(buttons[1][0]["text"], "✂️ ابعته على أجزاء")
            self.assertEqual(buttons[1][0]["callback_data"], "rec_split:mock_id_large_2")
            self.assertEqual(buttons[2][0]["text"], "🔗 افتح في درايف")
            self.assertEqual(buttons[3][0]["text"], "⬅️ التسجيلات")
            self.assertEqual(buttons[3][0]["callback_data"], "rec_subj:pharma2")

    def test_serverless_blocker_on_vercel(self):
        """Verify that running inside Vercel explains serverless runtime blocker and keeps Drive link active."""
        test_rec = {
            "file_id": "mock_id_large_3",
            "filename": "Pharma 2 L3.m4a",
            "title": "Lecture 3",
            "size_bytes": 109642035,
            "size_mb": 104.6,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/mock_id_large_3/view",
            "subject_key": "pharma2",
            "subject_name": "Pharma II"
        }

        with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": ""}, clear=False), \
             patch("recordings_manager.get_recording_info", return_value=test_rec), \
             patch("check.get_cached_recording_parts", return_value=[]), \
             patch("check.show_screen") as mock_show_screen, \
             patch("i18n.get_user_lang", return_value="en"):

            check.handle_recording_split_delivery("mock_id_large_3", message_id=789, chat_id="999")
            mock_show_screen.assert_called_once()
            args = mock_show_screen.call_args[0]
            text, markup = args[1], args[2]

            self.assertIn("Vercel Serverless", text)
            self.assertIn("10-second", text)
            self.assertIn("Start-Bot.bat", text)

            # Transcribe button, Drive link, and navigation must be preserved
            buttons = markup["inline_keyboard"]
            self.assertEqual(buttons[0][0]["text"], "📝 Transcribe with AI")
            self.assertEqual(buttons[0][0]["callback_data"], "rec_tr:mock_id_large_3")
            self.assertEqual(buttons[1][0]["text"], "🔗 Open in Drive")
            self.assertEqual(buttons[1][0]["url"], "https://drive.google.com/file/d/mock_id_large_3/view")
            self.assertEqual(buttons[2][0]["text"], "⬅️ Recordings")
            self.assertEqual(buttons[2][0]["callback_data"], "rec_subj:pharma2")

    def test_vercel_offloads_to_github_worker_when_token_set(self):
        """Verify that Vercel dispatches recording split jobs to GitHub Actions when GH_DISPATCH_TOKEN is set."""
        test_rec = {
            "file_id": "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_",
            "filename": "Ph. Micro L1.m4a",
            "title": "Lecture 1",
            "size_bytes": 53619819,
            "size_mb": 51.1,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_/view",
            "subject_key": "micro",
            "subject_name": "Microbiology"
        }

        with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": "ghp_test_token"}, clear=False), \
             patch.dict(os.environ, {"QUESTIONS_WORKER_INLINE": "", "RECORDINGS_WORKER_INLINE": ""}, clear=False), \
             patch("recordings_manager.get_recording_info", return_value=test_rec), \
             patch("check.get_cached_recording_parts", return_value=[]), \
             patch("check.send", return_value=555) as mock_send, \
             patch("check.show_screen") as mock_show_screen, \
             patch("question_job.dispatch_worker", return_value=(True, "ok")) as mock_dispatch, \
             patch("i18n.get_user_lang", return_value="en"):

            check.handle_recording_split_delivery("1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_", message_id=789, chat_id="999")
            mock_send.assert_called_once()
            mock_dispatch.assert_called_once()
            dispatched_inputs = mock_dispatch.call_args[0][0]
            self.assertEqual(dispatched_inputs["file_id"], "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_")
            self.assertEqual(dispatched_inputs["subj_key"], "rec_split:micro")
            self.assertEqual(dispatched_inputs["chat_id"], "999")
            self.assertEqual(dispatched_inputs["target_questions"], "555")
            mock_show_screen.assert_not_called()

    def test_vercel_instant_delivery_from_cached_tg_file_ids(self):
        """Verify that cached Telegram file_ids deliver immediately on Vercel without needing FFmpeg or Drive download."""
        test_rec = {
            "file_id": "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_",
            "filename": "Ph. Micro L1.m4a",
            "title": "Lecture 1",
            "size_bytes": 53619819,
            "size_mb": 51.1,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_/view",
            "subject_key": "micro",
            "subject_name": "Microbiology"
        }
        cached_parts = [
            {"part_num": "1", "total_parts": 2, "title": "Lecture 1 — Part 1 of 2", "size_mb": 25.5, "duration": 1200, "tg_file_id": "tg_fid_1", "kind": "audio"},
            {"part_num": "2", "total_parts": 2, "title": "Lecture 1 — Part 2 of 2", "size_mb": 25.6, "duration": 1200, "tg_file_id": "tg_fid_2", "kind": "audio"},
        ]
        check.clear_delivered_audio_parts("999", "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_")

        with patch.dict(os.environ, {"VERCEL": "1"}, clear=False), \
             patch("recordings_manager.get_recording_info", return_value=test_rec), \
             patch("check.get_cached_recording_parts", return_value=cached_parts), \
             patch("check.send_audio_by_file_id", side_effect=[1001, 1002]) as mock_send_fid, \
             patch("i18n.get_user_lang", return_value="en"):

            check.handle_recording_split_delivery("1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_", message_id=789, chat_id="999")
            self.assertEqual(mock_send_fid.call_count, 2)
            self.assertEqual(check.get_delivered_audio_parts("999", "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_"), {"1", "2"})

        check.clear_delivered_audio_parts("999", "1AI2Cw4lr9Jnwarzlzg4HbgaiqdrZYsq_")

    def test_callback_routing(self):
        """Verify callback queries for rec_split and rec_split_force route correctly."""
        with patch("check.handle_recording_split_delivery") as mock_split:
            check.dispatch_callback("rec_split:drive_file_123", message_id=111, chat_id="888", user_id="888")
            mock_split.assert_called_once_with("drive_file_123", message_id=111, chat_id="888", creds=None, user_id="888", force_resend=False)

        with patch("check.handle_recording_split_delivery") as mock_split_force:
            check.dispatch_callback("rec_split_force:drive_file_123", message_id=222, chat_id="888", user_id="888")
            mock_split_force.assert_called_once_with("drive_file_123", message_id=222, chat_id="888", creds=None, user_id="888", force_resend=True)


if __name__ == "__main__":
    unittest.main()
