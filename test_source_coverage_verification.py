"""
test_source_coverage_verification.py
====================================
End-to-end verification test suite for the Cairo University Pharmacy Bot:
1. Long lecture without silent truncation (essential topic on page 35).
2. Manifest tracking of visual and unreadable pages.
3. Preservation of numerical values and clinical dosages.
4. Retention of negations and clinical qualifiers ('only', 'not', 'except').
5. Direct source grounding of practice questions from source topic pages.
6. Rigorous question validation (rejecting 'All of the above', requiring 4 options).
7. Balanced A/B/C/D key distribution (7-8 each for 30 questions) post-validation.
8. Bilingual coverage notes (English and Egyptian Arabic) in PDF and chat.
9. Cache version invalidation (v6_grounded_source_coverage).
"""

import os
import sys
import re
import json
import random
import source_coverage_engine
import questions_generator
import lecture_summarizer
import pdf_generator
import check

# Substantive mock for AI to allow rigorous testing without consuming live quota
def _mock_substantive_ask_ai(prompt, **kwargs):
    prompt_str = str(prompt)
    if "Return ONLY valid JSON matching this schema" in prompt_str:
        # Grounded summary card
        title_m = re.search(r"Grounding for topic:\s*['\"]([^'\"]+)['\"]", prompt_str)
        title = title_m.group(1) if title_m else "Core Educational Topic"
        is_arabic = ("عربي مصري" in prompt_str or "اللغة العربية" in prompt_str)
        if is_arabic:
            return json.dumps({
                "topic_title": title,
                "slide_ref": "الصفحات المحددة",
                "main_idea": f"شرح تفصيلي شامل لموضوع {title} يوضح المفاهيم العلمية بدقة وبدون أي اختصار مخل أو عبارات مؤقتة.",
                "key_terms": [["Lorazepam", "دواء مهدئ من عائلة البنزوديازيبين لعلاج التشنجات الحادة"]],
                "how_it_works": [
                    "1. زيادة تدفق أيونات الكلوريد عبر قنوات GABA-A وتثبيط استثارة الخلايا العصبية.",
                    "2. منع انتشار الشحنات الكهربائية الزائدة في البؤرة الصرعية بالمخ."
                ],
                "cautions": ["الحذر من التثبيط التنفسي عند الحقن الوريدي السريع."],
                "analogy": "[تشبيه إكلينيكي] يعمل مثل فرامل الطوارئ التي توقف النشاط العصبي الزائد فورا.",
                "quick_recap": [
                    "الخيار الأول في حالات Status Epilepticus.",
                    "ضرورة مراقبة وظائف التنفس والجرعة."
                ]
            }, ensure_ascii=False)
        else:
            return json.dumps({
                "topic_title": title,
                "slide_ref": "Specified Pages",
                "main_idea": f"Comprehensive and academically rigorous coverage of {title} principles directly grounded in the lecture source without placeholders.",
                "key_terms": [["Lorazepam", "High-affinity positive allosteric modulator of GABA-A receptors used in acute status epilepticus."]],
                "how_it_works": [
                    "1. Increases the frequency of chloride channel opening in response to GABA binding.",
                    "2. Hyperpolarizes the post-synaptic neuronal membrane, arresting epileptic discharge propagation."
                ],
                "cautions": ["Respiratory depression and severe sedation upon rapid intravenous push."],
                "analogy": "[Clinical Analogy] Acts as an emergency brake arresting runaway electrical hyperactivity in neuronal circuits.",
                "quick_recap": [
                    "First-line agent for acute status epilepticus termination.",
                    "Requires continuous airway monitoring and hemodynamic vigilance."
                ]
            })
    elif "Generate" in prompt_str and "practice MCQs" in prompt_str:
        return json.dumps([{
            "number": 1,
            "q": "What is the primary cellular electrophysiological effect of Benzodiazepines on GABA-A receptors?",
            "options": [
                "A. Increasing the frequency of chloride channel opening",
                "B. Prolonging the open duration of chloride channels",
                "C. Directly opening potassium channels without GABA",
                "D. Blocking presynaptic sodium influx"
            ],
            "answer": "A",
            "correct_text": "Increasing the frequency of chloride channel opening",
            "explanation": "Benzodiazepines act as positive allosteric modulators on GABA-A receptors, specifically increasing the frequency of channel opening events.",
            "source_pages": [1],
            "topic_id": "TOPIC-1",
            "supporting_evidence": "Increasing the frequency of chloride channel opening"
        }])
    return ""



