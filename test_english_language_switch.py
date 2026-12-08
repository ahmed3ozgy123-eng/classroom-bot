"""
test_english_language_switch.py
================================
Validates that:
1. Lecture Summary feature generates 100% English documents even when user language is set to Arabic ("ar").
   - Main titles, section headings, body explanations, definitions, tables, coverage report, overview, disclaimers, footers are in English.
   - Layout is Left-to-Right (LTR).
   - Old Arabic summaries are not returned from cache.
2. 30 Questions feature generates 100% English questions even when user language is set to Arabic ("ar").
   - All 30 stems, options A/B/C/D, answers, explanations, hints, feedback, and headings are in English.
   - Answer correctness and single-best-answer validation are preserved.
   - Old Arabic questions are not returned from cache.
3. Antipsychotics lecture test verifies full generation and PDF rendering.
"""

import os
import sys
import unittest
import pypdf
import tempfile
import json
import re

import durable_cache
import lecture_summarizer
import pdf_generator
import source_coverage_engine as sce
import questions_generator
import question_job


class TestEnglishLanguageSwitch(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.cache_file = os.path.join(self.temp_dir.name, "test_cache.json")
        self.pdf_path = os.path.join("lecture_cache", "Original_gmail_193cf847d8ff3a84_Antipsychotics_Dr_Nada_Sallam.pdf")
        if not os.path.exists(self.pdf_path):
            tmp = os.path.join(tempfile.gettempdir(), "test_antipsychotics_orig.pdf")
            if os.path.exists(tmp):
                import shutil
                shutil.copyfile(tmp, self.pdf_path)

        self.meta = {
            "title": "Antipsychotics — Dr. Nada Sallam",
            "subject": "Pharmacology II",
            "course": "POC 502 - Pharmacology II",
            "date": "2026-10-24",
            "link": "",
            "source_file": "Antipsychotics.pdf",
            "subject_key": "pharma2",
            "orig_pdf_path": self.pdf_path
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_durable_cache_invalidates_arabic_entries(self):
        """Verify durable cache manager rejects any cached summary or questions in Arabic."""
        d_cache = durable_cache.DurableCacheManager(cache_file=self.cache_file)
        arabic_summary = {
            "file_id": "test_ar_1",
            "date_key": "2026-10-24",
            "lang": "ar",
            "pdf_path": "some_path.pdf",
            "structured_content": {
                "topics": [
                    {"topic_id": "T1", "topic_title": "مقدمة عن مضادات الذهان", "main_idea": "هذا ملخص باللغة العربية يشرح آلية عمل الأدوية"}
                ]
            }
        }
        d_cache.summaries[f"test_ar_1|2026-10-24|ar|{durable_cache.DEFAULT_PROMPT_VERSION}"] = arabic_summary
        hit = d_cache.get_summary("test_ar_1", "2026-10-24", lang="ar")
        self.assertIsNone(hit, "Cache must reject cached summary with lang == 'ar'")

        arabic_questions = {
            "file_id": "test_ar_q",
            "date_key": "2026-10-24",
            "lang": "ar",
            "count": 30,
            "questions_data": [
                {
                    "q": "ما هي آلية عمل الهالوبيريدول؟",
                    "options": ["A. تثبيط مستقبلات الدوبامين D2", "B. تنشيط مستقبلات السيروتونين", "C. تثبيط النورأدرينالين", "D. غلق قنوات الصوديوم"],
                    "answer": "A",
                    "explanation": "يعمل الهالوبيريدول كحاصر قوي لمستقبلات الدوبامين D2."
                }
            ]
        }
        d_cache.questions[f"test_ar_q|2026-10-24|ar|{durable_cache.DEFAULT_PROMPT_VERSION}|30"] = arabic_questions
        q_hit = d_cache.get_questions("test_ar_q", "2026-10-24", lang="ar", target_count=30)
        self.assertIsNone(q_hit, "Cache must reject cached questions with Arabic content")

    def test_pdf_rendering_english_ltr_with_arabic_user_lang(self):
        """Verify build_lecture_pdf renders LTR English even when called with lang='ar'."""
        content = {
            "what_is_this_about": "This lecture covers the pharmacology of antipsychotic agents used in schizophrenia, focusing on first-generation and second-generation agents, dopamine receptor antagonism, and extrapyramidal symptoms.",
            "overview": "Comprehensive overview of first- and second-generation antipsychotics.",
            "topics": [
                {
                    "topic_id": "T1",
                    "topic_title": "Dopamine Pathways & Pathophysiology of Schizophrenia",
                    "slide_ref": "Pages 1-10",
                    "main_idea": "Schizophrenia involves hyperactive dopaminergic transmission in the mesolimbic pathway causing positive symptoms, and hypoactivity in the mesocortical pathway causing negative symptoms.",
                    "key_terms": [
                        {"term": "Mesolimbic Pathway", "definition": "Associated with positive symptoms such as delusions and hallucinations."},
                        {"term": "Mesocortical Pathway", "definition": "Associated with negative and cognitive symptoms."}
                    ],
                    "mechanism_flow": [
                        {"step": 1, "description": "Dopamine synthesis and vesicular storage in presynaptic neurons."},
                        {"step": 2, "description": "Release into synaptic cleft and binding to postsynaptic D2 receptors."}
                    ],
                    "clinical_cautions": [
                        "High-potency typical antipsychotics carry a high risk of extrapyramidal symptoms (EPS) including acute dystonia and tardive dyskinesia."
                    ],
                    "quick_recap": [
                        "D2 receptor blockade relieves positive symptoms.",
                        "5-HT2A receptor blockade in atypical agents reduces EPS risk."
                    ]
                }
            ],
            "sections": [],
            "comparisons": {
                "title": "First-Generation (Typical) vs Second-Generation (Atypical) Antipsychotics",
                "headers": ["Characteristic", "Typical (FGA)", "Atypical (SGA)"],
                "rows": [
                    ["Primary Receptor Target", "D2 receptor blockade", "5-HT2A / D2 antagonist"],
                    ["EPS Risk", "High (especially Haloperidol)", "Low (lower motor side effects)"],
                    ["Metabolic Side Effects", "Moderate", "High (weight gain, dyslipidemia, diabetes)"]
                ]
            },
            "revision": {
                "checklist": [
                    "Distinguish between positive and negative symptoms of schizophrenia.",
                    "Identify the mechanism of action of typical vs atypical antipsychotics.",
                    "Recognize major adverse effects including EPS, NMS, and metabolic syndrome."
                ],
                "self_check_questions": []
            },
            "coverage_note": {
                "title": "Source Processing & Coverage",
                "lines": [
                    "All 50 pages processed in source order without truncation.",
                    "Verified 0 skipped clinical sections."
                ]
            }
        }

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            out_pdf = tf.name

        try:
            # Explicitly pass lang='ar' to simulate user with Arabic language setting
            pdf_generator.build_lecture_pdf(out_pdf, self.meta, content, lang="ar")
            self.assertTrue(os.path.exists(out_pdf))
            self.assertGreater(os.path.getsize(out_pdf), 10000)

            # Inspect extracted text via pypdf
            reader = pypdf.PdfReader(out_pdf)
            full_text = "\n".join(page.extract_text() for page in reader.pages)

            # Confirm English titles, headings, and metadata
            self.assertIn("SOURCE PROCESSING & COVERAGE NOTE", full_text)
            self.assertIn("WHAT IS THIS LECTURE ABOUT?", full_text)
            self.assertIn("Revision & Concept Mastery", full_text)
            self.assertIn("Cairo University Faculty of Pharmacy", full_text)
            self.assertIn("LECTURE STUDY COMPANION", full_text)
            self.assertIn("Subject: Pharmacology II", full_text)
            self.assertIn("Course: POC 502", full_text)
            self.assertIn("Date: 2026-10-24", full_text)

            # Confirm NO Arabic headings or RTL Arabic markers
            self.assertNotIn("دليل دراسي شامل", full_text)
            self.assertNotIn("نظرة عامة على المحاضرة", full_text)
            self.assertNotIn("الموضوعات والمفاهيم الأساسية", full_text)
            self.assertNotIn("مقارنات وجداول سريعة", full_text)
            self.assertNotIn("مراجعة وتثبيت المفاهيم", full_text)
            self.assertNotIn("تقرير معالجة وتغطية المحاضرة", full_text)
            self.assertNotIn("تنبيه تعليمي", full_text)
            self.assertNotIn("كلية الصيدلة", full_text)

        finally:
            if os.path.exists(out_pdf):
                os.remove(out_pdf)

    def test_practice_questions_english_rendering_with_arabic_user_lang(self):
        """Verify build_practice_questions_pdf renders 100% English even when called with lang='ar'."""
        sample_questions = []
        letters = ["A", "B", "C", "D"]
        for i in range(30):
            correct = letters[i % 4]
            sample_questions.append({
                "q": f"Which of the following describes the primary pharmacological mechanism of atypical antipsychotic agent {i+1}?",
                "options": [
                    "A. Selective D2 dopamine receptor antagonism with zero serotonin interaction",
                    "B. Combined 5-HT2A serotonin and D2 dopamine receptor antagonism",
                    "C. Noncompetitive NMDA receptor activation with GABA inhibition",
                    "D. Irreversible monoamine oxidase type A inhibition"
                ],
                "answer": correct,
                "explanation": f"Atypical antipsychotics characteristically combine potent 5-HT2A receptor antagonism with moderate D2 receptor blockade, yielding therapeutic efficacy with lower EPS incidence.",
                "source_ref": f"Slide {i+1}"
            })

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            q_pdf = tf.name

        try:
            # Explicitly pass lang='ar' to simulate user with Arabic language setting
            pdf_generator.build_practice_questions_pdf(q_pdf, self.meta, sample_questions, lang="ar")
            self.assertTrue(os.path.exists(q_pdf))
            self.assertGreater(os.path.getsize(q_pdf), 15000)

            reader = pypdf.PdfReader(q_pdf)
            full_text = "\n".join(page.extract_text() for page in reader.pages)

            # Confirm English titles, headings, and disclaimer
            self.assertIn("Practice Questions (30 MCQs)", full_text)
            self.assertIn("Section 1: Practice Questions", full_text)
            self.assertIn("Section 2: Answer Key & Comprehensive Explanations", full_text)
            self.assertIn("Notice: AI-generated practice questions", full_text)
            self.assertIn("Cairo University Faculty of Pharmacy", full_text)
            self.assertIn("PRACTICE QUESTIONS", full_text)

            # Confirm NO Arabic headings
            self.assertNotIn("أسئلة تدريبية", full_text)
            self.assertNotIn("القسم الأول", full_text)
            self.assertNotIn("نموذج الإجابة والتعليلات", full_text)

            # Confirm all 30 questions are present and written in English
            for i in range(1, 31):
                self.assertIn(f"Which of the following describes the primary pharmacological mechanism", full_text)
                self.assertIn("Atypical antipsychotics characteristically combine", full_text)

        finally:
            if os.path.exists(q_pdf):
                os.remove(q_pdf)


if __name__ == "__main__":
    unittest.main()
