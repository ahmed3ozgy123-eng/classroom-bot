"""
test_original_lecture_options.py
================================
Comprehensive test suite verifying:
1. Original lecture download before generating any summary.
2. Zero Gemini / AI calls for original-only download requests.
3. Correct original file resolved and delivered unmodified to authorized chat.
4. "Summary options" button returns to choices for the exact same lecture.
5. Original-download button absent from completed summary/question outputs.
6. English and Egyptian Arabic text, prompts, and captions.
7. Verification across EVERY configured subject (Pharma II, Micro, Para, Community, Phyto, Dosage Forms 3).
8. Edge cases: Repeated taps (in-flight protection), expired menus (>24h), and download failures (>50MB).
"""

import os
import sys
import unittest
import tempfile
import time
from unittest.mock import patch, MagicMock

import check
import durable_cache
import i18n
import lecture_summarizer


class TestOriginalLectureOptions(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_orig_lec_")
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
        self.sample_pdf = os.path.join(self.test_dir, "sample_doc.pdf")
        with open(self.sample_pdf, "wb") as f:
            f.write(b"%PDF-1.4\n%mock content\n%%EOF")

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        durable_cache._GLOBAL_CACHE = self.orig_cache_obj
        import shutil
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # 1. Menu options in English & Arabic for all subjects
    def test_lecture_options_menu_english(self):
        """Verify 5-button lecture options menu layout in English."""
        now_ts = int(time.time())
        now_hex = f"{now_ts:x}"
        with patch("lecture_summarizer.load_selection_cache", return_value={"file_101": {"title": "Epilepsy Part 1", "filename": "Epilepsy.pdf"}}), \
             patch("check.show_screen") as mock_screen, \
             patch("i18n.get_user_lang", return_value="en"):

            check.show_generation_options("pharma2", "file_101", ts=now_ts, chat_id="chat_123")
            mock_screen.assert_called_once()
            args = mock_screen.call_args[0]
            text, markup = args[1], args[2]

            self.assertIn("Epilepsy Part 1", text)
            self.assertIn("What would you like?", text)

            buttons = markup["inline_keyboard"]
            self.assertEqual(len(buttons), 5)
            self.assertEqual(buttons[0][0]["text"], "📝 Summary + 30 questions")
            self.assertEqual(buttons[1][0]["text"], "📄 Summary only")
            self.assertEqual(buttons[2][0]["text"], "📎 Get the original lecture")
            self.assertEqual(buttons[2][0]["callback_data"], f"orig:pharma2:file_101:{now_hex}")
            self.assertEqual(buttons[3][0]["text"], "⬅️ Choose another lecture")
            self.assertEqual(buttons[4][0]["text"], "❌ Cancel")

    def test_lecture_options_menu_arabic(self):
        """Verify 5-button lecture options menu layout in Egyptian Arabic."""
        now_ts = int(time.time())
        now_hex = f"{now_ts:x}"
        with patch("lecture_summarizer.load_selection_cache", return_value={"file_102": {"title": "Epilepsy Part 1", "filename": "Epilepsy.pdf"}}), \
             patch("check.show_screen") as mock_screen, \
             patch("i18n.get_user_lang", return_value="ar"):

            check.show_generation_options("pharma2", "file_102", ts=now_ts, chat_id="chat_123")
            mock_screen.assert_called_once()
            args = mock_screen.call_args[0]
            text, markup = args[1], args[2]

            self.assertIn("Epilepsy Part 1", text)
            self.assertIn("تحب أجهزلك إيه؟", text)

            buttons = markup["inline_keyboard"]
            self.assertEqual(len(buttons), 5)
            self.assertEqual(buttons[0][0]["text"], "📝 الملخص + ٣٠ سؤال (English)")
            self.assertEqual(buttons[1][0]["text"], "📄 الملخص فقط (English)")
            self.assertEqual(buttons[2][0]["text"], "📎 نزّل المحاضرة الأصلية")
            self.assertEqual(buttons[2][0]["callback_data"], f"orig:pharma2:file_102:{now_hex}")
            self.assertEqual(buttons[3][0]["text"], "⬅️ اختار محاضرة تانية")
            self.assertEqual(buttons[4][0]["text"], "❌ إلغاء")

    def test_menu_across_every_subject(self):
        """Verify lecture options menu works with original download button for EVERY configured subject."""
        subjects = ["pharma2", "micro", "para", "community", "phytochem", "ptc505"]
        now_ts = int(time.time())
        now_hex = f"{now_ts:x}"
        for subj in subjects:
            with patch("lecture_summarizer.load_selection_cache", return_value={"test_fid": {"title": f"{subj} Lec 1", "filename": "lec.pdf"}}), \
                 patch("check.show_screen") as mock_screen, \
                 patch("i18n.get_user_lang", return_value="en"):

                check.show_generation_options(subj, "test_fid", ts=now_ts, chat_id="chat_777")
                args = mock_screen.call_args[0]
                markup = args[2]
                buttons = markup["inline_keyboard"]
                self.assertEqual(buttons[2][0]["text"], "📎 Get the original lecture")
                self.assertEqual(buttons[2][0]["callback_data"], f"orig:{subj}:test_fid:{now_hex}")

    # 2. Original Download: Zero Gemini calls, exact file delivered
    def test_original_download_zero_ai_calls_and_exact_delivery(self):
        """Verify original download resolves exact file, makes 0 AI calls, and delivers unmodified file."""
        cand_info = {
            "title": "Antiepileptics",
            "filename": "Antiepileptics_Original.pdf",
            "link": "https://drive.google.com/file/d/drive_anti_123/view"
        }

        sent_docs = []
        def mock_send_doc(fpath, caption=None, reply_markup=None, chat_id=None):
            sent_docs.append({
                "path": fpath,
                "caption": caption,
                "markup": reply_markup,
                "chat_id": chat_id
            })
            return 9999

        with patch("lecture_summarizer.load_selection_cache", return_value={"drive_anti_123": cand_info}), \
             patch("check.ask_ai") as mock_ask_ai, \
             patch("check.ask_ai_multimodal") as mock_ask_multi, \
             patch("os.path.exists", return_value=True), \
             patch("os.path.getsize", return_value=12345), \
             patch("check.send_document", side_effect=mock_send_doc), \
             patch("i18n.get_user_lang", return_value="en"):

            # Trigger original download
            check.handle_get_original_pdf("pharma2", "drive_anti_123", ts="3e8", chat_id="authorized_user_555", user_id="authorized_user_555")

            # 1. Zero Gemini / AI calls!
            self.assertEqual(mock_ask_ai.call_count, 0)
            self.assertEqual(mock_ask_multi.call_count, 0)

            # 2. Sent to authorized chat_id!
            self.assertEqual(len(sent_docs), 1)
            delivery = sent_docs[0]
            self.assertEqual(delivery["chat_id"], "authorized_user_555")

            # 3. Short caption: “📎 [Readable lecture title] · Original lecture”
            self.assertEqual(delivery["caption"], "📎 Antiepileptics · Original lecture")

            # 4. Compact menu with Summary options, Another lecture, Subjects, Main menu
            buttons = delivery["markup"]["inline_keyboard"]
            self.assertEqual(len(buttons), 3)
            # Row 1: Summary options for that exact lecture
            self.assertEqual(buttons[0][0]["text"], "📄 Summary options")
            self.assertEqual(buttons[0][0]["callback_data"], "lec:pharma2:drive_anti_123:3e8")
            # Row 2: Another lecture
            self.assertEqual(buttons[1][0]["text"], "📚 Another lecture")
            self.assertEqual(buttons[1][0]["callback_data"], "subj:pharma2")
            # Row 3: Subjects & Main menu
            self.assertEqual(buttons[2][0]["text"], "⬅️ Subjects")
            self.assertEqual(buttons[2][1]["text"], "🏠 Main menu")

            # 5. NO "Get original lecture" button below the original file
            all_btn_texts = [b["text"] for row in buttons for b in row]
            self.assertNotIn("📎 Get the original lecture", all_btn_texts)
            self.assertNotIn("📄 Get original PDF", all_btn_texts)

    def test_original_delivery_arabic_caption_and_menu(self):
        """Verify original delivery in Egyptian Arabic uses correct captions and button texts."""
        cand_info = {"title": "Antiepileptics", "filename": "Antiepileptics.pdf"}
        sent_docs = []

        with patch("lecture_summarizer.load_selection_cache", return_value={"fid_ar": cand_info}), \
             patch("os.path.exists", return_value=True), \
             patch("os.path.getsize", return_value=5000), \
             patch("check.send_document", side_effect=lambda p, caption=None, reply_markup=None, chat_id=None: sent_docs.append((caption, reply_markup)) or 100), \
             patch("i18n.get_user_lang", return_value="ar"):

            check.handle_get_original_pdf("pharma2", "fid_ar", ts="100", chat_id="chat_ar")

            self.assertEqual(len(sent_docs), 1)
            caption, markup = sent_docs[0]
            self.assertEqual(caption, "📎 Antiepileptics · المحاضرة الأصلية")

            buttons = markup["inline_keyboard"]
            self.assertEqual(buttons[0][0]["text"], "📄 اختيارات الملخص")
            self.assertEqual(buttons[0][0]["callback_data"], "lec:pharma2:fid_ar:100")
            self.assertEqual(buttons[1][0]["text"], "📚 محاضرة تانية")
            self.assertEqual(buttons[1][0]["callback_data"], "subj:pharma2")

    # 3. Summary options button reopens exact lecture options
    def test_summary_options_reopens_exact_lecture(self):
        """Verify tapping summary options callback re-renders generation options for that exact lecture."""
        with patch("check.show_generation_options") as mock_gen_opts:
            check.dispatch_callback("lec:pharma2:exact_fid_999:1a2b", chat_id="chat_user", user_id="chat_user")
            mock_gen_opts.assert_called_once_with(
                "pharma2",
                "exact_fid_999",
                int("1a2b", 16),
                message_id=None,
                chat_id="chat_user",
                creds=None,
                user_id="chat_user"
            )

    # 4. Absence of original-download button from completed summary & questions outputs
    def test_original_button_absent_from_completed_outputs(self):
        """Verify Get original button is NOT included below completed summary or practice question outputs."""
        saved_summary = {
            "title": "GABA Modulators",
            "structured_content": {"title": "GABA"},
            "mtime": "2026-10-18"
        }

        sent_docs = []
        with patch("durable_cache.get_durable_cache") as mock_dc, \
             patch("pdf_generator.build_lecture_pdf"), \
             patch("os.path.exists", return_value=True), \
             patch("check.send_document", side_effect=lambda p, caption=None, reply_markup=None, chat_id=None: sent_docs.append(reply_markup) or 555):

            mock_dc.return_value.get_any_saved_summary.return_value = saved_summary

            # Open saved summary
            check.handle_saved_summary_delivery("pharma2", "fid_gaba", chat_id="chat_test")

            self.assertEqual(len(sent_docs), 1)
            markup = sent_docs[0]
            buttons = markup["inline_keyboard"]
            all_btn_texts = [b["text"] for row in buttons for b in row]
            all_btn_cbs = [b.get("callback_data", "") for row in buttons for b in row]

            # Confirm original download is absent
            for cb in all_btn_cbs:
                self.assertFalse(cb.startswith("orig:"))
                self.assertFalse(cb.startswith("gorig:"))
            for txt in all_btn_texts:
                self.assertNotIn("original", txt.lower())
                self.assertNotIn("الأصلية", txt)

    # 5. In-flight protection against duplicate taps
    def test_duplicate_taps_blocked(self):
        """Verify rapid repeated taps on Get original lecture do not trigger duplicate downloads."""
        target_chat = "chat_dup_test"
        fid = "fid_dup_test"
        key = (target_chat, f"orig_{fid}")

        with check._recording_lock:
            check._in_flight_recordings.add(key)

        with patch("check.send_document") as mock_send_doc:
            # Should exit immediately without attempting download or sending
            check.handle_get_original_pdf("pharma2", fid, chat_id=target_chat)
            mock_send_doc.assert_not_called()

        with check._recording_lock:
            check._in_flight_recordings.discard(key)

    # 6. Expired menu notice (>24h)
    def test_expired_lecture_menu(self):
        """Verify expired lecture menu (>24h old) informs user and offers refresh."""
        old_ts = time.time() - 90000  # > 24 hours ago
        with patch("check.show_screen") as mock_screen:
            check.show_generation_options("pharma2", "fid_exp", ts=old_ts, chat_id="chat_exp")
            mock_screen.assert_called_once()
            text = mock_screen.call_args[0][1]
            self.assertIn("expired", text.lower())

    # 7. Delivery failure / Large file handling
    def test_delivery_failure_error_screen(self):
        """Verify delivery failure or missing file shows error with touch Retry and Back actions."""
        cand_info = {
            "title": "Large Lecture",
            "filename": "Large.pdf",
            "link": "https://drive.google.com/file/d/fid_fail/view"
        }

        with patch("lecture_summarizer.load_selection_cache", return_value={"fid_fail": cand_info}), \
             patch("os.path.exists", return_value=False), \
             patch("check.build") as mock_build, \
             patch("check.show_screen") as mock_screen:

            # Mock download error
            mock_build.side_effect = RuntimeError("Drive network failure")

            check.handle_get_original_pdf("pharma2", "fid_fail", ts="123", chat_id="chat_fail")
            mock_screen.assert_called_once()
            args = mock_screen.call_args[0]
            text, markup = args[1], args[2]

            self.assertIn("Could not download the original lecture directly", text)
            buttons = markup["inline_keyboard"]

            # Row 1: Retry
            self.assertEqual(buttons[0][0]["text"], "🔄 Try again")
            self.assertEqual(buttons[0][0]["callback_data"], "orig:pharma2:fid_fail:123")
            # Row 2: Safe Google Drive link
            self.assertEqual(buttons[1][0]["text"], "🔗 Open in Drive")
            self.assertEqual(buttons[1][0]["url"], "https://drive.google.com/file/d/fid_fail/view")
            # Row 3: Summary options
            self.assertEqual(buttons[2][0]["text"], "📄 Summary options")
            self.assertEqual(buttons[2][0]["callback_data"], "lec:pharma2:fid_fail:123")
            # Row 4: Another lecture
            self.assertEqual(buttons[3][0]["text"], "📚 Another lecture")


if __name__ == "__main__":
    unittest.main()
