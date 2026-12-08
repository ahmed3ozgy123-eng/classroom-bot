"""
question_job.py
===============
Bounded, observable generation for the "30 practice questions" feature.

Why this module exists (measured, see report): the old path made one AI request per topic with
nested retries (3 models x 3 attempts x 2 loop attempts), no overall deadline, no truncation
detection and silently shipped fewer than 30 questions. Under Vercel's 60 s function limit the
job was killed mid-flight, leaving a loading message forever.

Guarantees:
- Overall job deadline; every AI call has a hard wall-clock budget.
- Bounded retries only for transient errors; credentials/billing/quota/model errors stop at once.
- Truncated/malformed output is salvaged; only the MISSING questions are re-requested.
- Completed batches are never regenerated; top-up rounds ask only for the shortfall.
- Never pads to reach 30. Returns an honest partial result instead.
- Structured, redacted logs per request (no keys, tokens, prompts or source text).
"""

import os
import re
import json
import time
import uuid
import hashlib
import tempfile
import threading
import urllib.request
import urllib.error
import contextlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import source_coverage_engine as sce

QUESTIONS_JOB_VERSION = "v6_bounded_questions_job"

# ---- tunables (all overridable via env for ops) ---------------------------------------------
CALL_TIMEOUT_S = float(os.environ.get("QJOB_CALL_TIMEOUT_S", "25"))
MIN_CALL_BUDGET_S = float(os.environ.get("QJOB_MIN_CALL_BUDGET_S", "6"))
MAX_ATTEMPTS_PER_BATCH = 2
MAX_TOPUP_ROUNDS = 2
BATCH_MAX_QUESTIONS = 5
MAX_WORKERS = 3
WORKER_DEADLINE_S = float(os.environ.get("QUESTION_JOB_DEADLINE_S", "420"))
INLINE_SERVERLESS_DEADLINE_S = 50.0
DISPATCH_LOCK_TTL_S = 60.0
PARTIAL_TTL_S = 6 * 3600

FATAL_KINDS = {"invalid_credentials", "billing_restriction", "daily_quota_exhausted", "model_unavailable"}
TRANSIENT_KINDS = {"rate_limit_temp", "provider_outage", "request_malformed", "unknown", "empty_output", "malformed_output"}

_RE_BOT_TOKEN = re.compile(r"\b\d{6,12}:[A-Za-z0-9_\-]{25,}\b")
_RE_SECRETS = re.compile(r"(gsk_[A-Za-z0-9_\-]{10,}|AIza[0-9A-Za-z_\-]{20,}|Bearer\s+[A-Za-z0-9_\-\.]{10,}|ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,})")


def redact(text, limit=160):
    t = str(text or "")
    t = _RE_BOT_TOKEN.sub("[REDACTED_TOKEN]", t)
    t = _RE_SECRETS.sub("[REDACTED]", t)
    t = re.sub(r"\s+", " ", t)
    return t[:limit]


def short_hash(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:8]


def new_request_id():
    return uuid.uuid4().hex[:10]


# ---- clock abstraction (real by default, fake in tests) --------------------------------------
class Clock:
    def now(self):
        return time.monotonic()

    def sleep(self, s):
        if s > 0:
            time.sleep(s)


# ---- errors ----------------------------------------------------------------------------------
class QuestionGenError(RuntimeError):
    """Terminal, user-explainable failure of the question stage."""

    def __init__(self, category, detail="", partial=None):
        super().__init__(f"{category}: {detail}" if detail else category)
        self.category = category
        self.detail = detail
        self.partial = partial or []

    def user_message(self, lang="en", got=0, target=30):
        return user_message(self.category, lang=lang, got=got, target=target)


