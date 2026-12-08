"""
run_questions_worker.py
=======================
Headless, standalone worker for generating and delivering practice questions
via GitHub Actions or standalone background jobs.

Bypasses serverless timeout limitations (runs under GitHub Actions with generous timeouts).
Delivers the generated PDF directly to the user's Telegram chat.
"""

import os
import sys
import argparse
import time
import json
import traceback

os.environ["QUESTIONS_WORKER_INLINE"] = "1"

import check
import question_job
import durable_cache
import lecture_summarizer
import pdf_generator
import source_coverage_engine
import questions_generator
import i18n


def run_worker(file_id, subj_key, chat_id, user_id=None, lang="en", target_questions=30, allow_broad=False, request_id=None):
    clock = question_job.Clock()
    trace = question_job.JobTrace(
        request_id=request_id or question_job.new_request_id(),
        user_id=user_id or chat_id,
        chat_id=chat_id,
        file_id=file_id,
        clock=clock
    )
    trace.event("worker_start", "init", subj=subj_key, lang=lang, target=target_questions, allow_broad=allow_broad)

    # 0. Handle large audio recording split & delivery jobs dispatched from Vercel
    if str(subj_key).startswith("rec_split"):
        os.environ["RECORDINGS_WORKER_INLINE"] = "1"
        force_resend = str(subj_key).startswith("rec_split_force:") or bool(allow_broad)
        existing_msg_id = int(target_questions) if isinstance(target_questions, int) and target_questions > 0 else None
        trace.event("recording_split_worker", "start", file_id=file_id, force_resend=force_resend, status_msg_id=existing_msg_id)
        try:
            ok = check.handle_recording_split_delivery(
                file_id,
                chat_id=chat_id,
                user_id=user_id or chat_id,
                force_resend=force_resend,
                existing_status_msg_id=existing_msg_id,
            )
            trace.event("recording_split_worker", "done" if ok is not False else "failed", file_id=file_id)
            return 0 if ok is not False else 1
        except Exception as e:
            trace.event("recording_split_worker", "error", error_type=type(e).__name__, error=question_job.redact(e))
            return 1

    # 0b. Handle AI audio recording transcription jobs dispatched from Vercel
    if str(subj_key).startswith("rec_tr"):
        os.environ["REC_TRANSCRIBE_INLINE"] = "1"
        os.environ["RECORDINGS_WORKER_INLINE"] = "1"
        force_regen = str(subj_key).startswith("rec_tr_force:") or bool(allow_broad)
        existing_msg_id = int(target_questions) if isinstance(target_questions, int) and target_questions > 0 else None
        trace.event("recording_transcribe_worker", "start", file_id=file_id, force_regen=force_regen, status_msg_id=existing_msg_id)
        try:
            ok = check.handle_recording_transcription(
                file_id,
                chat_id=chat_id,
                user_id=user_id or chat_id,
                force_regen=force_regen,
                existing_status_msg_id=existing_msg_id,
            )
            trace.event("recording_transcribe_worker", "done" if ok else "failed", file_id=file_id)
            return 0 if ok else 1
        except Exception as e:
            trace.event("recording_transcribe_worker", "error", error_type=type(e).__name__, error=question_job.redact(e))
            return 1

    # 1. Guard against older duplicate runs in GitHub Actions
    run_id = os.environ.get("GITHUB_RUN_ID")
    title = f"questions-{file_id}-{chat_id}"
    if run_id and question_job.find_older_duplicate_run(title, run_id):
        trace.event("worker", "skipped", reason="older_duplicate_active")
        print(f"[qworker] Older duplicate run active for {file_id} - skipping.")
        return 0

    # 2. Check durable cache first
    d_cache = durable_cache.get_durable_cache()
    cached_q = d_cache.get_questions(file_id, "recent", lang="en", target_count=target_questions)
    if not cached_q:
        # Also check without date constraint across cache entries
        with d_cache._lock:
            for k, entry in d_cache.questions.items():
                if entry.get("file_id") == file_id and entry.get("lang") == lang and entry.get("count") == target_questions:
                    pdf_p = entry.get("pdf_path")
                    if pdf_p and os.path.exists(pdf_p):
                        cached_q = entry
                        break

    if cached_q and cached_q.get("pdf_path") and os.path.exists(cached_q["pdf_path"]):
        trace.event("worker", "cache_hit", pdf=cached_q["pdf_path"])
        ok, res = question_job.deliver_questions_pdf(
            cached_q["pdf_path"], chat_id=chat_id, lang=lang,
            questions_count=cached_q.get("count", target_questions), trace=trace
        )
        return 0 if ok else 1

    # 3. Authenticate with Google
    try:
        creds = check.get_credentials()
        from googleapiclient.discovery import build
        classroom = build("classroom", "v1", credentials=creds)
        drive = build("drive", "v3", credentials=creds)
    except Exception as e:
        trace.event("worker_auth", "error", error_type=type(e).__name__, error=question_job.redact(e))
        err_msg = question_job.user_message("service_unavailable", lang=lang)
        check.send(f"⚠️ {err_msg}", chat_id=chat_id)
        return 1

    # 4. Generate questions via process_subject_lecture
    try:
        with trace.stage("worker_pipeline"):
            res = lecture_summarizer.process_subject_lecture(
                classroom, drive,
                subject_key=subj_key,
                target_file_id=file_id,
                include_questions=True,
                target_questions=target_questions,
                lang=lang,
                allow_broad=allow_broad,
                user_id=user_id or chat_id
            )

        if res.get("questions_pdf_path") and os.path.exists(res["questions_pdf_path"]):
            q_cnt = res.get("questions_count", target_questions)
            ok, delivery_res = question_job.deliver_questions_pdf(
                res["questions_pdf_path"], chat_id=chat_id, lang=lang,
                questions_count=q_cnt, trace=trace
            )
            if ok:
                trace.event("worker_complete", "ok", delivered=True, count=q_cnt)
                return 0
            else:
                trace.event("worker_complete", "delivery_failed", reason=str(delivery_res))
                err_msg = question_job.user_message("delivery_failed", lang=lang)
                ts_hex = f"{int(time.time()):x}"
                retry_markup = {
                    "inline_keyboard": [
                        [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}]
                    ]
                }
                check.send(f"⚠️ {err_msg}", reply_markup=retry_markup, chat_id=chat_id)
                return 1

        elif res.get("questions_error"):
            trace.event("worker_complete", "failed", questions_error=res["questions_error"])
            ts_hex = f"{int(time.time()):x}"
            fail_text = (
                f"⚠️ <b>Practice questions notice:</b>\n"
                f"{res['questions_error']}\n\nTap below to retry:"
                if lang == "en" else
                f"⚠️ <b>تنبيه أسئلة التدريب:</b>\n"
                f"{res['questions_error']}\n\nاضغط تحت للمحاولة مرة تانية:"
            )
            retry_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}]
                ]
            }
            check.send(fail_text, reply_markup=retry_markup, chat_id=chat_id)
            return 1
        elif res.get("limited_source"):
            w_cnt = res.get("word_count", 0)
            lim_text = question_job.user_message("source_insufficient", lang=lang, got=10, target=target_questions)
            ts_hex = f"{int(time.time()):x}"
            lim_markup = {
                "inline_keyboard": [
                    [{"text": "📝 10 questions" if lang == "en" else "📝 ١٠ أسئلة", "callback_data": f"gl:10:{subj_key.lower()}:{file_id}:{ts_hex}"}]
                ]
            }
            check.send(f"⚠️ {lim_text}", reply_markup=lim_markup, chat_id=chat_id)
            return 0
        else:
            trace.event("worker_complete", "no_pdf_returned")
            err_msg = question_job.user_message("unexpected", lang=lang)
            check.send(f"⚠️ {err_msg}", chat_id=chat_id)
            return 1

    except question_job.QuestionGenError as qge:
        trace.event("worker_exception", "QuestionGenError", category=qge.category, error=question_job.redact(qge))
        err_msg = qge.user_message(lang=lang, target=target_questions)
        ts_hex = f"{int(time.time()):x}"
        retry_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}]
            ]
        }
        check.send(f"⚠️ {err_msg}", reply_markup=retry_markup, chat_id=chat_id)
        return 1
    except Exception as e:
        trace.event("worker_exception", "unhandled", error_type=type(e).__name__, error=question_job.redact(e))
        print(f"[qworker] Error: {e}", file=sys.stderr)
        err_msg = question_job.user_message("unexpected", lang=lang)
        ts_hex = f"{int(time.time()):x}"
        retry_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}]
            ]
        }
        check.send(f"⚠️ {err_msg}", reply_markup=retry_markup, chat_id=chat_id)
        return 1


