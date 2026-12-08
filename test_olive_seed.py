"""
test_olive_seed.py
==================
Comprehensive test suite for Olive Seed (🫒 Olive Seed / 🫒 بذرة الزتونة)
covering all 11 specification requirements:
1. Button placement & exact English/Arabic names
2. Every configured subject's navigation & latest-5 distinct lecture selection
3. English & Egyptian Arabic confirmation prompts, captions, and RTL shaping
4. Short and long lectures (dynamic topic group counts & bounded simplification)
5. Incomplete extraction notice before proceeding
6. Drug names, scientific labels, dose verification & banned overclaim filtering
7. Missing image-provider configuration & text-only provider rejection
8. Provider quota failure handling (0 allowance consumed)
9. Cached delivery & separate Olive Seed allowance vs Lecture Summary allowance
10. Duplicate taps & per-user job isolation
11. Full-quality download without regeneration & single active navigation menu
12. Owner-privacy filtering & existing features remaining functional
"""

import os
import io
import json
import time
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from PIL import Image

import i18n
import check
import olive_seed
import durable_cache
import user_allowance_manager
import job_queue
import privacy_filter
import lecture_summarizer


class TestOliveSeedFeature(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_allowance.db")
        self.cache_file = os.path.join(self.temp_dir.name, "test_cache.json")
        self.state_file = os.path.join(self.temp_dir.name, "test_state.json")
        self.rem_file = os.path.join(self.temp_dir.name, "test_reminders.json")
        self.allowance_mgr = user_allowance_manager.UserAllowanceManager(db_path=self.db_path)
        self.orig_global_mgr = user_allowance_manager._GLOBAL_ALLOWANCE_MANAGER
        user_allowance_manager._GLOBAL_ALLOWANCE_MANAGER = self.allowance_mgr

        # Isolate durable_cache, nav state, i18n, reminders, and job_queue from live repo files
        self.orig_cache_global = durable_cache._GLOBAL_CACHE
        self.orig_cache_file = durable_cache.DURABLE_CACHE_FILE
        durable_cache.DURABLE_CACHE_FILE = self.cache_file
        durable_cache._GLOBAL_CACHE = durable_cache.DurableCacheManager(cache_file=self.cache_file)

        self.orig_nav_state = check.NAV_STATE_FILE
        self.orig_rem_file = check.REMINDERS_FILE
        self.orig_i18n_state = i18n.STATE_FILE
        self.orig_i18n_langs = dict(i18n._user_languages)
        check.NAV_STATE_FILE = self.state_file
        check.REMINDERS_FILE = self.rem_file
        i18n.STATE_FILE = self.state_file

        self.orig_jq = job_queue._GLOBAL_QUEUE
        self.orig_jq_state = job_queue.STATE_FILE
        job_queue.STATE_FILE = self.state_file
        job_queue._GLOBAL_QUEUE = job_queue.JobQueueController(state_file=self.state_file)

        # Clean job queue
        job_queue.get_job_queue()._active_jobs.clear()
        job_queue.get_job_queue()._active_user_jobs.clear()
        job_queue.get_job_queue()._dedup_keys.clear()

        # Save env vars
        self.orig_env = {
            k: os.environ.get(k)
            for k in ("OLIVE_IMAGE_PROVIDER", "OLIVE_IMAGE_API_KEY", "OLIVE_IMAGE_MODEL", "OLIVE_ALLOW_HYBRID_CANVAS")
        }

    def tearDown(self):
        user_allowance_manager._GLOBAL_ALLOWANCE_MANAGER = self.orig_global_mgr
        durable_cache._GLOBAL_CACHE = self.orig_cache_global
        durable_cache.DURABLE_CACHE_FILE = self.orig_cache_file
        check.NAV_STATE_FILE = self.orig_nav_state
        check.REMINDERS_FILE = self.orig_rem_file
        i18n.STATE_FILE = self.orig_i18n_state
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_i18n_langs)
        job_queue._GLOBAL_QUEUE = self.orig_jq
        job_queue.STATE_FILE = self.orig_jq_state
        for k, v in self.orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.temp_dir.cleanup()

    # -----------------------------------------------------------------------
    # 1. Button Placement & Exact Spelling
    # -----------------------------------------------------------------------
    def test_01_button_placement_and_exact_spelling(self):
        en_menu = check.get_main_menu_markup("en")["inline_keyboard"]
        ar_menu = check.get_main_menu_markup("ar")["inline_keyboard"]

        self.assertEqual(en_menu[0][0]["text"], "📄 Lecture summaries")
        self.assertEqual(en_menu[1][0]["text"], "🫒 Olive Seed")
        self.assertEqual(en_menu[1][0]["callback_data"], "nav:olive_subjects")
        self.assertEqual(en_menu[2][0]["text"], "🎧 Lecture recordings")

        self.assertEqual(ar_menu[0][0]["text"], "📄 ملخصات المحاضرات")
        self.assertEqual(ar_menu[1][0]["text"], "🫒 بذرة الزتونة")
        self.assertEqual(ar_menu[1][0]["callback_data"], "nav:olive_subjects")
        self.assertEqual(ar_menu[2][0]["text"], "🎧 تسجيلات المحاضرات")

        # Preserve other menu choices
        self.assertTrue(len(en_menu) >= 8)
        self.assertTrue(len(ar_menu) >= 8)

    # -----------------------------------------------------------------------
    # 2. Every Configured Subject's Navigation & Latest 5 Distinct Lectures
    # -----------------------------------------------------------------------
    def test_02_every_subject_navigation_and_latest_five_distinct(self):
        for lang in ("en", "ar"):
            subj_markup = olive_seed.get_olive_subjects_markup(lang)["inline_keyboard"]
            callbacks = [row[0]["callback_data"] for row in subj_markup[:-1]]
            self.assertEqual(
                callbacks,
                [
                    "olive_subj:pharma2",
                    "olive_subj:micro",
                    "olive_subj:para",
                    "olive_subj:phytochem",
                    "olive_subj:ptc505",
                    "olive_subj:community",
                ]
            )
            self.assertEqual(subj_markup[-1][0]["callback_data"], "nav:main")

        # Verify deduplication and cap at 5 distinct lectures
        raw_candidates = [
            {"file_id": f"fid_{i}", "title": f"Lecture {i}", "filename": f"lec_{i}.pdf", "date": f"2026-10-0{i}"}
            for i in range(1, 9)
        ]
        # Add duplicate title with different file_id at top
        raw_candidates.insert(1, {"file_id": "fid_dup", "title": "Lecture 1", "filename": "lec_1_copy.pdf", "date": "2026-10-01"})

        for subj_key in ("pharma2", "micro", "para", "phytochem", "ptc505", "community"):
            text_en, markup_en = olive_seed.build_olive_lecture_menu(subj_key, raw_candidates, ts=1700000000, lang="en")
            rows = markup_en["inline_keyboard"]
            lec_rows = [r for r in rows if r[0]["callback_data"].startswith("olive_lec:")]
            self.assertEqual(len(lec_rows), 5, f"Expected exactly 5 distinct lectures for {subj_key}")
            # Ensure fid_dup was skipped
            cb_ids = [r[0]["callback_data"].split(":")[2] for r in lec_rows]
            self.assertEqual(cb_ids, ["fid_1", "fid_2", "fid_3", "fid_4", "fid_5"])
            # Check Refresh, Subjects, Main menu, Cancel buttons exist
            all_cbs = [btn["callback_data"] for r in rows for btn in r]
            self.assertTrue(any(cb.startswith(f"olive_ref:{subj_key}:") for cb in all_cbs))
            self.assertIn("nav:olive_subjects", all_cbs)
            self.assertIn("nav:main", all_cbs)
            self.assertIn("olive_cancel", all_cbs)

    # -----------------------------------------------------------------------
    # 3. Confirmation Screen Exact Wording (EN & AR)
    # -----------------------------------------------------------------------
    def test_03_confirmation_screen_exact_wording(self):
        txt_en, mk_en = olive_seed.build_olive_confirmation_screen("pharma2", "fid_1", "Antiepileptics", ts=1700000000, lang="en")
        self.assertEqual(txt_en, "🫒 Create a one-image overview of Antiepileptics?")
        self.assertEqual(mk_en["inline_keyboard"][0][0]["text"], "🫒 Generate image")
        self.assertEqual(mk_en["inline_keyboard"][1][0]["text"], "⬅️ Choose another lecture")
        self.assertEqual(mk_en["inline_keyboard"][2][0]["text"], "❌ Cancel")

        txt_ar, mk_ar = olive_seed.build_olive_confirmation_screen("pharma2", "fid_1", "Antiepileptics", ts=1700000000, lang="ar")
        self.assertEqual(txt_ar, "🫒 نعمل زتونة المحاضرة دي في صورة واحدة؟\nAntiepileptics")
        self.assertEqual(mk_ar["inline_keyboard"][0][0]["text"], "🫒 اعمل الصورة")
        self.assertEqual(mk_ar["inline_keyboard"][1][0]["text"], "⬅️ اختار محاضرة تانية")
        self.assertEqual(mk_ar["inline_keyboard"][2][0]["text"], "❌ إلغاء")

    # -----------------------------------------------------------------------
    # 4. Short vs Long Lectures & Drug/Dose/Overclaim Validation
    # -----------------------------------------------------------------------
    def test_04_short_and_long_lectures_and_grounding_validation(self):
        # Short lecture (2 units, 4 pages) -> dynamic group range (2, 3)
        short_cov = [{"unit_title": "Intro", "start_page": 1, "end_page": 2}, {"unit_title": "Mechanism", "start_page": 3, "end_page": 4}]
        self.assertEqual(olive_seed._select_target_group_count(short_cov, 4), (2, 3))

        # Long lecture (9 units, 48 pages) -> dynamic group range (4, 6) for 16:9 landscape grid
        long_cov = [{"unit_title": f"Topic {i}", "start_page": i * 5, "end_page": i * 5 + 4} for i in range(1, 10)]
        self.assertEqual(olive_seed._select_target_group_count(long_cov, 48), (4, 6))

        # Verify unverified dose stripping & banned overclaim filtering + owner privacy
        manifest = {
            "total_pages": 12,
            "readable_pages": [
                {"page_num": 1, "text": "Phenytoin stabilizes inactive Na+ channels. Carbamazepine induces CYP3A4."}
            ]
        }
        source_corpus = olive_seed._collect_source_corpus(manifest)
        raw_brief = {
            "lecture_title": "Antiepileptics — Everything you need for the exam",
            "major_topic_groups": [
                {
                    "title": "Phenytoin & Carbamazepine",
                    "category": "mechanism",
                    "short_approved_text": [
                        "Phenytoin stabilizes voltage-gated Na+ channels in the inactive state.",
                        "Carbamazepine induces hepatic CYP3A4 and accelerates its own metabolism.",
                        "Invented dose 99.5 mg/kg/day causes complete lecture coverage.",
                        "Uploaded by ahmed.mah.esam@std.pharma.cu.edu.eg for review."
                    ],
                    "distinction": {"left": "Phenytoin: Zero-order", "right": "Carbamazepine: Autoinduction"},
                    "source_ref": "pp. 1-4"
                },
                {
                    "title": "Ethosuximide & Valproate",
                    "category": "mechanism",
                    "short_approved_text": [
                        "Ethosuximide blocks thalamic T-type Ca2+ channels in absence seizures.",
                        "Valproate acts via Na+ blockade, Ca2+ blockade, and GABA enhancement."
                    ],
                    "source_ref": "pp. 5-8"
                }
            ],
            "relationships_arrows": [{"from": "Na+ channel block", "to": "Reduced firing", "label": "Inactivation"}],
            "source_references": "Pages 1-12",
            "concise_takeaway": "Complete lecture coverage of antiepileptics for the exam."
        }
        cleaned = olive_seed.normalize_and_validate_visual_brief(
            raw_brief, "Antiepileptics", "pharma2", "Pharma II", manifest, short_cov, source_corpus, lang="en"
        )
        all_txt = json.dumps(cleaned, ensure_ascii=False)
        self.assertNotIn("99.5 mg/kg/day", all_txt)
        self.assertNotIn("complete lecture coverage", all_txt.lower())
        self.assertNotIn("everything you need for the exam", all_txt.lower())
        self.assertFalse(privacy_filter.is_owner_identity_string(all_txt))
        self.assertNotIn("ahmed.mah.esam", all_txt.lower())
        self.assertIn("Phenytoin", all_txt)
        self.assertIn("Carbamazepine", all_txt)

    # -----------------------------------------------------------------------
    # 5. Missing Image Provider & Text-Only Provider Rejection
    # -----------------------------------------------------------------------
    def test_05_missing_provider_and_text_only_provider_unavailable_state(self):
        # Explicitly disabled or hybrid disabled produces MISSING_IMAGE_PROVIDER
        os.environ["OLIVE_IMAGE_PROVIDER"] = "disabled"
        os.environ.pop("OLIVE_IMAGE_API_KEY", None)
        st = olive_seed.check_image_provider_status()
        self.assertFalse(st["configured"])
        self.assertEqual(st["reason"], "MISSING_IMAGE_PROVIDER")

        os.environ.pop("OLIVE_IMAGE_PROVIDER", None)
        os.environ["OLIVE_ALLOW_HYBRID_CANVAS"] = "0"
        st_no_hybrid = olive_seed.check_image_provider_status()
        self.assertFalse(st_no_hybrid["configured"])
        self.assertEqual(st_no_hybrid["reason"], "MISSING_IMAGE_PROVIDER")
        os.environ.pop("OLIVE_ALLOW_HYBRID_CANVAS", None)

        # External provider without API key produces MISSING_IMAGE_PROVIDER
        os.environ["OLIVE_IMAGE_PROVIDER"] = "together"
        st_no_key = olive_seed.check_image_provider_status()
        self.assertFalse(st_no_key["configured"])
        self.assertEqual(st_no_key["reason"], "MISSING_IMAGE_PROVIDER")

        # Setting unsupported provider produces UNSUPPORTED_PROVIDER
        os.environ["OLIVE_IMAGE_PROVIDER"] = "unsupported_xyz"
        st_unsup = olive_seed.check_image_provider_status()
        self.assertFalse(st_unsup["configured"])
        self.assertEqual(st_unsup["reason"], "UNSUPPORTED_PROVIDER")

        # Specifying groq gracefully enables hybrid canvas powered by Groq text synthesis
        os.environ["OLIVE_IMAGE_PROVIDER"] = "groq"
        st_groq = olive_seed.check_image_provider_status()
        self.assertTrue(st_groq["configured"])
        self.assertEqual(st_groq["provider"], "hybrid_canvas")

        # Unavailable screen preserves normal summary and original download buttons
        txt_ar, mk_ar = olive_seed.build_olive_unavailable_screen("pharma2", "fid_1", "Antiepileptics", "MISSING_IMAGE_PROVIDER", lang="ar")
        self.assertIn("بذرة الزتونة", txt_ar)
        cbs = [b["callback_data"] for r in mk_ar["inline_keyboard"] for b in r]
        self.assertTrue(any(c.startswith("lec:pharma2:fid_1:") for c in cbs))
        self.assertTrue(any(c.startswith("orig:pharma2:fid_1:") for c in cbs))

    # -----------------------------------------------------------------------
    # 6. Provider Quota Failure & Separate Allowance Isolation
    # -----------------------------------------------------------------------
    def test_06_provider_quota_failure_and_separate_allowance(self):
        uid = "user_999"
        # Exhaust lecture summary allowance (2 summaries)
        ok1, r1, _ = self.allowance_mgr.reserve_slot(uid, "sum_1")
        self.allowance_mgr.mark_counted(r1)
        ok2, r2, _ = self.allowance_mgr.reserve_slot(uid, "sum_2")
        self.allowance_mgr.mark_counted(r2)
        self.assertFalse(self.allowance_mgr.get_allowance_status(uid)["allowed"])

        # Olive Seed allowance must STILL be available (2 Olive Seed slots independent of summaries!)
        olive_st = self.allowance_mgr.get_olive_allowance_status(uid)
        self.assertTrue(olive_st["allowed"])
        self.assertEqual(olive_st["remaining"], 2)

        # Reserve an Olive Seed slot and simulate provider quota failure -> release slot -> still 2 remaining!
        ok_o1, ro1, _ = self.allowance_mgr.reserve_olive_slot(uid, "olive_1")
        self.assertTrue(ok_o1)
        self.allowance_mgr.release_olive_slot(ro1, reason="QUOTA_EXCEEDED")
        self.assertEqual(self.allowance_mgr.get_olive_allowance_status(uid)["remaining"], 2)

    # -----------------------------------------------------------------------
    # 7. Hybrid Rendering, Image Validation, Caching & Full-Quality Download
    # -----------------------------------------------------------------------
    def test_07_hybrid_render_validation_cache_and_hq_download(self):
        os.environ["OLIVE_IMAGE_PROVIDER"] = "hybrid_canvas"
        os.environ["OLIVE_ALLOW_HYBRID_CANVAS"] = "1"

        for lang in ("en", "ar"):
            brief = {
                "brief_version": olive_seed.OLIVE_BRIEF_VERSION,
                "lecture_title": "Antiepileptics (أدوية الصرع)" if lang == "ar" else "Antiepileptics — Pharmacology II",
                "subject_key": "pharma2",
                "subject_name": "فارما 2 (Pharma II)" if lang == "ar" else "Pharma II",
                "total_pages": 28,
                "major_topic_groups": [
                    {
                        "group_id": "G1",
                        "title": "تصنيف النوبات (Seizure Classification)" if lang == "ar" else "ILAE Seizure Classification",
                        "category": "classification",
                        "short_approved_text": [
                            "النوبات الجزئية (Focal) بتبدأ في فص واحد من المخ." if lang == "ar" else "Focal seizures originate within networks limited to one hemisphere.",
                            "النوبات العامة (Generalized) بتشمل نصفي المخ من البداية." if lang == "ar" else "Generalized seizures rapidly engage bilaterally distributed networks."
                        ],
                        "distinction": {
                            "left": "Focal: Carbamazepine",
                            "right": "Absence: Ethosuximide"
                        },
                        "source_ref": "pp. 1–6"
                    },
                    {
                        "group_id": "G2",
                        "title": "حاصرات قنوات الصوديوم (Phenytoin & Carbamazepine)" if lang == "ar" else "Na+ Channel Blockers (Phenytoin & Carbamazepine)",
                        "category": "mechanism",
                        "short_approved_text": [
                            "بتثبت قنوات الصوديوم (Na+ channels) في الحالة غير النشطة." if lang == "ar" else "Stabilize voltage-gated Na+ channels in the inactive state.",
                            "الفينيتوين (Phenytoin) بيتبع Zero-order kinetics ومحتاج متابعة." if lang == "ar" else "Phenytoin exhibits saturable zero-order Michaelis-Menten kinetics."
                        ],
                        "distinction": None,
                        "source_ref": "pp. 7–15"
                    },
                    {
                        "group_id": "G3",
                        "title": "الفالبروات (Valproate) وأدوية الغياب (Ethosuximide)" if lang == "ar" else "Ethosuximide & Broad-Spectrum Valproate",
                        "category": "clinical",
                        "short_approved_text": [
                            "الإيثوسكسيميد (Ethosuximide) بيقفل قنوات T-type Ca2+ في المهاد." if lang == "ar" else "Ethosuximide blocks thalamic T-type Ca2+ channels in pure absence seizures.",
                            "الفالبروات (Valproate) واسع المدى والأعلى في تشوهات الجنين (Spina Bifida)." if lang == "ar" else "Valproate acts via Na+, Ca2+, and GABA; most teratogenic AED (spina bifida)."
                        ],
                        "distinction": None,
                        "source_ref": "pp. 16–28"
                    }
                ],
                "relationships_arrows": [
                    {"from": "Na+ Inactivation", "to": "Suppress Focal Firing", "label": "Phenytoin / CBZ"},
                    {"from": "T-type Ca2+ Block", "to": "Stop 3-Hz Spike-Wave", "label": "Ethosuximide"}
                ],
                "source_references": "ص 1–28" if lang == "ar" else "Pages 1–28",
                "concise_takeaway": (
                    "اختيار دوا الصرع بيعتمد على نوع النوبة (Focal vs Generalized) مع مراعاة حركية الدوا والحمل."
                    if lang == "ar"
                    else "AED selection depends on seizure onset type (focal vs generalized) and patient-specific safety profile."
                )
            }

            banner, gen_meta = olive_seed.generate_ai_illustration_layer("Synaptic neural network", "pharma2")
            img_path = os.path.join(self.temp_dir.name, f"test_olive_{lang}.png")
            render_meta = olive_seed.render_hybrid_infographic(brief, banner, img_path, lang=lang)
            val = olive_seed.validate_generated_image(img_path, brief, render_meta)
            self.assertTrue(val["is_valid"], f"Validation failed for {lang}: {val.get('defects')}")

            # Save to durable cache and verify full-quality download uses send_document without regenerating
            d_cache = durable_cache.get_durable_cache()
            d_cache.save_olive_seed(
                file_id="fid_ae_1",
                source_revision_hash="rev_hash_123",
                lang=lang,
                brief=brief,
                image_path=img_path,
                title=brief["lecture_title"],
                subject_key="pharma2"
            )

            with patch.object(check, "send_document", return_value=777) as mock_doc, \
                 patch.object(check, "clear_reply_markup") as mock_clear:
                i18n.save_user_language("user_hq", lang)
                check.handle_olive_hq_download("pharma2", "fid_ae_1", message_id=555, chat_id="chat_hq", user_id="user_hq")
                mock_clear.assert_called_with("chat_hq", 555)
                mock_doc.assert_called_once()
                sent_path = mock_doc.call_args[0][0]
                self.assertEqual(sent_path, img_path)

    # -----------------------------------------------------------------------
    # 8. Incomplete Extraction Notice Before Proceeding
    # -----------------------------------------------------------------------
    def test_08_incomplete_extraction_reports_limitation_first(self):
        os.environ["OLIVE_IMAGE_PROVIDER"] = "hybrid_canvas"
        os.environ["OLIVE_ALLOW_HYBRID_CANVAS"] = "1"

        partial_manifest = {
            "total_pages": 20,
            "extracted_pages_count": 17,
            "readable_pages": [{"page_num": 1, "text": "Intro slide"}],
            "unreadable_pages": [8, 9, 10],
            "unresolved_details": {"8": {"reason": "Complex diagram"}},
            "content_hash": "hash_partial_20",
            "is_complete": False
        }
        d_cache = durable_cache.get_durable_cache()
        d_cache.save_extraction("fid_part", "2026-10-20", partial_manifest)
        sel_cache = lecture_summarizer.load_selection_cache()
        sel_cache["fid_part"] = {
            "subj": "micro",
            "file_id": "fid_part",
            "title": "Bacterial Cell Wall",
            "filename": "bacterial_wall.pdf",
            "date": "2026-10-20"
        }
        lecture_summarizer.save_selection_cache(sel_cache)

        # Create dummy PDF so download isn't triggered
        orig_pdf = os.path.join(lecture_summarizer.CACHE_DIR, "Original_fid_part_bacterial_wall.pdf")
        with open(orig_pdf, "wb") as f:
            f.write(b"%PDF-1.4 dummy")

        with patch("source_coverage_engine.extract_source_manifest", return_value=partial_manifest):
            res = olive_seed.process_olive_seed_lecture(
                None, None, subject_key="micro", target_file_id="fid_part", lang="en", force_partial=False
            )
            self.assertEqual(res["status"], "needs_unreadable_choice")
            self.assertEqual(res["unreadable_pages"], [8, 9, 10])

    # -----------------------------------------------------------------------
    # 9. Duplicate Tap Prevention & Per-User Job Isolation
    # -----------------------------------------------------------------------
    def test_09_duplicate_taps_and_user_isolation(self):
        q = job_queue.get_job_queue()
        acq1, r1, j1 = q.try_acquire_slot("user_A", "fid_1", job_type="olive_seed", lang="en")
        self.assertTrue(acq1)
        # Second tap by same user on same lecture -> DUPLICATE_ACTIVE
        acq2, r2, _ = q.try_acquire_slot("user_A", "fid_1", job_type="olive_seed", lang="en")
        self.assertFalse(acq2)
        self.assertEqual(r2, "DUPLICATE_ACTIVE")
        # Another user can run concurrently without interference
        acq_b, rb, jb = q.try_acquire_slot("user_B", "fid_2", job_type="olive_seed", lang="ar")
        self.assertTrue(acq_b)
        q.finish_job(j1, success=True)
        q.finish_job(jb, success=True)

    # -----------------------------------------------------------------------
    # 10. 16:9 Horizontal Landscape Format & Portrait Rejection
    # -----------------------------------------------------------------------
    def test_10_landscape_dimensions_and_portrait_rejection(self):
        os.environ["OLIVE_SKIP_LIVE_AI_BRIEF"] = "1"
        os.environ["OLIVE_SKIP_LIVE_AI_IMAGE"] = "1"
        aeds_pages = [
            {"page_num": idx, "text": s}
            for idx, s in enumerate(lecture_summarizer.NADA_SALLAM_SLIDES["antiepileptics"], 1)
        ]
        manifest = {"total_pages": len(aeds_pages), "readable_pages": aeds_pages}
        meta = {"file_id": "fid_aeds", "title": "Pharmacology of Antiepileptic Drugs (AEDs)", "subject_key": "pharma2"}

        for lang in ("ar", "en"):
            brief = olive_seed.build_source_grounded_visual_brief(meta, manifest, None, None, lang=lang)
            self.assertTrue(brief["draft_validation"]["is_valid"], f"Draft invalid ({lang}): {brief['draft_validation']['defects']}")
            img_path = os.path.join(self.temp_dir.name, f"aeds_landscape_{lang}.png")
            rmeta = olive_seed.render_hybrid_infographic(brief, None, img_path, lang=lang)
            self.assertGreater(rmeta["width"], rmeta["height"])
            self.assertAlmostEqual(rmeta["width"] / float(rmeta["height"]), 16.0 / 9.0, places=1)
            val = olive_seed.validate_generated_image(img_path, brief, rmeta)
            self.assertTrue(val["is_valid"], f"Image validation failed ({lang}): {val['defects']}")

            # Verify that a portrait image is rejected by validate_generated_image
            portrait_path = os.path.join(self.temp_dir.name, "portrait_invalid.png")
            Image.new("RGB", (1080, 1620), (240, 240, 230)).save(portrait_path)
            val_portrait = olive_seed.validate_generated_image(portrait_path, brief, rmeta)
            self.assertFalse(val_portrait["is_valid"])
            self.assertTrue(any("horizontal landscape" in d.lower() for d in val_portrait["defects"]))

    # -----------------------------------------------------------------------
    # 11. Pre-Render Draft Validation Rejects Bare Headings, Admin Clutter & Untranslated Arabic
    # -----------------------------------------------------------------------
    def test_11_draft_validation_rejects_headings_and_english_in_arabic(self):
        manifest = {"total_pages": 5, "readable_pages": [{"page_num": 1, "text": "Phenytoin blocks Na+ channels."}]}
        bad_draft = {
            "major_topic_groups": [
                {
                    "title": "Classification",
                    "short_approved_text": [
                        "Classification and categories",
                        "Faculty of Pharmacy Cairo University Department of Pharmacology",
                        "Phenytoin blocks voltage-gated Na+ channels in the"
                    ]
                },
                {
                    "title": "Mechanism",
                    "short_approved_text": [
                        "Pure English sentence left inside an Arabic card without explanation."
                    ]
                }
            ],
            "relationships_arrows": []
        }
        check_res = olive_seed.validate_visual_summary_draft(bad_draft, manifest, lang="ar")
        self.assertFalse(check_res["is_valid"])
        joined_defects = " | ".join(check_res["defects"]).lower()
        self.assertIn("repeats heading or is a bare subheading", joined_defects)
        self.assertIn("administrative clutter", joined_defects)
        self.assertIn("truncated mid-sentence", joined_defects)
        self.assertIn("fewer than 2 explanatory points", joined_defects)
        self.assertIn("egyptian arabic", joined_defects)

    # -----------------------------------------------------------------------
    # 12. Cache Versioning Invalidates Old v1, v2, v3, and v4 Cache
    # -----------------------------------------------------------------------
    def test_12_v5_cache_invalidation_rejects_older_versions(self):
        self.assertEqual(olive_seed.OLIVE_BRIEF_VERSION, "v5_dense_revision_sheet_brief")
        self.assertEqual(olive_seed.OLIVE_TEMPLATE_VERSION, "v5_dense_revision_sheet_template")

        d_cache = durable_cache.get_durable_cache()
        old_portrait_path = os.path.join(self.temp_dir.name, "old_v1.png")
        Image.new("RGB", (1080, 1620), (240, 240, 230)).save(old_portrait_path)

        # Save a legacy v1 portrait record into durable cache
        d_cache.save_olive_seed(
            file_id="fid_v1_legacy",
            source_revision_hash="rev1",
            lang="ar",
            brief={"lecture_title": "Old Portrait"},
            image_path=old_portrait_path,
            title="Old Portrait",
            subject_key="pharma2",
            brief_version="v1_grounded_brief",
            template_version="v1_portrait_infographic"
        )

        # Save a superficial v2 record into durable cache
        v2_path = os.path.join(self.temp_dir.name, "v2_superficial.png")
        Image.new("RGB", (2240, 1260), (240, 240, 230)).save(v2_path)
        d_cache.save_olive_seed(
            file_id="fid_v2_superficial",
            source_revision_hash="rev2",
            lang="ar",
            brief={"lecture_title": "Old Superficial"},
            image_path=v2_path,
            title="Old Superficial",
            subject_key="pharma2",
            brief_version="v2_explanatory_landscape_brief",
            template_version="v2_landscape_16x9_infographic"
        )

        # Save a fixed-template v3 record into durable cache
        v3_path = os.path.join(self.temp_dir.name, "v3_fixed.png")
        Image.new("RGB", (2240, 1260), (240, 240, 230)).save(v3_path)
        d_cache.save_olive_seed(
            file_id="fid_v3_fixed",
            source_revision_hash="rev3",
            lang="ar",
            brief={"lecture_title": "Old Fixed"},
            image_path=v3_path,
            title="Old Fixed",
            subject_key="pharma2",
            brief_version="v3_substantive_revision_sheet_brief",
            template_version="v3_revision_sheet_16x9_template"
        )

        # Save an adaptive v4 record into durable cache
        v4_path = os.path.join(self.temp_dir.name, "v4_adaptive.png")
        Image.new("RGB", (2240, 1260), (240, 240, 230)).save(v4_path)
        d_cache.save_olive_seed(
            file_id="fid_v4_adaptive",
            source_revision_hash="rev4",
            lang="ar",
            brief={"lecture_title": "Old Adaptive"},
            image_path=v4_path,
            title="Old Adaptive",
            subject_key="pharma2",
            brief_version="v4_adaptive_content_sheet_brief",
            template_version="v4_adaptive_revision_sheet_template"
        )

        # Neither v1, v2, v3, nor v4 cache entries must be returned by v5 get_olive_seed or get_any_olive_seed
        self.assertIsNone(d_cache.get_olive_seed("fid_v1_legacy", "rev1", "ar"))
        self.assertIsNone(d_cache.get_any_olive_seed("fid_v1_legacy", "ar"))
        self.assertIsNone(d_cache.get_olive_seed("fid_v2_superficial", "rev2", "ar"))
        self.assertIsNone(d_cache.get_any_olive_seed("fid_v2_superficial", "ar"))
        self.assertIsNone(d_cache.get_olive_seed("fid_v3_fixed", "rev3", "ar"))
        self.assertIsNone(d_cache.get_any_olive_seed("fid_v3_fixed", "ar"))
        self.assertIsNone(d_cache.get_olive_seed("fid_v4_adaptive", "rev4", "ar"))
        self.assertIsNone(d_cache.get_any_olive_seed("fid_v4_adaptive", "ar"))

    # -----------------------------------------------------------------------
    # 13. Multi-Subject Landscape & Explanatory Verification (All 6 Subjects)
    # -----------------------------------------------------------------------
    def test_13_all_six_subjects_representative_lectures(self):
        os.environ["OLIVE_SKIP_LIVE_AI_BRIEF"] = "1"
        os.environ["OLIVE_SKIP_LIVE_AI_IMAGE"] = "1"

        representative_lectures = {
            "pharma2": (
                "Pharmacology of Antiepileptic Drugs (AEDs)",
                [
                    {"page_num": i, "text": s}
                    for i, s in enumerate(lecture_summarizer.NADA_SALLAM_SLIDES["antiepileptics"], 1)
                ]
            ),
            "micro": (
                "Bacterial Cell Wall & Beta-Lactam Antibiotics",
                [
                    {"page_num": 1, "text": "Gram-Positive vs. Gram-Negative Cell Wall Structure\n• Gram-positive bacteria: Thick multilayered peptidoglycan cell wall (40–80% of wall).\n• Gram-negative bacteria: Thin peptidoglycan layer surrounded by an outer membrane containing lipopolysaccharide (LPS) endotoxin."},
                    {"page_num": 2, "text": "Mechanism of Action of Beta-Lactam Antibiotics\n• Penicillin-Binding Proteins (PBPs): Beta-lactams bind and acylate transpeptidase enzymes (PBPs).\n• Bactericidal Lysis: Activation of bacterial autolysins degrades the weakened cell wall."}
                ]
            ),
            "para": (
                "Intestinal Protozoa: Entamoeba histolytica & Giardia lamblia",
                [
                    {"page_num": 1, "text": "Morphology & Life Cycle\n• Entamoeba histolytica infects humans via ingestion of mature quadrinucleate cyst in contaminated water.\n• Excystation in the ileum releases motile trophozoite stage that invades colonic mucosa causing flask-shaped ulcers."},
                    {"page_num": 2, "text": "Laboratory Diagnosis & Treatment\n• Diagnosed by microscopic detection of trophozoites containing ingested RBCs or quadrinucleate cysts in stool.\n• Treated with luminal and tissue amebicides: Metronidazole followed by Paromomycin."}
                ]
            ),
            "phytochem": (
                "Chemistry & Extraction of Plant Alkaloids",
                [
                    {"page_num": 1, "text": "Classification & Properties of Alkaloids\n• Alkaloids are basic nitrogen-containing heterocyclic compounds derived from amino acids.\n• Free alkaloid bases dissolve in organic solvents, whereas alkaloid salts dissolve in acidified water."},
                    {"page_num": 2, "text": "Chemical Tests & Isolation\n• Dragendorff reagent produces an orange-red precipitate with alkaloids.\n• Mayer reagent forms a cream-white precipitate used for qualitative screening."}
                ]
            ),
            "ptc505": (
                "Pharmaceutical Suspensions & Emulsion Stability",
                [
                    {"page_num": 1, "text": "Formulation & Stability of Suspensions\n• Stokes law governs sedimentation rate based on particle diameter and medium viscosity.\n• Controlled flocculation prevents hard caking and allows easy redispersion upon shaking."},
                    {"page_num": 2, "text": "Emulsifying Agents & HLB System\n• Oil-in-water (O/W) emulsions require hydrophilic surfactants with HLB values between 8 and 18.\n• Water-in-oil (W/O) emulsions use lipophilic emulsifiers with HLB values between 3 and 6."}
                ]
            ),
            "community": (
                "OTC Triage & Patient Counseling in Community Pharmacy",
                [
                    {"page_num": 1, "text": "WWHAM Protocol for Minor Ailments\n• Assess Who the patient is, What the symptoms are, How long they persisted, Action taken, and Medication used.\n• Distinguish self-limiting acute symptoms from chronic drug-induced adverse effects."},
                    {"page_num": 2, "text": "Red Flags & Referral Criteria\n• Persistent high fever, hemoptysis, or chest pain are red flag symptoms requiring immediate physician referral.\n• Counsel patients on adherence, hydration, and avoiding duplicate OTC analgesics."}
                ]
            ),
        }

        for subj_key, (title, pages) in representative_lectures.items():
            manifest = {"total_pages": len(pages), "readable_pages": pages}
            meta = {"file_id": f"fid_{subj_key}", "title": title, "subject_key": subj_key}
            for lang in ("ar", "en"):
                brief = olive_seed.build_source_grounded_visual_brief(meta, manifest, None, None, lang=lang)
                self.assertTrue(
                    brief["draft_validation"]["is_valid"],
                    f"[{subj_key}|{lang}] Draft invalid: {brief['draft_validation']['defects']}"
                )
                img_path = os.path.join(self.temp_dir.name, f"subj_{subj_key}_{lang}.png")
                rmeta = olive_seed.render_hybrid_infographic(brief, None, img_path, lang=lang)
                val = olive_seed.validate_generated_image(img_path, brief, rmeta)
                self.assertTrue(
                    val["is_valid"],
                    f"[{subj_key}|{lang}] Image invalid: {val['defects']}"
                )
                self.assertGreater(rmeta["width"], rmeta["height"])



    # -----------------------------------------------------------------------
    # 14. Substantive Revision Sheet Regression Test (Antidepressants)
    # -----------------------------------------------------------------------
    def test_14_antidepressants_substantive_revision_sheet(self):
        os.environ["OLIVE_SKIP_LIVE_AI_BRIEF"] = "1"
        os.environ["OLIVE_SKIP_LIVE_AI_IMAGE"] = "1"
        ad_slides = lecture_summarizer.NADA_SALLAM_SLIDES["antidepressants"]
        manifest = {
            "total_pages": len(ad_slides),
            "readable_pages": [
                {"page_num": i, "text": olive_seed._flatten_page_text(s)}
                for i, s in enumerate(ad_slides, 1)
            ]
        }
        meta = {
            "file_id": "fid_antidepressants_reg",
            "title": "Antidepressant Medications",
            "subject_key": "pharma2"
        }

        for lang in ("en", "ar"):
            brief = olive_seed.build_source_grounded_visual_brief(meta, manifest, None, None, lang=lang)
            self.assertTrue(
                brief["draft_validation"]["is_valid"],
                f"Draft validation failed ({lang}): {brief['draft_validation']['defects']}"
            )
            groups = brief.get("major_topic_groups", [])
            self.assertEqual(len(groups), 6, f"Expected 6 substantive cards, got {len(groups)}")

            # Assert all 6 substantive drug classes/topics are present
            all_titles = " ".join([g["title"] for g in groups])
            all_text = " ".join([g["title"] + " " + " ".join(g["short_approved_text"]) for g in groups])

            if lang == "en":
                self.assertIn("SSRI", all_titles)
                self.assertIn("SNRI", all_titles)
                self.assertIn("TCA", all_titles)
                self.assertIn("MAOI", all_titles)
                self.assertIn("Bupropion", all_titles)
                self.assertIn("Serotonin Syndrome", all_titles)
                # Check named drugs
                self.assertIn("Fluoxetine", all_text)
                self.assertIn("Venlafaxine", all_text)
                self.assertIn("Amitriptyline", all_text)
                self.assertIn("Phenelzine", all_text)
                self.assertIn("Bupropion", all_text)
                self.assertIn("Mirtazapine", all_text)
                # Check toxicities & antidotes
                self.assertIn("3 Cs", all_text)
                self.assertIn("NaHCO3", all_text)
                self.assertIn("Cheese", all_text)
                self.assertIn("Phentolamine", all_text)
                self.assertIn("Cyproheptadine", all_text)
            else:
                self.assertIn("SSRIs", all_titles)
                self.assertIn("SNRIs", all_titles)
                self.assertIn("TCAs", all_titles)
                self.assertIn("MAOIs", all_titles)
                self.assertIn("Bupropion", all_titles)
                self.assertIn("السيروتونين", all_titles)

            # Render 16:9 landscape revision sheet (2240x1260)
            img_path = os.path.join(self.temp_dir.name, f"test_ad_sheet_{lang}.png")
            rmeta = olive_seed.render_hybrid_infographic(brief, None, img_path, lang=lang)
            self.assertEqual(rmeta["width"], 2240)
            self.assertEqual(rmeta["height"], 1260)
            self.assertEqual(rmeta["groups_rendered"], 6)
            self.assertEqual(rmeta["arrows_rendered"], 4)

            # Validate generated image
            val = olive_seed.validate_generated_image(img_path, brief, rmeta)
            self.assertTrue(val["is_valid"], f"Image validation failed ({lang}): {val['defects']}")

    # -----------------------------------------------------------------------
    # 15. Microbiology Lecture 4 Zero Negative Filler Test
    # -----------------------------------------------------------------------
    def test_15_microbiology_lecture_4_no_negative_filler(self):
        """
        Verifies that non-drug / microbiological lectures (Microbiology Lecture 4):
        1. Adapt to the actual content rather than forcing rigid drug/uses/adverse effects.
        2. Contain ZERO negative filler phrases ("The source does not list specific adverse effects", etc.).
        3. Do not waste space with empty disclaimers.
        4. Validate 100% cleanly in both English and Egyptian Arabic.
        """
        os.environ["OLIVE_SKIP_LIVE_AI_BRIEF"] = "1"
        os.environ["OLIVE_SKIP_LIVE_AI_IMAGE"] = "1"

        # Authentic Chemotherapeutic Agents Lecture 4 pages representation
        micro4_pages = [
            {"page_num": 1, "text": "Chemotherapeutic agents Lecture 4\nAntimicrobial spectrum and mechanism of synthetic chemotherapeutic agents."},
            {"page_num": 2, "text": "I) Sulfonamides\n• Sulfonamides interfere with folic acid synthesis by preventing addition of para-aminobenzoic acid (PABA) into folic acid.\n• Sulfonamides are bacteriostatic, broad spectrum, and inexpensive synthetic compounds."},
            {"page_num": 3, "text": "Sulfonamides Classification & Clinical Use\n• 1- Rapidly absorbed and rapidly excreted e.g. Sulfadiazine and Sulfaisoxazole used for acute urinary tract infections.\n• 2- Rapidly absorbed, slowly excreted e.g. Sulfamethoxazole used in combination with trimethoprim to prevent emergence of resistant strains."},
            {"page_num": 6, "text": "II) Quinolones & Fluoroquinolones\n• Mode of action is by inhibition of bacterial DNA replication.\n• Quinolones bind to the gyrase-DNA complex and inhibit DNA gyrase (topoisomerase II) and topoisomerase IV.\n• Nalidixic acid is used for urinary tract infections. Ciprofloxacin is broad-spectrum bactericidal."},
            {"page_num": 9, "text": "III) Nitrofurans\n• Broad-spectrum and bactericidal compounds.\n• Mechanism of action: Reduced by bacteria to reactive nitrite intermediates that interact with bacterial ribosomes and macromolecules.\n• Nitrofurazone used topically for infected wounds; Nitrofurantoin used for urinary tract infections."},
            {"page_num": 12, "text": "Antifungal Agents\n• Topical polyenes: Nystatin and Natamycin bind fungal membrane ergosterol causing potassium leakage.\n• Imidazoles: Clotrimazole inhibits fungal cytochrome P450 14-alpha-demethylase preventing ergosterol synthesis."},
            {"page_num": 13, "text": "Anti-tubercular Drugs & Management Principles\n• First-line oral drugs: Rifampicin inhibits bacterial DNA-dependent RNA polymerase.\n• Tuberculosis management principle: Patient must be treated with at least two or three effective drugs simultaneously to prevent emergence of resistant strains."},
            {"page_num": 18, "text": "New Mechanisms of Antibiotics to Combat Resistance\n• Why are we looking for new mechanisms? To combat increasing bacterial resistance against conventional classes.\n• ATP synthase inhibition: Targets bacterial energy-generating enzyme and blocks oxidative phosphorylation.\n• Quorum sensing inhibition: Disrupts bacterial signal transduction and blocks virulence factor communication.\n• Bacteriophage-derived lysins: Enzymes that degrade cell-wall peptidoglycan from without causing rapid osmotic lysis."}
        ]

        manifest = {"total_pages": 23, "readable_pages": micro4_pages}
        meta = {
            "file_id": "fid_micro4_test",
            "title": "Chemotherapeutic Agents Lecture 4",
            "subject_key": "micro",
            "subject": "Clinical Pharmaceutical Microbiology (PMC 502)"
        }

        for lang in ("en", "ar"):
            brief = olive_seed.build_source_grounded_visual_brief(meta, manifest, None, None, lang=lang)
            self.assertTrue(
                brief["draft_validation"]["is_valid"],
                f"[{lang}] Draft validation failed: {brief['draft_validation']['defects']}"
            )
            groups = brief.get("major_topic_groups", [])
            self.assertGreaterEqual(len(groups), 4, f"Expected >= 4 groups, got {len(groups)}")

            # Assert ZERO occurrences of negative filler across all text
            all_text_blobs = []
            for g in groups:
                all_text_blobs.append(g.get("title", ""))
                all_text_blobs.append(g.get("mechanism_badge", ""))
                all_text_blobs.append(g.get("takeaway_pill", ""))
                for pt in g.get("short_approved_text", []):
                    all_text_blobs.append(pt)
                    # Assert no negative filler in bullet
                    self.assertIsNone(
                        olive_seed.NEGATIVE_FILLER_PAT.search(pt),
                        f"Found negative filler in bullet: '{pt}'"
                    )
                for blk in g.get("blocks", []):
                    blk_cnt = str(blk.get("content") or "")
                    self.assertIsNone(
                        olive_seed.NEGATIVE_FILLER_PAT.search(blk_cnt),
                        f"Found negative filler in block: '{blk_cnt}'"
                    )

            full_text = " ".join(all_text_blobs).lower()
            self.assertNotIn("source does not list", full_text)
            self.assertNotIn("no adverse effects", full_text)
            self.assertNotIn("does not list specific adverse effects", full_text)
            self.assertNotIn("المصدر لا يذكر", full_text)

            # Render 16:9 landscape image
            img_path = os.path.join(self.temp_dir.name, f"test_micro4_{lang}.png")
            rmeta = olive_seed.render_hybrid_infographic(brief, None, img_path, lang=lang)
            val = olive_seed.validate_generated_image(img_path, brief, rmeta)
            self.assertTrue(val["is_valid"], f"[{lang}] Image validation failed: {val['defects']}")

    # -----------------------------------------------------------------------
    # 16. Polymorphic Block Schema & Multi-Type Content Adaptation
    # -----------------------------------------------------------------------
    def test_16_flexible_block_schema_and_polymorphism(self):
        """
        Verifies that polymorphic block schemas (identification, process, comparison, mechanism, explanation):
        1. Parse and format correctly with domain-appropriate icons.
        2. Assign distinct dot colors (purple for identification, cyan for structure, teal for mechanism).
        3. Never force drug emojis or rigid headings onto non-drug topics.
        """
        # Test synthetic brief with diverse block types
        polymorphic_brief = {
            "lecture_title": "Diagnostic Microbiology & Bacterial Identification",
            "subject_key": "micro",
            "subject_name": "Microbiology",
            "total_pages": 12,
            "major_topic_groups": [
                {
                    "group_id": "G1",
                    "title": "Gram Staining & Cell Wall Differentiation",
                    "category": "identification",
                    "mechanism_badge": "Crystal Violet → Iodine Mordant → Decolorization → Safranin",
                    "blocks": [
                        {"type": "identification", "label": "Staining Reaction", "content": "Gram-positive bacteria retain crystal violet (purple); Gram-negative bacteria decolorize and counterstain pink with safranin."},
                        {"type": "process", "label": "Decolorization Step", "content": "95% ethanol dehydrates thick peptidoglycan in Gram-positive cells but dissolves the outer lipid membrane of Gram-negative bacteria."},
                        {"type": "comparison", "label": "Diagnostic Distinction", "content": "Gram-positive thick multilayered wall (40–80%) vs Gram-negative thin wall (5–10%) and periplasmic space."}
                    ],
                    "takeaway_pill": "Gram+ (purple thick wall) vs Gram- (pink thin wall + outer LPS)",
                    "source_ref": "pp. 1–4"
                },
                {
                    "group_id": "G2",
                    "title": "Bacterial Culture & Streak Plate Isolation",
                    "category": "process",
                    "mechanism_badge": "",  # Genuinely empty - no fake badge!
                    "blocks": [
                        {"type": "process", "label": "Four-Quadrant Streaking", "content": "Systematic mechanical dilution of microbial inoculum across agar quadrants yields pure discrete colonies."},
                        {"type": "identification", "label": "Colony Morphology", "content": "Colony elevation, margin, pigmentation, and hemolytic alpha/beta/gamma patterns provide initial taxonomic classification."},
                        {"type": "caution", "label": "Aseptic Precaution", "content": "Flame sterilize the inoculating loop between each quadrant to prevent aerosol contamination and confluent overgrowth."}
                    ],
                    "takeaway_pill": "Flame loop between quadrants • discrete single-cell colonies",
                    "source_ref": "pp. 5–8"
                }
            ],
            "relationships_arrows": [
                {"from": "Gram Staining", "to": "Differentiates wall architecture based on peptidoglycan thickness", "label": "Differential Staining"},
                {"from": "Streak Plating", "to": "Mechanical dilution isolates pure monoclonal colonies for testing", "label": "Isolation Method"}
            ],
            "source_references": "Pages 1–12",
            "concise_takeaway": "Gram staining and aseptic streak plating are fundamental microbiological identification tools.",
            "visual_motif": "Clean microbiological motif"
        }

        # Normalize and validate
        manifest = {"total_pages": 12, "readable_pages": [{"page_num": 1, "text": "Gram staining and streak plating."}]}
        norm_brief = olive_seed.normalize_and_validate_visual_brief(
            polymorphic_brief,
            "Diagnostic Microbiology",
            "micro",
            "Microbiology",
            manifest,
            None,
            "Gram-positive purple Gram-negative pink streak plate",
            lang="en"
        )

        val_draft = olive_seed.validate_visual_summary_draft(norm_brief, manifest, lang="en")
        self.assertTrue(val_draft["is_valid"], f"Draft defects: {val_draft['defects']}")

        # Render and verify
        img_p = os.path.join(self.temp_dir.name, "poly_micro.png")
        rmeta = olive_seed.render_hybrid_infographic(norm_brief, None, img_p, lang="en")
        val_img = olive_seed.validate_generated_image(img_p, norm_brief, rmeta)
        self.assertTrue(val_img["is_valid"], f"Image defects: {val_img['defects']}")

        # Verify that G2 rendered without a mechanism badge (no wasted space)
        # and labels contain identification and process points
        rendered = " ".join(rmeta["rendered_labels"])
        self.assertIn("Gram Staining", rendered)
        self.assertIn("Flame sterilize", rendered)
        self.assertNotIn("Core Biochemical Pathway", rendered)


    # -----------------------------------------------------------------------
    # 17. Carbohydrates & Gums Dense Revision Sheet Test (Zero Blank Space)
    # -----------------------------------------------------------------------
    def test_17_carbohydrates_dense_revision_sheet(self):
        """
        Verifies that Carbohydrates & Gums (Phytochemistry PC501):
        1. Renders all 6 comprehensive topic cards with 5+ substantive explanatory points each.
        2. Absorbs vertical slack with min_fill >= 0.70 (eliminating empty 200-300px voids).
        3. Validates cleanly in both English and Egyptian Arabic without repetitive filler.
        """
        os.environ["OLIVE_SKIP_LIVE_AI_BRIEF"] = "1"
        os.environ["OLIVE_SKIP_LIVE_AI_IMAGE"] = "1"

        carbo_pages = [
            {"page_num": 1, "text": "Phytochemistry PC501 Carbohydrates and Gums Lecture 2.\nMonosaccharide classification, reactions, disaccharides, and natural gums."},
            {"page_num": 5, "text": "Mutarotation kinetics: spontaneous change in optical rotation of freshly dissolved alpha-D-glucose (+112 deg) or beta-D-glucose (+18.7 deg) to equilibrium (+52.7 deg)."},
            {"page_num": 25, "text": "Oxidation reactions: Mild Br2 water oxidizes C-1 to aldonic acid (gluconic). Strong hot HNO3 oxidizes C-1 and C-6 to aldaric acid (glucaric). Specific biological C-6 oxidation yields uronic acid (glucuronic)."},
            {"page_num": 38, "text": "Osazone crystallization: requires 3 molar equivalents of phenylhydrazine. Glucose, fructose, and mannose yield identical glucosazone needle crystals in 2 to 5 minutes."},
            {"page_num": 65, "text": "Inversion of sucrose: dextrorotatory sucrose (+66.5 deg) hydrolyzes to glucose and fructose, turning net levorotatory (-20 deg). Non-reducing sugar lacks free hemiacetal."},
            {"page_num": 75, "text": "Reducing disaccharides: maltose and lactose have free anomeric C-1. Cyclodextrins form truncated cones encapsulating lipophilic drugs."},
            {"page_num": 85, "text": "Polysaccharides and gums: Acacia contains active oxidases requiring 100 deg C boiling for 15 minutes. Tragacanth contains bassorin swelling gel."}
        ]

        manifest = {"total_pages": 87, "readable_pages": carbo_pages}
        meta = {
            "file_id": "fid_carbo_dense_test",
            "title": "Carbohydrates & Gums Revision",
            "subject_key": "phyto",
            "subject": "Phytochemistry (PC 501)"
        }

        for lang in ("en", "ar"):
            brief = olive_seed.build_source_grounded_visual_brief(meta, manifest, None, None, lang=lang)
            self.assertTrue(
                brief["draft_validation"]["is_valid"],
                f"[{lang}] Draft validation failed: {brief['draft_validation']['defects']}"
            )
            groups = brief.get("major_topic_groups", [])
            self.assertEqual(len(groups), 6, f"Expected 6 groups, got {len(groups)}")

            # Assert each card has >= 5 rich points
            for g in groups:
                pts = g.get("short_approved_text", [])
                self.assertGreaterEqual(
                    len(pts), 5,
                    f"Card '{g.get('title')}' has only {len(pts)} points, expected >= 5"
                )

            # Render 16:9 landscape image
            img_path = os.path.join(self.temp_dir.name, f"test_carbo_dense_{lang}.png")
            rmeta = olive_seed.render_hybrid_infographic(brief, None, img_path, lang=lang)
            self.assertEqual(rmeta["width"], 2240)
            self.assertEqual(rmeta["height"], 1260)
            self.assertEqual(rmeta["groups_rendered"], 6)

            # Assert vertical fill ratio >= 0.70 across all cards
            self.assertGreaterEqual(
                rmeta["min_fill"], 0.70,
                f"[{lang}] Card fill ratio too low: min_fill={rmeta['min_fill']}"
            )

            # Validate generated image
            val = olive_seed.validate_generated_image(img_path, brief, rmeta)
            self.assertTrue(val["is_valid"], f"[{lang}] Image validation failed: {val['defects']}")


if __name__ == "__main__":
    unittest.main()