_MESSAGES = {
    "rate_limited": (
        "The AI service is busy right now (rate limit). Please try again in a few minutes.",
        "خدمة الذكاء الاصطناعي مشغولة دلوقتي (حد الاستخدام). جرّب تاني بعد كام دقيقة.",
    ),
    "timeout": (
        "The AI service did not respond in time. Please try again.",
        "خدمة الذكاء الاصطناعي ماردّتش في الوقت المناسب. جرّب تاني.",
    ),
    "provider_outage": (
        "The AI service is temporarily unreachable. Please try again shortly.",
        "خدمة الذكاء الاصطناعي مش متاحة مؤقتًا. جرّب تاني بعد شوية.",
    ),
    "service_unavailable": (
        "The question generator is temporarily unavailable. Please try again later.",
        "مولّد الأسئلة مش متاح مؤقتًا. جرّب تاني بعدين.",
    ),
    "empty_output": (
        "The AI returned an empty response. Please try again.",
        "الذكاء الاصطناعي رجّع رد فاضي. جرّب تاني.",
    ),
    "malformed_output": (
        "The AI returned an unusable response. Please try again.",
        "الذكاء الاصطناعي رجّع رد مش مفهوم. جرّب تاني.",
    ),
    "validation_failed": (
        "The generated questions did not pass the quality checks. Please try again.",
        "الأسئلة اللي اتولّدت ماعدّتش فحص الجودة. جرّب تاني.",
    ),
    "deadline": (
        "Preparing the questions took too long and was stopped. Please try again.",
        "تجهيز الأسئلة أخد وقت طويل واتوقف. جرّب تاني.",
    ),
    "source_insufficient": (
        "Only {got} distinct, source-verified questions could be prepared from this lecture (target {target}).",
        "اتجهّز {got} سؤال مختلف وموثّق من المحاضرة بس (المطلوب {target}).",
    ),
    "delivery_failed": (
        "Your questions were prepared but could not be delivered. Tap Retry (no new AI request is needed).",
        "الأسئلة اتجهّزت بس ماقدرناش نبعتها. اضغط إعادة المحاولة (من غير طلب AI جديد).",
    ),
    "unexpected": (
        "Something went wrong while preparing the questions. Please try again.",
        "حصلت مشكلة أثناء تجهيز الأسئلة. جرّب تاني.",
    ),
}

_KIND_TO_CATEGORY = {
    "rate_limit_temp": "rate_limited",
    "provider_outage": "provider_outage",
    "invalid_credentials": "service_unavailable",
    "billing_restriction": "service_unavailable",
    "daily_quota_exhausted": "service_unavailable",
    "model_unavailable": "service_unavailable",
    "request_malformed": "malformed_output",
    "unknown": "provider_outage",
}


def user_message(category, lang="en", got=0, target=30):
    en, ar = _MESSAGES.get(category, _MESSAGES["unexpected"])
    txt = ar if str(lang).lower() == "ar" else en
    return txt.format(got=got, target=target) if "{" in txt else txt


# ---- observability ---------------------------------------------------------------------------
class JobTrace:
    """Structured, redacted, per-request trace. Prints one JSON line per event ('[qjob] {...}')."""

    def __init__(self, request_id=None, user_id=None, chat_id=None, file_id=None, sink=print, clock=None):
        self.request_id = request_id or new_request_id()
        self.clock = clock or Clock()
        self.t0 = self.clock.now()
        self.sink = sink
        self.base = {"rid": self.request_id, "v": QUESTIONS_JOB_VERSION}
        if user_id is not None:
            self.base["uid"] = short_hash(user_id)
        if chat_id is not None:
            self.base["cid"] = short_hash(chat_id)
        if file_id is not None:
            self.base["fid"] = short_hash(file_id)
        self.events = []
        self._lock = threading.Lock()

    def event(self, stage, status, **fields):
        rec = dict(self.base)
        rec["t"] = round(self.clock.now() - self.t0, 2)
        rec["stage"] = stage
        rec["status"] = status
        for k, v in fields.items():
            if isinstance(v, (int, float, bool)) or v is None:
                rec[k] = v
            elif isinstance(v, (list, tuple, dict)):
                rec[k] = redact(json.dumps(v, default=str), 240)
            else:
                rec[k] = redact(v)
        with self._lock:
            self.events.append(rec)
        try:
            self.sink("[qjob] " + json.dumps(rec, ensure_ascii=False))
        except Exception:
            pass
        return rec

    @contextlib.contextmanager
    def stage(self, name, **fields):
        start = self.clock.now()
        self.event(name, "start", **fields)
        try:
            yield
        except BaseException as e:  # never swallow: log then re-raise
            self.event(name, "error", dur_s=round(self.clock.now() - start, 2),
                       error_type=type(e).__name__, error=redact(e))
            raise
        else:
            self.event(name, "done", dur_s=round(self.clock.now() - start, 2))


