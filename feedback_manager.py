"""
feedback_manager.py
===================
Durable feedback management and session routing for Cairo University Pharmacy Bot.
Handles:
1. User feedback sessions (Suggestion, Problem, Quick Rating) with TTL expiry and per-user isolation.
2. Durable JSON storage with atomic writes and schema versioning.
3. Cooldown enforcement (30s) and duplicate submission prevention.
4. Input validation (1,000 chars max, untrusted text escaping).
5. Owner-only review queries and status tracking (new / reviewed).
6. Owner notification formatting without forwarding user messages or exposing private accounts.
"""

import os
import json
import time
import uuid
import html
import tempfile
import threading
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple

FEEDBACK_FILE = "feedback.json"
FEEDBACK_TMP_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_feedback.json")
MAX_FEEDBACK_TEXT_LEN = 1000
SESSION_TTL_SECONDS = 900  # 15 minutes
COOLDOWN_SECONDS = 30
SCHEMA_VERSION = "v1"

_storage_lock = threading.Lock()
_sessions_lock = threading.Lock()

# In-memory sessions: {str(user_id): {"category": str, "rating": int|None, "step": str, "draft_text": str|None, "updated_at": float, "token": str}}
_feedback_sessions: Dict[str, Dict[str, Any]] = {}

# Cooldown tracking: {str(user_id): float(last_submission_time)}
_user_last_submission: Dict[str, float] = {}


# ---------------------------------------------------------------------------
# 1. Session Management
# ---------------------------------------------------------------------------

def start_session(user_id: Any, category: str, rating: Optional[int] = None) -> Dict[str, Any]:
    """Starts a new feedback session for user_id, clearing any prior draft."""
    uid = str(user_id).strip()
    session = {
        "user_id": uid,
        "category": category,  # "suggestion", "problem", "rating"
        "rating": rating,
        "step": "awaiting_text" if category != "rating" else "rating_chosen",
        "draft_text": None,
        "updated_at": time.time(),
        "token": uuid.uuid4().hex[:12]
    }
    with _sessions_lock:
        _feedback_sessions[uid] = session
    return session


def get_session(user_id: Any) -> Optional[Dict[str, Any]]:
    """Retrieves active session for user_id, automatically expiring stale sessions (> 15 min)."""
    uid = str(user_id).strip()
    with _sessions_lock:
        sess = _feedback_sessions.get(uid)
        if not sess:
            return None
        # Check TTL
        if time.time() - sess.get("updated_at", 0) > SESSION_TTL_SECONDS:
            del _feedback_sessions[uid]
            return None
        return dict(sess)


def update_session(user_id: Any, **kwargs) -> Optional[Dict[str, Any]]:
    """Updates session fields and refreshes the timestamp."""
    uid = str(user_id).strip()
    with _sessions_lock:
        sess = _feedback_sessions.get(uid)
        if not sess:
            return None
        sess.update(kwargs)
        sess["updated_at"] = time.time()
        return dict(sess)


def clear_session(user_id: Any) -> None:
    """Clears the feedback session for user_id."""
    uid = str(user_id).strip()
    with _sessions_lock:
        _feedback_sessions.pop(uid, None)


def is_in_feedback_session(user_id: Any) -> bool:
    """Checks whether user is actively in a feedback session awaiting input."""
    sess = get_session(user_id)
    if not sess:
        return False
    return sess.get("step") in ("awaiting_text", "awaiting_rate_comment")


# ---------------------------------------------------------------------------
# 2. Cooldown & Spam Checks
# ---------------------------------------------------------------------------

def check_cooldown(user_id: Any) -> Tuple[bool, int]:
    """Returns (in_cooldown, remaining_seconds)."""
    uid = str(user_id).strip()
    last_time = _user_last_submission.get(uid, 0.0)
    elapsed = time.time() - last_time
    if elapsed < COOLDOWN_SECONDS:
        return True, int(COOLDOWN_SECONDS - elapsed)
    return False, 0


def record_submission_time(user_id: Any) -> None:
    uid = str(user_id).strip()
    _user_last_submission[uid] = time.time()


# ---------------------------------------------------------------------------
# 3. Persistent Storage
# ---------------------------------------------------------------------------

def _load_storage() -> Dict[str, Any]:
    """Loads feedback data from persistent storage."""
    for path in (FEEDBACK_FILE, FEEDBACK_TMP_FILE):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and "feedbacks" in data:
                        return data
            except Exception:
                pass
    return {"schema_version": SCHEMA_VERSION, "feedbacks": []}


