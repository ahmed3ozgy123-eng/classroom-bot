"""
test_owner_privacy.py
=====================
Comprehensive Test Suite for the Owner-Privacy Protection Layer.
Verifies:
1. Connected account email scrubbing in English and Egyptian Arabic.
2. Connected account owner name scrubbing while strictly preserving academic
   names, syndromes (e.g. Stevens-Johnson), and faculty names (e.g. Dr. Nada Sallam).
3. Calendar display name neutralization ("Google Calendar" without personal email).
4. Google Calendar event link inspection and eid base64 decoding (omits leaking links).
5. Clean URL query sanitization (strips authuser, blocks parameter leaks).
6. Compliance with the new mobile alert format in English and Arabic.
7. ReportLab PDF document metadata and title/author institutionalization.
8. AI input and output gateway sanitization.
9. Outgoing Telegram message and inline keyboard button sanitization.
10. Clear disclaimer distinguishing original uploaded files from privacy-verified generated aids.
"""

import os
import sys
import json
import base64
import unittest
import datetime as dt
from unittest.mock import patch, MagicMock

# Ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import privacy_filter
import pdf_generator
import check


class TestOwnerPrivacyLayer(unittest.TestCase):

    def setUp(self):
        self.owner_email = "ahmed.mah.esam@std.pharma.cu.edu.eg"
        self.owner_name_en = "Ahmed Mahmoud Esam"
        self.owner_name_ar = "أحمد محمود عصام"
        self.owner_user = "ahmed.mah.esam"

    # ------------------------------------------------------------------------
    # 1. Connected Account Email Scrubbing
    # ------------------------------------------------------------------------
    def test_owner_email_scrubbing_en_and_ar(self):
        text_en = f"Created by {self.owner_email} for Pharmacology II quiz preparation."
        sanitized_en = privacy_filter.sanitize_text(text_en)
        self.assertNotIn(self.owner_email, sanitized_en)
        self.assertNotIn(self.owner_user, sanitized_en)
        self.assertIn("Pharmacology II", sanitized_en)

        text_ar = f"تم إرسال التنبيه بواسطة {self.owner_email} لكويز الفارما."
        sanitized_ar = privacy_filter.sanitize_text(text_ar)
        self.assertNotIn(self.owner_email, sanitized_ar)
        self.assertNotIn(self.owner_user, sanitized_ar)
        self.assertIn("كويز الفارما", sanitized_ar)

    # ------------------------------------------------------------------------
    # 2. Owner Name Scrubbing vs Academic & Faculty Preservation
    # ------------------------------------------------------------------------
    def test_owner_name_scrubbing_preserves_faculty_and_syndromes(self):
        raw = (
            f"Organizer: {self.owner_name_en} / {self.owner_name_ar}. "
            "Lecture by Dr. Nada Sallam on Antiepileptic Drugs, "
            "focusing on Carbamazepine and Stevens-Johnson syndrome, "
            "Parkinsonism symptoms, and contact nada.sallam@pharma.cu.edu.eg."
        )
        cleaned = privacy_filter.sanitize_text(raw)
        # Owner name must be scrubbed
        self.assertNotIn(self.owner_name_en, cleaned)
        self.assertNotIn(self.owner_name_ar, cleaned)
        self.assertNotIn("Ahmed Mahmoud", cleaned)
        self.assertNotIn("أحمد محمود", cleaned)

        # Academic and faculty terms must be preserved
        self.assertIn("Dr. Nada Sallam", cleaned)
        self.assertIn("Antiepileptic Drugs", cleaned)
        self.assertIn("Carbamazepine", cleaned)
        self.assertIn("Stevens-Johnson syndrome", cleaned)
        self.assertIn("Parkinsonism", cleaned)
        self.assertIn("nada.sallam@pharma.cu.edu.eg", cleaned)

    # ------------------------------------------------------------------------
    # 3. Calendar Display Name Neutralization
    # ------------------------------------------------------------------------
    def test_calendar_display_name_neutralization(self):
        legacy_source = f"Google Calendar ({self.owner_email})"
        cleaned = privacy_filter.sanitize_text(legacy_source)
        self.assertEqual(cleaned, "Google Calendar")

        # Test check.py split_quiz_title with owner email as course name
        sub, ass = check.split_quiz_title("Pharma II: Midterm Exam", course_name=self.owner_email)
        self.assertNotIn(self.owner_email, sub)
        self.assertNotIn(self.owner_user, sub)
        self.assertEqual(sub, "Pharma II")
        self.assertEqual(ass, "Midterm Exam")

    # ------------------------------------------------------------------------
    # 4. Google Calendar Event Link & base64 eid Inspection
    # ------------------------------------------------------------------------
    def test_calendar_event_link_omission(self):
        # Construct actual Google Calendar eid containing event_id and owner email
        raw_eid_data = f"b6317574d80940d09b2e9359b6dbdd18 {self.owner_email}"
        b64_eid = base64.b64encode(raw_eid_data.encode("utf-8")).decode("utf-8").rstrip("=")
        cal_url_with_eid = f"https://www.google.com/calendar/event?eid={b64_eid}"

        # Must return None (omitted)
        inspected = privacy_filter.inspect_and_sanitize_link(cal_url_with_eid)
        self.assertIsNone(inspected)

        # Standard /calendar/event URL without eid also leaks organizer in UI -> must return None
        cal_event_url = "https://calendar.google.com/calendar/event?action=VIEW&eid=xyz123"
        self.assertIsNone(privacy_filter.inspect_and_sanitize_link(cal_event_url))

        # Safe public classroom link must be preserved
        classroom_url = "https://classroom.google.com/c/NjM0OTgzOTUwNzEx/m/NjQ2NTIxNjAwMDY5/details"
        self.assertEqual(privacy_filter.inspect_and_sanitize_link(classroom_url), classroom_url)

    # ------------------------------------------------------------------------
    # 5. URL Query Sanitization
    # ------------------------------------------------------------------------
    def test_url_query_sanitization(self):
        # Strips authuser safely
        url_with_authuser = "https://classroom.google.com/c/MTIzNDU2?authuser=0&view=1"
        cleaned_url = privacy_filter.inspect_and_sanitize_link(url_with_authuser)
        self.assertNotIn("authuser", cleaned_url)
        self.assertIn("view=1", cleaned_url)

        # If owner email is in query param, URL is blocked
        url_with_email_param = f"https://example.com/share?invited_by={self.owner_email}"
        self.assertIsNone(privacy_filter.inspect_and_sanitize_link(url_with_email_param))

    # ------------------------------------------------------------------------
    # 6. Mobile Alert Format Compliance (English & Arabic)
    # ------------------------------------------------------------------------
    def test_mobile_alert_format_en(self):
        when_dt = dt.datetime(2026, 11, 25, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=3)))
        event_dict = {
            "title": "Pharma II: Midterm Exam",
            "course": self.owner_email, # Leak attempt in course field
            "when": when_dt,
            "link": "https://www.google.com/calendar/event?eid=YjYzMTc1NzRkODA5NDBkMDliMmU5MzU5YjZkYmRkMTggYWhtZWQubWFoLmVzYW1Ac3RkLnBoYXJtYS5jdS5lZHUuZWc", # Leaking link
            "all_day": False
        }

        msg, markup = privacy_filter.format_safe_event_alert(event_dict, lang="en")
        lines = msg.split("\n")

        self.assertIn("📅 <b>New exam</b>", lines[0])
        self.assertIn("💊 Pharma II", lines[1])
        self.assertIn("📝 Midterm Exam", lines[2])
        self.assertIn("🗓 Wed, 25 Nov 2026", lines[3])
        self.assertIn("⏰ 09:00 AM · Cairo", lines[4])

        # No owner email or username anywhere
        self.assertNotIn(self.owner_email, msg)
        self.assertNotIn(self.owner_user, msg)
        # Link leaked owner identity, so markup button must be omitted
        self.assertIsNone(markup)

    def test_mobile_alert_format_ar(self):
        when_dt = dt.datetime(2026, 11, 25, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=3)))
        event_dict = {
            "title": "ميكروبيولوجي: امتحان عملي",
            "course": None,
            "when": when_dt,
            "link": "https://classroom.google.com/c/NjM0OTgzOTUwNzEx", # Safe link
            "all_day": False
        }

        msg, markup = privacy_filter.format_safe_event_alert(event_dict, lang="ar")
        lines = msg.split("\n")

        self.assertIn("📅 <b>امتحان جديد</b>", lines[0])
        self.assertIn("💊 ميكروبيولوجي", lines[1])
        self.assertIn("📝 امتحان عملي", lines[2])
        self.assertIn("🗓 Wed, 25 Nov 2026", lines[3])
        self.assertIn("⏰ 10:30 AM · بتوقيت القاهرة", lines[4])

        # Safe link should produce a safe button
        self.assertIsNotNone(markup)
        btn = markup["inline_keyboard"][0][0]
        self.assertEqual(btn["text"], "📅 فتح الموعد")
        self.assertEqual(btn["url"], "https://classroom.google.com/c/NjM0OTgzOTUwNzEx")

    # ------------------------------------------------------------------------
    # 7. PDF Metadata & Institutional Attribution
    # ------------------------------------------------------------------------
    def test_pdf_metadata_sanitization(self):
        raw_meta = {
            "title": f"Pharma II Summary by {self.owner_name_en}",
            "subject": "Pharmacology II",
            "course": f"PMC502 ({self.owner_email})",
            "link": f"https://www.google.com/calendar/event?eid=YjYzMTc1NzRkODA5NDBkMDliMmU5MzU5YjZkYmRkMTggYWhtZWQubWFoLmVzYW1Ac3RkLnBoYXJtYS5jdS5lZHUuZWc",
            "source_file": f"Lecture_by_{self.owner_user}.pdf",
            "author": self.owner_name_en
        }

        clean_meta_en = privacy_filter.sanitize_pdf_metadata(raw_meta, lang="en")
        self.assertEqual(clean_meta_en["author"], "Cairo University Faculty of Pharmacy")
        self.assertEqual(clean_meta_en["creator"], "Faculty of Pharmacy Study Bot")
        self.assertNotIn(self.owner_name_en, clean_meta_en["title"])
        self.assertNotIn(self.owner_email, clean_meta_en["course"])
        self.assertEqual(clean_meta_en["link"], "") # Leaking calendar link was removed
        self.assertNotIn(self.owner_user, clean_meta_en["source_file"])

        clean_meta_ar = privacy_filter.sanitize_pdf_metadata(raw_meta, lang="ar")
        self.assertEqual(clean_meta_ar["author"], "كلية الصيدلة - جامعة القاهرة")
        self.assertEqual(clean_meta_ar["creator"], "بوت كلية الصيدلة")

    # ------------------------------------------------------------------------
    # 8. AI Input/Output Gateway Sanitization
    # ------------------------------------------------------------------------
    def test_ai_gateway_sanitization(self):
        raw_prompt = f"Summarize lecture slides uploaded by {self.owner_email} on Lamotrigine."
        clean_prompt = privacy_filter.sanitize_ai_prompt(raw_prompt)
        self.assertNotIn(self.owner_email, clean_prompt)
        self.assertNotIn(self.owner_user, clean_prompt)
        self.assertIn("Lamotrigine", clean_prompt)

        raw_output = f"In this lecture by {self.owner_name_en}, Ethosuximide is used for absence seizures."
        clean_output = privacy_filter.sanitize_ai_output(raw_output)
        self.assertNotIn(self.owner_name_en, clean_output)
        self.assertIn("Ethosuximide", clean_output)
        self.assertIn("absence seizures", clean_output)

    # ------------------------------------------------------------------------
    # 9. Outgoing Message & Inline Keyboard Sanitization
    # ------------------------------------------------------------------------
    def test_sanitize_reply_markup(self):
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "Safe Classroom", "url": "https://classroom.google.com/c/123"},
                    {"text": "Leaking Calendar", "url": "https://www.google.com/calendar/event?eid=YjYzMTc1NzRkODA5NDBkMDliMmU5MzU5YjZkYmRkMTggYWhtZWQubWFoLmVzYW1Ac3RkLnBoYXJtYS5jdS5lZHUuZWc"}
                ],
                [
                    {"text": "Callback Action", "callback_data": "nav:main"}
                ]
            ]
        }
        sanitized = check.sanitize_reply_markup(keyboard)
        row0 = sanitized["inline_keyboard"][0]
        # Only the safe button should remain in row 0
        self.assertEqual(len(row0), 1)
        self.assertEqual(row0[0]["text"], "Safe Classroom")
        # Row 1 with callback action remains intact
        row1 = sanitized["inline_keyboard"][1]
        self.assertEqual(row1[0]["text"], "Callback Action")

    # ------------------------------------------------------------------------
    # 10. Original Upload vs Generated Study Aid Distinction
    # ------------------------------------------------------------------------
    def test_original_file_disclaimer(self):
        disc_en = privacy_filter.get_original_file_disclaimer(lang="en")
        self.assertIn("Note: This is the original uploaded document as-is", disc_en)
        self.assertIn("not AI-generated or privacy-filtered", disc_en)

        disc_ar = privacy_filter.get_original_file_disclaimer(lang="ar")
        self.assertIn("ملاحظة: هذا هو الملف الأصلي المرفوع على المنصة دون تعديل", disc_ar)
        self.assertIn("وليس ملخصًا مفحوصًا عبر طبقة الخصوصية", disc_ar)

        badge_en = privacy_filter.get_privacy_verified_badge(lang="en")
        self.assertIn("Privacy-Verified", badge_en)

        badge_ar = privacy_filter.get_privacy_verified_badge(lang="ar")
        self.assertIn("معتمد الخصوصية", badge_ar)


if __name__ == "__main__":
    unittest.main()