# ---- result container ------------------------------------------------------------------------
class QuestionResult:
    def __init__(self, questions, target, status, category=None, calls=0, retries=0, elapsed=0.0,
                 invalid_reasons=None, failures=None):
        self.questions = questions
        self.target = target
        self.status = status            # "complete" | "partial"
        self.category = category        # why not complete (None when complete)
        self.calls = calls
        self.retries = retries
        self.elapsed = elapsed
        self.invalid_reasons = invalid_reasons or {}
        self.failures = failures or {}

    @property
    def count(self):
        return len(self.questions)


# ---- helpers ---------------------------------------------------------------------------------
def tokens_for(quota):
    """Output-token allowance for a batch: enough for `quota` questions + explanations, bounded."""
    return int(min(4000, 700 + 450 * max(1, quota)))


def _default_ask(prompt, timeout, max_tokens):
    import check
    text = check.ask_ai(prompt, json_mode=True, timeout=timeout, max_tokens=max_tokens, max_retries=0)
    getter = getattr(check, "get_last_ai_meta", None)
    meta = getter() if callable(getter) else {}
    return text, (meta if isinstance(meta, dict) else {})


def _extract_items(parsed):
    if isinstance(parsed, dict):
        items = parsed.get("questions", [])
    elif isinstance(parsed, list):
        items = parsed
    else:
        items = []
    return [i for i in items if isinstance(i, dict) and i.get("q") and i.get("options")]


class _State:
    def __init__(self, clock, deadline_s, max_calls):
        self.clock = clock
        self.t_end = clock.now() + float(deadline_s)
        self.max_calls = max_calls
        self.calls = 0
        self.retries = 0
        self.failures = Counter()
        self.fatal = None
        self.lock = threading.Lock()

    def remaining(self):
        return self.t_end - self.clock.now()

    def take_call(self):
        with self.lock:
            if self.calls >= self.max_calls:
                return False
            self.calls += 1
            return True

    def note_failure(self, kind):
        with self.lock:
            self.failures[kind] += 1


def _topic_source(top, readable_by_page, max_chars=2800):
    parts = []
    for p in range(top["start_page"], top["end_page"] + 1):
        if p in readable_by_page:
            parts.append(f"[Page {p}]:\n{readable_by_page[p]}")
    raw = "\n\n".join(parts)
    if not raw.strip():
        return ""
    return sce._compact_source_chunk(raw, max_chars=max_chars)


