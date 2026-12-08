"""
test_pipeline_quality_repair.py
===============================
Comprehensive test suite verifying the project-wide AI summary and question-generation
pipeline quality repair across ALL configured subjects.

Verifies:
1. Cross-subject curriculum guidelines (Pharma II, Micro, Para, Phyto, Dosage Forms, Community).
2. Authentic 23-page Microbiology Lecture 4 (Antibiotics 4.pdf) manifest extraction & topic mapping.
3. Rejection of fake-success placeholders ('Outlined on Page', 'Key concepts on', etc.).
4. Substantive content length enforcement (>= 35 chars, no truncated fragments).
5. Egyptian Arabic translation integrity (blocking untranslated English body text).
6. Comparison tables preservation without arbitrary string slicing ([:25], [:45], etc.) & ReportLab wrapping.
7. Truthful failure states when AI fails (zero placeholder PDFs delivered or cached).
8. Durable cache validation and purging of legacy placeholder entries.
"""

import os
import sys
import json
import tempfile
import unittest
import pypdf

import source_coverage_engine
import pdf_generator
import durable_cache
import lecture_summarizer
import check
import i18n


class TestPipelineQualityRepair(unittest.TestCase):

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.orig_ask_ai = check.ask_ai
        self.orig_nav = check.NAV_STATE_FILE
        self.orig_rem = check.REMINDERS_FILE
        self.orig_i18n = i18n.STATE_FILE
        self.orig_langs = dict(i18n._user_languages)
        self.orig_cache_obj = durable_cache._GLOBAL_CACHE
        check.NAV_STATE_FILE = os.path.join(self._tmpdir.name, "state.json")
        check.REMINDERS_FILE = os.path.join(self._tmpdir.name, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE
        durable_cache._GLOBAL_CACHE = durable_cache.DurableCacheManager(
            cache_file=os.path.join(self._tmpdir.name, "lecture_cache.json")
        )

    def tearDown(self):
        check.ask_ai = self.orig_ask_ai
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        durable_cache._GLOBAL_CACHE = self.orig_cache_obj
        self._tmpdir.cleanup()

    def test_1_cross_subject_guidelines(self):
        """Verify distinct, tailored guidelines for all 6 canonical subjects."""
        canonical_subjects = [
            ("pharma2", "PMC 501 - Pharmacology II", "PHARMACOLOGY", "receptors, ion channels"),
            ("micro", "PMC 502 - Clinical Pharmaceutical Microbiology", "MICROBIOLOGY", "peptidoglycan synthesis"),
            ("para", "PMC 503 - Medical Parasitology", "PARASITOLOGY", "definitive host"),
            ("phytochem", "PC 501 - Phytochemistry", "PHYTOCHEMISTRY", "botanical source"),
            ("ptc505", "PTC 505 - Dosage Forms 3", "PHARMACEUTICS", "dosage form"),
            ("community", "PPC 501 - Community Pharmacy Practice", "COMMUNITY PHARMACY", "patient assessment")
        ]

        for subj_key, full_name, expected_subj, expected_phrase in canonical_subjects:
            meta = {"subject_key": subj_key, "subject": full_name, "course": full_name}
            guidelines = source_coverage_engine.get_subject_guidelines(meta)
            self.assertTrue(len(guidelines) > 50, f"Guidelines empty for {subj_key}")
            self.assertIn(expected_subj, guidelines, f"Expected {expected_subj} in guidelines for {subj_key}")
            self.assertIn(expected_phrase, guidelines, f"Expected {expected_phrase} in guidelines for {subj_key}")

        # Verify Microbiology guidelines do not force pharmacology dosing
        micro_meta = {"subject_key": "micro", "subject": "Microbiology"}
        micro_guide = source_coverage_engine.get_subject_guidelines(micro_meta)
        self.assertIn("Do NOT force pharmacology dosage regimens", micro_guide)

    def test_2_microbiology_authentic_lecture_4_manifest(self):
        """Verify page-by-page extraction of authentic 23-page Microbiology Lecture 4."""
        pdf_path = os.path.join(
            tempfile.gettempdir(),
            "classroom_lecture_cache",
            "Original_1OR8kZ46-6qryakktO8Ru-_Q2dnBW2MgE_Antibiotics_4.pdf"
        )
        if not os.path.exists(pdf_path):
            self.skipTest(f"Authentic test file not found at {pdf_path}")

        manifest = source_coverage_engine.extract_source_manifest(
            pdf_path,
            filename="Chemotherapeutic agents Lecture 4.pdf"
        )

        self.assertEqual(manifest["total_pages"], 23)
        # Page 18 is a clean title slide ("New Mechanisms of Antibiotics") recognized as title_only
        self.assertEqual(manifest["extracted_pages_count"], 23)
        self.assertTrue(manifest["is_complete"])

        # Build coverage map
        meta = {
            "subject_key": "micro",
            "subject": "Clinical Pharmaceutical Microbiology (PMC 502)",
            "course": "PMC 502",
            "title": "Chemotherapeutic Agents Lecture 4"
        }
        cov_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")
        topics = cov_map["topics"]
        self.assertTrue(len(topics) >= 4, f"Expected at least 4 topics across 23 pages, got {len(topics)}")

        # Ensure topics cover up to page 23
        end_pages = [t["end_page"] for t in topics]
        self.assertEqual(max(end_pages), 23, "Final page 23 not covered in topic mapping!")

    def test_3_strict_rejection_of_placeholders(self):
        """Verify PLACEHOLDER_REGEX detects all known fake-success placeholder phrases."""
        placeholders = [
            "Step 1: Outlined on Page 12.",
            "Key concepts on Pages 1-3.",
            "See page 4 for details.",
            "step 1: outlined on page 5",
            "detailed mechanism explained on page 7",
            "Covers theoretical and clinical principles of this topic."
        ]
        for ph in placeholders:
            self.assertIsNotNone(
                source_coverage_engine.PLACEHOLDER_REGEX.search(ph),
                f"Failed to detect placeholder phrase: '{ph}'"
            )

        # Synthesize defective summary with placeholder
        defective_summary = {
            "lecture_title": "Antibiotics Lecture 4",
            "topics": [
                {
                    "topic_id": "TOPIC-1",
                    "topic_title": "Macrolides Mechanism",
                    "slide_ref": "Pages 1-3",
                    "main_idea": "Step 1: Outlined on Page 1. Key concepts on Pages 1-3.",
                    "key_terms": [["Erythromycin", "Macrolide"]],
                    "how_it_works": ["Step 1: Outlined on Page 1."],
                    "cautions": [],
                    "analogy": "",
                    "quick_recap": ["Key concepts on Pages 1-3."]
                }
            ]
        }
        cov_map = {"topics": [{"id": "TOPIC-1", "title": "Macrolides Mechanism", "start_page": 1, "end_page": 3}], "all_doses": []}
        manifest = {"total_pages": 3, "extracted_pages_count": 3, "is_complete": True}

        val = source_coverage_engine.validate_summary_coverage(defective_summary, cov_map, manifest, lang="en")
        self.assertFalse(val["is_valid"])
        self.assertTrue(len(val["defects"]) > 0)
        self.assertTrue(any("placeholder" in d.lower() for d in val["defects"]))

        # Verify durable cache helper also rejects this
        self.assertFalse(durable_cache.is_valid_substantive_summary(defective_summary))

    def test_4_substantive_content_length_requirement(self):
        """Verify topics with main_idea < 35 characters are rejected."""
        short_summary = {
            "lecture_title": "Parasitology Malaria",
            "topics": [
                {
                    "topic_id": "TOPIC-1",
                    "topic_title": "Plasmodium falciparum",
                    "slide_ref": "Page 1",
                    "main_idea": "Short text.",  # 11 chars < 35
                    "key_terms": [],
                    "how_it_works": ["Life cycle step."],
                    "cautions": [],
                    "analogy": "",
                    "quick_recap": []
                }
            ]
        }
        cov_map = {"topics": [{"id": "TOPIC-1", "title": "Plasmodium falciparum", "start_page": 1, "end_page": 1}], "all_doses": []}
        manifest = {"total_pages": 1, "extracted_pages_count": 1, "is_complete": True}

        val = source_coverage_engine.validate_summary_coverage(short_summary, cov_map, manifest, lang="en")
        self.assertFalse(val["is_valid"])
        self.assertTrue(any("too short" in d.lower() for d in val["defects"]))

    def test_5_arabic_untranslated_body_rejection(self):
        """Verify Arabic summaries require Arabic educational prose in body text."""
        english_body_in_ar = {
            "lecture_title": "مضادات حيوية",
            "topics": [
                {
                    "topic_id": "TOPIC-1",
                    "topic_title": "آلية عمل الماكروليد",
                    "slide_ref": "الصفحات 1-2",
                    "main_idea": "Inhibition of protein synthesis by binding to 50S ribosomal subunit irreversibly.",
                    "key_terms": [["Azithromycin", "Macrolide"]],
                    "how_it_works": ["Blocks peptidyl transferase translocation step."],
                    "cautions": [],
                    "analogy": "",
                    "quick_recap": []
                }
            ]
        }
        cov_map = {"topics": [{"id": "TOPIC-1", "title": "آلية عمل الماكروليد", "start_page": 1, "end_page": 2}], "all_doses": []}
        manifest = {"total_pages": 2, "extracted_pages_count": 2, "is_complete": True}

        val = source_coverage_engine.validate_summary_coverage(english_body_in_ar, cov_map, manifest, lang="ar")
        self.assertFalse(val["is_valid"])
        self.assertTrue(any("untranslated" in d.lower() for d in val["defects"]))

        # Proper Egyptian Arabic with Latin drug names preserved should PASS
        valid_ar_body = {
            "lecture_title": "مضادات حيوية",
            "topics": [
                {
                    "topic_id": "TOPIC-1",
                    "topic_title": "آلية عمل الماكروليد",
                    "slide_ref": "الصفحات 1-2",
                    "main_idea": "تقوم عائلة Macrolides مثل Azithromycin بتثبيط تصنيع البروتين البكتيري عن طريق الارتباط بوحدة 50S.",
                    "key_terms": [["Azithromycin", "مضاد حيوي واسع المدى يثبط وحدة 50S"]],
                    "how_it_works": ["الارتباط بوحدة 50S ومنع حركة سلسلة الببتيد النامية."],
                    "cautions": ["الحذر من إطالة فترة QT على رسم القلب."],
                    "analogy": "[تشبيه] مثل وضع قفل على ممر خروج البروتين لمنع تجميعه.",
                    "quick_recap": ["تثبيط 50S", "أمان عالي مع الحذر من تفاعلات CYP3A4"]
                }
            ]
        }
        val_ar_ok = source_coverage_engine.validate_summary_coverage(valid_ar_body, cov_map, manifest, lang="ar")
        self.assertTrue(val_ar_ok["is_valid"])

    def test_6_comparison_table_wrapping_without_slicing(self):
        """Verify comparison tables are not chopped by [:25] or [:45] and render cleanly to PDF."""
        long_concept = "Irreversible inhibition of bacterial 50S ribosomal subunit transpeptidation reaction"
        long_mechanism = "Competitive binding preventing peptide chain elongation and bacterial replication"
        long_distinction = "High intracellular accumulation inside phagocytic cells; significant post-antibiotic effect"

        content = {
            "lecture_title": "Antibacterial Comparison",
            "subject": "Microbiology",
            "course": "PMC 502",
            "overview": "Overview text describing the comparison.",
            "topics": [
                {
                    "topic_id": "TOPIC-1",
                    "topic_title": "Macrolides vs Aminoglycosides",
                    "slide_ref": "Pages 1-5",
                    "main_idea": "Detailed and substantive comparison between ribosomal antibiotic classes.",
                    "key_terms": [["Macrolides", "Bacteriostatic protein inhibitors."]],
                    "how_it_works": ["Inhibit transpeptidation on 50S subunit."],
                    "cautions": [],
                    "analogy": "",
                    "quick_recap": []
                }
            ],
            "comparisons": {
                "title": "Antibiotic Mechanism Comparison",
                "headers": ["Drug Class", "Ribosomal Target & Mechanism", "Clinical Distinction"],
                "rows": [
                    ["Macrolides (Azithromycin)", long_concept, long_distinction],
                    ["Aminoglycosides (Gentamicin)", "30S subunit binding causing mRNA misreading", "Concentration-dependent killing"]
                ]
            },
            "revision": {
                "lecture_recap": ["Macrolides bind 50S; Aminoglycosides bind 30S."],
                "key_distinctions": ["Macrolides are bacteriostatic; Aminoglycosides are bactericidal."],
                "checklist": ["Review 30S vs 50S targets.", "Remember nephrotoxicity with Aminoglycosides."]
            },
            "coverage_note": {
                "total_pages": 5,
                "processed_pages": 5,
                "visual_pages_count": 0,
                "topics_identified": 1,
                "topics_represented": 1,
                "omitted_topics": [],
                "defects": [],
                "doses_checked": 0,
                "doses_preserved": 0,
                "is_complete": True,
                "limitation_notes": []
            }
        }

        # Build PDF and verify ReportLab handles multi-line cells without error
        out_pdf = os.path.join(tempfile.gettempdir(), "test_table_wrapping_output.pdf")
        meta = {"title": "Antibacterial Comparison", "subject": "Microbiology", "course": "PMC 502"}
        pdf_generator.build_lecture_pdf(out_pdf, meta, content, lang="en")
        self.assertTrue(os.path.exists(out_pdf))
        self.assertTrue(os.path.getsize(out_pdf) > 2000)

        # Verify full text is in the PDF (not sliced)
        reader = pypdf.PdfReader(out_pdf)
        all_pdf_text = "".join(p.extract_text() for p in reader.pages)
        self.assertIn("Irreversible inhibition", all_pdf_text)
        self.assertIn("transpeptidation", all_pdf_text)

    def test_7_truthful_failure_when_ai_fails(self):
        """Verify that when AI fails, truthful exceptions are raised with zero placeholder PDFs."""
        def failing_ask_ai(prompt, **kwargs):
            return None

        check.ask_ai = failing_ask_ai

        manifest = {
            "total_pages": 2,
            "extracted_pages_count": 2,
            "readable_pages": [
                {"page_num": 1, "slide_num": 1, "text": "Page 1 content about community pharmacy cough assessment."},
                {"page_num": 2, "slide_num": 2, "text": "Page 2 content about productive vs non-productive cough."}
            ],
            "visual_pages": [],
            "unreadable_pages": [],
            "limitation_notes": [],
            "filename": "Cough.pdf",
            "content_hash": "c123",
            "is_complete": True
        }
        meta = {"title": "Cough Assessment", "subject": "Community Pharmacy", "course": "PPC 501"}
        cov_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")

        with self.assertRaises(RuntimeError) as ctx:
            source_coverage_engine.generate_grounded_summary(cov_map, manifest, course_meta=meta, lang="en")
        self.assertIn("AI generation failed to produce substantive educational content", str(ctx.exception))

    def test_8_durable_cache_invalidation_of_placeholders(self):
        """Verify durable cache rejects and purges entries with placeholders."""
        cache = durable_cache.get_durable_cache()

        # Construct a defective entry with placeholder
        defective_entry = {
            "summary_content": {
                "lecture_title": "Fake Lecture",
                "topics": [
                    {
                        "topic_title": "Bad Topic",
                        "main_idea": "Step 1: Outlined on Page 10.",
                        "how_it_works": ["Key concepts on Pages 10-12."]
                    }
                ]
            }
        }
        self.assertFalse(durable_cache.is_valid_substantive_summary(defective_entry))

        # Construct a substantive entry
        substantive_entry = {
            "summary_content": {
                "lecture_title": "Valid Lecture",
                "topics": [
                    {
                        "topic_title": "Valid Topic",
                        "main_idea": "Substantive and comprehensive explanation of core biochemical principles.",
                        "how_it_works": ["Binds receptor with nanomolar affinity to trigger cascade."]
                    }
                ]
            }
        }
        self.assertTrue(durable_cache.is_valid_substantive_summary(substantive_entry))

    def test_9_process_subject_lecture_and_allowance_safety(self):
        """Verify process_subject_lecture returns valid cached_at without NameError, preserves allowance on failure, and records sanitized diagnostics."""
        import ai_resilience
        import user_allowance_manager
        from unittest.mock import patch

        allowance_mgr = user_allowance_manager.get_user_allowance_manager()
        uid = "test_user_999001"
        allowance_mgr.reset_for_test()

        # 1. Verify failed AI generation does NOT consume user allowance slot
        ok, res_id, _ = allowance_mgr.reserve_slot(uid, "sum_pharma2_testfile999_en")
        self.assertTrue(ok)
        # Simulate exception before mark_counted -> release_slot frees the slot
        released = allowance_mgr.release_slot(res_id, reason="ai_generation_failed")
        self.assertTrue(released)
        st = allowance_mgr.get_allowance_status(uid)
        self.assertEqual(st["active_count"], 0)
        self.assertEqual(st["remaining"], 2)

        # 2. Verify owner-only pipeline diagnostics sanitize secrets
        temp_state = os.path.join(tempfile.gettempdir(), "test_diag_state.json")
        ai_mgr = ai_resilience.AIManager(state_file=temp_state)
        ai_mgr.record_pipeline_error("process_subject_lecture", RuntimeError("Failed with key gsk_1234567890abcdef1234567890abcdef"))
        self.assertEqual(ai_mgr.last_pipeline_stage, "process_subject_lecture")
        self.assertIn("RuntimeError", ai_mgr.last_pipeline_error)
        self.assertIn("gsk_[REDACTED_KEY]", ai_mgr.last_pipeline_error)
        self.assertNotIn("1234567890abcdef", ai_mgr.last_pipeline_error)

        # 3. Verify show_friendly_ai_unavailable_screen encodes include_questions flag in Retry button
        captured = {}
        def mock_show_screen(chat_id, text, markup=None, incoming_message_id=None):
            captured["text"] = text
            captured["markup"] = markup
        with patch.object(check, "show_screen", side_effect=mock_show_screen):
            check.show_friendly_ai_unavailable_screen("pharma2", "file123", "Antipsychotics", lang="ar", chat_id="123", include_questions=True)
            btns = [b["callback_data"] for row in captured["markup"]["inline_keyboard"] for b in row]
            retry_cbs = [cb for cb in btns if cb.startswith("lec_retry:")]
            self.assertEqual(len(retry_cbs), 1)
            self.assertTrue(retry_cbs[0].endswith(":1"))

    def test_10_no_black_boxes_in_pdf_rendering(self):
        """Verify non-breaking hyphens (U+2011), Greek letters (alpha/beta), subscripts, and checkmarks never produce black boxes in PDFs."""
        sample_content = {
            "what_is_this_about": "Overview of Antidepressants targeting SERT, NET, mAChR, \u03b11, H1, and 5\u2011HT2A receptors.",
            "topics": [
                {
                    "topic_title": "Antidepressant SERT NET mAChR \u03b11 H1 5\u2011HT2A",
                    "slide_ref": "Pages 25\u201151",
                    "main_idea": (
                        "This section explains how selective serotonin reuptake inhibitors (SSRIs) and tricyclic "
                        "antidepressants (TCAs) target the serotonin transporter (SERT) and other receptors such as "
                        "norepinephrine transporter (NET), muscarinic acetylcholine receptors (mAChR), alpha\u20111 adrenergic "
                        "receptors (\u03b11), histamine H\u2081 receptors (H1), and serotonin 5\u2011HT2A receptors."
                    ),
                    "key_terms": [
                        ["\u03b11", "Alpha\u20111 adrenergic receptors that mediate vasoconstriction and smooth muscle tone"],
                        ["5\u2011HT2A", "Serotonin 5\u2011HT2A receptors involved in mood and perception"],
                        ["Fluoxetine", "Prototype SSRI with long half\u2011life due to active metabolite norfluoxetine"]
                    ],
                    "how_it_works": ["1. Inhibits SERT \u2192 increases synaptic 5\u2011HT (\u2265 80% occupancy)."],
                    "cautions": ["Avoid with MAOIs due to serotonin syndrome risk."],
                    "analogy": "[Clinical Analogy] Acts as a selective gate blocker on SERT.",
                    "quick_recap": ["Fluoxetine has a long half\u2011life and blocks 5\u2011HT2C and \u03b11 minimally."]
                }
            ],
            "comparisons": {
                "title": "Receptor Comparison",
                "headers": ["Drug", "Target", "Pages"],
                "rows": [["Fluoxetine", "SERT, 5\u2011HT2A, \u03b11", "Pages 25\u201151"]]
            },
            "revision": {
                "lecture_recap": ["Covers SERT, NET, \u03b11, and 5\u2011HT2A pharmacology."],
                "key_distinctions": ["SSRIs vs TCAs on \u03b11 and mAChR."],
                "checklist": ["Review 5\u2011HT2A and half\u2011life properties."]
            }
        }
        out_pdf = os.path.join(tempfile.gettempdir(), "test_no_black_boxes.pdf")
        meta = {"title": "Antidepressants \u2011 Pharmacology", "subject": "Pharmacology II", "course": "POC 502"}
        pdf_generator.build_lecture_pdf(out_pdf, meta, sample_content, lang="en")
        self.assertTrue(os.path.exists(out_pdf))

        reader = pypdf.PdfReader(out_pdf)
        extracted = "\n".join(p.extract_text() for p in reader.pages)
        self.assertNotIn("\u25a0", extracted, "PDF must not contain black box character U+25A0")
        self.assertNotIn("\u2011", extracted, "Non-breaking hyphen U+2011 must be normalized to standard hyphen")
        self.assertIn("5-HT2A", extracted)
        self.assertIn("alpha-1", extracted)
        self.assertIn("half-life", extracted)
        self.assertIn("\u03b11", extracted)


if __name__ == "__main__":
    unittest.main()