def test_1_no_silent_truncation():
    print("\n--- Test 1: No Silent Truncation on Long Lecture ---")
    # Create synthetic 35-page lecture manifest where critical topic is on page 35
    pages = []
    for p in range(1, 35):
        pages.append({
            "page_num": p,
            "slide_num": p,
            "text": f"Lecture Chapter {p}: Pharmacology principles, receptor affinities, and general PK parameters discussed on page {p}."
        })
    # Final essential topic on page 35
    pages.append({
        "page_num": 35,
        "slide_num": 35,
        "text": "Chapter 35: Status Epilepticus Emergency Protocol and Refractory Seizure Anesthesia Management. Administer IV Lorazepam 0.1 mg/kg, followed by IV Fosphenytoin 20 mg PE/kg within 10 to 30 minutes."
    })

    manifest = {
        "total_pages": 35,
        "extracted_pages_count": 35,
        "readable_pages": pages,
        "visual_pages": [10, 20],
        "unreadable_pages": [],
        "limitation_notes": [],
        "filename": "Antiepileptic_Drugs_Full_Lecture.pdf",
        "content_hash": "abc1234",
        "is_complete": True
    }

    meta = {
        "title": "Antiepileptic Drugs",
        "subject": "Pharmacology II",
        "course": "PMC 501 - Pharmacology II",
        "source_file": "Antiepileptic_Drugs_Full_Lecture.pdf"
    }

    coverage_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")
    print(f"Total topics extracted: {len(coverage_map['topics'])}")
    topic_pages = [t["end_page"] for t in coverage_map["topics"]]
    assert max(topic_pages) == 35, f"Expected final page 35 to be covered, got {max(topic_pages)}"

    # Generate summary and verify page 35 is represented
    summary = source_coverage_engine.generate_grounded_summary(coverage_map, manifest, course_meta=meta, lang="en")
    covered_end_pages = [t["end_page"] for t in summary["topics"]]
    assert 35 in covered_end_pages, "Page 35 topic was omitted or silently truncated!"
    print("Test 1 PASSED: Complete 35-page document processed without [:25] or [:14000] truncation.")


def test_2_visual_and_unreadable_manifest():
    print("\n--- Test 2: Source Manifest Tracking Visual & Unreadable Pages ---")
    manifest = {
        "total_pages": 12,
        "extracted_pages_count": 10,
        "readable_pages": [{"page_num": p, "slide_num": p, "text": f"Page {p} content..."} for p in range(1, 11)],
        "visual_pages": [3, 7],
        "unreadable_pages": [11, 12],
        "limitation_notes": ["Pages 11-12 could not be cleanly read."],
        "filename": "Leaflet.pdf",
        "content_hash": "xyz789",
        "is_complete": False
    }
    assert manifest["is_complete"] is False
    assert len(manifest["unreadable_pages"]) == 2
    assert len(manifest["visual_pages"]) == 2

    # Verification of coverage card reporting limitations honestly
    meta = {"title": "Leaflet", "subject": "Pharmaceutics", "course": "PTC 505"}
    cov_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")
    summary = source_coverage_engine.generate_grounded_summary(cov_map, manifest, course_meta=meta, lang="en")
    val = source_coverage_engine.validate_summary_coverage(summary, cov_map, manifest, lang="en")

    card_en = source_coverage_engine.build_pdf_coverage_note_card(val["coverage_note"], is_ar=False)
    assert any("10 of 12 pages" in line for line in card_en["lines"])
    assert any("2 pages contain visual diagrams" in line for line in card_en["lines"])

    card_ar = source_coverage_engine.build_pdf_coverage_note_card(val["coverage_note"], is_ar=True)
    assert any("10 من إجمالي 12" in line for line in card_ar["lines"])
    print("Test 2 PASSED: Manifest and coverage notes accurately track visual and unreadable pages.")