def _run_batch(ctx, task, avoid_stems=None):
    """Runs one bounded batch (<= BATCH_MAX_QUESTIONS) with bounded retries.
    Returns the items obtained (possibly fewer than requested). Never raises for AI errors."""
    st = ctx["state"]
    trace = ctx["trace"]
    ask = ctx["ask"]
    top = task["top"]
    quota = task["quota"]
    got = []
    for attempt in range(1, MAX_ATTEMPTS_PER_BATCH + 1):
        if st.fatal:
            break
        if st.remaining() < MIN_CALL_BUDGET_S:
            st.note_failure("deadline")
            trace.event("ai_call", "skipped", topic=top["id"], reason="deadline", remaining_s=round(st.remaining(), 1))
            break
        if not st.take_call():
            st.note_failure("call_cap")
            trace.event("ai_call", "skipped", topic=top["id"], reason="call_cap")
            break
        need = quota - len(got)
        stems = list(avoid_stems or []) + [str(g.get("q", ""))[:90] for g in got]
        prompt = sce.build_topic_questions_prompt(
            top, need, ctx["course_name"], ctx["guidelines"], ctx["lang_rules"], task["source"],
            avoid_stems=stems or None
        )
        timeout = max(2.0, min(CALL_TIMEOUT_S, st.remaining() - 1.0))
        t_call = ctx["clock"].now()
        try:
            text, meta = ask(prompt, timeout, tokens_for(need))
        except Exception as e:  # defensive: ask() should not raise, but never swallow silently
            text, meta = None, {"error_kind": "unknown", "error": redact(e)}
        dur = round(ctx["clock"].now() - t_call, 2)
        finish = meta.get("finish_reason")
        truncated = (finish == "length")
        kind = meta.get("error_kind")
        base_fields = dict(topic=top["id"], attempt=attempt, requested=need, dur_s=dur,
                           model=meta.get("model", ""), finish_reason=finish, truncated=truncated,
                           out_chars=len(text) if text else 0, empty=not text, api_error=kind,
                           api_error_msg=meta.get("error", ""))
        if not text:
            kind = kind or "empty_output"
            st.note_failure(kind)
            trace.event("ai_call", "failed", **base_fields)
            if kind in FATAL_KINDS:
                st.fatal = kind
                break
            if attempt < MAX_ATTEMPTS_PER_BATCH:
                with st.lock:
                    st.retries += 1
                ctx["clock"].sleep(min(1.5, max(0.0, st.remaining() / 8.0)))
            continue
        try:
            parsed = sce.robust_json_loads(text)
            items = _extract_items(parsed)
        except Exception:
            parsed, items = None, []
        trace.event("parse", "done", topic=top["id"], parsed_items=len(items), truncated=truncated,
                    parse_ok=parsed is not None)
        if not items:
            st.note_failure("malformed_output")
            trace.event("ai_call", "failed", **dict(base_fields, api_error="malformed_output"))
            if attempt < MAX_ATTEMPTS_PER_BATCH:
                with st.lock:
                    st.retries += 1
            continue
        if truncated:
            st.note_failure("truncated_output")
        trace.event("ai_call", "ok", **base_fields)
        for it in items:
            it["topic_id"] = top["id"]
            it.setdefault("source_pages", [top["start_page"]])
            got.append(it)
        if len(got) >= quota:
            break
    return got[:quota]


def _run_parallel(ctx, jobs, workers=MAX_WORKERS):
    """jobs: list of (task, avoid_stems). Returns flat list of items, preserving completed batches."""
    if not jobs:
        return []
    results = []
    with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as ex:
        futs = [ex.submit(_run_batch, ctx, t, a) for t, a in jobs]
        for f in futs:
            try:
                results.append(f.result())
            except Exception as e:
                ctx["trace"].event("batch", "error", error_type=type(e).__name__, error=redact(e))
                ctx["state"].note_failure("batch_exception")
                results.append([])
    flat = []
    for r in results:
        flat.extend(r)
    return flat


def _dominant_category(failures, fatal):
    if fatal:
        return _KIND_TO_CATEGORY.get(fatal, "service_unavailable")
    order = ["deadline", "rate_limit_temp", "provider_outage", "malformed_output", "empty_output",
             "request_malformed", "unknown", "truncated_output"]
    for k in order:
        if failures.get(k):
            return {"deadline": "deadline", "truncated_output": "malformed_output"}.get(k, _KIND_TO_CATEGORY.get(k, k))
    return None