def main():
    parser = argparse.ArgumentParser(description="Headless 30-Questions Worker")
    parser.add_argument("--file_id", default=os.environ.get("QWORKER_FILE_ID", ""))
    parser.add_argument("--subj_key", default=os.environ.get("QWORKER_SUBJ_KEY", ""))
    parser.add_argument("--chat_id", default=os.environ.get("QWORKER_CHAT_ID", ""))
    parser.add_argument("--user_id", default=os.environ.get("QWORKER_USER_ID", ""))
    parser.add_argument("--lang", default=os.environ.get("QWORKER_LANG", "en"))
    parser.add_argument("--target_questions", type=int, default=int(os.environ.get("QWORKER_TARGET_QUESTIONS", "30")))
    parser.add_argument("--allow_broad", action="store_true", default=os.environ.get("QWORKER_ALLOW_BROAD") in ("1", "true", "True"))
    parser.add_argument("--request_id", default=os.environ.get("QWORKER_REQUEST_ID", ""))

    args = parser.parse_args()
    if not args.file_id or not args.chat_id:
        print("[qworker] Error: missing --file_id or --chat_id", file=sys.stderr)
        sys.exit(2)

    code = run_worker(
        file_id=args.file_id,
        subj_key=args.subj_key,
        chat_id=args.chat_id,
        user_id=args.user_id,
        lang=args.lang,
        target_questions=args.target_questions,
        allow_broad=args.allow_broad,
        request_id=args.request_id
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