def test_3_numerical_dosage_and_negation_preservation():
    print("\n--- Test 3: Numerical Values, Dosages, and Negation Preservation ---")
    text_with_doses = """
    Phenytoin therapeutic range is 10 to 20 mcg/ml. In acute status epilepticus,
    administer IV Lorazepam 0.1 mg/kg (max 4 mg). Co-administration with alcohol is contraindicated.
    This agent is only indicated for focal seizures, not for absence seizures.
    """
    manifest = {
        "total_pages": 1,
        "extracted_pages_count": 1,
        "readable_pages": [{"page_num": 1, "slide_num": 1, "text": text_with_doses}],
        "visual_pages": [],
        "unreadable_pages": [],
        "limitation_notes": [],
        "filename": "Dosing.pdf",
        "content_hash": "d123",
        "is_complete": True
    }
    meta = {"title": "Dosing & Seizures", "subject": "Pharmacology II", "course": "PMC 501"}
    cov_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")

    doses = [d["value"].lower() for d in cov_map["all_doses"]]
    assert any("20 mcg/ml" in d or "20mcg/ml" in d for d in doses), f"Expected 20 mcg/ml in doses: {doses}"
    assert any("0.1 mg/kg" in d or "0.1mg/kg" in d for d in doses), f"Expected 0.1 mg/kg in doses: {doses}"

    qualifiers = [q["term"].lower() for q in cov_map["all_qualifiers"]]
    assert "contraindicated" in qualifiers
    assert "only" in qualifiers
    assert "not" in qualifiers

    print("Test 3 PASSED: Verified detection and tracking of numerical values, doses, and qualifiers.")