def generate_questions_bounded(coverage_map, plan, manifest, course_meta, lang="en", target_count=30,
                               deadline_s=None, trace=None, clock=None, ask=None, seed_questions=None):
    """Generate up to `target_count` validated, non-duplicate questions within `deadline_s`.

    Returns QuestionResult (status complete|partial). Raises QuestionGenError when nothing usable
    could be produced. Never pads with filler.
    """
    clock = clock or Clock()
    trace = trace or JobTrace(clock=clock)
    ask = ask or _default_ask
    deadline_s = WORKER_DEADLINE_S if deadline_s is None else float(deadline_s)

    topics_by_id = {t["id"]: t for t in coverage_map.get("topics", [])}
    readable_by_page = {r["page_num"]: r["text"] for r in manifest.get("readable_pages", [])}
    course_name = course_meta.get("course") or course_meta.get("subject") or "Pharmacy"
    guidelines = sce.get_subject_guidelines(course_meta)
    lang_rules = ""  # Practice questions are strictly English-only

    allocs = [(tid, q) for tid, q in plan.get("topic_allocations", {}).items() if q > 0 and tid in topics_by_id]
    tasks = []
    for tid, quota in allocs:
        top = topics_by_id[tid]
        src = _topic_source(top, readable_by_page)
        if not src:
            continue
        left = quota
        while left > 0:
            q = min(BATCH_MAX_QUESTIONS, left)
            tasks.append({"top": top, "quota": q, "source": src})
            left -= q

    state = _State(clock, deadline_s, max_calls=max(6, 2 * len(tasks) + 6))
    ctx = {"state": state, "trace": trace, "ask": ask, "clock": clock, "course_name": course_name,
           "guidelines": guidelines, "lang_rules": lang_rules}
    t_start = clock.now()
    trace.event("generate", "start", target=target_count, topics=len(topics_by_id), batches=len(tasks),
                deadline_s=deadline_s, seeded=len(seed_questions or []))

    raw = list(seed_questions or [])
    # Seeds already cover part of the target: reduce first-pass work to the missing share.
    first_jobs = [(t, None) for t in tasks]
    if raw:
        seeded_per_topic = Counter(q.get("topic_id") for q in raw)
        trimmed = []
        for t in tasks:
            tid = t["top"]["id"]
            if seeded_per_topic.get(tid, 0) >= t["quota"]:
                seeded_per_topic[tid] -= t["quota"]
                continue
            trimmed.append(t)
        first_jobs = [(t, None) for t in trimmed]

    with trace.stage("generate_first_pass", jobs=len(first_jobs)):
        raw.extend(_run_parallel(ctx, first_jobs))

    def _validate(items):
        with trace.stage("validate", raw=len(items)):
            v, inv = sce.validate_questions_rigorously(items, coverage_map, manifest)
        reasons = Counter(r for _, r in inv)
        trace.event("validate", "result", parsed=len(items), validated=len(v), invalid=len(inv),
                    top_invalid=dict(reasons.most_common(3)))
        return v, inv

    valid, invalid = _validate(raw) if raw else ([], [])

    rounds = 0
    while (len(valid) < target_count and rounds < MAX_TOPUP_ROUNDS and not state.fatal
           and state.remaining() >= MIN_CALL_BUDGET_S and tasks):
        rounds += 1
        missing = target_count - len(valid)
        want = missing + min(2, missing)          # small buffer for rejected items
        have_by_topic = Counter(q.get("topic_id") for q in valid)
        ranked = sorted({t["top"]["id"]: t for t in tasks}.values(),
                        key=lambda t: (have_by_topic.get(t["top"]["id"], 0),
                                       -(t["top"]["end_page"] - t["top"]["start_page"])))
        jobs = []
        for t in ranked:
            if want <= 0 or len(jobs) >= MAX_WORKERS * 2:
                break
            q = min(BATCH_MAX_QUESTIONS, want)
            stems = [v["q"] for v in valid if v.get("topic_id") == t["top"]["id"]][:10]
            jobs.append(({"top": t["top"], "quota": q, "source": t["source"]}, stems))
            want -= q
        trace.event("topup", "start", round=rounds, missing=missing, batches=len(jobs))
        new_items = _run_parallel(ctx, jobs)
        raw.extend(new_items)
        valid, invalid = _validate(raw)
        trace.event("topup", "done", round=rounds, validated=len(valid), added_raw=len(new_items))

    elapsed = round(clock.now() - t_start, 2)
    inv_reasons = dict(Counter(r for _, r in invalid).most_common(5))
    cat = _dominant_category(state.failures, state.fatal)

    if not valid:
        if state.fatal or cat:
            final_cat = cat or "unexpected"
        elif raw:
            final_cat = "validation_failed"
        else:
            final_cat = "empty_output"
        trace.event("generate", "failed", category=final_cat, calls=state.calls, retries=state.retries,
                    failures=dict(state.failures), invalid=inv_reasons, elapsed_s=elapsed)
        raise QuestionGenError(final_cat, f"calls={state.calls} failures={dict(state.failures)} invalid={inv_reasons}")

    complete = len(valid) >= target_count
    final = valid[:target_count]
    balanced, counts = sce.balance_and_shuffle_final_questions(final)
    status = "complete" if complete else "partial"
    why = None if complete else (cat or "source_insufficient")
    trace.event("generate", status, validated=len(balanced), target=target_count, category=why,
                calls=state.calls, retries=state.retries, failures=dict(state.failures),
                invalid=inv_reasons, answer_balance=counts, elapsed_s=elapsed)
    return QuestionResult(balanced, target_count, status, why, state.calls, state.retries, elapsed,
                          inv_reasons, dict(state.failures))


