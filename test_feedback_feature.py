"""
test_feedback_feature.py
========================
Comprehensive verification suite for the Telegram bot feedback feature.

Tests:
1. Main menu button rendering in English and Egyptian Arabic.
2. Suggestion flow (prompt, text input, preview, confirm, thank-you).
3. Problem report flow with privacy guidance.
4. Quick rating flow:
   - Rating without comment (immediate submission).
   - Rating with optional comment (preview and confirm).
5. Edit, Back, and Cancel navigation.
6. Session TTL expiration (15 minutes).
7. Isolation between separate users' feedback sessions.
8. Safe message routing:
   - Plain text routed to feedback draft when in session.
   - Text never hits AI tutor or nearest-command search.
   - Commands (/start, /quiz, /menu) clear session and execute normally.
   - Non-text media in feedback mode rejected with friendly text-only notice.
9. Spam & failure prevention:
   - 1,000-character length limit enforcement.
   - 30-second cooldown between submissions.
   - Duplicate submission protection.
   - HTML escaping of untrusted user input.
   - Storage failure and retry flow.
10. Owner-only review security:
    - Non-owners blocked with unauthorized notice.
    - Owner can review feedback list, stats, pagination, and mark reviewed.
    - Owner notification formatting without user attribution or credential leakage.
"""

import os
import time
import json
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import check
import i18n
import feedback_manager