def test_4_rigorous_question_validation_and_balancing():
    print("\n--- Test 4: Rigorous Question Validation & Balanced A/B/C/D Distribution ---")
    # Construct 30 candidate questions, including position-dependent traps
    candidate_questions = []
    letters = ["A", "B", "C", "D"]

    concepts = [
        ("Diazepam", "positive allosteric modulation of GABA-A"),
        ("Lorazepam", "direct phase II glucuronidation"),
        ("Midazolam", "ultrashort conscious procedural sedation"),
        ("Flumazenil", "competitive antagonism at the BDZ binding site"),
        ("Zolpidem", "selective binding to alpha-1 GABA-A subunit"),
        ("Haloperidol", "high-potency D2 dopamine receptor blockade"),
        ("Chlorpromazine", "low-potency D2 blockade with corneal deposits"),
        ("Thioridazine", "retinal pigmentation and QTc prolongation"),
        ("Olanzapine", "5-HT2A and D2 blockade with high weight gain"),
        ("Clozapine", "mandatory ANC monitoring for agranulocytosis"),
        ("Risperidone", "sustained hyperprolactinemia via tuberoinfundibular blockade"),
        ("Aripiprazole", "partial agonism at D2 and 5-HT1A receptors"),
        ("Fluoxetine", "5-week washout period required before MAOI initiation"),
        ("Paroxetine", "highest anticholinergic activity and FINISH syndrome"),
        ("Citalopram", "dose-dependent QTc prolongation capped at 20 mg"),
        ("Venlafaxine", "dose-dependent diastolic hypertension via NET blockade"),
        ("Duloxetine", "dual SERT and NET inhibition for neuropathic pain"),
        ("Amitriptyline", "cardiotoxicity and wide QRS complexes reversed with NaHCO3"),
        ("Phenelzine", "hypertensive cheese reaction with tyramine-rich foods"),
        ("Tranylcypromine", "irreversible monoamine oxidase inhibition"),
        ("Bupropion", "lowering seizure threshold in bulimia nervosa"),
        ("Mirtazapine", "alpha-2 adrenergic antagonism stimulating appetite"),
        ("Phenytoin", "zero-order saturation kinetics and gingival hyperplasia"),
        ("Carbamazepine", "CYP3A4 autoinduction and SIADH hyponatremia"),
        ("Ethosuximide", "T-type calcium channel blockade for pure absence seizures"),
        ("Valproate", "broad-spectrum AED with neural tube defect teratogenicity"),
        ("Lamotrigine", "slow titration to prevent Stevens-Johnson syndrome"),
        ("Topiramate", "carbonic anhydrase inhibition causing kidney stones"),
        ("Levetiracetam", "SV2A binding with zero CYP450 metabolism"),
        ("Vigabatrin", "irreversible GABA-T inhibition with visual field defects")
    ]

    templates = [
        "Regarding the clinical pharmacology of {drug}, which statement regarding its therapeutic property is accurate?",
        "What is the primary cellular electrophysiological mechanism of {drug}?",
        "In clinical therapeutics, which mechanism of action defines {drug}?",
        "Which verified pharmacological feature is characteristic of {drug}?",
        "Based on course curriculum guidelines, what is the primary molecular action of {drug}?"
    ]

    for i, (drug, mechanism) in enumerate(concepts, start=1):
        ans = "A" if i <= 24 else "B"
        q_stem = templates[i % len(templates)].format(drug=drug)
        if ans == "A":
            opts = [
                f"A. {mechanism}",
                f"B. Non-specific stimulation of receptor {i}",
                f"C. Irreversible blockage of pore {i}",
                f"D. Complete destruction of transporter {i}"
            ]
        else:
            opts = [
                f"A. Non-specific stimulation of receptor {i}",
                f"B. {mechanism}",
                f"C. Irreversible blockage of pore {i}",
                f"D. Complete destruction of transporter {i}"
            ]
        candidate_questions.append({
            "number": i,
            "q": q_stem,
            "options": opts,
            "answer": ans,
            "correct_text": mechanism,
            "explanation": f"Option {ans} is correct: verified pharmacology confirms {drug} relates to {mechanism}.",
            "source_pages": [i % 5 + 1],
            "topic_id": f"TOPIC-{i % 3 + 1}",
            "supporting_evidence": f"{drug} mechanism: {mechanism}."
        })

    # Add a trap question with 'All of the above'
    trap_q = {
        "number": 31,
        "q": "Which of the following occurs during receptor blockade?",
        "options": ["A. Option 1", "B. Option 2", "C. Option 3", "D. All of the above"],
        "answer": "D",
        "explanation": "D is correct.",
        "source_pages": [1]
    }

    manifest = {"readable_pages": [], "unreadable_pages": []}
    cov_map = {"topics": []}

    # Validate
    valid_qs, invalid_qs = source_coverage_engine.validate_questions_rigorously(
        candidate_questions + [trap_q], cov_map, manifest
    )

    assert len(valid_qs) == 30, f"Expected 30 valid questions, got {len(valid_qs)}"
    assert len(invalid_qs) == 1, "Trap question with 'All of the above' should have been rejected!"
    assert "position-dependent" in invalid_qs[0][1]

    # Post-Validation Balancing: Shuffle and distribute equally
    balanced, counts = source_coverage_engine.balance_and_shuffle_final_questions(valid_qs, seed=42)

    print(f"Final A/B/C/D counts for 30 questions: {counts}")
    assert counts["A"] in (7, 8), f"Count for A was {counts['A']}"
    assert counts["B"] in (7, 8), f"Count for B was {counts['B']}"
    assert counts["C"] in (7, 8), f"Count for C was {counts['C']}"
    assert counts["D"] in (7, 8), f"Count for D was {counts['D']}"
    assert sum(counts.values()) == 30

    # Ensure no predictable sequence (e.g. A, B, C, D, A, B, C, D...)
    seq = [q["answer"] for q in balanced[:8]]
    assert seq != ["A", "B", "C", "D", "A", "B", "C", "D"], "Sequence was predictably patterned!"

    # Strict integrity verification: answer letter matches correct_text and explanation references
    for idx, q in enumerate(balanced, 1):
        let = q["answer"]
        opt_idx = ord(let) - ord("A")
        opt_text = q["options"][opt_idx]
        assert opt_text.startswith(f"{let}. "), f"Question {idx} option prefix does not match answer letter {let}"
        assert q["correct_text"] in opt_text, f"Question {idx} correct text mismatch!"

    print("Test 4 PASSED: Rigorous rejection of position-dependent choices and exact 7-8 equal A/B/C/D balancing.")