_AR_RULES = """
LANGUAGE REQUIREMENT (EGYPTIAN ARABIC - عربي مصري):
- Write the question stems ("q") and explanations ("explanation") in warm, educational Egyptian Arabic ("عربي مصري تعليمي").
- Prefix each option with Latin letters: "A. ...", "B. ...", "C. ...", "D. ...".
- Keep all drug names (e.g. Haloperidol, Carbamazepine, Phenytoin), organism names (e.g. Staphylococcus aureus, Pseudomonas aeruginosa), chemical names, enzyme/receptor names, excipients, numbers, doses, and units in English verbatim.
"""


# ---- partial-work preservation (best effort, same environment only) --------------------------
def _partial_path(file_id, lang):
    key = hashlib.sha256(f"{file_id}|{lang}|{QUESTIONS_JOB_VERSION}".encode()).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), f"classroom_bot_qpartial_{key}.json")


def save_partial(file_id, lang, questions):
    try:
        with open(_partial_path(file_id, lang), "w", encoding="utf-8") as f:
            json.dump({"saved_at": time.time(), "questions": questions}, f)
    except Exception as e:
        print("[qjob] partial save notice:", redact(e))


def load_partial(file_id, lang):
    try:
        with open(_partial_path(file_id, lang), "r", encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - float(d.get("saved_at", 0)) > PARTIAL_TTL_S:
            return []
        return [q for q in d.get("questions", []) if isinstance(q, dict)]
    except Exception:
        return []


def clear_partial(file_id, lang):
    try:
        os.remove(_partial_path(file_id, lang))
    except OSError:
        pass


# ---- production worker offload ---------------------------------------------------------------
def is_serverless():
    return os.environ.get("VERCEL") == "1" or os.environ.get("VERCEL_ENV") is not None


def should_offload():
    """True when running on a serverless runtime and not already inside the worker."""
    return is_serverless() and not os.environ.get("QUESTIONS_WORKER_INLINE")


def default_deadline_s():
    """Whole-job deadline: tight on serverless inline fallback, generous in the worker/local."""
    env = os.environ.get("QUESTION_JOB_DEADLINE_S")
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    return INLINE_SERVERLESS_DEADLINE_S if should_offload() else WORKER_DEADLINE_S


WORKER_WORKFLOW = "questions.yml"
DEFAULT_REPO = "ahmed3ozgy123-eng/classroom-bot"


def dispatch_worker(inputs, opener=None):
    """Trigger the GitHub Actions worker. Returns (ok, reason). Never logs the token.
    reason: 'ok' | 'not_configured' | 'http_<code>' | 'network'."""
    token = (os.environ.get("GH_DISPATCH_TOKEN") or "").strip()
    if not token:
        return False, "not_configured"
    repo = (os.environ.get("GH_REPO") or DEFAULT_REPO).strip()
    ref = (os.environ.get("GH_REF") or "main").strip()
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{WORKER_WORKFLOW}/dispatches"
    body = json.dumps({"ref": ref, "inputs": {k: str(v) for k, v in inputs.items()}}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ClassroomBot/1.0",
        "Content-Type": "application/json",
    })
    try:
        with (opener or urllib.request.urlopen)(req, timeout=8) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
        if code == 204 or code == 200:
            return True, "ok"
        return False, f"http_{code}"
    except urllib.error.HTTPError as e:
        return False, f"http_{e.code}"
    except Exception:
        return False, "network"