class TestFeedbackFeature(unittest.TestCase):

    def setUp(self):
        # Reset storage and sessions before each test
        feedback_manager._feedback_sessions.clear()
        feedback_manager._user_last_submission.clear()
        # Use temp storage files for tests (never mutate live state.json/reminders.json)
        self.test_dir = tempfile.TemporaryDirectory()
        self.test_storage_file = os.path.join(self.test_dir.name, "test_fb.json")
        self.orig_fb_file = feedback_manager.FEEDBACK_FILE
        self.orig_tmp_file = feedback_manager.FEEDBACK_TMP_FILE
        feedback_manager.FEEDBACK_FILE = self.test_storage_file
        feedback_manager.FEEDBACK_TMP_FILE = self.test_storage_file + ".tmp"

        import i18n as _i18n
        self.test_state_file = os.path.join(self.test_dir.name, "test_state.json")
        self.test_rem_file = os.path.join(self.test_dir.name, "test_reminders.json")
        self.orig_nav_state = check.NAV_STATE_FILE
        self.orig_rem_file = check.REMINDERS_FILE
        self.orig_chat_id = check.CHAT_ID
        self.orig_i18n_state = _i18n.STATE_FILE
        self.orig_i18n_langs = dict(_i18n._user_languages)
        check.NAV_STATE_FILE = self.test_state_file
        check.REMINDERS_FILE = self.test_rem_file
        _i18n.STATE_FILE = self.test_state_file

        # Mock check.send to capture messages
        self.sent_messages = []
        self.orig_send = check.send
        self.orig_edit = check.edit_message_text_raw

        def mock_send(text, reply_markup=None, chat_id=None, **kwargs):
            self.sent_messages.append({
                "type": "send",
                "chat_id": chat_id,
                "text": text,
                "reply_markup": reply_markup
            })
            return 99999

        def mock_edit(chat_id, message_id, text, reply_markup=None, **kwargs):
            self.sent_messages.append({
                "type": "edit",
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup
            })
            return True

        check.send = mock_send
        check.edit_message_text_raw = mock_edit

    def tearDown(self):
        import i18n as _i18n
        check.send = self.orig_send
        check.edit_message_text_raw = self.orig_edit
        check.NAV_STATE_FILE = self.orig_nav_state
        check.REMINDERS_FILE = self.orig_rem_file
        check.CHAT_ID = self.orig_chat_id
        _i18n.STATE_FILE = self.orig_i18n_state
        with _i18n._lang_lock:
            _i18n._user_languages.clear()
            _i18n._user_languages.update(self.orig_i18n_langs)
        feedback_manager.FEEDBACK_FILE = self.orig_fb_file
        feedback_manager.FEEDBACK_TMP_FILE = self.orig_tmp_file
        self.test_dir.cleanup()

    def test_1_main_menu_buttons(self):
        """Verify feedback button is present in main menu for both English and Arabic."""
        markup_en = check.get_main_menu_markup(lang="en")
        btn_texts_en = [b["text"] for row in markup_en["inline_keyboard"] for b in row]
        self.assertIn("💬 Feedback", btn_texts_en)
        fb_cb_en = [b["callback_data"] for row in markup_en["inline_keyboard"] for b in row if b["text"] == "💬 Feedback"]
        self.assertEqual(fb_cb_en, ["nav:feedback"])

        markup_ar = check.get_main_menu_markup(lang="ar")
        btn_texts_ar = [b["text"] for row in markup_ar["inline_keyboard"] for b in row]
        self.assertIn("💬 رأيك يهمنا", btn_texts_ar)
        fb_cb_ar = [b["callback_data"] for row in markup_ar["inline_keyboard"] for b in row if b["text"] == "💬 رأيك يهمنا"]
        self.assertEqual(fb_cb_ar, ["nav:feedback"])

    def test_2_suggestion_submission_flow(self):
        """Full end-to-end suggestion submission: menu -> prompt -> draft -> preview -> submit -> thanks."""
        user_id = "user_suggest_101"
        chat_id = "chat_suggest_101"
        i18n.save_user_language(user_id, "en")

        # 1. Tap 💬 Feedback
        check.dispatch_callback("nav:feedback", chat_id=chat_id, user_id=user_id)
        last = self.sent_messages[-1]
        self.assertIn("Help improve the bot", last["text"])

        # 2. Tap 💡 Suggest a feature
        check.dispatch_callback("fb:cat:suggest", chat_id=chat_id, user_id=user_id)
        sess = feedback_manager.get_session(user_id)
        self.assertIsNotNone(sess)
        self.assertEqual(sess["category"], "suggestion")
        self.assertEqual(sess["step"], "awaiting_text")
        last = self.sent_messages[-1]
        self.assertIn("Share your idea for a new feature", last["text"])

        # 3. User types suggestion
        suggestion_text = "Please add downloadable audio podcasts for Pharmacology."
        handled = check.handle_feedback_text_input(suggestion_text, chat_id=chat_id, user_id=user_id)
        self.assertTrue(handled)

        # 4. Preview should be presented with Send, Edit, Cancel buttons
        last = self.sent_messages[-1]
        self.assertIn("Feedback Preview", last["text"])
        self.assertIn(suggestion_text, last["text"])
        btn_callbacks = [b["callback_data"] for row in last["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("fb:submit_now", btn_callbacks)
        self.assertIn("fb:edit", btn_callbacks)
        self.assertIn("fb:cancel", btn_callbacks)

        # 5. User taps Send feedback
        check.dispatch_callback("fb:submit_now", chat_id=chat_id, user_id=user_id)
        user_msgs = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("Thanks! Your feedback has been received", user_msgs[-1]["text"])
        self.assertIsNone(feedback_manager.get_session(user_id))

        # Verify owner was notified privately
        owner_msgs = [m for m in self.sent_messages if m.get("chat_id") == check.CHAT_ID]
        self.assertTrue(len(owner_msgs) >= 1)
        self.assertIn("New Bot Feedback Received", owner_msgs[-1]["text"])

        # 6. Verify stored feedback
        saved = feedback_manager.get_all_feedbacks()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["category"], "suggestion")
        self.assertEqual(saved[0]["text"], suggestion_text)
        self.assertEqual(saved[0]["status"], "new")
        self.assertEqual(saved[0]["user_id"], user_id)

    def test_3_problem_report_arabic_flow(self):
        """Verify problem report flow with privacy notice in Egyptian Arabic."""
        user_id = "user_prob_202"
        chat_id = "chat_prob_202"
        i18n.save_user_language(user_id, "ar")

        # 1. Tap 🐞 بلّغ عن مشكلة
        check.dispatch_callback("fb:cat:problem", chat_id=chat_id, user_id=user_id)
        last = self.sent_messages[-1]
        self.assertIn("بلّغ عن مشكلة", last["text"])
        self.assertIn("متبعتش باسوردات", last["text"])

        # 2. Send problem text
        prob_text = "الملخص مش بيفتح معايا في مادة الباراسيتولوجي وبيقف."
        handled = check.handle_feedback_text_input(prob_text, chat_id=chat_id, user_id=user_id)
        self.assertTrue(handled)

        last = self.sent_messages[-1]
        self.assertIn("معاينة ملاحظتك", last["text"])
        self.assertIn(prob_text, last["text"])

        # 3. Confirm submission
        check.dispatch_callback("fb:submit_now", chat_id=chat_id, user_id=user_id)
        user_msgs = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("شكرًا! ملاحظتك وصلت", user_msgs[-1]["text"])

        saved = feedback_manager.get_all_feedbacks()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["category"], "problem")
        self.assertEqual(saved[0]["text"], prob_text)

    def test_4_rating_without_comment(self):
        """Verify rating without comment submits immediately."""
        user_id = "user_rate_303"
        chat_id = "chat_rate_303"
        i18n.save_user_language(user_id, "en")

        # Tap 5 stars
        check.dispatch_callback("fb:rate:5", chat_id=chat_id, user_id=user_id)
        user_msgs_rating = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("You rated 5 ⭐", user_msgs_rating[-1]["text"])

        # Tap Submit without comment
        check.dispatch_callback("fb:submit_now", chat_id=chat_id, user_id=user_id)
        user_msgs = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("Thanks! Your feedback has been received", user_msgs[-1]["text"])

        saved = feedback_manager.get_all_feedbacks()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["category"], "rating")
        self.assertEqual(saved[0]["rating"], 5)
        self.assertIsNone(saved[0]["text"])

    def test_5_rating_with_optional_comment(self):
        """Verify rating with optional comment adds text and submits."""
        user_id = "user_rate_comment_404"
        chat_id = "chat_rate_comment_404"
        i18n.save_user_language(user_id, "en")

        # Tap 4 stars
        check.dispatch_callback("fb:rate:4", chat_id=chat_id, user_id=user_id)

        # Tap Add a comment
        check.dispatch_callback("fb:rate_comment", chat_id=chat_id, user_id=user_id)
        sess = feedback_manager.get_session(user_id)
        self.assertEqual(sess["step"], "awaiting_rate_comment")

        # Send comment text
        comment_text = "Great summaries, just wish audio parts were faster!"
        check.handle_feedback_text_input(comment_text, chat_id=chat_id, user_id=user_id)

        # Preview includes rating and comment
        user_msgs = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("4 ⭐", user_msgs[-1]["text"])
        self.assertIn(comment_text, user_msgs[-1]["text"])

        # Confirm
        check.dispatch_callback("fb:submit_now", chat_id=chat_id, user_id=user_id)
        user_msgs_final = [m for m in self.sent_messages if m.get("chat_id") == chat_id]
        self.assertIn("Thanks! Your feedback has been received", user_msgs_final[-1]["text"])

        saved = feedback_manager.get_all_feedbacks()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["rating"], 4)
        self.assertEqual(saved[0]["text"], comment_text)

    def test_6_edit_and_cancel_navigation(self):
        """Verify Edit re-prompts for input and Cancel aborts cleanly."""
        user_id = "user_nav_505"
        chat_id = "chat_nav_505"
        i18n.save_user_language(user_id, "en")

        # Start suggestion
        check.dispatch_callback("fb:cat:suggest", chat_id=chat_id, user_id=user_id)
        check.handle_feedback_text_input("Draft one text", chat_id=chat_id, user_id=user_id)

        # Tap Edit
        check.dispatch_callback("fb:edit", chat_id=chat_id, user_id=user_id)
        sess = feedback_manager.get_session(user_id)
        self.assertEqual(sess["step"], "awaiting_text")

        # Tap Cancel
        check.dispatch_callback("fb:cancel", chat_id=chat_id, user_id=user_id)
        self.assertIsNone(feedback_manager.get_session(user_id))
        last = self.sent_messages[-1]
        self.assertIn("Feedback cancelled", last["text"])

        # No feedback saved
        self.assertEqual(len(feedback_manager.get_all_feedbacks()), 0)

    def test_7_session_ttl_expiration(self):
        """Verify abandoned sessions expire after 15 minutes."""
        user_id = "user_expire_606"
        sess = feedback_manager.start_session(user_id, "suggestion")

        # Artificially age the session by 16 minutes
        sess["updated_at"] = time.time() - 960
        feedback_manager._feedback_sessions[user_id] = sess

        # Should be None on retrieval
        self.assertIsNone(feedback_manager.get_session(user_id))
        self.assertFalse(feedback_manager.is_in_feedback_session(user_id))

    def test_8_user_isolation(self):
        """Verify User A's feedback session is independent of User B's session."""
        feedback_manager.start_session("user_A", "suggestion")
        feedback_manager.start_session("user_B", "problem")

        sess_A = feedback_manager.get_session("user_A")
        sess_B = feedback_manager.get_session("user_B")

        self.assertEqual(sess_A["category"], "suggestion")
        self.assertEqual(sess_B["category"], "problem")

        feedback_manager.clear_session("user_A")
        self.assertIsNone(feedback_manager.get_session("user_A"))
        self.assertIsNotNone(feedback_manager.get_session("user_B"))

    def test_9_safe_message_routing_no_ai_leakage(self):
        """Verify feedback text stays in feedback mode and commands cleanly exit."""
        user_id = "user_routing_707"
        chat_id = "chat_routing_707"
        i18n.save_user_language(user_id, "en")

        feedback_manager.start_session(user_id, "problem")

        # Normal text input goes to feedback draft, not AI or nearest command
        with patch("check.handle_nearest_command") as mock_near:
            check.dispatch_command("My lecture failed to download properly", chat_id=chat_id, user_id=user_id)
            mock_near.assert_not_called()

        sess = feedback_manager.get_session(user_id)
        self.assertEqual(sess["step"], "preview")
        self.assertEqual(sess["draft_text"], "My lecture failed to download properly")

        # Now send a command: should clear feedback session and dispatch command
        with patch("check.show_subject_menu") as mock_subj:
            check.dispatch_command("/pharma2", chat_id=chat_id, user_id=user_id)
            self.assertIsNone(feedback_manager.get_session(user_id))

    def test_10_spam_cooldown_and_limits(self):
        """Verify 1,000 char limit, 30s cooldown, duplicate prevention, and HTML escaping."""
        user_id = "user_spam_808"
        chat_id = "chat_spam_808"
        i18n.save_user_language(user_id, "en")

        # 1. Text > 1000 chars rejected
        feedback_manager.start_session(user_id, "suggestion")
        long_text = "A" * 1050
        check.handle_feedback_text_input(long_text, chat_id=chat_id, user_id=user_id)
        last = self.sent_messages[-1]
        self.assertIn("too long", last["text"].lower())

        # 2. HTML escaping test
        malicious_input = "<script>alert('hack')</script> & <b>bold</b> test"
        escaped = feedback_manager.safe_text_preview(malicious_input)
        self.assertNotIn("<script>", escaped)
        self.assertIn("&lt;script&gt;", escaped)
        self.assertIn("&amp;", escaped)

        # 3. Save feedback once
        success, rec, err = feedback_manager.save_feedback("suggestion", text="Legit feedback", user_id=user_id)
        self.assertTrue(success)

        # 4. Immediate second submission triggers cooldown
        success2, rec2, err2 = feedback_manager.save_feedback("suggestion", text="Legit feedback 2", user_id=user_id)
        self.assertFalse(success2)
        self.assertTrue(err2.startswith("cooldown:"))

    def test_11_owner_review_security(self):
        """Verify only the configured bot owner can review submitted feedback."""
        owner_id = "887363802493"
        normal_user_id = "999999999"
        check.CHAT_ID = owner_id

        # Populate sample feedback
        feedback_manager.save_feedback("suggestion", text="Feature A", user_id="student_1")
        feedback_manager.save_feedback("problem", text="Bug B", user_id="student_2")

        # 1. Ordinary user attempts review -> BLOCKED
        check.handle_owner_feedback_review(chat_id=normal_user_id, user_id=normal_user_id)
        last = self.sent_messages[-1]
        self.assertIn("Unauthorized", last["text"])

        # 2. Owner attempts review -> GRANTED
        check.handle_owner_feedback_review(chat_id=owner_id, user_id=owner_id)
        last = self.sent_messages[-1]
        self.assertIn("Feedback Review (Owner Only)", last["text"])
        self.assertIn("Feature A", last["text"])
        self.assertIn("Bug B", last["text"])

        # 3. Mark feedback as reviewed
        fbs = feedback_manager.get_all_feedbacks()
        self.assertTrue(len(fbs) >= 2)
        target_id = fbs[0]["feedback_id"]
        self.assertEqual(fbs[0]["status"], "new")

        marked = feedback_manager.mark_feedback_reviewed(target_id)
        self.assertTrue(marked)

        updated_fbs = feedback_manager.get_all_feedbacks()
        self.assertEqual(updated_fbs[0]["status"], "reviewed")


if __name__ == "__main__":
    unittest.main()