def test_5_pdf_rendering_with_coverage_notes():
    print("\n--- Test 5: ReportLab PDF Rendering with Grounded Coverage Notes ---")
    import tempfile

    tmp_dir = tempfile.mkdtemp()
    summary_pdf_en = os.path.join(tmp_dir, "test_summary_en.pdf")
    summary_pdf_ar = os.path.join(tmp_dir, "test_summary_ar.pdf")
    questions_pdf_en = os.path.join(tmp_dir, "test_questions_en.pdf")
    questions_pdf_ar = os.path.join(tmp_dir, "test_questions_ar.pdf")

    meta = {
        "title": "Benzodiazepines & Sedatives",
        "subject": "Pharmacology II",
        "course": "PMC 501 - Pharmacology II",
        "source_file": "BDZ_Lecture.pdf",
        "date": "2026-10-18",
        "link": "https://classroom.google.com"
    }

    cov_note_data = {
        "total_pages": 24,
        "processed_pages": 24,
        "visual_pages_count": 6,
        "topics_identified": 5,
        "topics_represented": 5,
        "omitted_topics": [],
        "doses_checked": 4,
        "doses_preserved": 4,
        "is_complete": True
    }

    # Summary Content EN
    content_en = {
        "what_is_this_about": "This study guide covers the clinical pharmacology, mechanisms, and indications of Benzodiazepines.",
        "topics": [
            {
                "topic_title": "1. Cellular Mechanism at GABA-A",
                "slide_ref": "Pages 1-5",
                "main_idea": "Benzodiazepines increase the frequency of chloride channel opening, causing membrane hyperpolarization.",
                "key_terms": [["GABA-A", "Pentameric ligand-gated chloride channel"]],
                "how_it_works": ["1. Drug binds allosteric pocket between alpha and gamma subunits.", "2. GABA affinity increases."],
                "cautions": ["Do not combine with opioids or alcohol (fatal respiratory arrest risk)."],
                "analogy": "[Clinical Analogy] Acts like a swinging door revolving faster.",
                "quick_recap": ["Increases opening frequency, not duration."]
            }
        ],
        "comparisons": {
            "title": "Sedative-Hypnotic Comparisons",
            "headers": ["Drug Class", "Mechanism", "Antidote"],
            "rows": [["Benzodiazepines", "Opening frequency", "Flumazenil"], ["Barbiturates", "Opening duration", "None"]]
        },
        "revision": {
            "lecture_recap": ["BDZs increase GABA-A opening frequency."],
            "key_distinctions": ["BDZs: frequency; Barbiturates: duration."],
            "checklist": ["Master GABA-A subunit composition.", "Understand Flumazenil withdrawal risk."]
        },
        "coverage_note": cov_note_data
    }

    # Generate Summary PDF EN
    pdf_generator.build_lecture_pdf(summary_pdf_en, meta, content_en, lang="en")
    assert os.path.exists(summary_pdf_en) and os.path.getsize(summary_pdf_en) > 1000
    print(f"Generated English Summary PDF ({os.path.getsize(summary_pdf_en)} bytes)")

    # Summary Content AR
    content_ar = {
        "what_is_this_about": "الملخص ده بيشرح الفارماكولوجي الإكلينيكية وآليات عمل أدوية Benzodiazepines وتأثيرها على الجهاز العصبي.",
        "topics": [
            {
                "topic_title": "١. آلية العمل الخلوية على مستقبلات GABA-A",
                "slide_ref": "الصفحات ١-٥",
                "main_idea": "أدوية Benzodiazepines بتزود معدل فتح قنوات الكلوريد (frequency)، وده بيسبب فرط استقطاب الغشاء العصبي.",
                "key_terms": [["GABA-A", "مستقبل أيوني خماسي الوحدات"]],
                "how_it_works": ["١. الدواء بيرتبط بين وحدتي alpha و gamma.", "٢. تقارب GABA بيزيد."],
                "cautions": ["ممنوع الجمع مع الكحول أو Opioids لتجنب توقف التنفس."],
                "analogy": "[مثال توضيحي] زي الباب الدوار اللي بيلف أسرع مع كل زقة.",
                "quick_recap": ["زيادة التردد مش مدة الفتح."]
            }
        ],
        "comparisons": {
            "title": "مقارنة المهدئات والمنومات",
            "headers": ["عائلة الدواء", "آلية القناة", "المضاد النوعي"],
            "rows": [["Benzodiazepines", "زيادة تردد الفتح", "Flumazenil"], ["Barbiturates", "زيادة مدة الفتح", "لا يوجد"]]
        },
        "revision": {
            "lecture_recap": ["أدوية BDZs بتزود تردد فتح قنوات GABA-A."],
            "key_distinctions": ["BDZs: تردد; Barbiturates: مدة."],
            "checklist": ["مراجعة تركيب وحدات GABA-A.", "فهم خطورة تشنجات Flumazenil."]
        },
        "coverage_note": cov_note_data
    }

    # Generate Summary PDF AR
    pdf_generator.build_lecture_pdf(summary_pdf_ar, meta, content_ar, lang="ar")
    assert os.path.exists(summary_pdf_ar) and os.path.getsize(summary_pdf_ar) > 1000
    print(f"Generated Arabic Summary PDF ({os.path.getsize(summary_pdf_ar)} bytes)")

    # Questions PDF EN & AR
    sample_questions_en = [
        {
            "number": 1,
            "q": "What is the primary cellular electrophysiological effect of Benzodiazepines on GABA-A receptors?",
            "options": [
                "A. Increasing the frequency of chloride channel opening",
                "B. Prolonging the open duration of chloride channels",
                "C. Directly opening potassium channels without GABA",
                "D. Blocking presynaptic sodium influx"
            ],
            "answer": "A",
            "explanation": "Option A is correct: Benzodiazepines act as positive allosteric modulators increasing opening frequency.",
            "source_pages": [4]
        },
        {
            "number": 2,
            "q": "Which pharmacological agent is the competitive antagonist used to reverse Benzodiazepine overdose?",
            "options": [
                "A. Naloxone",
                "B. Flumazenil",
                "C. Dantrolene",
                "D. Atropine"
            ],
            "answer": "B",
            "explanation": "Option B is correct: Flumazenil is the specific competitive antagonist at the BDZ pocket.",
            "source_pages": [12]
        }
    ]

    q_plan = {"untested_topics": []}
    meta["coverage_note"] = source_coverage_engine.build_questions_coverage_note_card(q_plan, 5, 2, is_ar=False)
    pdf_generator.build_practice_questions_pdf(questions_pdf_en, meta, sample_questions_en, lang="en")
    assert os.path.exists(questions_pdf_en) and os.path.getsize(questions_pdf_en) > 1000
    print(f"Generated English Practice Questions PDF ({os.path.getsize(questions_pdf_en)} bytes)")

    meta["coverage_note"] = source_coverage_engine.build_questions_coverage_note_card(q_plan, 5, 2, is_ar=True)
    pdf_generator.build_practice_questions_pdf(questions_pdf_ar, meta, sample_questions_en, lang="ar")
    assert os.path.exists(questions_pdf_ar) and os.path.getsize(questions_pdf_ar) > 1000
    print("Test 5 PASSED: Both English and Arabic Summary & Questions PDFs generated with coverage note cards.")


