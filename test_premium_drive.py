"""
test_premium_drive.py
======================
Unit test suite verifying the secret Google Drive folders and files feature for Premium users:
1. Secret button appears ONLY for premium users in the main menu.
2. Standard non-premium users never see the secret button.
3. Non-premium users cannot access folders, files, or download them (access control guard).
4. Folders menu renders subject folders dynamically with bilingual titles and file counts.
5. Folder content menu displays files, natural sorting, sizes, direct download triggers, and back button.
6. Empty folders are handled gracefully with friendly messages and back buttons.
7. File downloads deliver PDFs with back navigation to parent folder and all folders.
8. Background auto-refresh dynamically monitors root folder and all subfolders.
9. Drive tree caching and subfolder discovery operate cleanly.
"""

import os
import json
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import check
import i18n
import premium_drive_manager
import user_allowance_manager
from premium_drive_manager import (
    PREMIUM_DRIVE_FOLDER_ID,
    fetch_premium_tree,
    fetch_premium_files,
    build_premium_folders_menu,
    build_premium_folder_content_menu,
    get_monitored_drive_folders,
    clean_file_title,
    sort_key_for_file,
    format_size,
    map_folder_to_subject_key,
    get_folder_display_title
)


class TestPremiumDriveFeature(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_nav = check.NAV_STATE_FILE
        self.orig_rem = check.REMINDERS_FILE
        self.orig_i18n = i18n.STATE_FILE
        self.orig_langs = dict(i18n._user_languages)
        check.NAV_STATE_FILE = os.path.join(self.temp_dir.name, "state.json")
        check.REMINDERS_FILE = os.path.join(self.temp_dir.name, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE
        self.premium_id = "8690074390"
        self.premium_id_2 = "8706208586"
        self.standard_id = "9998887771"

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        self.temp_dir.cleanup()

    # ------------------------------------------------------------------------
    # 1. Secret Button Visibility in Main Menu
    # ------------------------------------------------------------------------
    def test_01_secret_button_appears_only_for_premium_users(self):
        """Verify the secret button appears ONLY for premium users in the main menu."""
        # English premium user
        menu_en_prem = check.get_main_menu_markup(lang="en", user_id=self.premium_id)
        callbacks_en = [btn["callback_data"] for row in menu_en_prem["inline_keyboard"] for btn in row]
        self.assertIn("nav:premium_drive", callbacks_en)
        first_btn_en = menu_en_prem["inline_keyboard"][0][0]
        self.assertEqual(first_btn_en["callback_data"], "nav:premium_drive")
        self.assertIn("Exclusive Premium Files", first_btn_en["text"])

        # Arabic premium user (second ID)
        menu_ar_prem = check.get_main_menu_markup(lang="ar", user_id=self.premium_id_2)
        first_btn_ar = menu_ar_prem["inline_keyboard"][0][0]
        self.assertEqual(first_btn_ar["callback_data"], "nav:premium_drive")
        self.assertIn("الملفات الحصرية", first_btn_ar["text"])

        # Standard non-premium user MUST NOT see the secret button
        menu_std = check.get_main_menu_markup(lang="en", user_id=self.standard_id)
        callbacks_std = [btn["callback_data"] for row in menu_std["inline_keyboard"] for btn in row]
        self.assertNotIn("nav:premium_drive", callbacks_std)

        # Anonymous / unauthenticated user MUST NOT see the secret button
        menu_anon = check.get_main_menu_markup(lang="en", user_id=None)
        callbacks_anon = [btn["callback_data"] for row in menu_anon["inline_keyboard"] for btn in row]
        self.assertNotIn("nav:premium_drive", callbacks_anon)

    # ------------------------------------------------------------------------
    # 2. Access Restriction Guard
    # ------------------------------------------------------------------------
    def test_02_unauthorized_user_blocked_from_menu_and_download(self):
        """Verify unauthorized users are blocked if they attempt to trigger premium callbacks directly."""
        sent_messages = []
        with patch.object(check, "send", side_effect=lambda msg, **kw: sent_messages.append(msg)):
            # Standard user triggers premium root menu
            check.show_premium_drive_menu(folder_id="root", chat_id=self.standard_id, user_id=self.standard_id)
            self.assertTrue(len(sent_messages) > 0)
            self.assertIn("Access Restricted", sent_messages[0])

            sent_messages.clear()
            # Standard user triggers premium folder sub-menu
            check.show_premium_drive_menu(folder_id="folder_sub_123", chat_id=self.standard_id, user_id=self.standard_id)
            self.assertTrue(len(sent_messages) > 0)
            self.assertIn("Access Restricted", sent_messages[0])

            sent_messages.clear()
            # Standard user triggers premium file download
            check.handle_premium_file_download("file_abc_123", chat_id=self.standard_id, user_id=self.standard_id)
            self.assertTrue(len(sent_messages) > 0)
            self.assertIn("Access Restricted", sent_messages[0])

    # ------------------------------------------------------------------------
    # 3. File Discovery, Natural Sorting & Title Normalization
    # ------------------------------------------------------------------------
    def test_03_file_sorting_and_title_cleaning(self):
        """Verify natural sorting orders Lecture 1 before Lecture 2 before Lecture 3."""
        mock_files = [
            {"name": "Lecture 3 Pharma Questions.pdf", "size": 43935},
            {"name": "Lecture 1 Pharma Questions.pdf", "size": 41294},
            {"name": "Lecture 2 Pharma Questions.pdf", "size": 55661},
        ]
        sorted_files = sorted(mock_files, key=sort_key_for_file)
        names = [f["name"] for f in sorted_files]
        self.assertEqual(names, [
            "Lecture 1 Pharma Questions.pdf",
            "Lecture 2 Pharma Questions.pdf",
            "Lecture 3 Pharma Questions.pdf"
        ])

        # Title cleaning
        self.assertEqual(clean_file_title("Lecture 1 Pharma Questions.pdf"), "Lecture 1 Pharma Questions")
        self.assertEqual(format_size(41294), "40.3 KB")
        self.assertEqual(format_size(5 * 1024 * 1024), "5.0 MB")

    # ------------------------------------------------------------------------
    # 4. Folders Menu Construction
    # ------------------------------------------------------------------------
    def test_04_folders_menu_construction(self):
        """Verify the folders menu lists all subject folders with count badges and callbacks."""
        sample_tree = {
            "cached_at": 1000.0,
            "root_id": PREMIUM_DRIVE_FOLDER_ID,
            "folders": [
                {"id": "fold_pharma", "name": "Pharma II", "file_count": 3, "files": []},
                {"id": "fold_phyto", "name": "Phytochemistry", "file_count": 0, "files": []},
                {"id": "fold_micro", "name": "Microbiology", "file_count": 1, "files": []},
            ],
            "root_files": [],
            "all_files": [{}, {}, {}, {}]
        }
        text_en, markup_en = build_premium_folders_menu(sample_tree, lang="en")
        self.assertIn("Exclusive Premium Files", text_en)
        self.assertIn("4 in 3 folders", text_en)

        callbacks = [btn["callback_data"] for row in markup_en["inline_keyboard"] for btn in row]
        self.assertIn("prem_fold:fold_pharma", callbacks)
        self.assertIn("prem_fold:fold_phyto", callbacks)
        self.assertIn("prem_fold:fold_micro", callbacks)
        self.assertIn("prem_nav:refresh", callbacks)
        self.assertIn("nav:main", callbacks)

        # Arabic text & badges
        text_ar, markup_ar = build_premium_folders_menu(sample_tree, lang="ar")
        self.assertIn("الملفات الحصرية", text_ar)
        button_texts = [btn["text"] for row in markup_ar["inline_keyboard"] for btn in row]
        pharma_btn = [t for t in button_texts if "فارما" in t][0]
        self.assertIn("(3)", pharma_btn)

    # ------------------------------------------------------------------------
    # 5. Folder Content View & Pagination
    # ------------------------------------------------------------------------
    def test_05_folder_content_view_and_pagination(self):
        """Verify viewing a folder displays files, direct download buttons, pagination, and back buttons."""
        folder = {
            "id": "fold_pharma",
            "name": "Pharma II",
            "files": [
                {"id": f"fid_{i}", "name": f"Lecture {i} Pharma.pdf", "clean_title": f"Lecture {i} Pharma", "size_str": "45 KB"}
                for i in range(1, 8)  # 7 files -> 2 pages
            ]
        }
        text_p0, markup_p0 = build_premium_folder_content_menu(folder, page=0, lang="en")
        self.assertIn("Pharma II", text_p0)
        self.assertIn("1 of 2", text_p0)

        callbacks_p0 = [btn["callback_data"] for row in markup_p0["inline_keyboard"] for btn in row]
        self.assertIn("prem_dl:fid_1", callbacks_p0)
        self.assertIn("prem_dl:fid_5", callbacks_p0)
        self.assertNotIn("prem_dl:fid_6", callbacks_p0)
        self.assertIn("prem_fp:fold_pharma:1", callbacks_p0)
        self.assertIn("prem_fold:root", callbacks_p0)
        self.assertIn("prem_nav:refresh:fold_pharma", callbacks_p0)
        self.assertIn("nav:main", callbacks_p0)

        # Page 1 in Arabic
        text_p1, markup_p1 = build_premium_folder_content_menu(folder, page=1, lang="ar")
        self.assertIn("2 من 2", text_p1)
        callbacks_p1 = [btn["callback_data"] for row in markup_p1["inline_keyboard"] for btn in row]
        self.assertIn("prem_dl:fid_6", callbacks_p1)
        self.assertIn("prem_dl:fid_7", callbacks_p1)
        self.assertIn("prem_fp:fold_pharma:0", callbacks_p1)

    # ------------------------------------------------------------------------
    # 6. Empty Folder Handling
    # ------------------------------------------------------------------------
    def test_06_empty_folder_handling(self):
        """Verify empty folders display a reassuring message, back button, and refresh."""
        empty_folder = {
            "id": "fold_empty",
            "name": "Parasitology",
            "files": []
        }
        text_ar, markup_ar = build_premium_folder_content_menu(empty_folder, page=0, lang="ar")
        self.assertIn("لا توجد ملفات في هذا المجلد حاليًا", text_ar)
        callbacks = [btn["callback_data"] for row in markup_ar["inline_keyboard"] for btn in row]
        self.assertIn("prem_fold:root", callbacks)
        self.assertIn("prem_nav:refresh:fold_empty", callbacks)

    # ------------------------------------------------------------------------
    # 7. File Delivery & Telegram Limit Handling
    # ------------------------------------------------------------------------
    def test_07_download_and_delivery_to_telegram(self):
        """Verify downloading and delivering PDF files to chat with back-to-folder buttons."""
        dummy_pdf = os.path.join(self.temp_dir.name, "test_file.pdf")
        with open(dummy_pdf, "wb") as f:
            f.write(b"%PDF-1.4 dummy content")

        mock_tree = {
            "all_files": [{
                "id": "fid_test",
                "folder_id": "fold_pharma",
                "folder_name": "Pharma II"
            }],
            "folders": [{"id": "fold_pharma", "name": "Pharma II", "files": []}]
        }

        sent_docs = []
        with patch.object(premium_drive_manager, "fetch_premium_tree", return_value=mock_tree):
            with patch.object(premium_drive_manager, "download_premium_file", return_value=(dummy_pdf, "Lecture 1 Questions.pdf", len(b"%PDF-1.4 dummy content"))):
                with patch.object(check, "send_document", side_effect=lambda p, **kw: sent_docs.append((p, kw))):
                    check.handle_premium_file_download("fid_test", chat_id=self.premium_id, user_id=self.premium_id)
                    self.assertEqual(len(sent_docs), 1)
                    doc_path, meta = sent_docs[0]
                    self.assertEqual(doc_path, dummy_pdf)
                    self.assertIn("Lecture 1 Questions.pdf", meta.get("caption", ""))
                    self.assertIn("Pharma II", meta.get("caption", ""))
                    reply_markup = meta.get("reply_markup", {})
                    callbacks = [b["callback_data"] for row in reply_markup.get("inline_keyboard", []) for b in row]
                    self.assertIn("prem_fold:fold_pharma", callbacks)
                    self.assertIn("prem_fold:root", callbacks)
                    self.assertIn("nav:main", callbacks)

    # ------------------------------------------------------------------------
    # 8. Monitored Drive Folders for Auto-Refresh
    # ------------------------------------------------------------------------
    def test_08_dynamic_monitored_drive_folders(self):
        """Verify get_monitored_drive_folders discovers root and all subfolders."""
        mock_tree = {
            "folders": [
                {"id": "fold_pharma", "name": "Pharma II"},
                {"id": "fold_phyto", "name": "Phytochemistry"},
                {"id": "fold_micro", "name": "Microbiology"}
            ]
        }
        with patch.object(premium_drive_manager, "fetch_premium_tree", return_value=mock_tree):
            monitored = get_monitored_drive_folders(None)
            self.assertEqual(len(monitored), 4)  # Root + 3 subfolders
            self.assertEqual(monitored[0], (PREMIUM_DRIVE_FOLDER_ID, "Premium Files (Root)"))
            self.assertIn(("fold_pharma", "Premium Files (Pharma II)"), monitored)
            self.assertIn(("fold_phyto", "Premium Files (Phytochemistry)"), monitored)
            self.assertIn(("fold_micro", "Premium Files (Microbiology)"), monitored)


if __name__ == "__main__":
    unittest.main()