def _save_storage(data: Dict[str, Any]) -> bool:
    """Atomically writes feedback data to disk."""
    success = False
    for path in (FEEDBACK_FILE, FEEDBACK_TMP_FILE):
        try:
            dname = os.path.dirname(os.path.abspath(path))
            fd, tmp_p = tempfile.mkstemp(dir=dname, prefix="fb_tmp_", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            if os.path.exists(path):
                try:
                    os.replace(tmp_p, path)
                except OSError:
                    os.remove(path)
                    os.rename(tmp_p, path)
            else:
                os.rename(tmp_p, path)
            success = True
        except Exception as e:
            print(f"Feedback storage write notice ({path}):", e)
    return success


def save_feedback(
    category: str,
    rating: Optional[int] = None,
    text: Optional[str] = None,
    user_id: Optional[Any] = None
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Validates, sanitizes, and persistently saves user feedback.
    Returns: (success, feedback_dict, error_code)
    """
    uid_str = str(user_id).strip() if user_id is not None else ""

    # 1. Cooldown check
    if uid_str:
        in_cd, rem = check_cooldown(uid_str)
        if in_cd:
            return False, None, f"cooldown:{rem}"

    # 2. Text validation & sanitization
    clean_text = (text or "").strip()
    if len(clean_text) > MAX_FEEDBACK_TEXT_LEN:
        return False, None, "too_long"

    clean_rating = None
    if rating is not None:
        try:
            r_val = int(rating)
            if 1 <= r_val <= 5:
                clean_rating = r_val
        except (ValueError, TypeError):
            clean_rating = None

    # Must have either text or rating
    if not clean_text and clean_rating is None:
        return False, None, "empty_feedback"

    now_utc = datetime.now(timezone.utc).isoformat()
    now_ts = int(time.time())
    rand_hex = uuid.uuid4().hex[:8]
    fb_id = f"fb_{now_ts}_{rand_hex}"

    feedback_record = {
        "feedback_id": fb_id,
        "category": category,  # "suggestion", "problem", "rating"
        "rating": clean_rating,
        "text": clean_text if clean_text else None,
        "timestamp": now_utc,
        "status": "new",
        "user_id": uid_str if uid_str else None
    }

    with _storage_lock:
        store = _load_storage()
        feedbacks = store.get("feedbacks", [])

        # 3. Duplicate check (same user, category, text within last 5 minutes)
        for existing in reversed(feedbacks[-20:]):
            if (
                existing.get("user_id") == uid_str
                and existing.get("category") == category
                and existing.get("text") == (clean_text if clean_text else None)
                and existing.get("rating") == clean_rating
            ):
                # Check timestamp proximity
                try:
                    ex_time = datetime.fromisoformat(existing["timestamp"]).timestamp()
                    if time.time() - ex_time < 300:
                        return False, existing, "duplicate"
                except Exception:
                    pass

        feedbacks.append(feedback_record)
        store["feedbacks"] = feedbacks
        saved = _save_storage(store)

    if saved:
        if uid_str:
            record_submission_time(uid_str)
            clear_session(uid_str)
        return True, feedback_record, ""
    else:
        return False, None, "storage_error"


# ---------------------------------------------------------------------------
# 4. Owner Review Queries
# ---------------------------------------------------------------------------

def get_all_feedbacks(status: Optional[str] = None, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
    """Returns stored feedback items, ordered newest first."""
    with _storage_lock:
        store = _load_storage()
        feedbacks = store.get("feedbacks", [])
        if status:
            feedbacks = [f for f in feedbacks if f.get("status") == status]
        feedbacks_sorted = sorted(feedbacks, key=lambda x: x.get("timestamp", ""), reverse=True)
        return feedbacks_sorted[offset:offset + limit]


def get_feedback_stats() -> Dict[str, Any]:
    with _storage_lock:
        store = _load_storage()
        fbs = store.get("feedbacks", [])
        total = len(fbs)
        new_cnt = sum(1 for f in fbs if f.get("status") == "new")
        ratings = [f["rating"] for f in fbs if f.get("rating") is not None]
        avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None
        return {
            "total": total,
            "new": new_cnt,
            "reviewed": total - new_cnt,
            "ratings_count": len(ratings),
            "average_rating": avg_rating
        }


def mark_feedback_reviewed(feedback_id: str) -> bool:
    """Marks a specific feedback entry as reviewed."""
    with _storage_lock:
        store = _load_storage()
        feedbacks = store.get("feedbacks", [])
        modified = False
        for f in feedbacks:
            if f.get("feedback_id") == feedback_id:
                f["status"] = "reviewed"
                modified = True
                break
        if modified:
            return _save_storage(store)
    return False


# ---------------------------------------------------------------------------
# 5. Escaping & Safe Presentation
# ---------------------------------------------------------------------------

def safe_text_preview(text: str) -> str:
    """Safely escapes untrusted user text for HTML message rendering."""
    if not text:
        return ""
    clean = text.strip()
    return html.escape(clean, quote=True)


def format_owner_notification(feedback_record: Dict[str, Any]) -> str:
    """
    Formats a clean, attribution-free notification for the bot owner.
    Does not forward the user's raw message or leak connected account info.
    """
    cat = feedback_record.get("category", "feedback").capitalize()
    rating = feedback_record.get("rating")
    text = feedback_record.get("text")
    fb_id = feedback_record.get("feedback_id", "")
    ts = feedback_record.get("timestamp", "")[:19].replace("T", " ")

    lines = [
        "💬 <b>New Bot Feedback Received</b>",
        f"• <b>Category:</b> {cat}",
        f"• <b>Received:</b> {ts} UTC"
    ]
    if rating:
        lines.append(f"• <b>Rating:</b> {rating} / 5 ⭐")
    if text:
        lines.append(f"• <b>Message:</b>\n<i>{safe_text_preview(text)}</i>")
    lines.append(f"• <b>ID:</b> <code>{fb_id}</code>")

    return "\n".join(lines)


def format_owner_review_page(
    feedbacks: List[Dict[str, Any]],
    stats: Dict[str, Any],
    page: int = 0,
    per_page: int = 5
) -> Tuple[str, Dict[str, Any]]:
    """Formats owner review screen with pagination controls."""
    total = stats.get("total", 0)
    new_cnt = stats.get("new", 0)
    avg_r = stats.get("average_rating")
    rating_str = f" · Avg: {avg_r} ⭐" if avg_r else ""

    header = (
        f"📋 <b>Feedback Review (Owner Only)</b>\n"
        f"Total: {total} ({new_cnt} new){rating_str}\n"
    )

    if not feedbacks:
        body = "\n<i>No feedback records found.</i>"
        markup = {
            "inline_keyboard": [
                [{"text": "🔄 Refresh", "callback_data": f"fb_rev:page:{page}"}],
                [{"text": "🏠 Main menu", "callback_data": "nav:main"}]
            ]
        }
        return header + body, markup

    items_text = []
    action_buttons = []

    start_idx = page * per_page
    for idx, fb in enumerate(feedbacks, start=start_idx + 1):
        f_id = fb.get("feedback_id", "")
        cat = fb.get("category", "").capitalize()
        status = fb.get("status", "new")
        stat_emoji = "🆕" if status == "new" else "✅"
        ts = fb.get("timestamp", "")[:16].replace("T", " ")
        r = fb.get("rating")
        r_str = f" ({r} ⭐)" if r else ""
        txt = fb.get("text")
        txt_str = f"\n   <i>\"{safe_text_preview(txt)[:150]}\"</i>" if txt else ""

        items_text.append(f"{idx}. {stat_emoji} <b>[{cat}{r_str}]</b> · {ts}{txt_str}")

        if status == "new":
            action_buttons.append([{"text": f"Mark #{idx} Reviewed", "callback_data": f"fb_rev:ack:{f_id}:{page}"}])

    body = "\n\n".join(items_text)

    # Navigation buttons
    nav_row = []
    if page > 0:
        nav_row.append({"text": "◀️ Prev", "callback_data": f"fb_rev:page:{page - 1}"})
    if (page + 1) * per_page < total:
        nav_row.append({"text": "Next ▶️", "callback_data": f"fb_rev:page:{page + 1}"})

    buttons = action_buttons
    if nav_row:
        buttons.append(nav_row)
    buttons.append([
        {"text": "🔄 Refresh", "callback_data": f"fb_rev:page:{page}"},
        {"text": "🏠 Main menu", "callback_data": "nav:main"}
    ])

    return f"{header}\n{body}", {"inline_keyboard": buttons}