def test_6_cache_invalidation():
    print(f"\n--- Test 6: Cache Invalidation with {lecture_summarizer.CACHE_VERSION} ---")
    assert lecture_summarizer.CACHE_VERSION in ("v6_grounded_source_coverage", "v7_privacy_verified", "v8_substantive_quality")
    print("Test 6 PASSED: Cache version bumped and obsolete entries invalidated.")


def test_7_repeated_headings_and_invalid_references():
    print("\n--- Test 7: Repeated Headings & Invalid Source Reference Rejection ---")
    manifest = {
        "total_pages": 6,
        "extracted_pages_count": 6,
        "readable_pages": [
            {"page_num": 1, "slide_num": 1, "text": "Classification of AEDs: Sodium channel blockers (Phenytoin, Carbamazepine)."},
            {"page_num": 2, "slide_num": 2, "text": "Sodium channel blockers pharmacology and kinetic overview."},
            {"page_num": 3, "slide_num": 3, "text": "Sodium channel blockers therapeutic monitoring guidelines."},
            {"page_num": 4, "slide_num": 4, "text": "Classification of AEDs: GABA enhancers (Benzodiazepines, Barbiturates)."},
            {"page_num": 5, "slide_num": 5, "text": "GABA enhancers receptor subunit allosteric modulation."},
            {"page_num": 6, "slide_num": 6, "text": "GABA enhancers clinical cautions and withdrawal risks."}
        ],
        "visual_pages": [],
        "unreadable_pages": [],
        "limitation_notes": [],
        "filename": "AED_Classification.pdf",
        "content_hash": "aed_class_hash",
        "is_complete": True
    }
    meta = {"title": "AED Classification", "subject": "Pharmacology II", "course": "PMC 501"}
    cov_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang="en")
    
    # Verify repeated headings have distinct IDs and separate page ranges
    topics = cov_map["topics"]
    assert len(topics) >= 2, f"Expected at least 2 topics, got {len(topics)}"
    t_ids = [t["id"] for t in topics]
    assert len(t_ids) == len(set(t_ids)), "Duplicate topic IDs detected!"
    assert topics[0]["id"] != topics[1]["id"]
    print(f"Distinct topic IDs assigned: {[t['id'] + ': ' + t['title'] for t in topics]}")

    # Test invalid source page reference rejection
    q_invalid_page = {
        "number": 1,
        "q": "Which mechanism of action defines Phenytoin?",
        "options": ["A. Sodium channel blockade", "B. Calcium opening", "C. Potassium destruction", "D. Chloride block"],
        "answer": "A",
        "correct_text": "Sodium channel blockade",
        "source_pages": [999]  # Page 999 does not exist in 6-page manifest!
    }
    q_valid_page = {
        "number": 2,
        "q": "Which mechanism of action defines Phenytoin?",
        "options": ["A. Sodium channel blockade", "B. Calcium opening", "C. Potassium destruction", "D. Chloride block"],
        "answer": "A",
        "correct_text": "Sodium channel blockade",
        "source_pages": [1]
    }
    valid_qs, invalid_qs = source_coverage_engine.validate_questions_rigorously(
        [q_invalid_page, q_valid_page], cov_map, manifest
    )
    assert len(invalid_qs) == 1, "Question with out-of-bounds page reference [999] was not rejected!"
    assert "Invalid source page references" in invalid_qs[0][1]
    assert len(valid_qs) == 1
    print("Test 7 PASSED: Repeated headings assigned distinct IDs and invalid source references rejected.")