def find_older_duplicate_run(display_title, my_run_id, opener=None):
    """Worker-side duplicate guard: is another queued/in-progress run with the same title older than me?"""
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO).strip()
    if not token or not my_run_id:
        return False
    for status in ("in_progress", "queued"):
        url = f"https://api.github.com/repos/{repo}/actions/workflows/{WORKER_WORKFLOW}/runs?status={status}&per_page=50"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "User-Agent": "ClassroomBot/1.0"})
        try:
            with (opener or urllib.request.urlopen)(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue
        for run in data.get("workflow_runs", []):
            if str(run.get("id")) != str(my_run_id) and run.get("display_title") == display_title \
                    and int(run.get("id", 0)) < int(my_run_id):
                return True
    return False


def deliver_questions_pdf(pdf_path, chat_id, lang="en", questions_count=30, trace=None, reply_markup=None, sender=None):
    """
    Delivers the practice questions PDF to a Telegram chat.
    Uses `sender` callable if provided; otherwise falls back to `check.send_document`.
    Returns (ok: bool, info: dict_or_str).
    Distinguishes delivery failures from generation failures.
    """
    if trace:
        trace.event("delivery", "start", chat_id=chat_id, pdf=os.path.basename(pdf_path), count=questions_count)

    if not os.path.exists(pdf_path):
        err = f"PDF file not found: {pdf_path}"
        if trace:
            trace.event("delivery", "failed", reason="file_not_found", error=err)
        return False, "file_not_found"

    caption = (
        f"📝 {questions_count} أسئلة تدريب (English) · الإجابات متضمنة"
        if str(lang).lower() == "ar"
        else f"📝 {questions_count} practice questions · Answers included"
    )

    t0 = time.monotonic()
    try:
        if sender is not None:
            res = sender(pdf_path, caption=caption, reply_markup=reply_markup, chat_id=chat_id)
        else:
            import check
            res = check.send_document(pdf_path, caption=caption, reply_markup=reply_markup, chat_id=chat_id)

        dur_s = round(time.monotonic() - t0, 2)
        if res:
            if trace:
                trace.event("delivery", "ok", dur_s=dur_s, chat_id=chat_id, msg_id=res if isinstance(res, int) else None)
            return True, res
        else:
            if trace:
                trace.event("delivery", "failed", dur_s=dur_s, reason="telegram_rejected")
            return False, "telegram_rejected"
    except Exception as e:
        dur_s = round(time.monotonic() - t0, 2)
        if trace:
            trace.event("delivery", "failed", dur_s=dur_s, error_type=type(e).__name__, error=redact(e))
        return False, redact(e)

