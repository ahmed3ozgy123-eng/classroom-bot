"""
questions_generator.py
======================
Generates rigorous, single-best-answer practice multiple-choice questions (MCQs)
for Cairo University Faculty of Pharmacy students.
Guarantees that the original lecture PDF is the absolute source of truth:
1. Questions are planned and generated directly from verified source pages per topic.
2. NEVER substitutes unverified hardcoded question banks or canned text.
3. Enforces strict question validation (4 independent options, no position-dependent choices, verified evidence).
4. Equal A/B/C/D balancing performed ONLY post-validation with synchronized explanations.
5. Bilingual support for English and Egyptian Arabic.
"""

import os
import re
import json
import source_coverage_engine

POSITION_DEPENDENT_PATTERN = source_coverage_engine.POSITION_DEPENDENT_PATTERN


def update_explanation_letter(explanation: str, old_letter: str, new_letter: str) -> str:
    """Updates option-letter references in explanation text."""
    return source_coverage_engine.update_explanation_letter(explanation, old_letter, new_letter)


def balance_and_shuffle_questions(questions, seed=None):
    """Rearranges options for balanced A/B/C/D keys post-validation."""
    balanced, _ = source_coverage_engine.balance_and_shuffle_final_questions(questions, seed=seed)
    return balanced


def validate_questions_data(questions, target_count=30, source_text=""):
    """Validates question payload format and count."""
    manifest = {"readable_pages": [], "unreadable_pages": []}
    coverage_map = {"topics": []}
    validated, invalid = source_coverage_engine.validate_questions_rigorously(questions, coverage_map, manifest)
    if len(validated) == target_count:
        return True, validated
    if len(validated) > 0 and not invalid:
        return True, validated
    err_reasons = "; ".join([reason for _, reason in invalid[:3]]) if invalid else "Invalid count or structure"
    return False, f"Validation failed ({len(validated)}/{target_count} valid): {err_reasons}"


def generate_practice_questions(lecture_meta, pdf_extraction, target_count=30, lang="en", manifest=None, coverage_map=None, allow_broad=False, deadline_s=None, trace=None):
    lang = "en"  # Practice questions are strictly English-only
    """
    Main generator for practice questions:
    1. Checks text sufficiency and builds/receives source manifest & coverage map.
    2. Plans question distribution systematically across topics.
    3. Handles limited source or broad revision without padding.
    4. Generates MCQs directly from original extracted source pages using bounded batches.
    5. Validates structure, single correct answer, and evidence; bounded top-up loop for shortfalls.
    6. Post-validation balanced shuffling across A, B, C, D (7-8 each).
    """
    # 1. Build or retrieve manifest
    if not manifest:
        pdf_path = lecture_meta.get("orig_pdf_path") or lecture_meta.get("pdf_path")
        fname = lecture_meta.get("source_file") or lecture_meta.get("filename") or ""
        if pdf_path and os.path.exists(pdf_path):
            manifest = source_coverage_engine.extract_source_manifest(pdf_path, filename=fname)
        else:
            manifest = {
                "total_pages": pdf_extraction.get("total_pages", len(pdf_extraction.get("readable_pages", []))),
                "extracted_pages_count": len(pdf_extraction.get("readable_pages", [])),
                "readable_pages": [
                    {"page_num": p, "slide_num": p, "text": t}
                    for p, t in pdf_extraction.get("readable_pages", [])
                ],
                "visual_pages": pdf_extraction.get("visual_pages", []),
                "unreadable_pages": pdf_extraction.get("empty_pages", []),
                "limitation_notes": [],
                "filename": fname,
                "content_hash": "",
                "is_complete": len(pdf_extraction.get("empty_pages", [])) == 0
            }

    # 2. Build or retrieve coverage map
    if not coverage_map:
        coverage_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=lecture_meta, lang=lang)

    # 3. Plan Question Coverage across Source Topics
    plan = source_coverage_engine.plan_question_coverage(coverage_map, target_count=target_count)

    # Handle limited source
    if plan.get("mode") == "limited_source":
        return {
            "limited_source": True,
            "mode": "limited_source",
            "word_count": sum(len(r["text"].split()) for r in manifest.get("readable_pages", [])),
            "page_count": manifest.get("total_pages", 1),
            "suggested_count": plan.get("suggested_count", 10),
            "error_msg": plan.get("error_msg", "Source material is too short to support 30 distinct questions without padding.")
        }

    # Handle large lecture with more topics than target_count
    if plan.get("mode") == "broad_revision" and not allow_broad:
        return {
            "needs_question_choice": True,
            "mode": "broad_revision",
            "full_topic_count": plan.get("full_topic_count", len(coverage_map.get("topics", []))),
            "untested_topics": plan.get("untested_topics", []),
            "target_count": target_count,
            "lecture_title": lecture_meta.get("title", "Lecture")
        }

    # 4. Generate source-grounded questions with deadline, salvage, and top-up
    import question_job

    deadline = deadline_s if deadline_s is not None else question_job.default_deadline_s()
    job_trace = trace or question_job.JobTrace(
        file_id=lecture_meta.get("file_id") or lecture_meta.get("id"),
        user_id=lecture_meta.get("user_id"),
        chat_id=lecture_meta.get("chat_id")
    )

    fid = lecture_meta.get("file_id") or lecture_meta.get("id") or ""
    seeded = question_job.load_partial(fid, lang) if fid else []

    try:
        q_result = question_job.generate_questions_bounded(
            coverage_map=coverage_map,
            plan=plan,
            manifest=manifest,
            course_meta=lecture_meta,
            lang=lang,
            target_count=target_count,
            deadline_s=deadline,
            trace=job_trace,
            seed_questions=seeded
        )
    except question_job.QuestionGenError as qe:
        if qe.partial and fid:
            question_job.save_partial(fid, lang, qe.partial)
        raise

    balanced_questions = q_result.questions

    if fid and q_result.status == "complete":
        question_job.clear_partial(fid, lang)
    elif fid and q_result.status == "partial":
        question_job.save_partial(fid, lang, balanced_questions)

    # 5. Generate structured coverage note card and attach to lecture_meta
    q_card = source_coverage_engine.build_questions_coverage_note_card(
        plan=plan,
        total_topics=len(coverage_map.get("topics", [])),
        questions_count=len(balanced_questions),
        is_ar=False
    )
    lecture_meta["question_coverage_note"] = q_card
    lecture_meta["question_job_result"] = q_result

    return balanced_questions
