"""
test_qa_simplification_and_fidelity.py
======================================
Regression tests for end-to-end QA/QC fixes and bot simplification:
1. Scanned image PDFs with hyperlink-only annotations are never faked as readable text lectures.
2. Slide topic boundary detection skips cover/closing slides, table headers, and numbered list sentences.
3. Malformed LLM key_terms schema leaks are sanitized and salvaged cleanly.
4. Simultaneous 4-option letter remapping in shuffled MCQ explanations avoids self-contradiction.
5. Olive Seed rejoins wrapped PDF lines, blocks cross-lecture drug badge hallucinations, and avoids bottom-bar clipping.
6. Native .pptx conversion, stacked extension cleanup, duplicate lecture date disambiguation, and Calendar ?eid= reminder scrubbing.
"""

import io
import os
import json
import zipfile
import tempfile
import unittest
from unittest.mock import patch

import pypdf
from PIL import Image
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.utils import ImageReader

import check
import i18n
import olive_seed
import pdf_generator
import lecture_summarizer
import source_coverage_engine as sce


class TestQASimplificationAndFidelity(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_01_scanned_pdf_with_youtube_url_not_faked_as_readable(self):
        """A rasterized slide PDF with 1-2 YouTube URL strings must NOT fabricate 'Visual diagram illustrating https://...'."""
        pdf_path = os.path.join(self.temp_dir.name, "scanned_hyperlipidemia.pdf")
        img_buf = io.BytesIO()
        Image.new("RGB", (320, 180), (40, 80, 120)).save(img_buf, format="JPEG")
        img_bytes = img_buf.getvalue()

        c = rl_canvas.Canvas(pdf_path, pagesize=(600, 400))
        for page_no in range(1, 11):
            c.drawImage(ImageReader(io.BytesIO(img_bytes)), 20, 20, width=560, height=360)
            if page_no in (2, 5):
                c.drawString(30, 10, "https://www.youtube.com/watch?v=wQY0xpwqPfQ&utm")
            c.showPage()
        c.save()

        manifest = sce.extract_source_manifest(pdf_path, filename="Hyperlipidemia 2026-2.pdf", max_ocr_pages=0, force_refresh=True)
        self.assertFalse(manifest["is_complete"])
        self.assertEqual(len(manifest["unreadable_pages"]), 10)
        for rp in manifest["readable_pages"]:
            self.assertNotIn("youtube.com", rp.get("text", ""))
            self.assertNotIn("Visual diagram", rp.get("text", ""))

    def test_02_slide_topic_detection_ignores_cover_closing_and_numbered_sentences(self):
        """Cover slide 'PHARMACEUTICAL... PMC 502', numbered sentences '1) It can be used...', and 'THANK YOU' must not become topic headings."""
        readable_pages = [
            {"page_num": 1, "slide_num": 1, "text": "PHARMACEUTICAL\nMICROBIOLOGY &\nANTIMICROBIALS\nPMC 502"},
            {"page_num": 2, "slide_num": 2, "text": "Evaluation of fungicidal agents\n- Determined by viable count on Sabouraud-dextrose agar at 25-30C for 48-72 hr."},
            {"page_num": 3, "slide_num": 3, "text": "Evaluation of mycobactericidal activity\n- Presumptive test uses Mycobacterium smegmatis."},
            {"page_num": 4, "slide_num": 4, "text": "- Confirmative test uses M. tuberculosis on 10 porcelain carriers for 10 min."},
            {"page_num": 5, "slide_num": 5, "text": "Evaluation of antiseptics\nToxicity on leukocytes and skin tests are included."},
            {"page_num": 6, "slide_num": 6, "text": "Evaluation of preservatives\nRecommendations are listed in the following table:"},
            {"page_num": 7, "slide_num": 7, "text": "Item B.P. U.S.P.\n1) Cell density 10^6 cfu/ml"},
            {"page_num": 8, "slide_num": 8, "text": "Advantages of microbiological methods:\n1) It can be used for assay of small amounts of antibiotics.\n2) It measures biological activity."},
            {"page_num": 9, "slide_num": 9, "text": "Factors affecting diameter (size) of inhibition zone\n1) Conc. of antibiotic solution in the reservoir (cup).\n2) Volume of antibiotic solution."},
            {"page_num": 10, "slide_num": 10, "text": "THANK YOU"},
        ]
        topics = sce.detect_deterministic_topics_from_text(readable_pages, [])
        titles = [t["title"] for t in topics]

        self.assertEqual(topics[0]["start_page"], 1)
        self.assertEqual(topics[-1]["end_page"], 10)
        self.assertNotIn("PHARMACEUTICAL", titles)
        self.assertNotIn("THANK YOU", titles)
        self.assertNotIn("Item B.P. U.S.P.", titles)
        self.assertFalse(any(t.startswith("1)") for t in titles), f"Numbered bullet leaked as heading: {titles}")
        self.assertTrue(any("Factors affecting diameter" in t for t in titles), f"Expected Slide 9 heading in {titles}")

    def test_03_malformed_key_terms_schema_sanitized_and_salvaged(self):
        """Malformed LLM key_terms arrays containing nested how_it_works lists must be sanitized and salvaged."""
        manifest = {
            "total_pages": 2,
            "extracted_pages_count": 2,
            "readable_pages": [
                {"page_num": 1, "slide_num": 1, "text": "Evaluation of fungicidal agents\nSabouraud-dextrose agar or malt agar at 25-30C for 48-72 hr."},
                {"page_num": 2, "slide_num": 2, "text": "Viable count determines surviving fungal spores and yeast colonies."},
            ],
            "visual_pages": [],
            "unreadable_pages": [],
            "limitation_notes": [],
            "filename": "Fungicidal.pdf",
            "content_hash": "fung123",
            "is_complete": True,
        }
        meta = {"title": "Fungicidal Agents", "subject": "Microbiology", "course": "PMC 502"}
        cov_map = sce.build_source_coverage_map(manifest, meta, lang="en")

        malformed_json = json.dumps({
            "topic_title": "Evaluation of Fungicidal Agents",
            "slide_ref": "Pages 1-2",
            "main_idea": "Fungicidal activity is measured by viable colony counts using fungal spores or yeast cultures on selective media.",
            "key_terms": [
                ["Sabouraud-dextrose agar", "Selective medium used to culture and count fungal colonies."],
                "how_it_works",
                ":",
                ["1. Inoculate fungal spores onto agar.", "2. Incubate at 25-30C for 48-72 hours and count colonies."],
                "cautions",
                ":"
            ],
            "cautions": [],
            "quick_recap": ["Incubate Sabouraud or malt agar at 25-30C for 48-72 hr."]
        })

        with patch.object(check, "ask_ai", return_value=malformed_json):
            summary = sce.generate_grounded_summary(cov_map, manifest, meta, lang="en")

        card = summary["topics"][0]
        self.assertEqual(len(card["key_terms"]), 1)
        self.assertEqual(card["key_terms"][0][0], "Sabouraud-dextrose agar")
        self.assertEqual(len(card["how_it_works"]), 2)
        self.assertFalse(card["how_it_works"][0].startswith("1."))

        out_pdf = os.path.join(self.temp_dir.name, "clean_summary.pdf")
        pdf_generator.build_lecture_pdf(out_pdf, meta, summary, lang="en")
        pdf_txt = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(out_pdf).pages)
        self.assertNotIn("how_it_works", pdf_txt)
        self.assertNotIn("[1] 1.", pdf_txt)

    def test_04_simultaneous_option_letter_remapping_in_shuffled_explanations(self):
        """Shuffling all 4 MCQ options must remap plural distractor references simultaneously without contradiction."""
        expl = "Option B captures both parts. Options A, C, and D misstate the reduction factor or duration."
        mapped = sce.update_explanation_letters_map(expl, {"A": "C", "B": "A", "C": "D", "D": "B"})
        self.assertEqual(mapped, "Option A captures both parts. Options C, D, and B misstate the reduction factor or duration.")

    def test_05_olive_seed_rejoins_wrapped_lines_blocks_rifampicin_and_avoids_clipping(self):
        """Olive Seed rejoins wrapped slide lines, blocks cross-lecture Rifampicin badge hallucinations, and omits meaningless contrast bars."""
        raw_lines = [
            "Evaluation of fungicidal agents",
            "- It can be determined by viable count method using",
            "fungal spores or yeast cultures as the test organism.",
            "& therefore toxicity & permeability of the test agent",
            "are included in these tests.",
        ]
        rejoined = olive_seed._rejoin_wrapped_slide_lines(raw_lines)
        self.assertEqual(len(rejoined), 2)
        self.assertIn("using fungal spores", rejoined[1])

        manifest = {
            "total_pages": 4,
            "readable_pages": [
                {"page_num": 1, "text": "Fungicidal Testing\n- Viable count uses fungal spores on Sabouraud-dextrose agar.\n- Incubate at 25-30C for 48-72 hr."},
                {"page_num": 2, "text": "Mycobactericidal Testing\n- Presumptive screen uses non-pathogenic Mycobacterium smegmatis.\n- Confirmative carrier test uses M. tuberculosis for 10 min with 10 ml serum."},
            ],
        }
        raw_brief = {
            "lecture_title": "Disinfectant Evaluation",
            "major_topic_groups": [
                {
                    "title": "Fungicidal Testing",
                    "mechanism_badge": "Mandatory Multi-Drug Combination (Rifampicin Blocks RNA Polymerase)",
                    "blocks": [
                        {"type": "process", "label": "Media", "content": "Viable count uses fungal spores on Sabouraud-dextrose or malt agar."},
                        {"type": "process", "label": "Incubation", "content": "Plates are incubated at 25-30C for 48-72 hr to count surviving colonies."},
                    ],
                    "takeaway_pill": "Sabouraud or malt agar at 25-30C for 48-72 hr using",
                    "source_ref": "p. 1",
                },
                {
                    "title": "Mycobactericidal Testing",
                    "mechanism_badge": "Smegmatis Screen → M. tuberculosis Carrier Test",
                    "blocks": [
                        {"type": "identification", "label": "Presumptive", "content": "Rapid-growing Mycobacterium smegmatis screens disinfectant potency."},
                        {"type": "process", "label": "Confirmative", "content": "Ten porcelain carriers with M. tuberculosis are exposed for 10 min and neutralized in 10 ml serum."},
                    ],
                    "takeaway_pill": "Presumptive M. smegmatis then confirmative M. tuberculosis (10 min)",
                    "source_ref": "p. 2",
                },
            ],
            "relationships_arrows": [
                {"from": "Fungicidal Testing", "to": "Mycobactericidal Testing", "label": "key rule"},
                {"from": "Mycobactericidal Testing", "to": "Fungicidal Testing", "label": "key rule"},
            ],
        }
        corpus = olive_seed._collect_source_corpus(manifest)
        norm = olive_seed.normalize_and_validate_visual_brief(
            raw_brief, "Disinfectant Evaluation", "micro", "Microbiology", manifest, None, corpus, lang="en"
        )
        self.assertTrue(norm["draft_validation"]["is_valid"], norm["draft_validation"]["defects"])
        self.assertNotIn("Rifampicin", norm["major_topic_groups"][0]["mechanism_badge"])
        self.assertFalse(norm["major_topic_groups"][0]["takeaway_pill"].endswith("using"))
        self.assertFalse(olive_seed._has_meaningful_bottom_contrasts(norm))

        out_png = os.path.join(self.temp_dir.name, "clean_olive.png")
        rmeta = olive_seed.render_hybrid_infographic(norm, None, out_png, lang="en")
        self.assertEqual(rmeta["arrows_rendered"], 0)
        val = olive_seed.validate_generated_image(out_png, norm, rmeta)
        self.assertTrue(val["is_valid"], val["defects"])

    def test_06_pptx_conversion_extensions_disambiguation_and_reminder_privacy(self):
        """Native .pptx slide conversion, stacked extensions, duplicate lecture date labels, and Calendar ?eid= reminder scrubbing work cleanly."""
        pptx_path = os.path.join(self.temp_dir.name, "Temperature_Effect.pptx")
        pdf_out = os.path.join(self.temp_dir.name, "Temperature_Effect.pdf")
        slide1_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree><p:sp><p:txBody>'
            '<a:p><a:r><a:t>Effect of Temperature on Rate of Hydrolysis</a:t></a:r></a:p>'
            '<a:p><a:r><a:t>Arrhenius equation links rate constant k with temperature.</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
        )
        with zipfile.ZipFile(pptx_path, "w") as zf:
            zf.writestr("ppt/slides/slide1.xml", slide1_xml)

        lecture_summarizer.convert_pptx_to_pdf(pptx_path, pdf_out)
        extracted = pypdf.PdfReader(pdf_out).pages[0].extract_text() or ""
        self.assertIn("Effect of Temperature", extracted)
        self.assertIn("Arrhenius equation", extracted)

        self.assertEqual(lecture_summarizer.clean_display_title("Ht failure.pptx.pdf"), "Ht failure")

        cands = [
            {"file_id": "f_new", "filename": "Hyperlipidemia 2026-2.pdf", "title": "Hyperlipidemia 2026-2.pdf", "date": "2026-12-12T10:00:00Z"},
            {"file_id": "f_old", "filename": "Hyperlipidemia 2026-2.pdf", "title": "Hyperlipidemia 2026-2.pdf", "date": "2026-12-08T10:00:00Z"},
        ]
        _, markup = lecture_summarizer.build_lecture_menu("pharma2", cands, lang="en")
        b1 = markup["inline_keyboard"][0][0]["text"]
        b2 = markup["inline_keyboard"][1][0]["text"]
        self.assertNotEqual(b1, b2, "Duplicate lecture titles should be disambiguated by date")

        raw_sent = {
            "https://www.google.com/calendar/event?eid=b3duZXJAZ21haWwuY29t": {"title": "Pharma Quiz", "sent_to": {"111": ["24h"]}},
            "https://classroom.google.com/c/123/a/456/details": {"title": "HW 1", "sent_to": {"111": ["2h"]}},
        }
        scrubbed = check._scrub_reminders_sent_map(raw_sent)
        self.assertFalse(any("eid=" in k for k in scrubbed.keys()))
        self.assertTrue(any(k.startswith("cal:") for k in scrubbed.keys()))
        self.assertIn("https://classroom.google.com/c/123/a/456/details", scrubbed)

        cap = i18n.t("rec_transcript_caption", "en", title="Lecture 1", subject_name="🏥 Community Pharmacy", duration="45:00")
        self.assertNotIn("🎓 🏥", cap)


if __name__ == "__main__":
    unittest.main()