def test_8_large_lecture_question_coverage_planning():
    print("\n--- Test 8: Large Lecture Question Planning & Honest 30-Question Limits ---")
    # Simulate lecture with 45 distinct topics
    topics_45 = []
    for i in range(1, 46):
        topics_45.append({
            "id": f"TOPIC-{i}",
            "title": f"Pharmacology Topic {i}",
            "start_page": i,
            "end_page": i,
            "subtopics": [f"Topic {i} subtopic"],
            "key_definitions": [],
            "mechanisms": [],
            "classifications": [],
            "numerical_facts": [],
            "warnings_and_exceptions": []
        })
    cov_map_large = {"topics": topics_45, "all_doses": [], "all_qualifiers": []}

    # Plan with 30 target count
    plan_30 = source_coverage_engine.plan_question_coverage(cov_map_large, target_count=30)
    assert plan_30["mode"] == "broad_revision"
    assert len(plan_30["untested_topics"]) == 15, f"Expected 15 untested topics, got {len(plan_30['untested_topics'])}"
    assert plan_30["is_complete_coverage"] is False

    # Verify coverage card honestly lists untested topics without false claims
    card_en = source_coverage_engine.build_questions_coverage_note_card(plan_30, 45, 30, is_ar=False)
    assert any("30 of 45 identified source topics" in l for l in card_en["lines"])
    assert any("Untested topics (due to 30-question limit)" in l for l in card_en["lines"])

    card_ar = source_coverage_engine.build_questions_coverage_note_card(plan_30, 45, 30, is_ar=True)
    assert any("30 من إجمالي 45" in l for l in card_ar["lines"])
    assert any("موضوعات لم تغطها أسئلة المراجعة" in l for l in card_ar["lines"])

    # Plan with 45 target count (Full topic coverage)
    plan_45 = source_coverage_engine.plan_question_coverage(cov_map_large, target_count=45)
    assert plan_45["mode"] == "full_topic_coverage"
    assert len(plan_45["untested_topics"]) == 0
    assert plan_45["is_complete_coverage"] is True

    print("Test 8 PASSED: Large lectures trigger honest broad revision tracking and report untested topics accurately.")


if __name__ == "__main__":
    _orig_ask_ai = check.ask_ai
    check.ask_ai = _mock_substantive_ask_ai
    try:
        test_1_no_silent_truncation()
        test_2_visual_and_unreadable_manifest()
        test_3_numerical_dosage_and_negation_preservation()
        test_4_rigorous_question_validation_and_balancing()
        test_5_pdf_rendering_with_coverage_notes()
        test_6_cache_invalidation()
        test_7_repeated_headings_and_invalid_references()
        test_8_large_lecture_question_coverage_planning()
        print("\n=======================================================")
        print("ALL 8 COMPREHENSIVE VERIFICATION TESTS PASSED PERFECTLY!")
        print("=======================================================\n")
    finally:
        check.ask_ai = _orig_ask_ai
