import html, io, json, os, re, time, urllib.parse, urllib.request, urllib.error, tempfile, threading
import datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

try:
    import requests as _requests
    from requests.adapters import HTTPAdapter as _HTTPAdapter
except Exception:
    _requests = None
    _HTTPAdapter = None

_ORIG_URLOPEN = urllib.request.urlopen
_ORIG_BUILD = build
_TG_SESSION_LOCK = threading.Lock()
_TG_SESSION = None
_CREDS_LOCK = threading.Lock()
_CACHED_CREDS = None
_CACHED_CREDS_FINGERPRINT = None
_GMAIL_FORBIDDEN = False
_GOOGLE_SVC_TLS = threading.local()


def _get_tg_session():
    """Return a shared keep-alive requests Session for Telegram Bot API calls."""
    global _TG_SESSION
    if _requests is None:
        return None
    sess = _TG_SESSION
    if sess is not None:
        return sess
    with _TG_SESSION_LOCK:
        if _TG_SESSION is None:
            s = _requests.Session()
            if _HTTPAdapter is not None:
                adapter = _HTTPAdapter(pool_connections=16, pool_maxsize=32)
                s.mount("https://", adapter)
                s.mount("http://", adapter)
            _TG_SESSION = s
        return _TG_SESSION


def _tg_post_urlencoded(endpoint, payload, timeout=10):
    """POST form-urlencoded payload to Telegram Bot API via pooled HTTPS keep-alive session.
    Delegates to urllib.request.urlopen when monkeypatched in unit tests, and raises
    urllib.error.HTTPError on >=400 status codes so existing error handlers stay identical.
    """
    sess = _get_tg_session() if urllib.request.urlopen is _ORIG_URLOPEN else None
    if sess is None:
        data = urllib.parse.urlencode(payload).encode()
        req = urllib.request.Request(f"{TG}/{endpoint}", data=data)
        resp = urllib.request.urlopen(req, timeout=timeout)
        try:
            return resp.read().decode("utf-8", errors="ignore")
        finally:
            close_fn = getattr(resp, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
    try:
        r = sess.post(f"{TG}/{endpoint}", data=payload, timeout=timeout)
    except Exception as e:
        raise urllib.error.URLError(e)
    if r.status_code >= 400:
        raise urllib.error.HTTPError(
            r.url, r.status_code, r.reason or "HTTP Error", r.headers, io.BytesIO(r.content or b"")
        )
    return r.content.decode("utf-8", errors="ignore")


def has_gmail_scope(creds=None):
    """Return False in 0ms when Gmail scope is known absent or returned 403 insufficientPermissions."""
    if _GMAIL_FORBIDDEN:
        return False
    if creds is None:
        return True
    scopes = getattr(creds, "scopes", None)
    if isinstance(scopes, (list, tuple, set, frozenset)):
        return any("gmail" in str(s).lower() for s in scopes)
    return True


def _mark_gmail_forbidden_if_scope_err(exc):
    global _GMAIL_FORBIDDEN
    low = str(exc or "").lower()
    if "insufficient" in low or "403" in low or "permission" in low:
        _GMAIL_FORBIDDEN = True


def build_google_service(service_name, version, creds=None):
    """Build or reuse a thread-local Google API client (httplib2 is not thread-safe across threads)."""
    if creds is None:
        creds = get_credentials()
    if build is _ORIG_BUILD:
        cache = getattr(_GOOGLE_SVC_TLS, "services", None)
        if cache is None:
            cache = {}
            _GOOGLE_SVC_TLS.services = cache
        key = (service_name, version, id(creds), getattr(creds, "token", None))
        svc = cache.get(key)
        if svc is not None:
            return svc
        svc = build(service_name, version, credentials=creds)
        cache[key] = svc
        return svc
    return build(service_name, version, credentials=creds)


def _extract_real_creds(svc, creds=None):
    """Return real Google Credentials from an explicit arg or service._http.credentials."""
    if creds is not None:
        return creds
    c = getattr(getattr(svc, "_http", None), "credentials", None)
    if c is not None and type(svc).__name__ == "Resource":
        return c
    return None


_CAL_PREFETCH_TLS = threading.local()
_MENU_CAND_CACHE_LOCK = threading.Lock()
_MENU_CAND_CACHE = {}  # {canon_subj_key: (ts, list_of_candidates)}
_MENU_CAND_TTL_SECONDS = 45.0
_ORIG_FIND_CANDIDATES_FN = None


def invalidate_menu_candidate_cache(subj_key=None):
    with _MENU_CAND_CACHE_LOCK:
        if subj_key:
            _MENU_CAND_CACHE.pop(str(subj_key).lower(), None)
        else:
            _MENU_CAND_CACHE.clear()


def _get_menu_candidates_cached(subj_key, classroom_svc, course_id, gmail_service=None, drive_service=None, force_reload=False):
    global _ORIG_FIND_CANDIDATES_FN
    import lecture_summarizer
    if _ORIG_FIND_CANDIDATES_FN is None and type(lecture_summarizer.find_candidate_lectures).__name__ == "function":
        _ORIG_FIND_CANDIDATES_FN = lecture_summarizer.find_candidate_lectures

    is_unmocked = (
        _ORIG_FIND_CANDIDATES_FN is not None
        and lecture_summarizer.find_candidate_lectures is _ORIG_FIND_CANDIDATES_FN
    )
    key = (str(subj_key or "").lower(), str(course_id))
    now = time.time()

    if not force_reload and is_unmocked:
        with _MENU_CAND_CACHE_LOCK:
            entry = _MENU_CAND_CACHE.get(key)
            if entry and (now - entry[0]) < _MENU_CAND_TTL_SECONDS:
                return entry[1]

    cands = lecture_summarizer.find_candidate_lectures(
        classroom_svc, course_id, subject_key=subj_key, gmail_service=gmail_service, drive_service=drive_service
    )
    if is_unmocked:
        with _MENU_CAND_CACHE_LOCK:
            _MENU_CAND_CACHE[key] = (time.time(), cands)
    return cands
import i18n
import ai_resilience
import durable_cache
import job_queue
import privacy_filter
import feedback_manager
import user_allowance_manager
import premium_drive_manager

os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
_env_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if load_dotenv is not None:
    load_dotenv(_env_file, override=False)

TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
CHAT_ID = str(os.getenv("CHAT_ID", "")).strip()
GROQ_KEY = (os.getenv("GROQ_API_KEY") or "").strip()
GROQ_MODEL = (os.getenv("GROQ_MODEL") or "qwen/qwen3.8-27b").strip()
# Groq AI Model Configuration
try:
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO = dt.timezone(dt.timedelta(hours=3))
SEEN_FILE = "seen.json"
OFFSET_FILE = "offset.json"
REMINDERS_FILE = "reminders.json"
REMINDERS_TMP_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_reminders.json")
_reminders_lock = threading.Lock()
QUIZ_WORDS = re.compile(r"quiz|exam|test|midterm|final|periodical|practical|oral\s*exam|assessment|mcq|كويز|امتحان|اختبار|شفوي|دوري|ميدترم", re.I)
TG = f"https://api.telegram.org/bot{TOKEN}"


# ---------- Navigation State & Active Menu Management ----------
NAV_STATE_FILE = "state.json"
NAV_TMP_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_nav_state.json")
_nav_lock = threading.Lock()
_active_menus = {}       # {str(chat_id): int(message_id)}
_nav_generations = {}    # {str(chat_id): int(counter)}


def load_nav_state():
    """Load durable active navigation mapping {chat_id: message_id}."""
    global _active_menus
    with _nav_lock:
        loaded = {}
        # 1. Primary durable file: state.json
        if os.path.exists(NAV_STATE_FILE):
            try:
                with open(NAV_STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and "active_menus" in data and isinstance(data["active_menus"], dict):
                        loaded.update(data["active_menus"])
            except Exception:
                pass
        # 2. Secondary fallback file: /tmp
        if os.path.exists(NAV_TMP_FILE):
            try:
                with open(NAV_TMP_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        loaded.update(data)
            except Exception:
                pass
        for k, v in loaded.items():
            if k not in _active_menus and v:
                try:
                    _active_menus[str(k)] = int(v)
                except (ValueError, TypeError):
                    pass
        return dict(_active_menus)


def save_nav_state(chat_id=None, message_id=None):
    """Persist active navigation mapping durably."""
    with _nav_lock:
        if chat_id:
            s_chat = str(chat_id).strip()
            if message_id:
                _active_menus[s_chat] = int(message_id)
            else:
                _active_menus.pop(s_chat, None)

        # 1. Persist to state.json
        try:
            curr_data = {}
            if os.path.exists(NAV_STATE_FILE):
                try:
                    with open(NAV_STATE_FILE, "r", encoding="utf-8") as f:
                        curr_data = json.load(f)
                except Exception:
                    curr_data = {}
            if not isinstance(curr_data, dict):
                curr_data = {}
            curr_data["active_menus"] = dict(_active_menus)
            with open(NAV_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(curr_data, f, indent=2)
        except OSError:
            # Read-only filesystem on serverless runtime (e.g. Vercel)
            pass
        except Exception as e:
            print("save_nav_state state.json notice:", e)

        # 2. Fallback persistence to temporary filesystem
        try:
            with open(NAV_TMP_FILE, "w", encoding="utf-8") as f:
                json.dump(_active_menus, f)
        except Exception:
            pass


def get_active_menu(chat_id):
    """Retrieve currently active navigation message ID for a chat."""
    if not chat_id:
        return None
    s_chat = str(chat_id).strip()
    load_nav_state()
    with _nav_lock:
        return _active_menus.get(s_chat)


def set_active_menu(chat_id, message_id):
    """Record the new active navigation message ID for a chat."""
    if not chat_id:
        return
    s_chat = str(chat_id).strip()
    msg_id = int(message_id) if message_id else None
    save_nav_state(s_chat, msg_id)


def clear_active_menu(chat_id, old_msg_id=None):
    """Safely remove reply markup from previously active menu and clear state."""
    if not chat_id:
        return
    s_chat = str(chat_id).strip()
    target_id = old_msg_id or get_active_menu(s_chat)
    if target_id:
        clear_reply_markup(s_chat, target_id)
    save_nav_state(s_chat, None)


def get_nav_generation(chat_id):
    """Get the current navigation generation counter for background race protection."""
    if not chat_id:
        return 0
    s_chat = str(chat_id).strip()
    with _nav_lock:
        return _nav_generations.get(s_chat, 0)


def bump_nav_generation(chat_id):
    """Increment navigation generation counter when user explicitly navigates."""
    if not chat_id:
        return 0
    s_chat = str(chat_id).strip()
    with _nav_lock:
        gen = _nav_generations.get(s_chat, 0) + 1
        _nav_generations[s_chat] = gen
        return gen


# ---------- Large Audio Parts Delivery Tracking & Telegram File-ID Cache ----------
DELIVERED_PARTS_TMP_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_delivered_parts.json")
RECORDINGS_PARTS_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings_parts_index.json")
RECORDINGS_PARTS_INDEX_TMP = os.path.join(tempfile.gettempdir(), "classroom_bot_rec_parts_index.json")
_delivered_parts_lock = threading.RLock()
_delivered_parts = {}  # {f"{chat_id}:{file_id}": [1, 2, ...]}
_last_upload_meta = threading.local()


def get_last_uploaded_file_id():
    """Returns (tg_file_id, kind) from the most recent send_audio/send_document call on this thread."""
    return getattr(_last_upload_meta, "file_id", None), getattr(_last_upload_meta, "kind", "audio")


def get_cached_recording_parts(file_id: str) -> list:
    """Returns cached Telegram file_id descriptors for a split recording if available."""
    if not file_id:
        return []
    fid = str(file_id).strip()
    for path in (RECORDINGS_PARTS_INDEX_TMP, RECORDINGS_PARTS_INDEX_FILE):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                entry = data.get(fid) if isinstance(data, dict) else None
                if isinstance(entry, dict):
                    parts = entry.get("parts") or []
                    expected_total = entry.get("total_parts") or len(parts)
                    if parts and len(parts) == expected_total and all(isinstance(p, dict) and p.get("tg_file_id") for p in parts):
                        return parts
            except Exception:
                pass
    return []


def save_cached_recording_parts(file_id: str, title: str, parts: list, total_parts: int = 0):
    """Persists Telegram file_id descriptors for a split recording (supports incremental part updates)."""
    if not file_id or not parts:
        return
    fid = str(file_id).strip()
    for path in (RECORDINGS_PARTS_INDEX_FILE, RECORDINGS_PARTS_INDEX_TMP):
        try:
            curr = {}
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        curr = json.load(f)
                except Exception:
                    curr = {}
            if not isinstance(curr, dict):
                curr = {}
            existing_entry = curr.get(fid) if isinstance(curr.get(fid), dict) else {}
            existing_by_num = {
                str(p.get("part_num")): p
                for p in (existing_entry.get("parts") or [])
                if isinstance(p, dict) and p.get("part_num") is not None and p.get("tg_file_id")
            }
            for p in parts:
                if isinstance(p, dict) and p.get("part_num") is not None and p.get("tg_file_id"):
                    existing_by_num[str(p["part_num"])] = p
            merged_parts = sorted(existing_by_num.values(), key=lambda x: str(x.get("part_num", "")))
            expected_total = total_parts or existing_entry.get("total_parts") or len(merged_parts)
            curr[fid] = {
                "file_id": fid,
                "title": title,
                "total_parts": expected_total,
                "updated_at": time.time(),
                "parts": merged_parts,
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(curr, f, indent=2, ensure_ascii=False)
        except Exception:
            pass


TRANSCRIPTS_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcripts_index.json")
TRANSCRIPTS_INDEX_TMP = os.path.join(tempfile.gettempdir(), "classroom_bot_transcripts_index.json")


def _load_merged_transcript_index():
    """Load and merge cached transcript entries from repo index and temp fallback."""
    merged = {}
    for path in (TRANSCRIPTS_INDEX_FILE, TRANSCRIPTS_INDEX_TMP):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    merged.update(data)
            except Exception:
                pass
    return merged


def get_cached_transcript_entry(file_id):
    """Return cached transcript metadata (PDF file_id, preview, compressed raw text) or None."""
    if not file_id:
        return None
    entry = _load_merged_transcript_index().get(str(file_id).strip())
    if isinstance(entry, dict) and (entry.get("pdf_tg_file_id") or entry.get("raw_text_b64")):
        return entry
    return None


def save_cached_transcript_entry(file_id, entry):
    """Persist cached transcript entry to repo index and temp fallback."""
    if not file_id or not isinstance(entry, dict):
        return
    fid = str(file_id).strip()
    for path in (TRANSCRIPTS_INDEX_TMP, TRANSCRIPTS_INDEX_FILE):
        try:
            curr = {}
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    curr = loaded
            curr[fid] = entry
            with open(path, "w", encoding="utf-8") as f:
                json.dump(curr, f, indent=2, ensure_ascii=False)
        except Exception:
            pass


def load_delivered_parts():
    """Load delivered audio parts mapping {chat_id:file_id: [part_nums]}."""
    global _delivered_parts
    with _delivered_parts_lock:
        loaded = {}
        # 1. state.json
        if os.path.exists(NAV_STATE_FILE):
            try:
                with open(NAV_STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and "delivered_audio_parts" in data and isinstance(data["delivered_audio_parts"], dict):
                        loaded.update(data["delivered_audio_parts"])
            except Exception:
                pass
        # 2. Fallback /tmp
        if os.path.exists(DELIVERED_PARTS_TMP_FILE):
            try:
                with open(DELIVERED_PARTS_TMP_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        loaded.update(data)
            except Exception:
                pass
        _delivered_parts = loaded
        return dict(_delivered_parts)


def get_delivered_audio_parts(chat_id, file_id) -> set:
    """Returns set of part numbers (strings) that were already delivered for this recording."""
    if not chat_id or not file_id:
        return set()
    key = f"{str(chat_id).strip()}:{str(file_id).strip()}"
    load_delivered_parts()
    with _delivered_parts_lock:
        parts_list = _delivered_parts.get(key, [])
        return set(str(p) for p in parts_list)


def record_delivered_audio_part(chat_id, file_id, part_num):
    """Records that a specific audio part was delivered to the user."""
    if not chat_id or not file_id:
        return
    key = f"{str(chat_id).strip()}:{str(file_id).strip()}"
    p_str = str(part_num)
    with _delivered_parts_lock:
        load_delivered_parts()
        curr_list = list(_delivered_parts.get(key, []))
        if p_str not in [str(x) for x in curr_list]:
            curr_list.append(p_str)
        _delivered_parts[key] = curr_list

        # Save to state.json
        try:
            curr_data = {}
            if os.path.exists(NAV_STATE_FILE):
                try:
                    with open(NAV_STATE_FILE, "r", encoding="utf-8") as f:
                        curr_data = json.load(f)
                except Exception:
                    curr_data = {}
            if not isinstance(curr_data, dict):
                curr_data = {}
            curr_data["delivered_audio_parts"] = dict(_delivered_parts)
            with open(NAV_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(curr_data, f, indent=2)
        except OSError:
            pass
        except Exception as e:
            print("record_delivered_audio_part state.json notice:", e)

        # Fallback to /tmp
        try:
            with open(DELIVERED_PARTS_TMP_FILE, "w", encoding="utf-8") as f:
                json.dump(_delivered_parts, f)
        except Exception:
            pass


def clear_delivered_audio_parts(chat_id, file_id):
    """Clears recorded delivered parts for a recording (for force resend)."""
    if not chat_id or not file_id:
        return
    key = f"{str(chat_id).strip()}:{str(file_id).strip()}"
    with _delivered_parts_lock:
        load_delivered_parts()
        _delivered_parts.pop(key, None)

        try:
            curr_data = {}
            if os.path.exists(NAV_STATE_FILE):
                try:
                    with open(NAV_STATE_FILE, "r", encoding="utf-8") as f:
                        curr_data = json.load(f)
                except Exception:
                    curr_data = {}
            if isinstance(curr_data, dict):
                curr_data["delivered_audio_parts"] = dict(_delivered_parts)
                with open(NAV_STATE_FILE, "w", encoding="utf-8") as f:
                    json.dump(curr_data, f, indent=2)
        except Exception:
            pass

        try:
            with open(DELIVERED_PARTS_TMP_FILE, "w", encoding="utf-8") as f:
                json.dump(_delivered_parts, f)
        except Exception:
            pass


def clear_reply_markup(chat_id, message_id):
    """Remove inline keyboard from any message (text or document) without altering content."""
    if not chat_id or not message_id:
        return False
    try:
        payload = {
            "chat_id": str(chat_id).strip(),
            "message_id": int(message_id),
            "reply_markup": json.dumps({"inline_keyboard": []})
        }
        _tg_post_urlencoded("editMessageReplyMarkup", payload, timeout=5)
        return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore").lower()
        if "message is not modified" in err_msg or "message to edit not found" in err_msg:
            return True
        print(f"clear_reply_markup notice (chat={chat_id}, msg={message_id}):", err_msg)
        return False
    except Exception as e:
        print(f"clear_reply_markup error (chat={chat_id}, msg={message_id}):", e)
        return False


def sanitize_reply_markup(reply_markup):
    """Deterministically inspects and sanitizes URLs in inline keyboards."""
    if not reply_markup:
        return reply_markup
    if isinstance(reply_markup, dict) and "inline_keyboard" in reply_markup:
        clean_ik = []
        for row in reply_markup.get("inline_keyboard", []):
            clean_row = []
            for btn in row:
                if isinstance(btn, dict) and "url" in btn:
                    safe_url = privacy_filter.inspect_and_sanitize_link(btn["url"])
                    if safe_url:
                        b_copy = dict(btn)
                        b_copy["url"] = safe_url
                        clean_row.append(b_copy)
                else:
                    clean_row.append(btn)
            if clean_row:
                clean_ik.append(clean_row)
        res = dict(reply_markup)
        res["inline_keyboard"] = clean_ik
        return res
    return reply_markup


def _has_html_markup(text):
    """Detects intentional Telegram HTML formatting tags."""
    s = str(text or "")
    return any(tag in s for tag in ("<b>", "<i>", "<code>", "<a ", "<u>", "<s>", "<pre>"))


def _safe_err_html(err_or_text):
    """Sanitizes secrets and escapes HTML metacharacters before interpolation into Telegram HTML messages."""
    clean = ai_resilience.sanitize_sensitive_details(str(err_or_text or ""))
    return html.escape(clean)


def edit_message_text_raw(chat_id, message_id, text, reply_markup=None, disable_web_page_preview=True):
    """Directly edit text and reply markup. Returns True on success, False if message cannot be edited in place."""
    target_chat = str(chat_id or CHAT_ID).strip()
    if not message_id:
        return False
    clean_text = privacy_filter.sanitize_text(str(text))
    clean_markup = sanitize_reply_markup(reply_markup)
    payload = {
        "chat_id": target_chat,
        "message_id": int(message_id),
        "text": clean_text,
        "disable_web_page_preview": "true" if disable_web_page_preview else "false"
    }
    if clean_markup is not None:
        if isinstance(clean_markup, dict):
            payload["reply_markup"] = json.dumps(clean_markup)
        else:
            payload["reply_markup"] = str(clean_markup)
    else:
        payload["reply_markup"] = json.dumps({"inline_keyboard": []})

    if _has_html_markup(clean_text):
        payload["parse_mode"] = "HTML"
    try:
        _tg_post_urlencoded("editMessageText", payload, timeout=10)
        return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore").lower()
        if "message is not modified" in err_msg:
            return True
        if payload.get("parse_mode") == "HTML" and ("parse" in err_msg or "entity" in err_msg):
            try:
                payload.pop("parse_mode", None)
                _tg_post_urlencoded("editMessageText", payload, timeout=10)
                return True
            except urllib.error.HTTPError as e2:
                if "message is not modified" in e2.read().decode("utf-8", errors="ignore").lower():
                    return True
            except Exception:
                pass
        # Document messages, deleted messages, or missing text cannot be edited via editMessageText
        return False
    except Exception:
        return False


def delete_message(chat_id, message_id):
    """Deletes a message from chat. Returns True if deleted or already absent."""
    if not chat_id or not message_id:
        return False
    try:
        payload = {
            "chat_id": str(chat_id).strip(),
            "message_id": int(message_id)
        }
        _tg_post_urlencoded("deleteMessage", payload, timeout=5)
        return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore").lower()
        if "message to delete not found" in err_msg or "message can't be deleted" in err_msg:
            return True
        print(f"delete_message notice (chat={chat_id}, msg={message_id}):", err_msg)
        return False
    except Exception as e:
        print(f"delete_message error (chat={chat_id}, msg={message_id}):", e)
        return False


def send_chat_action(chat_id, action="upload_document"):
    """Sends a chat action / typing indicator (e.g. upload_document, typing)."""
    target_chat = str(chat_id or CHAT_ID).strip()
    if not target_chat:
        return False
    try:
        payload = {
            "chat_id": target_chat,
            "action": str(action)
        }
        _tg_post_urlencoded("sendChatAction", payload, timeout=5)
        return True
    except Exception:
        return False


def start_loading_animation(chat_id, message_id, title):
    """
    Spawns a background thread that animates loading dots on the message and
    pulsates the Telegram upload_document chat action until stopped.
    """
    import threading
    stop_event = threading.Event()

    def _worker():
        frames = [
            "⏳ Loading.",
            "⏳ Loading..",
            "⏳ Loading...",
            f"⏳ Preparing {title}.",
            f"⏳ Preparing {title}..",
            f"⏳ Preparing {title}...",
            "⏳ Generating PDF.",
            "⏳ Generating PDF..",
            "⏳ Generating PDF...",
        ]
        idx = 0
        while not stop_event.is_set():
            try:
                if idx % 2 == 0:
                    send_chat_action(chat_id, "upload_document")
                frame = frames[idx % len(frames)]
                if message_id:
                    edit_message_text_raw(chat_id, message_id, frame, reply_markup=None)
            except Exception:
                pass
            idx += 1
            if stop_event.wait(1.5):
                break

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return stop_event, t


def show_screen(chat_id, text, reply_markup, incoming_message_id=None, disable_web_page_preview=True):
    """
    Central navigation screen presenter:
    1. Attempts in-place edit if incoming_message_id is supplied and message is text.
    2. If incoming_message_id cannot be edited in-place (e.g. document caption), strips its keyboard.
    3. Safely clears previously active navigation keyboard in this chat (in parallel with send/edit).
    4. Sends the new navigation screen and registers its message ID as the single active menu.
    """
    target_chat = str(chat_id or CHAT_ID).strip()
    bump_nav_generation(target_chat)
    current_active = get_active_menu(target_chat)

    has_buttons = bool(reply_markup and isinstance(reply_markup, dict) and reply_markup.get("inline_keyboard"))
    clear_threads = []

    def _spawn_clear(mid):
        if not mid:
            return
        t = threading.Thread(target=clear_reply_markup, args=(target_chat, mid), daemon=True)
        t.start()
        clear_threads.append(t)

    # Clear distinct previous active menu concurrently so we never add an extra serial RTT
    if current_active and (not incoming_message_id or int(current_active) != int(incoming_message_id)):
        _spawn_clear(current_active)

    try:
        # 1. Attempt in-place edit if an existing message was tapped
        if incoming_message_id:
            success = edit_message_text_raw(target_chat, incoming_message_id, text, reply_markup=reply_markup, disable_web_page_preview=disable_web_page_preview)
            if success:
                if has_buttons:
                    set_active_menu(target_chat, incoming_message_id)
                else:
                    clear_active_menu(target_chat, incoming_message_id)
                return int(incoming_message_id)
            else:
                # In-place edit failed (e.g. document message or deleted message).
                # Remove buttons concurrently while sending the new screen!
                _spawn_clear(incoming_message_id)

        # 2. Send new navigation screen
        new_msg_id = send(text, reply_markup=reply_markup, disable_web_page_preview=disable_web_page_preview, chat_id=target_chat)
        if new_msg_id:
            if has_buttons:
                set_active_menu(target_chat, new_msg_id)
            else:
                clear_active_menu(target_chat, new_msg_id)
        return new_msg_id
    finally:
        for t in clear_threads:
            t.join(timeout=2.0)


# ---------- Telegram ----------
def send(text, reply_markup=None, disable_web_page_preview=True, chat_id=None):
    if isinstance(text, tuple):
        if len(text) == 2:
            text, reply_markup = text
    text_str = privacy_filter.sanitize_text(str(text) if text is not None else "")
    clean_markup = sanitize_reply_markup(reply_markup)
    target_chat = str(chat_id or CHAT_ID).strip()
    last_msg_id = None
    for i in range(0, len(text_str), 4000):
        chunk = text_str[i:i + 4000]
        payload = {
            "chat_id": target_chat,
            "text": chunk,
            "disable_web_page_preview": "true" if disable_web_page_preview else "false"
        }
        if clean_markup and (i + 4000 >= len(text_str)):
            if isinstance(clean_markup, dict):
                payload["reply_markup"] = json.dumps(clean_markup)
            else:
                payload["reply_markup"] = str(clean_markup)
        if _has_html_markup(chunk):
            payload["parse_mode"] = "HTML"
        try:
            body_txt = _tg_post_urlencoded("sendMessage", payload, timeout=10)
            res_obj = json.loads(body_txt)
            if res_obj.get("ok"):
                last_msg_id = res_obj.get("result", {}).get("message_id")
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore").lower()
            except Exception:
                pass
            if payload.get("parse_mode") == "HTML" and ("parse" in err_body or "entity" in err_body):
                try:
                    payload.pop("parse_mode", None)
                    body_txt2 = _tg_post_urlencoded("sendMessage", payload, timeout=10)
                    res_obj2 = json.loads(body_txt2)
                    if res_obj2.get("ok"):
                        last_msg_id = res_obj2.get("result", {}).get("message_id")
                except Exception as e2:
                    print("sendMessage plain fallback error:", e2)
            else:
                print("sendMessage HTTP error:", e)
        except Exception as e:
            print("sendMessage error:", e)
    return last_msg_id


def edit_message(chat_id, message_id, text, reply_markup=None, disable_web_page_preview=True):
    return show_screen(chat_id, text, reply_markup, incoming_message_id=message_id, disable_web_page_preview=disable_web_page_preview)


def send_document(file_path, caption=None, reply_markup=None, chat_id=None):
    if not os.path.exists(file_path):
        print(f"send_document error: {file_path} not found.")
        return False
    target_chat = str(chat_id or CHAT_ID).strip()
    clean_markup = sanitize_reply_markup(reply_markup)
    clean_caption = privacy_filter.sanitize_text(caption) if caption else None
    clean_fname = privacy_filter.sanitize_text(os.path.basename(file_path))
    try:
        sess = _get_tg_session()
        if sess is None:
            import requests as sess
        with open(file_path, "rb") as f:
            data = {"chat_id": target_chat, "parse_mode": "HTML"}
            if clean_caption:
                data["caption"] = clean_caption[:1024]
            if clean_markup:
                if isinstance(clean_markup, dict):
                    data["reply_markup"] = json.dumps(clean_markup)
                else:
                    data["reply_markup"] = str(clean_markup)
            low_fp = file_path.lower()
            if low_fp.endswith(".pdf"):
                mime = "application/pdf"
            elif low_fp.endswith(".png"):
                mime = "image/png"
            elif low_fp.endswith((".jpg", ".jpeg")):
                mime = "image/jpeg"
            else:
                mime = "application/octet-stream"
            files = {"document": (clean_fname, f, mime)}
            r = sess.post(f"{TG}/sendDocument", data=data, files=files, timeout=60)
            res = r.json()
            if not res.get("ok"):
                print("sendDocument API error:", res)
                err_desc = str(res.get("description", "")).lower()
                if "parse" in err_desc or "entity" in err_desc or "can't parse" in err_desc:
                    f.seek(0)
                    data.pop("parse_mode", None)
                    r = sess.post(f"{TG}/sendDocument", data=data, files=files, timeout=60)
                    res = r.json()
                    if res.get("ok"):
                        res_obj = res.get("result", {})
                        doc_fid = (res_obj.get("document") or {}).get("file_id") or (res_obj.get("audio") or {}).get("file_id")
                        _last_upload_meta.file_id = doc_fid
                        _last_upload_meta.kind = "document"
                        return res_obj.get("message_id") or True
                return False
            res_obj = res.get("result", {})
            doc_fid = (res_obj.get("document") or {}).get("file_id") or (res_obj.get("audio") or {}).get("file_id")
            _last_upload_meta.file_id = doc_fid
            _last_upload_meta.kind = "document"
            return res_obj.get("message_id") or True
    except Exception as e:
        print("send_document exception:", e)
        return False


def send_photo(file_path, caption=None, reply_markup=None, chat_id=None):
    if not os.path.exists(file_path):
        print(f"send_photo error: {file_path} not found.")
        return False
    target_chat = str(chat_id or CHAT_ID).strip()
    clean_markup = sanitize_reply_markup(reply_markup)
    clean_caption = privacy_filter.sanitize_text(caption) if caption else None
    clean_fname = privacy_filter.sanitize_text(os.path.basename(file_path))
    try:
        sess = _get_tg_session()
        if sess is None:
            import requests as sess
        with open(file_path, "rb") as f:
            data = {"chat_id": target_chat}
            if clean_caption:
                data["caption"] = clean_caption[:1024]
                if _has_html_markup(clean_caption):
                    data["parse_mode"] = "HTML"
            if clean_markup:
                if isinstance(clean_markup, dict):
                    data["reply_markup"] = json.dumps(clean_markup)
                else:
                    data["reply_markup"] = str(clean_markup)
            mime = "image/png" if file_path.lower().endswith(".png") else "image/jpeg"
            files = {"photo": (clean_fname, f, mime)}
            r = sess.post(f"{TG}/sendPhoto", data=data, files=files, timeout=60)
            res = r.json()
            if not res.get("ok"):
                print("sendPhoto API notice (falling back to sendDocument):", res)
                return send_document(file_path, caption=caption, reply_markup=reply_markup, chat_id=chat_id)
            return res.get("result", {}).get("message_id") or True
    except Exception as e:
        print("send_photo exception:", e)
        return False


def send_audio(file_path, caption=None, title=None, performer=None, duration=None, reply_markup=None, chat_id=None):
    if not os.path.exists(file_path):
        print(f"send_audio error: {file_path} not found.")
        return False
    target_chat = str(chat_id or CHAT_ID).strip()
    clean_markup = sanitize_reply_markup(reply_markup)
    clean_caption = privacy_filter.sanitize_text(caption) if caption else None
    clean_title = privacy_filter.sanitize_text(title) if title else None
    clean_performer = privacy_filter.sanitize_text(performer) if performer else None
    try:
        sess = _get_tg_session()
        if sess is None:
            import requests as sess
        with open(file_path, "rb") as f:
            data = {"chat_id": target_chat, "parse_mode": "HTML"}
            if clean_caption:
                data["caption"] = clean_caption[:1024]
            if clean_title:
                data["title"] = clean_title[:64]
            if clean_performer:
                data["performer"] = clean_performer[:64]
            if duration:
                try:
                    data["duration"] = int(round(float(duration)))
                except Exception:
                    pass
            if clean_markup:
                if isinstance(clean_markup, dict):
                    data["reply_markup"] = json.dumps(clean_markup)
                else:
                    data["reply_markup"] = str(clean_markup)

            fn = os.path.basename(file_path)
            mime = "audio/mp4" if fn.lower().endswith((".m4a", ".aac")) else "audio/mpeg"
            files = {"audio": (fn, f, mime)}
            r = sess.post(f"{TG}/sendAudio", data=data, files=files, timeout=120)
            res = r.json()
            if not res.get("ok"):
                print("sendAudio API error:", res)
                err_desc = str(res.get("description", "")).lower()
                if "parse" in err_desc or "entity" in err_desc or "can't parse" in err_desc:
                    f.seek(0)
                    data.pop("parse_mode", None)
                    r = sess.post(f"{TG}/sendAudio", data=data, files=files, timeout=120)
                    res = r.json()
                    if res.get("ok"):
                        res_obj = res.get("result", {})
                        aud_fid = (res_obj.get("audio") or {}).get("file_id") or (res_obj.get("document") or {}).get("file_id")
                        _last_upload_meta.file_id = aud_fid
                        _last_upload_meta.kind = "audio"
                        return res_obj.get("message_id") or True
                return False
            res_obj = res.get("result", {})
            aud_fid = (res_obj.get("audio") or {}).get("file_id") or (res_obj.get("document") or {}).get("file_id")
            _last_upload_meta.file_id = aud_fid
            _last_upload_meta.kind = "audio"
            return res_obj.get("message_id") or True
    except Exception as e:
        print("send_audio exception:", e)
        return False


def send_audio_by_file_id(tg_file_id, kind="audio", caption=None, title=None, performer=None, duration=None, reply_markup=None, chat_id=None):
    """Instantly sends a previously uploaded audio part using its Telegram file_id (zero upload overhead)."""
    if not tg_file_id:
        return False
    target_chat = str(chat_id or CHAT_ID).strip()
    clean_markup = sanitize_reply_markup(reply_markup)
    clean_caption = privacy_filter.sanitize_text(caption) if caption else None
    clean_title = privacy_filter.sanitize_text(title) if title else None
    clean_performer = privacy_filter.sanitize_text(performer) if performer else None
    try:
        sess = _get_tg_session()
        if sess is None:
            import requests as sess
        endpoint = "sendDocument" if kind == "document" else "sendAudio"
        field_key = "document" if kind == "document" else "audio"
        data = {"chat_id": target_chat, field_key: tg_file_id, "parse_mode": "HTML"}
        if clean_caption:
            data["caption"] = clean_caption[:1024]
        if kind != "document":
            if clean_title:
                data["title"] = clean_title[:64]
            if clean_performer:
                data["performer"] = clean_performer[:64]
            if duration:
                try:
                    data["duration"] = int(round(float(duration)))
                except Exception:
                    pass
        if clean_markup:
            data["reply_markup"] = json.dumps(clean_markup) if isinstance(clean_markup, dict) else str(clean_markup)
        r = sess.post(f"{TG}/{endpoint}", data=data, timeout=20)
        res = r.json()
        if res.get("ok"):
            return res.get("result", {}).get("message_id") or True
        return False
    except Exception as e:
        print("send_audio_by_file_id exception:", e)
        return False



def get_updates(offset):
    try:
        url = f"{TG}/getUpdates?timeout=0&offset={offset}"
        return json.load(urllib.request.urlopen(url)).get("result", [])
    except Exception as e:
        print("getUpdates skipped (webhook is active):", e)
        return []


# ---------- Classroom ----------
def load_classroom(service):
    courses = service.courses().list(courseStates=["ACTIVE"]).execute().get("courses", [])
    if len(courses) <= 1:
        data = []
        for c in courses:
            works, anns = [], []
            try:
                works = service.courses().courseWork().list(courseId=c["id"]).execute().get("courseWork", [])
            except Exception as e:
                print("coursework error", c["name"], e)
            try:
                anns = service.courses().announcements().list(courseId=c["id"]).execute().get("announcements", [])
            except Exception as e:
                print("announcement error", c["name"], e)
            data.append((c, works, anns))
        return data

    real_creds = _extract_real_creds(service)
    use_tls = bool(real_creds and build is _ORIG_BUILD)

    def _fetch_work(c):
        cid = c["id"]
        cname = c.get("name", "")
        svc = build_google_service("classroom", "v1", creds=real_creds) if use_tls else service
        try:
            return svc.courses().courseWork().list(courseId=cid).execute().get("courseWork", [])
        except Exception as e:
            print("coursework error", cname, e)
            return []

    def _fetch_ann(c):
        cid = c["id"]
        cname = c.get("name", "")
        svc = build_google_service("classroom", "v1", creds=real_creds) if use_tls else service
        try:
            return svc.courses().announcements().list(courseId=cid).execute().get("announcements", [])
        except Exception as e:
            print("announcement error", cname, e)
            return []

    with ThreadPoolExecutor(max_workers=min(12, len(courses) * 2)) as ex:
        w_futs = [ex.submit(_fetch_work, c) for c in courses]
        a_futs = [ex.submit(_fetch_ann, c) for c in courses]
        return [(c, wf.result(), af.result()) for c, wf, af in zip(courses, w_futs, a_futs)]


def due_of(w):
    if "dueDate" not in w:
        return None
    d, t = w["dueDate"], w.get("dueTime", {})
    return dt.datetime(d["year"], d["month"], d["day"], t.get("hours", 0), t.get("minutes", 0),
                       tzinfo=dt.timezone.utc)


def fmt_due(when):
    return when.astimezone(CAIRO).strftime("%A %d %B %Y, %I:%M %p")


def w_text(w):
    return f"{w.get('title', '')} {w.get('description', '')}"


def materials_of(w):
    out = []
    for m in w.get("materials", []):
        for kind in ("driveFile", "link", "youtubeVideo", "form"):
            if kind in m:
                obj = m[kind].get("driveFile", m[kind])
                out.append(obj.get("title") or obj.get("url") or kind)
    return out


def new_post_alerts(data):
    items = []
    for c, works, anns in data:
        name = c["name"]
        for w in works:
            when = due_of(w)
            due = f"\nDue: {fmt_due(when)}" if when else ""
            items.append((w["id"], f"New assignment in {name}\n{w.get('title', '')}{due}\n{w.get('alternateLink', '')}"))
        for a in anns:
            items.append((a["id"], f"New announcement in {name}\n{a.get('text', '')[:500]}\n{a.get('alternateLink', '')}"))
    return items


# ---------- Auto-Refresh Engine (Classroom, Gmail, Calendar, Drive) ----------
_last_auto_refresh_time = 0
_auto_refresh_lock = threading.Lock()


def get_last_auto_refresh_time():
    global _last_auto_refresh_time
    return _last_auto_refresh_time


def load_seen():
    paths = [
        SEEN_FILE,
        os.path.join(tempfile.gettempdir(), "classroom_bot_seen.json")
    ]
    for p in paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
    return []


def save_seen(seen_list):
    if len(seen_list) > 1500:
        seen_list = seen_list[-1500:]
    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(seen_list, f)
            return
    except OSError:
        pass
    try:
        tmp_p = os.path.join(tempfile.gettempdir(), "classroom_bot_seen.json")
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump(seen_list, f)
    except Exception as e:
        print("save_seen notice:", e)


def run_auto_refresh(force=False, chat_id=None):
    """
    Automated 5-minute synchronization engine across:
    1. Google Classroom (assignments, announcements, coursework materials)
    2. Google Calendar (new quizzes, exams, upcoming events, and deadline reminders)
    3. Google Drive (new lecture audio recordings, newly uploaded lecture slides/PDFs)
    4. Gmail (new emails from professors/faculty with attachments)

    All top-level sources and per-course/per-folder queries execute concurrently via
    thread-local Google API clients while merging state deterministically on this thread.
    """
    global _last_auto_refresh_time
    target_chat = str(chat_id or CHAT_ID).strip()

    with _auto_refresh_lock:
        now = dt.datetime.now(dt.timezone.utc)
        now_ts = time.time()
        # Enforce 5 min throttle unless force=True
        if not force and (now_ts - _last_auto_refresh_time < 270):
            return {"status": "throttled", "elapsed": round(now_ts - _last_auto_refresh_time, 1)}

        _last_auto_refresh_time = now_ts

    stats = {"classroom": 0, "calendar": 0, "drive": 0, "gmail": 0, "reminders": 0}
    new_alerts = []

    try:
        creds = get_credentials()
    except Exception as e:
        print("Auto-refresh credentials error:", e)
        return {"status": "error", "error": str(e)}

    seen = load_seen()
    is_first_run = (len(seen) == 0)
    seen_set = set(seen)

    import recordings_manager

    base_monitored_folders = [
        ("1dNqNo3azbKjy51Xpn7IUPdPpjE3LrqVB", "Semester 5"),
        ("1_tHzuTP0uE3Vru5OBgpb36sd4yhiPh8x", "Pharma II Recordings"),
        ("1QQyz9riiQpWxg6YVnllHTTGKEOvlo6ZP", "Microbiology Recordings"),
        ("1Vw1Hr4Ypxdcu3EuJ00lpGlrEmo_akM5T", "Parasitology Recordings"),
        ("1TxU-SXAOtN0g6S0gL-SqR75s61nfJG5g", "Phytochemistry Recordings"),
        ("1jgPR1Zb10tfOQUBVFgU_kmpQXoFuDISm", "Dosage Forms 3 Recordings"),
        ("1ZDT8RT1vz2G-sLWv5I9DM_1a69TSaZ2U", "Community Pharmacy Recordings"),
        ("1kbXeM3K5yzs9OgKUWgfBWqcLAhX1uY1f", "Community Lectures")
    ]

    # Parallel Phase: Classroom + Calendar + Drive + Conditional Gmail
    def _collect_classroom():
        rows = []
        try:
            cls_svc = build_google_service("classroom", "v1", creds=creds)
            courses = cls_svc.courses().list(courseStates=["ACTIVE"]).execute().get("courses", [])

            def _scan_course(c):
                c_name = c.get("name", "Classroom")
                cid = c.get("id")
                svc = build_google_service("classroom", "v1", creds=creds) if build is _ORIG_BUILD else cls_svc
                works, anns, mats = [], [], []
                try:
                    works = svc.courses().courseWork().list(courseId=cid).execute().get("courseWork", [])
                except Exception as we:
                    print(f"Classroom coursework notice ({c_name}):", we)
                try:
                    anns = svc.courses().announcements().list(courseId=cid).execute().get("announcements", [])
                except Exception as ae:
                    print(f"Classroom announcement notice ({c_name}):", ae)
                try:
                    mats = svc.courses().courseWorkMaterials().list(courseId=cid).execute().get("courseWorkMaterial", [])
                except Exception:
                    pass
                return (c, works, anns, mats)

            if len(courses) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(courses))) as cex:
                    rows = list(cex.map(_scan_course, courses))
            else:
                rows = [_scan_course(c) for c in courses]
        except Exception as ce:
            print("Auto-refresh Classroom error:", ce)
        return rows

    def _collect_calendar():
        try:
            return from_calendar(creds, now)
        except Exception as cale:
            print("Auto-refresh Calendar error:", cale)
            return [], None

    def _collect_drive():
        folder_results = []
        try:
            drive_svc = build_google_service("drive", "v3", creds=creds)
            monitored_folders = list(base_monitored_folders)
            try:
                prem_monitored = premium_drive_manager.get_monitored_drive_folders(drive_svc)
                monitored_folders.extend(prem_monitored)
            except Exception as pe:
                print("Notice discovering monitored premium folders:", pe)
                monitored_folders.append(("1JGRDGgsQO9Bfq5uz_l9CIYFcbCz0cVfX", "Premium Files (Root)"))

            def _scan_folder(item):
                fold_id, fold_label = item
                svc = build_google_service("drive", "v3", creds=creds) if build is _ORIG_BUILD else drive_svc
                try:
                    q_drive = f"'{fold_id}' in parents and trashed = false"
                    d_resp = svc.files().list(
                        q=q_drive,
                        fields="files(id, name, mimeType, size, webViewLink, createdTime, modifiedTime)",
                        pageSize=100,
                    ).execute()
                    return (fold_id, fold_label, d_resp.get("files", []))
                except Exception as fe:
                    print(f"Drive folder scan notice ({fold_label}):", fe)
                    return (fold_id, fold_label, [])

            if len(monitored_folders) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(monitored_folders))) as dex:
                    folder_results = list(dex.map(_scan_folder, monitored_folders))
            else:
                folder_results = [_scan_folder(m) for m in monitored_folders]
            return drive_svc, folder_results
        except Exception as d_err:
            print("Auto-refresh Drive error:", d_err)
            return None, folder_results

    def _collect_gmail():
        out = []
        if not has_gmail_scope(creds):
            return out
        try:
            gmail = build_google_service("gmail", "v1", creds=creds)
            g_res = gmail.users().messages().list(userId="me", maxResults=10).execute()
            for m_stub in g_res.get("messages", []):
                mid = m_stub.get("id")
                g_id = f"gmail_{mid}"
                if g_id not in seen_set:
                    msg_full = None
                    if not is_first_run:
                        try:
                            msg_full = gmail.users().messages().get(userId="me", id=mid, format="full").execute()
                        except Exception as me:
                            print("Gmail message parse notice:", me)
                    out.append((mid, msg_full))
        except Exception as ge:
            _mark_gmail_forbidden_if_scope_err(ge)
        return out

    with ThreadPoolExecutor(max_workers=4) as top_ex:
        fut_cls = top_ex.submit(_collect_classroom)
        fut_cal = top_ex.submit(_collect_calendar)
        fut_drv = top_ex.submit(_collect_drive)
        fut_gml = top_ex.submit(_collect_gmail)

        cls_rows = fut_cls.result()
        cal_items, _cal_err = fut_cal.result()
        drive_svc, drive_folders_data = fut_drv.result()
        gmail_items = fut_gml.result()

    # Deterministic merge: 1. Google Classroom
    classroom_data = []
    for c, works, anns, mats in cls_rows:
        c_name = c.get("name", "Classroom")
        for w in works:
            item_id = f"work_{w['id']}"
            if item_id not in seen_set:
                seen.append(item_id)
                seen_set.add(item_id)
                stats["classroom"] += 1
                if not is_first_run:
                    when = due_of(w)
                    due_str = f"\n⏰ <b>Due:</b> {fmt_due(when)}" if when else ""
                    raw_link = w.get("alternateLink", "")
                    safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
                    link_str = f"\n🔗 <a href='{safe_link}'>Open Assignment</a>" if safe_link else ""
                    new_alerts.append(
                        f"📚 <b>New Classroom Assignment</b>\n"
                        f"📌 <b>Course:</b> {privacy_filter.sanitize_text(c_name)}\n"
                        f"📝 <b>Title:</b> {privacy_filter.sanitize_text(w.get('title', ''))}{due_str}{link_str}"
                    )
        for a in anns:
            item_id = f"ann_{a['id']}"
            if item_id not in seen_set:
                seen.append(item_id)
                seen_set.add(item_id)
                stats["classroom"] += 1
                if not is_first_run:
                    text_snip = privacy_filter.sanitize_text((a.get("text", "") or "").strip()[:350])
                    raw_link = a.get("alternateLink", "")
                    safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
                    link_str = f"\n🔗 <a href='{safe_link}'>Open Announcement</a>" if safe_link else ""
                    new_alerts.append(
                        f"📢 <b>New Classroom Announcement</b>\n"
                        f"📌 <b>Course:</b> {privacy_filter.sanitize_text(c_name)}\n"
                        f"📝 {text_snip}{link_str}"
                    )
        for m in mats:
            item_id = f"mat_{m['id']}"
            if item_id not in seen_set:
                seen.append(item_id)
                seen_set.add(item_id)
                stats["classroom"] += 1
                if not is_first_run:
                    m_title = privacy_filter.sanitize_text(m.get("title", "New Material"))
                    raw_link = m.get("alternateLink", "")
                    safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
                    link_str = f"\n🔗 <a href='{safe_link}'>View Material</a>" if safe_link else ""
                    new_alerts.append(
                        f"📁 <b>New Course Material Uploaded</b>\n"
                        f"📌 <b>Course:</b> {privacy_filter.sanitize_text(c_name)}\n"
                        f"📝 <b>Title:</b> {m_title}{link_str}"
                    )
        classroom_data.append((c, works, anns))

    # Deterministic merge: 2. Google Calendar & Reminders (reusing cal_items!)
    reminders_state = None
    try:
        for ev in cal_items:
            ev_id = f"cal_{ev.get('title')}_{ev.get('when').isoformat()}"
            if ev_id not in seen_set:
                seen.append(ev_id)
                seen_set.add(ev_id)
                stats["calendar"] += 1
                if not is_first_run:
                    alert_tuple = privacy_filter.format_safe_event_alert(ev, lang="en")
                    new_alerts.append(alert_tuple)

        if classroom_data:
            reminders_state = load_reminders()
            check_reminders(classroom_data, creds, now, reminders_state, cal_items=cal_items)
            save_reminders(reminders_state)
            stats["reminders"] += 1
    except Exception as cale:
        print("Auto-refresh Calendar error:", cale)

    # Deterministic merge: 3. Google Drive (plus single deferred premium refresh + zero-RTT recordings cache sync)
    has_new_recordings = False
    has_new_premium_files = False
    active_subscribers_cache = None
    folder_files_by_id = {}

    for fold_id, fold_label, files_list in drive_folders_data:
        folder_files_by_id[fold_id] = files_list
        for df in files_list:
            df_id = f"drive_{df['id']}"
            if df_id not in seen_set:
                seen.append(df_id)
                seen_set.add(df_id)
                stats["drive"] += 1
                fname = df.get("name", "Document")
                sz_bytes = int(df.get("size") or 0)
                sz_str = premium_drive_manager.format_size(sz_bytes) if sz_bytes > 0 else "PDF"
                raw_link = df.get("webViewLink") or f"https://drive.google.com/file/d/{df['id']}/view"
                safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
                link_str = f"\n🔗 <a href='{safe_link}'>Open in Google Drive</a>" if safe_link else ""
                is_audio = df.get("mimeType", "").startswith("audio/") or fname.lower().endswith((".m4a", ".mp3", ".wav", ".aac"))
                if fold_label.startswith("Premium Files"):
                    has_new_premium_files = True
                    if not is_first_run and fname.lower().endswith(".pdf"):
                        if active_subscribers_cache is None:
                            if reminders_state is None:
                                reminders_state = load_reminders()
                            active_subscribers_cache = get_active_reminder_subscribers(reminders_state)
                        m_fold = re.search(r"\((.*?)\)", fold_label)
                        raw_fold_name = m_fold.group(1) if m_fold else "Premium Files"
                        s_key = premium_drive_manager.map_folder_to_subject_key(raw_fold_name)
                        for s_chat in active_subscribers_cache:
                            if user_allowance_manager.is_premium_user(s_chat):
                                s_lang = i18n.get_user_lang(s_chat)
                                folder_disp = (
                                    i18n.get_subject_display_name(s_key, s_lang)
                                    if s_key
                                    else raw_fold_name
                                )
                                if s_lang == "ar":
                                    p_msg = (
                                        f"⭐ <b>ملف جديد متاح حصريًا لطلاب البريميوم</b>\n\n"
                                        f"📄 <b>الملف:</b> {privacy_filter.sanitize_text(fname)} ({sz_str})\n"
                                        f"📂 <b>المجلد:</b> {folder_disp}\n"
                                        f"{link_str}\n\n"
                                        f"💡 <i>تقدر تنزل الملف مباشرة من زر الملفات الحصرية في القائمة الرئيسية.</i>"
                                    )
                                else:
                                    p_msg = (
                                        f"⭐ <b>New Exclusive Premium File Available</b>\n\n"
                                        f"📄 <b>File:</b> {privacy_filter.sanitize_text(fname)} ({sz_str})\n"
                                        f"📂 <b>Folder:</b> {folder_disp}\n"
                                        f"{link_str}\n\n"
                                        f"💡 <i>Open the Premium menu in bot to download directly.</i>"
                                    )
                                try:
                                    send(p_msg, chat_id=s_chat)
                                except Exception as se:
                                    print(f"Error delivering premium alert to {s_chat}:", se)
                elif is_audio:
                    has_new_recordings = True
                    clean_t = recordings_manager.clean_recording_title(fname)
                    if not is_first_run:
                        rec_alert_markup = {
                            "inline_keyboard": [[
                                {"text": i18n.t("btn_transcribe_recording", "en"), "callback_data": f"rec_tr:{df['id']}"},
                                {"text": "🎧 Audio Options", "callback_data": f"rec:{df['id']}"},
                            ]]
                        }
                        new_alerts.append((
                            f"🎧 <b>New Lecture Recording Available</b>\n"
                            f"🏷️ <b>Title:</b> {privacy_filter.sanitize_text(clean_t)}\n"
                            f"📁 <b>File:</b> {privacy_filter.sanitize_text(fname)} ({sz_str})\n"
                            f"📂 <b>Category:</b> {privacy_filter.sanitize_text(fold_label)}"
                            f"{link_str}",
                            rec_alert_markup,
                        ))
                else:
                    if not is_first_run and fname.lower().endswith((".pdf", ".pptx")):
                        new_alerts.append(
                            f"📄 <b>New Lecture File Uploaded</b>\n"
                            f"📁 <b>File:</b> {privacy_filter.sanitize_text(fname)} ({sz_str})\n"
                            f"📂 <b>Category:</b> {privacy_filter.sanitize_text(fold_label)}"
                            f"{link_str}"
                        )

    if drive_svc is not None:
        if has_new_premium_files:
            try:
                premium_drive_manager.fetch_premium_tree(drive_svc, force_refresh=True)
            except Exception as pe:
                print("Notice updating premium drive cache:", pe)
        if has_new_recordings or force:
            try:
                recordings_manager.update_recordings_cache_batch(folder_files_by_id)
            except Exception as rexc:
                print("Notice updating recordings cache:", rexc)

    # Deterministic merge: 4. Gmail
    for mid, msg_full in gmail_items:
        g_id = f"gmail_{mid}"
        if g_id not in seen_set:
            seen.append(g_id)
            seen_set.add(g_id)
            stats["gmail"] += 1
            if not is_first_run and msg_full:
                try:
                    headers = {h["name"].lower(): h["value"] for h in msg_full.get("payload", {}).get("headers", [])}
                    from_hdr = privacy_filter.sanitize_text(headers.get("from", "Faculty"))
                    subj_hdr = privacy_filter.sanitize_text(headers.get("subject", "No subject"))
                    snip = privacy_filter.sanitize_text((msg_full.get("snippet", "") or "").strip()[:250])
                    new_alerts.append(
                        f"✉️ <b>New Faculty Email</b>\n"
                        f"👤 <b>From:</b> {from_hdr}\n"
                        f"📌 <b>Subject:</b> {subj_hdr}\n"
                        f"📝 {snip}\n"
                        f"🔗 <a href='https://mail.google.com/mail/u/0/#inbox/{mid}'>Open in Gmail</a>"
                    )
                except Exception as me:
                    print("Gmail message parse notice:", me)

    if stats["classroom"] or stats["drive"] or stats["gmail"]:
        invalidate_menu_candidate_cache()

    # Save updated seen state
    save_seen(seen)

    # Broadcast alerts to ALL active subscribers (not only owner / /refresh caller)
    recipients = []
    ok_sends = 0
    if new_alerts:
        if reminders_state is None:
            reminders_state = load_reminders()
        recipients = get_alert_broadcast_recipients(reminders_state, fallback_chat=target_chat)
        for alert in new_alerts:
            for s_chat in recipients:
                try:
                    if isinstance(alert, tuple) and len(alert) == 2:
                        res_id = send(alert[0], reply_markup=alert[1], chat_id=s_chat)
                    else:
                        res_id = send(alert, chat_id=s_chat)
                    if res_id is not None:
                        ok_sends += 1
                except Exception as se:
                    print("Error delivering alert to subscriber:", type(se).__name__)
                if len(recipients) > 5:
                    time.sleep(0.04)
        print(
            f"Auto-refresh broadcast: {len(new_alerts)} alert(s) to "
            f"{len(recipients)} subscriber(s) (ok_sends={ok_sends})"
        )

    return {
        "status": "ok",
        "alerts_count": len(new_alerts),
        "recipients_count": len(recipients),
        "ok_sends": ok_sends,
        "is_first_run": is_first_run,
        "stats": stats,
        "timestamp": now.isoformat()
    }


# ---------- AI ----------
LAST_AI_ERROR = ""


_AI_META = threading.local()


def get_last_ai_meta():
    """Thread-local metadata of the most recent ask_ai() call on THIS thread:
    {error_kind, error, finish_reason, model}. Safe to read right after ask_ai()."""
    return dict(getattr(_AI_META, "meta", None) or {})


def ask_ai(prompt, json_mode=False, timeout=None, max_tokens=None, max_retries=None):
    """Returns generated text or None. On None, get_last_ai_meta()["error_kind"] says why.

    timeout / max_tokens / max_retries are optional per-call bounds (used by the bounded
    practice-questions job); when omitted the behavior is unchanged.
    """
    global LAST_AI_ERROR
    LAST_AI_ERROR = ""
    meta = {"error_kind": None, "error": "", "finish_reason": None, "model": ""}
    _AI_META.meta = meta
    clean_prompt = privacy_filter.sanitize_ai_prompt(prompt)
    mgr = ai_resilience.get_ai_manager()
    try:
        extra = {}
        if timeout is not None:
            extra["timeout"] = timeout
        if max_tokens is not None:
            extra["max_tokens"] = max_tokens
        if max_retries is not None:
            extra["max_retries"] = max_retries
        res = mgr.ask_ai(clean_prompt, json_mode=json_mode, **extra)
        try:
            info = mgr.get_last_call_info()
            if isinstance(info, dict):
                meta["finish_reason"] = info.get("finish_reason")
                meta["model"] = str(info.get("model") or "")
        except Exception:
            pass
        if isinstance(res, str):
            res = privacy_filter.sanitize_ai_output(res)
        return res
    except ai_resilience.StructuredAIError as se:
        LAST_AI_ERROR = privacy_filter.sanitize_text(se.message)
        meta["error_kind"] = se.kind.value
        meta["error"] = LAST_AI_ERROR[:160]
        print(f"AI error ({se.kind.value}): {se.message}")
        return None
    except Exception as e:
        LAST_AI_ERROR = privacy_filter.sanitize_text(str(e))
        meta["error_kind"] = "unknown"
        meta["error"] = LAST_AI_ERROR[:160]
        print("AI error:", e)
        return None


def ask_ai_multimodal(parts, json_mode=False):
    global LAST_AI_ERROR
    LAST_AI_ERROR = ""
    clean_parts = []
    for p in parts:
        if isinstance(p, str):
            clean_parts.append(privacy_filter.sanitize_ai_prompt(p))
        else:
            clean_parts.append(p)
    mgr = ai_resilience.get_ai_manager()
    try:
        res = mgr.ask_ai_multimodal(clean_parts, json_mode=json_mode)
        if isinstance(res, str):
            res = privacy_filter.sanitize_ai_output(res)
        return res
    except ai_resilience.StructuredAIError as se:
        LAST_AI_ERROR = privacy_filter.sanitize_text(se.message)
        print(f"AI Multimodal error ({se.kind.value}): {se.message}")
        return None
    except Exception as e:
        LAST_AI_ERROR = privacy_filter.sanitize_text(str(e))
        print("AI Multimodal error:", e)
        return None




# ---------- /quiz ----------
DATE_RE = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b")


def posted_of(a):
    t = a.get("updateTime") or a.get("creationTime")
    return dt.datetime.fromisoformat(t.replace("Z", "+00:00")) if t else None


def from_assignments(data, now):
    out = []
    for c, works, _ in data:
        for w in works:
            when = due_of(w)
            has_time = "dueTime" in w
            if when and when > now and QUIZ_WORDS.search(w_text(w)):
                out.append({"when": when, "source": "Classroom assignment", "title": w.get("title", ""),
                            "course": c, "link": w.get("alternateLink", ""),
                            "details": w.get("description", ""), "materials": materials_of(w),
                            "all_day": False, "time_specified": has_time})
    return out


_ANN_AI_CACHE_LOCK = threading.Lock()
_ANN_AI_CACHE = {}  # {(today_str, cand_sig): found_list}


def from_announcements(data, now):
    cands = []
    for c, _, anns in data:
        for a in anns:
            p = posted_of(a)
            if QUIZ_WORDS.search(a.get("text", "")) and p and (now - p).days <= 45:
                cands.append((c, a, p))
    if not cands:
        return []
    out = []
    today = now.astimezone(CAIRO).strftime("%Y-%m-%d (%A)")
    cand_sig = tuple(
        (str(c.get("id", "")), str(a.get("id", "")), str(a.get("updateTime") or a.get("creationTime") or ""), (a.get("text", "") or "")[:120])
        for c, a, _ in cands
    )
    cache_key = (today, cand_sig)
    can_use_cache = (type(ask_ai).__name__ == "function" and ask_ai.__module__ == __name__)
    found = None
    if can_use_cache:
        with _ANN_AI_CACHE_LOCK:
            cached = _ANN_AI_CACHE.get(cache_key)
            if cached is not None:
                found = cached

    if found is None:
        listing = "\n\n".join(
            f"[{i}] Course: {c['name']}\nPosted: {p.astimezone(CAIRO):%Y-%m-%d %A}\nText: {a.get('text', '')[:1500]}"
            for i, (c, a, p) in enumerate(cands))
        prompt = f"""Today is {today}. Below are university course announcements (may be Arabic or English).
For every quiz, exam, test or midterm they announce, work out its date (use the posted date to resolve
words like "next Monday" or "tomorrow"; dates like 20/10 are day/month).
Return ONLY a JSON array of objects: {{"i": <announcement number>, "title": "<short name>",
"date": "YYYY-MM-DD", "time": "HH:MM" or null, "topics": "<topics/lectures mentioned or empty>"}}.
Skip quizzes whose date cannot be determined. Return [] if none.

{listing}"""
        raw = ask_ai(prompt, json_mode=True)
        if raw:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
                cleaned = re.sub(r"\s*```$", "", cleaned)
            try:
                found = json.loads(cleaned)
                if isinstance(found, dict):
                    for k in ("quizzes", "items", "results", "data"):
                        if isinstance(found.get(k), list):
                            found = found[k]
                            break
                if can_use_cache and isinstance(found, list):
                    with _ANN_AI_CACHE_LOCK:
                        if len(_ANN_AI_CACHE) > 8:
                            _ANN_AI_CACHE.clear()
                        _ANN_AI_CACHE[cache_key] = found
            except Exception as e:
                print("parse error:", e)
                found = None
    if found is not None:
        for q in found:
            try:
                c, a, p = cands[int(q["i"])]
                hh, mm = (q.get("time") or "09:00").split(":")[:2]
                y, mo, d = map(int, q["date"].split("-"))
                when = dt.datetime(y, mo, d, int(hh), int(mm), tzinfo=CAIRO)
                out.append({"when": when, "source": "Classroom announcement", "title": q.get("title") or "Quiz",
                            "course": c, "link": a.get("alternateLink", ""),
                            "details": (q.get("topics") or "") + "\n" + a.get("text", "")[:1500], "materials": [],
                            "all_day": False, "time_specified": bool(q.get("time"))})
            except Exception as e:
                print("bad AI item:", q, e)
    else:
        # Fallback without AI: look for day/month dates in the text
        for c, a, p in cands:
            for m in DATE_RE.finditer(a.get("text", "")):
                d, mo = int(m.group(1)), int(m.group(2))
                y = int(m.group(3)) if m.group(3) else p.year
                if y < 100:
                    y += 2000
                try:
                    when = dt.datetime(y, mo, d, 9, 0, tzinfo=CAIRO)
                except ValueError:
                    continue
                if not m.group(3) and when < p - dt.timedelta(days=1):
                    when = when.replace(year=y + 1)
                out.append({"when": when, "source": "Classroom announcement", "title": "Quiz (from announcement)",
                            "course": c, "link": a.get("alternateLink", ""),
                            "details": a.get("text", "")[:1500], "materials": [],
                            "all_day": False, "time_specified": False})
    return [q for q in out if q["when"] > now]


def from_calendar(creds, now):
    out = []
    cal_error = None
    try:
        cal = build_google_service("calendar", "v3", creds=creds)
        cals = cal.calendarList().list().execute().get("items", [])
    except Exception as e:
        err_str = str(e)
        print("calendar unavailable:", err_str)
        if "accessNotConfigured" in err_str or "Google Calendar API has not been used" in err_str:
            cal_error = "Google Calendar API is disabled in Google Cloud Console."
        else:
            cal_error = f"Google Calendar error: {err_str[:80]}"
        return out, cal_error
    tmax = now + dt.timedelta(days=90)

    def _fetch_cal_events(ci):
        svc = build_google_service("calendar", "v3", creds=creds) if build is _ORIG_BUILD else cal
        try:
            return svc.events().list(
                calendarId=ci["id"], timeMin=now.isoformat(), timeMax=tmax.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=100
            ).execute().get("items", [])
        except Exception as e:
            print("calendar error", ci.get("summary"), e)
            return []

    if len(cals) > 1:
        with ThreadPoolExecutor(max_workers=min(6, len(cals))) as ex:
            all_evs = list(ex.map(_fetch_cal_events, cals))
    else:
        all_evs = [_fetch_cal_events(ci) for ci in cals]

    for evs in all_evs:
        for ev in evs:
            text = f"{ev.get('summary', '')} {ev.get('description', '')}"
            if not QUIZ_WORDS.search(text):
                continue
            st = ev.get("start", {})
            end = ev.get("end", {})
            is_all_day = False
            if "date" in st:
                y, mo, d = map(int, st["date"].split("-"))
                when = dt.datetime(y, mo, d, 9, 0, tzinfo=CAIRO)
                is_all_day = True
            elif "dateTime" in st:
                when = dt.datetime.fromisoformat(st["dateTime"].replace("Z", "+00:00"))
                if "dateTime" in end:
                    end_dt = dt.datetime.fromisoformat(end["dateTime"].replace("Z", "+00:00"))
                    if (end_dt - when).total_seconds() == 86400 and when.hour == 0 and when.minute == 0:
                        is_all_day = True
            else:
                continue

            if when.tzinfo is None:
                when = when.replace(tzinfo=CAIRO)
            if when <= now:
                continue
            out.append({"when": when, "source": "Google Calendar",
                        "title": privacy_filter.sanitize_text(ev.get("summary", "Quiz")),
                        "course": None, "link": ev.get("htmlLink", ""),
                        "details": privacy_filter.sanitize_text(ev.get("description", "") or ""),
                        "materials": [],
                        "all_day": is_all_day, "time_specified": not is_all_day})
    return out, None


def is_email(s):
    return bool(s and "@" in str(s) and "." in str(s).split("@")[-1])


def clean_assessment_name(name):
    if not name:
        return ""
    if name.isupper():
        words = []
        for w in name.split():
            if re.fullmatch(r"[IVXLCDM]+", w):
                words.append(w)
            elif w == "+":
                words.append("+")
            else:
                words.append(w.capitalize())
        return " ".join(words)
    return name


def split_quiz_title(title, course_name=""):
    title = (title or "").strip()
    if course_name and (is_email(course_name) or privacy_filter.is_owner_identity_string(course_name)):
        course_name = ""

    for delim in [":", " — ", " – ", " - ", " | "]:
        if delim in title:
            parts = [p.strip() for p in title.split(delim, 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                p1, p2 = parts[0], parts[1]
                if QUIZ_WORDS.search(p1) and not QUIZ_WORDS.search(p2):
                    return privacy_filter.sanitize_text(p2), clean_assessment_name(privacy_filter.sanitize_text(p1))
                if QUIZ_WORDS.search(p2) and not QUIZ_WORDS.search(p1):
                    return privacy_filter.sanitize_text(p1), clean_assessment_name(privacy_filter.sanitize_text(p2))
                if QUIZ_WORDS.search(p1):
                    return privacy_filter.sanitize_text(p2), clean_assessment_name(privacy_filter.sanitize_text(p1))

    if course_name and not is_email(course_name) and not privacy_filter.is_owner_identity_string(course_name):
        return privacy_filter.sanitize_text(course_name), clean_assessment_name(privacy_filter.sanitize_text(title))

    return "", clean_assessment_name(privacy_filter.sanitize_text(title))


_AR_DAYS = {
    "Mon": "الإثنين", "Tue": "الثلاثاء", "Wed": "الأربعاء",
    "Thu": "الخميس", "Fri": "الجمعة", "Sat": "السبت", "Sun": "الأحد",
}
_AR_MONTHS = {
    "Jan": "يناير", "Feb": "فبراير", "Mar": "مارس", "Apr": "أبريل",
    "May": "مايو", "Jun": "يونيو", "Jul": "يوليو", "Aug": "أغسطس",
    "Sep": "سبتمبر", "Oct": "أكتوبر", "Nov": "نوفمبر", "Dec": "ديسمبر",
}


def format_quiz_date(when, now, lang="en"):
    when_c = when.astimezone(CAIRO)
    now_c = now.astimezone(CAIRO)
    if lang == "ar":
        day_ar = _AR_DAYS.get(when_c.strftime("%a"), when_c.strftime("%a"))
        mon_ar = _AR_MONTHS.get(when_c.strftime("%b"), when_c.strftime("%b"))
        base = f"{day_ar}، {when_c.day} {mon_ar}"
    else:
        base = f"{when_c.strftime('%a')}, {when_c.day} {when_c.strftime('%b')}"
    if when_c.year != now_c.year:
        base += f" {when_c.year}"
    return base


def format_countdown(when, now, lang="en"):
    when_c = when.astimezone(CAIRO)
    now_c = now.astimezone(CAIRO)
    total_secs = (when_c - now_c).total_seconds()
    if total_secs <= 0:
        return "شغال دلوقتي" if lang == "ar" else "Happening now"

    days_diff = (when_c.date() - now_c.date()).days
    total_hours = total_secs / 3600.0

    if total_hours < 1.0:
        mins = max(1, round(total_secs / 60))
        if lang == "ar":
            return f"بعد {mins} {'دقيقة' if mins == 1 else 'دقائق' if mins <= 10 else 'دقيقة'}"
        return f"In {mins} minute{'s' if mins != 1 else ''}"
    elif total_hours < 24.0 and days_diff <= 1:
        hours = round(total_hours)
        if days_diff == 1 and hours >= 18:
            return "بكرة" if lang == "ar" else "Tomorrow"
        if lang == "ar":
            return f"بعد {hours} {'ساعة' if hours == 1 else 'ساعات' if hours <= 10 else 'ساعة'}"
        return f"In {hours} hour{'s' if hours != 1 else ''}"
    elif days_diff == 1:
        return "بكرة" if lang == "ar" else "Tomorrow"
    else:
        if lang == "ar":
            return f"بعد {days_diff} {'أيام' if days_diff <= 10 else 'يوم'}"
        return f"In {days_diff} days"


def format_time_str(q):
    if q.get("all_day"):
        return "All day"
    if q.get("time_specified") is False:
        return "Time not specified"
    when_c = q["when"].astimezone(CAIRO)
    return when_c.strftime("%I:%M %p")


def quiz_reply(data, creds, lang="en"):
    now = dt.datetime.now(dt.timezone.utc)
    prefetched = getattr(_CAL_PREFETCH_TLS, "cal_res", None)
    _CAL_PREFETCH_TLS.cal_res = None
    if prefetched is not None and prefetched[0] == id(creds) and (time.monotonic() - prefetched[1]) < 30.0:
        cal_items, cal_err = prefetched[2]
        quizzes = from_assignments(data, now) + from_announcements(data, now) + cal_items
    else:
        with ThreadPoolExecutor(max_workers=2) as qex:
            fut_cal = qex.submit(from_calendar, creds, now)
            fut_ann = qex.submit(from_announcements, data, now)
            assigns = from_assignments(data, now)
            cal_items, cal_err = fut_cal.result()
            anns = fut_ann.result()
        quizzes = assigns + anns + cal_items
    quizzes.sort(key=lambda q: q["when"])
    # Drop near-duplicates (same day, similar title)
    uniq = []
    for q in quizzes:
        if not any(abs((q["when"] - u["when"]).total_seconds()) < 86400 and
                   (q["title"].lower()[:12] in u["title"].lower() or u["title"].lower()[:12] in q["title"].lower())
                   for u in uniq):
            uniq.append(q)
    quizzes = uniq

    if not quizzes:
        upcoming = sorted(((due_of(w), c, w) for c, ws, _ in data for w in ws
                           if due_of(w) and due_of(w) > now), key=lambda x: x[0])
        if not upcoming:
            no_q_msg = "مفيش أي كويزات قادمة في الكلاس روم أو التقويم." if lang == "ar" else "No upcoming quizzes found in Classroom assignments, announcements, or Google Calendar."
            return no_q_msg, None

        when, c, w = upcoming[0]
        has_time = "dueTime" in w
        when_c = when.astimezone(CAIRO)
        t_not_spec = "الوقت مش محدد" if lang == "ar" else "Time not specified"
        t_str = f"{when_c.strftime('%I:%M %p')} · Cairo" if has_time else t_not_spec
        date_str = format_quiz_date(when, now, lang=lang)
        countdown = format_countdown(when, now, lang=lang)

        hdr = "📌 أقرب موعد تسليم" if lang == "ar" else "📌 Nearest deadline"
        note = "ℹ️ مفيش كويزات قادمة. ده أقرب موعد تسليم عندك." if lang == "ar" else "ℹ️ No upcoming quizzes found. Showing your nearest assignment deadline instead."
        lines = [
            hdr,
            "",
            f"💊 {privacy_filter.sanitize_text(c['name'])}",
            f"📝 {privacy_filter.sanitize_text(w.get('title', 'Assignment'))}",
            "",
            f"📅 {date_str}",
            f"⏰ {t_str}",
            f"⏳ {countdown}",
            "",
            note,
        ]
        if cal_err:
            lines.append(f"\n⚠️ Note: {cal_err}")
        btn_link = (w.get("alternateLink") or "").strip()
        safe_btn_link = privacy_filter.inspect_and_sanitize_link(btn_link)
        markup = None
        if safe_btn_link:
            oc_btn = "📚 فتح Classroom" if lang == "ar" else "📚 Open Classroom"
            markup = {"inline_keyboard": [[{"text": oc_btn, "url": safe_btn_link}]]}
        return "\n".join(lines), markup

    q = quizzes[0]
    c_name = q["course"]["name"] if q.get("course") else ""
    subject, assessment = split_quiz_title(q["title"], c_name)
    if not subject and not assessment:
        assessment = q["title"]

    q_hdr = "🎯 كويزك الجاي" if lang == "ar" else "🎯 Your next quiz"
    lines = [q_hdr, ""]
    if subject and assessment:
        lines.append(f"💊 {subject}")
        lines.append(f"📝 {assessment}")
    elif subject:
        lines.append(f"💊 {subject}")
    else:
        lines.append(f"📝 {assessment}")

    lines.append("")
    lines.append(f"📅 {format_quiz_date(q['when'], now, lang=lang)}")

    time_val = format_time_str(q)
    if time_val == "All day":
        lines.append("⏰ طوال اليوم" if lang == "ar" else "⏰ All day")
    elif time_val == "Time not specified":
        lines.append("⏰ الوقت مش محدد" if lang == "ar" else "⏰ Time not specified")
    else:
        lines.append(f"⏰ {time_val} · Cairo")

    lines.append(f"⏳ {format_countdown(q['when'], now, lang=lang)}")

    if len(quizzes) > 1:
        lines.append("")
        lines.append("📚 الكويزات اللي بعد كده" if lang == "ar" else "📚 Coming next")
        for o in quizzes[1:4]:
            o_cname = o["course"]["name"] if o.get("course") else ""
            o_sub, o_ass = split_quiz_title(o["title"], o_cname)
            if o_sub and o_ass:
                label = f"{o_sub} ({o_ass})"
            elif o_sub:
                label = o_sub
            else:
                label = o_ass or o["title"]
            o_date = format_quiz_date(o["when"], now, lang=lang)
            o_time = format_time_str(o)
            lines.append(f"• {label} — {o_date} · {o_time}")

    lines.append("")
    lines.append("بالتوفيق يا بطل! 💪" if lang == "ar" else "You’ve got this! 💪")

    link = (q.get("link") or "").strip()
    safe_link = privacy_filter.inspect_and_sanitize_link(link)
    markup = None
    if safe_link:
        is_cal = "calendar" in q.get("source", "").lower() or "calendar.google.com" in safe_link
        if lang == "ar":
            btn_text = "📅 فتح الموعد" if is_cal else "📚 فتح Classroom"
        else:
            btn_text = "📅 Open event" if is_cal else "📚 Open Classroom"
        markup = {"inline_keyboard": [[{"text": btn_text, "url": safe_link}]]}

    return "\n".join(lines), markup



def _sanitize_reminder_id(raw_id: str) -> str:
    """
    Ensures reminder tracking keys never leak Google Calendar '?eid=' base64 owner-email URLs
    into reminders.json on the public repository.
    """
    import hashlib
    s = str(raw_id or "").strip()
    if not s:
        return "item:unknown"
    if s.startswith(("http://", "https://")):
        safe_url = privacy_filter.inspect_and_sanitize_link(s)
        if safe_url:
            return safe_url
        digest = hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]
        return f"cal:{digest}"
    return privacy_filter.sanitize_text(s)


def _scrub_reminders_sent_map(sent_dict: dict) -> dict:
    """Migrates any legacy unsanitized Calendar URL keys to privacy-safe hashed keys while preserving sent_to history."""
    if not isinstance(sent_dict, dict):
        return {}
    cleaned = {}
    for raw_k, rec in sent_dict.items():
        safe_k = _sanitize_reminder_id(raw_k)
        if not isinstance(rec, dict):
            continue
        safe_rec = dict(rec)
        if "title" in safe_rec:
            safe_rec["title"] = privacy_filter.sanitize_text(str(safe_rec["title"]))
        if safe_k in cleaned:
            existing_st = cleaned[safe_k].setdefault("sent_to", {})
            for uid_k, wins in (safe_rec.get("sent_to") or {}).items():
                cur_w = existing_st.setdefault(uid_k, [])
                for w in (wins or []):
                    if w not in cur_w:
                        cur_w.append(w)
        else:
            cleaned[safe_k] = safe_rec
    return cleaned


SUBSCRIBER_SYNC_WORKFLOW = "sync_subscriber.yml"
SUBSCRIBER_SYNC_TMP_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_synced_subs.json")
_RE_TG_CHAT_ID = re.compile(r"^-?\d{5,20}$")
_subscriber_sync_lock = threading.Lock()


def _load_json_dict(path):
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _parse_extra_broadcast_chat_ids():
    raw_parts = [
        os.environ.get("BROADCAST_CHAT_ID", ""),
        os.environ.get("EXTRA_CHAT_IDS", ""),
    ]
    out = []
    seen_ids = set()
    for raw in raw_parts:
        for tok in str(raw or "").split(","):
            cid = tok.strip()
            if cid and _RE_TG_CHAT_ID.match(cid) and cid not in seen_ids:
                seen_ids.add(cid)
                out.append(cid)
    return out


def sync_subscriber_to_github(chat_id, enabled=True, opener=None):
    """Persist a subscriber state change from read-only serverless runtimes (Vercel)
    to reminders.json via the lightweight sync_subscriber.yml workflow_dispatch.
    Never raises and never logs tokens or raw subscriber IDs."""
    cid = str(chat_id or "").strip()
    if not cid or not _RE_TG_CHAT_ID.match(cid):
        return False, "invalid_chat_id"
    token = (os.environ.get("GH_DISPATCH_TOKEN") or "").strip()
    if not token:
        return False, "not_configured"
    if not (os.environ.get("VERCEL") or os.environ.get("SUBSCRIBER_SYNC_FORCE") == "1"):
        return False, "skipped_non_serverless"

    eff_enabled = bool(enabled)
    with _subscriber_sync_lock:
        # Check bundled reminders.json and local /tmp sync cache to avoid duplicate dispatches
        synced_cache = _load_json_dict(SUBSCRIBER_SYNC_TMP_FILE) or {}
        if cid in synced_cache and bool(synced_cache[cid]) == eff_enabled:
            return False, "already_synced"
        if cid not in synced_cache:
            base_rem = _load_json_dict(REMINDERS_FILE) or {}
            base_sub = (base_rem.get("subscribers") or {}).get(cid)
            if isinstance(base_sub, dict) and bool(base_sub.get("enabled", True)) == eff_enabled:
                return False, "already_persisted"

        repo = (os.environ.get("GH_REPO") or "ahmed3ozgy123-eng/classroom-bot").strip()
        ref = (os.environ.get("GH_REF") or "main").strip()
        url = f"https://api.github.com/repos/{repo}/actions/workflows/{SUBSCRIBER_SYNC_WORKFLOW}/dispatches"
        body = json.dumps({
            "ref": ref,
            "inputs": {
                "chat_id": cid,
                "enabled": "true" if eff_enabled else "false",
            },
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ClassroomBot/1.0",
            "Content-Type": "application/json",
        })
        try:
            with (opener or urllib.request.urlopen)(req, timeout=4) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
            if code in (200, 204):
                synced_cache[cid] = eff_enabled
                try:
                    with open(SUBSCRIBER_SYNC_TMP_FILE, "w", encoding="utf-8") as f:
                        json.dump(synced_cache, f)
                except Exception:
                    pass
                print("sync_subscriber_to_github: dispatched")
                return True, "ok"
            print(f"sync_subscriber_to_github notice: http_{code}")
            return False, f"http_{code}"
        except urllib.error.HTTPError as e:
            print(f"sync_subscriber_to_github notice: http_{e.code}")
            return False, f"http_{e.code}"
        except Exception as e:
            print(f"sync_subscriber_to_github notice: network ({type(e).__name__})")
            return False, "network"


# ---------- Reminders ----------
def load_reminders():
    rem = {"enabled": True, "subscribers": {}, "sent": {}}
    base_data = _load_json_dict(REMINDERS_FILE)
    tmp_data = _load_json_dict(REMINDERS_TMP_FILE)

    if base_data and tmp_data:
        try:
            use_tmp_overlay = os.path.getmtime(REMINDERS_TMP_FILE) >= os.path.getmtime(REMINDERS_FILE)
        except OSError:
            use_tmp_overlay = False
        if use_tmp_overlay:
            merged_subs = {}
            if isinstance(base_data.get("subscribers"), dict):
                merged_subs.update(base_data["subscribers"])
            if isinstance(tmp_data.get("subscribers"), dict):
                merged_subs.update(tmp_data["subscribers"])
            rem.update(base_data)
            rem.update(tmp_data)
            rem["subscribers"] = merged_subs
        else:
            rem.update(base_data)
    elif base_data:
        rem.update(base_data)
    elif tmp_data:
        rem.update(tmp_data)

    if not isinstance(rem.get("subscribers"), dict):
        rem["subscribers"] = {}
    rem["sent"] = _scrub_reminders_sent_map(rem.get("sent"))

    # Auto-seed subscribers from CHAT_ID and state.json so all known users receive reminders
    subs = rem["subscribers"]
    if CHAT_ID:
        cid_str = str(CHAT_ID).strip()
        if cid_str and cid_str not in subs:
            subs[cid_str] = {"enabled": True}

    try:
        if os.path.exists(NAV_STATE_FILE):
            with open(NAV_STATE_FILE, "r", encoding="utf-8") as sf:
                sdata = json.load(sf)
                if isinstance(sdata, dict):
                    for u_k in sdata.get("user_languages", {}).keys():
                        u_str = str(u_k).strip()
                        if u_str and u_str not in subs:
                            subs[u_str] = {"enabled": True}
                    for c_k in sdata.get("active_menus", {}).keys():
                        c_str = str(c_k).strip()
                        if c_str and c_str not in subs:
                            subs[c_str] = {"enabled": True}
    except Exception:
        pass

    return rem


def save_reminders(rem):
    if isinstance(rem, dict) and "sent" in rem:
        rem["sent"] = _scrub_reminders_sent_map(rem.get("sent"))
    with _reminders_lock:
        try:
            with open(REMINDERS_FILE, "w", encoding="utf-8") as f:
                json.dump(rem, f, indent=2)
                return True
        except OSError:
            pass
        try:
            with open(REMINDERS_TMP_FILE, "w", encoding="utf-8") as f:
                json.dump(rem, f, indent=2)
        except Exception as e:
            print("save_reminders error:", e)
        return False


def register_reminder_subscriber(chat_id, user_id=None, enabled=None):
    cid = str(chat_id or user_id or "").strip()
    if not cid:
        return
    rem = load_reminders()
    subs = rem.setdefault("subscribers", {})
    sub = subs.setdefault(cid, {})
    if enabled is not None:
        sub["enabled"] = bool(enabled)
    elif "enabled" not in sub:
        sub["enabled"] = True
    sub["last_seen"] = time.time()
    eff_enabled = bool(sub["enabled"])
    wrote_main = save_reminders(rem)
    if (not wrote_main) or os.environ.get("VERCEL") or os.environ.get("SUBSCRIBER_SYNC_FORCE") == "1":
        sync_subscriber_to_github(cid, enabled=eff_enabled)


def is_user_reminders_enabled(chat_id):
    cid = str(chat_id or "").strip()
    rem = load_reminders()
    if not rem.get("enabled", True):
        return False
    subs = rem.get("subscribers", {})
    if cid in subs and isinstance(subs[cid], dict):
        return subs[cid].get("enabled", True)
    # Default to True for all users
    return True


def set_user_reminders_enabled(chat_id, enabled: bool):
    cid = str(chat_id or "").strip()
    if not cid:
        return
    rem = load_reminders()
    subs = rem.setdefault("subscribers", {})
    sub = subs.setdefault(cid, {})
    sub["enabled"] = bool(enabled)
    sub["updated_at"] = time.time()
    wrote_main = save_reminders(rem)
    if (not wrote_main) or os.environ.get("VERCEL") or os.environ.get("SUBSCRIBER_SYNC_FORCE") == "1":
        sync_subscriber_to_github(cid, enabled=bool(enabled))


def get_active_reminder_subscribers(rem_state):
    if not rem_state.get("enabled", True):
        return []
    subs = rem_state.get("subscribers", {})
    active = []
    for cid, s_info in subs.items():
        if isinstance(s_info, dict) and s_info.get("enabled", True):
            active.append(str(cid))
    if CHAT_ID:
        cid_str = str(CHAT_ID).strip()
        if cid_str:
            owner_sub = subs.get(cid_str)
            if not isinstance(owner_sub, dict) or owner_sub.get("enabled", True):
                if cid_str not in active:
                    active.append(cid_str)
    return sorted(list(set(active)))


def get_alert_broadcast_recipients(rem_state=None, fallback_chat=None):
    """Returns deduplicated active recipients for Classroom/Drive/Calendar/Gmail alerts.
    Respects global kill-switch and per-user opt-out; also includes optional
    BROADCAST_CHAT_ID / EXTRA_CHAT_IDS env vars if configured."""
    if rem_state is None:
        rem_state = load_reminders()
    if not rem_state.get("enabled", True):
        return []
    subs = rem_state.get("subscribers") or {}
    active = set(get_active_reminder_subscribers(rem_state))
    for extra_cid in _parse_extra_broadcast_chat_ids():
        sub_info = subs.get(extra_cid)
        if not isinstance(sub_info, dict) or sub_info.get("enabled", True):
            active.add(extra_cid)
    if not active and fallback_chat:
        fb = str(fallback_chat).strip()
        if fb:
            sub_info = subs.get(fb)
            if not isinstance(sub_info, dict) or sub_info.get("enabled", True):
                active.add(fb)
    return sorted(active)


def format_reminder(item, window, hours_left, lang="en"):
    icon = "🚨" if window == "2h" else "⏰"
    course_display = item.get("course_name") or ("(بدون كورس)" if lang == "ar" else "(no course)")
    if is_email(course_display) or privacy_filter.is_owner_identity_string(course_display):
        course_display = "(بدون كورس)" if lang == "ar" else "(no course)"

    if lang == "ar":
        kind_label = "كويز أو امتحان" if item["kind"] == "quiz" else "موعد تسليم تكليف"
        urgency = "عاجل" if window == "2h" else "قادم"
        time_approx = f"خلال ~{hours_left:.1f} ساعة" if hours_left >= 1.0 else f"خلال ~{max(1, int(hours_left * 60))} دقيقة"
        window_txt = "ساعتين" if window == "2h" else "24 ساعة"
        msg = (
            f"{icon} <b>تنبيه {urgency}: {kind_label}</b> (باقي ~{window_txt})\n"
            f"• <b>العنصر:</b> {privacy_filter.sanitize_text(item['title'])}\n"
            f"• <b>المادة:</b> {privacy_filter.sanitize_text(course_display)}\n"
            f"• <b>الميعاد:</b> {fmt_due(item['when'])} ({time_approx})\n"
        )
        if item.get("link"):
            safe_link = privacy_filter.inspect_and_sanitize_link(item["link"])
            if safe_link:
                msg += f"• <b>الرابط:</b> {safe_link}"
    else:
        kind_label = "Quiz / Exam" if item["kind"] == "quiz" else "Assignment Deadline"
        urgency = "Urgent" if window == "2h" else "Upcoming"
        time_approx = f"in ~{hours_left:.1f} hours" if hours_left >= 1.0 else f"in ~{max(1, int(hours_left * 60))} minutes"
        msg = (
            f"{icon} <b>{urgency} {kind_label}</b> (~{window} left)\n"
            f"• <b>Item:</b> {privacy_filter.sanitize_text(item['title'])}\n"
            f"• <b>Course:</b> {privacy_filter.sanitize_text(course_display)}\n"
            f"• <b>Due / Starts:</b> {fmt_due(item['when'])} ({time_approx})\n"
        )
        if item.get("link"):
            safe_link = privacy_filter.inspect_and_sanitize_link(item["link"])
            if safe_link:
                msg += f"• <b>Link:</b> {safe_link}"
    return privacy_filter.sanitize_text(msg).strip()


def show_reminders_menu(message_id=None, chat_id=None, user_id=None):
    cid = str(chat_id or user_id or CHAT_ID).strip()
    uid = str(user_id or chat_id or cid).strip()
    lang = i18n.get_user_lang(uid)
    is_on = is_user_reminders_enabled(cid)
    status = i18n.t("enabled", lang) if is_on else i18n.t("disabled", lang)
    toggle_data = "reminders:off" if is_on else "reminders:on"
    toggle_txt = ("🔕 إيقاف التنبيهات" if is_on else "🔔 تفعيل التنبيهات") if lang == "ar" else ("🔕 Turn Off Reminders" if is_on else "🔔 Turn On Reminders")
    markup = {
        "inline_keyboard": [
            [{"text": toggle_txt, "callback_data": toggle_data}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }
    show_screen(cid, i18n.t("reminders_status", lang, status=status), markup, incoming_message_id=message_id)


def check_reminders(data, creds, now, rem_state, cal_items=None):
    if not rem_state.get("enabled", True):
        return

    sent = rem_state.setdefault("sent", {})

    # 1. Collect quizzes from Calendar, announcements, and assignments
    if cal_items is None:
        cal_items, _ = from_calendar(creds, now)
    raw_quizzes = from_assignments(data, now) + from_announcements(data, now) + cal_items
    raw_quizzes.sort(key=lambda q: q["when"])

    # Near-duplicate deduplication (same day, similar title)
    uniq_quizzes = []
    for q in raw_quizzes:
        if not any(abs((q["when"] - u["when"]).total_seconds()) < 86400 and
                   (q["title"].lower()[:12] in u["title"].lower() or u["title"].lower()[:12] in q["title"].lower())
                   for u in uniq_quizzes):
            uniq_quizzes.append(q)

    items = []
    for q in uniq_quizzes:
        course_name = q["course"]["name"] if q.get("course") else ""
        if not course_name or is_email(course_name) or privacy_filter.is_owner_identity_string(course_name):
            course_name = ""
        raw_q_id = q.get("link") or f"quiz:{q['title'][:25]}:{q['when'].isoformat()}"
        q_id = _sanitize_reminder_id(raw_q_id)
        items.append({
            "kind": "quiz",
            "id": q_id,
            "title": privacy_filter.sanitize_text(q["title"]),
            "course_name": course_name,
            "when": q["when"],
            "link": q.get("link", ""),
        })

    # 2. Collect regular Classroom assignments (skip if already captured in uniq_quizzes)
    for c, works, _ in data:
        for w in works:
            when = due_of(w)
            if not when or when <= now:
                continue
            w_link = w.get("alternateLink", "")
            w_title = w.get("title", "Assignment")
            if any(w_link and w_link == q.get("link") or
                   (abs((when - q["when"]).total_seconds()) < 86400 and
                    (w_title.lower()[:12] in q["title"].lower() or q["title"].lower()[:12] in w_title.lower()))
                   for q in uniq_quizzes):
                continue
            items.append({
                "kind": "assignment",
                "id": f"assignment:{w['id']}",
                "title": w_title,
                "course_name": c["name"],
                "when": when,
                "link": w_link,
            })

    # 3. Check each item against reminder thresholds (~24h and ~2h) for ALL active subscribers
    active_subscribers = get_active_reminder_subscribers(rem_state)
    if not active_subscribers:
        return

    for item in items:
        when = item["when"]
        if when <= now:
            continue

        hours_left = (when - now).total_seconds() / 3600.0
        item_id = item["id"]
        deadline_iso = when.isoformat()

        record = sent.get(item_id)
        if record:
            # If deadline changed, reset sent windows for the new date
            if record.get("deadline") != deadline_iso:
                record["deadline"] = deadline_iso
                record["windows"] = []
                record["sent_to"] = {}
        else:
            record = {"deadline": deadline_iso, "windows": [], "sent_to": {}}
            sent[item_id] = record

        sent_to = record.setdefault("sent_to", {})
        legacy_windows = record.setdefault("windows", [])

        # Backward compatibility: seed owner's sent_to from legacy_windows if present
        if legacy_windows and CHAT_ID and str(CHAT_ID) not in sent_to:
            sent_to[str(CHAT_ID)] = list(legacy_windows)

        # Threshold rules:
        # 2h window: hours_left <= 2.0
        # 24h window: 2.0 < hours_left <= 24.0
        # If a workflow runs late and hours_left <= 2.0, send ONLY the 2h urgent reminder,
        # and mark both "24h" and "2h" as sent so the stale 24h reminder is never sent.
        if hours_left <= 2.0:
            for s_chat in active_subscribers:
                user_windows = sent_to.setdefault(s_chat, [])
                if "2h" not in user_windows:
                    user_lang = i18n.get_user_lang(s_chat)
                    msg = format_reminder(item, "2h", hours_left, lang=user_lang)
                    try:
                        send(msg, chat_id=s_chat)
                    except Exception as se:
                        print(f"Error sending 2h reminder to {s_chat}:", se)
                    if "24h" not in user_windows:
                        user_windows.append("24h")
                    user_windows.append("2h")
        elif hours_left <= 24.0:
            for s_chat in active_subscribers:
                user_windows = sent_to.setdefault(s_chat, [])
                if "24h" not in user_windows:
                    user_lang = i18n.get_user_lang(s_chat)
                    msg = format_reminder(item, "24h", hours_left, lang=user_lang)
                    try:
                        send(msg, chat_id=s_chat)
                    except Exception as se:
                        print(f"Error sending 24h reminder to {s_chat}:", se)
                    user_windows.append("24h")

        # Mirror owner or primary subscriber into legacy record["windows"]
        if CHAT_ID and str(CHAT_ID) in sent_to:
            record["windows"] = list(sent_to[str(CHAT_ID)])
        elif active_subscribers:
            record["windows"] = list(sent_to.get(active_subscribers[0], []))

    # Prune sent records for items older than 7 days
    cutoff = (now - dt.timedelta(days=7)).isoformat()
    rem_state["sent"] = {k: v for k, v in sent.items() if v.get("deadline", "9999") >= cutoff}


# ---------- main ----------
def get_credentials():
    global _CACHED_CREDS, _CACHED_CREDS_FINGERPRINT
    raw_env = os.environ.get("GOOGLE_TOKEN_JSON", "").strip()
    if raw_env:
        fp = ("env", raw_env)
    elif os.path.exists("token.json"):
        fp = ("file", os.path.getmtime("token.json"))
    else:
        raise RuntimeError("No Google credentials found (neither GOOGLE_TOKEN_JSON nor token.json).")

    def _is_fresh(creds_obj):
        if creds_obj is None or not getattr(creds_obj, "valid", False):
            return False
        exp = getattr(creds_obj, "expiry", None)
        if exp is None:
            return True
        try:
            exp_naive = exp.replace(tzinfo=None) if getattr(exp, "tzinfo", None) else exp
            now_naive = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
            return (exp_naive - now_naive) > dt.timedelta(seconds=90)
        except Exception:
            return True

    if _CACHED_CREDS is not None and _CACHED_CREDS_FINGERPRINT == fp and _is_fresh(_CACHED_CREDS):
        return _CACHED_CREDS

    with _CREDS_LOCK:
        if _CACHED_CREDS is not None and _CACHED_CREDS_FINGERPRINT == fp and _is_fresh(_CACHED_CREDS):
            return _CACHED_CREDS
        if raw_env:
            creds = Credentials.from_authorized_user_info(json.loads(raw_env))
        else:
            creds = Credentials.from_authorized_user_file("token.json")
        if not creds.valid:
            creds.refresh(Request())
        _CACHED_CREDS = creds
        _CACHED_CREDS_FINGERPRINT = fp
        return creds


def answer_callback_query(callback_query_id, text=None, show_alert=False):
    if not callback_query_id:
        return
    try:
        payload = {"callback_query_id": str(callback_query_id)}
        if text:
            payload["text"] = str(text)[:200]
        if show_alert:
            payload["show_alert"] = "true"
        _tg_post_urlencoded("answerCallbackQuery", payload, timeout=5)
    except Exception as e:
        print("answerCallbackQuery notice:", e)


def get_reply_keyboard(lang="en"):
    return {
        "keyboard": [
            [{"text": i18n.t("rk_summaries", lang)}, {"text": i18n.t("rk_olive_seed", lang)}],
            [{"text": i18n.t("rk_recordings", lang)}, {"text": i18n.t("rk_help", lang)}, {"text": i18n.t("rk_language", lang)}]
        ],
        "resize_keyboard": True,
        "is_persistent": True
    }


def get_main_menu_markup(lang="en", user_id=None):
    buttons = []
    # Secret button for premium users only
    if user_id and user_allowance_manager.is_premium_user(user_id):
        prem_btn_text = "⭐ \u0627\u0644\u0645\u0644\u0641\u0627\u062a \u0627\u0644\u062d\u0635\u0631\u064a\u0629 (Premium Files)" if lang == "ar" else "⭐ Exclusive Premium Files"
        buttons.append([{"text": prem_btn_text, "callback_data": "nav:premium_drive"}])

    buttons.extend([
        [{"text": i18n.t("btn_lecture_summaries", lang), "callback_data": "nav:subjects"}],
        [{"text": i18n.t("btn_olive_seed", lang), "callback_data": "nav:olive_subjects"}],
        [{"text": i18n.t("btn_lecture_recordings", lang), "callback_data": "nav:rec_subjects"}],
        [{"text": i18n.t("btn_nearest_quiz", lang), "callback_data": "cmd:/quiz"}],
        [{"text": i18n.t("btn_reminders", lang), "callback_data": "cmd:/reminders"}],
        [{"text": i18n.t("btn_feedback", lang), "callback_data": "nav:feedback"}],
        [{"text": i18n.t("btn_language", lang), "callback_data": "nav:language"}],
        [{"text": i18n.t("btn_help", lang), "callback_data": "nav:help"}]
    ])
    return {"inline_keyboard": buttons}


def show_main_menu(message_id=None, chat_id=None, user_id=None):
    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)
    text = (
        f"{i18n.t('start_title', lang)}\n\n"
        f"{i18n.t('main_menu_header', lang)}"
    )
    markup = get_main_menu_markup(lang, user_id=uid)
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def show_language_picker(message_id=None, chat_id=None, user_id=None):
    lang = i18n.get_user_lang(user_id or chat_id)
    text = i18n.t("lang_picker_title", lang)
    buttons = [
        [{"text": i18n.t("lang_btn_ar", "ar"), "callback_data": "lang:ar"}],
        [{"text": i18n.t("lang_btn_en", "en"), "callback_data": "lang:en"}]
    ]
    if i18n.has_user_set_lang(user_id or chat_id):
        buttons.append([{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}])
    markup = {"inline_keyboard": buttons}
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def get_subjects_markup(lang="en"):
    return {
        "inline_keyboard": [
            [{"text": i18n.get_subject_display_name("pharma2", lang), "callback_data": "subj:pharma2"}],
            [{"text": i18n.get_subject_display_name("micro", lang), "callback_data": "subj:micro"}],
            [{"text": i18n.get_subject_display_name("para", lang), "callback_data": "subj:para"}],
            [{"text": i18n.get_subject_display_name("phytochem", lang), "callback_data": "subj:phytochem"}],
            [{"text": i18n.get_subject_display_name("ptc505", lang), "callback_data": "subj:ptc505"}],
            [{"text": i18n.get_subject_display_name("community", lang), "callback_data": "subj:community"}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }


def show_subject_menu(message_id=None, chat_id=None, user_id=None):
    lang = i18n.get_user_lang(user_id or chat_id)
    text = i18n.t("choose_subject_title", lang)
    markup = get_subjects_markup(lang)
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def get_recordings_subjects_markup(lang="en"):
    import recordings_manager
    return recordings_manager.get_recordings_subjects_markup(lang=lang)


def show_recordings_subject_menu(message_id=None, chat_id=None, user_id=None):
    lang = i18n.get_user_lang(user_id or chat_id)
    text = i18n.t("choose_rec_subject_title", lang)
    markup = get_recordings_subjects_markup(lang=lang)
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def show_recordings_menu(subj_key, page=0, message_id=None, chat_id=None, creds=None, force_refresh=False, user_id=None):
    import recordings_manager
    lang = i18n.get_user_lang(user_id or chat_id)
    try:
        if not creds:
            creds = get_credentials()
        drive_svc = build_google_service("drive", "v3", creds=creds)
        recordings = recordings_manager.fetch_subject_recordings(drive_svc, subj_key, force_refresh=force_refresh)
        text, markup = recordings_manager.build_recordings_menu(subj_key, recordings, page=page, lang=lang)
        show_screen(chat_id, text, markup, incoming_message_id=message_id)
    except Exception as e:
        print(f"Error loading recordings for {subj_key}:", e)
        subj_disp = i18n.get_subject_display_name(subj_key, lang)
        safe_e = _safe_err_html(e)
        err_text = f"⚠️ Could not load recordings for {subj_disp}: {safe_e}" if lang == "en" else f"⚠️ تعذر تحميل تسجيلات {subj_disp}: {safe_e}"
        err_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"rec_ref:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, err_text, err_markup, incoming_message_id=message_id)



def show_premium_drive_menu(folder_id: str = "root", page: int = 0, message_id=None, chat_id=None, user_id=None, creds=None, force_refresh=False):
    import premium_drive_manager
    from googleapiclient.discovery import build
    uid = str(user_id or chat_id or "").strip()
    lang = i18n.get_user_lang(uid)

    # 1. Access guard: Only exclusive premium users are authorized
    if not user_allowance_manager.is_premium_user(uid):
        unauth_msg = (
            "⛔ <b>محتوى حصري</b>\n\nهذا القسم مخصص حصريًا لأعضاء البريميوم فقط."
            if lang == "ar"
            else "⛔ <b>Access Restricted</b>\n\nThis section is exclusive to Premium members."
        )
        send(unauth_msg, chat_id=chat_id)
        return

    # 2. Fetch tree from Drive
    try:
        if not creds:
            creds = get_credentials()
        drive_svc = build_google_service("drive", "v3", creds=creds)
        tree = premium_drive_manager.fetch_premium_tree(drive_svc, force_refresh=force_refresh)

        if not folder_id or folder_id == "root":
            text, markup = premium_drive_manager.build_premium_folders_menu(tree, lang=lang)
        else:
            folder = premium_drive_manager.get_folder_by_id(tree, folder_id)
            if folder:
                text, markup = premium_drive_manager.build_premium_folder_content_menu(folder, page=page, lang=lang)
            else:
                text, markup = premium_drive_manager.build_premium_folders_menu(tree, lang=lang)

        show_screen(chat_id, text, markup, incoming_message_id=message_id)
    except Exception as e:
        print("Error displaying premium drive menu:", e)
        safe_e = _safe_err_html(e)
        err_msg = (
            f"⚠️ تعذر تحميل الملفات حاليًا: {safe_e}"
            if lang == "ar"
            else f"⚠️ Could not load premium files right now: {safe_e}"
        )
        send(err_msg, chat_id=chat_id)


def handle_premium_file_download(file_id: str, message_id=None, chat_id=None, user_id=None, creds=None):
    import premium_drive_manager
    from googleapiclient.discovery import build
    uid = str(user_id or chat_id or "").strip()
    lang = i18n.get_user_lang(uid)

    # 1. Access guard
    if not user_allowance_manager.is_premium_user(uid):
        unauth_msg = (
            "⛔ <b>محتوى حصري</b>\n\nهذا القسم مخصص حصريًا لأعضاء البريميوم فقط."
            if lang == "ar"
            else "⛔ <b>Access Restricted</b>\n\nThis section is exclusive to Premium members."
        )
        send(unauth_msg, chat_id=chat_id)
        return

    # 2. Download notice
    loading_text = "⏳ <b>جاري تحميل الملف من درايف...</b>" if lang == "ar" else "⏳ <b>Downloading file from Google Drive...</b>"
    if message_id:
        edit_message_text_raw(chat_id, message_id, loading_text, reply_markup=None)
    else:
        send(loading_text, chat_id=chat_id)

    # 3. Download & Deliver
    try:
        if not creds:
            creds = get_credentials()
        drive_svc = build("drive", "v3", credentials=creds)
        local_path, fname, size_bytes = premium_drive_manager.download_premium_file(drive_svc, file_id)

        tree = premium_drive_manager.fetch_premium_tree(drive_svc)
        file_obj = premium_drive_manager.get_file_by_id(tree, file_id)
        parent_folder_id = file_obj.get("folder_id") if file_obj else "root"
        folder_name = file_obj.get("folder_name") if file_obj else "Premium Files"
        folder_disp = premium_drive_manager.get_folder_display_title(folder_name, lang)

        sz_str = premium_drive_manager.format_size(size_bytes)

        reply_buttons = []
        if parent_folder_id and parent_folder_id != "root":
            back_folder_txt = f"🔙 العودة لمجلد {folder_name}" if lang == "ar" else f"🔙 Back to {folder_name}"
            reply_buttons.append([{"text": back_folder_txt, "callback_data": f"prem_fold:{parent_folder_id}"}])

        all_folders_txt = "📂 كل المجلدات" if lang == "ar" else "📂 All Folders"
        main_btn_text = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main Menu"
        reply_buttons.append([
            {"text": all_folders_txt, "callback_data": "prem_fold:root"},
            {"text": main_btn_text, "callback_data": "nav:main"}
        ])
        reply_markup = {"inline_keyboard": reply_buttons}

        safe_fname_html = html.escape(str(fname or "File"))
        safe_folder_html = html.escape(str(folder_disp or "Premium"))
        if size_bytes > premium_drive_manager.TELEGRAM_MAX_FILE_BYTES:
            raw_link = f"https://drive.google.com/file/d/{file_id}/view"
            safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
            oversize_msg = (
                f"📦 <b>الملف يتجاوز الحد الأقصى للإرسال عبر تليجرام (50 ميجابايت).</b>\n\n"
                f"📄 <b>الملف:</b> {safe_fname_html} ({sz_str})\n"
                f"📂 <b>المجلد:</b> {safe_folder_html}\n"
                f"🔗 <a href='{safe_link}'>فتح الملف مباشرة على جوجل درايف</a>"
                if lang == "ar"
                else
                f"📦 <b>File exceeds Telegram upload limit (50 MB).</b>\n\n"
                f"📄 <b>File:</b> {safe_fname_html} ({sz_str})\n"
                f"📂 <b>Folder:</b> {safe_folder_html}\n"
                f"🔗 <a href='{safe_link}'>Open directly in Google Drive</a>"
            )
            send(oversize_msg, reply_markup=reply_markup, chat_id=chat_id)
        else:
            caption = (
                f"⭐ <b>ملف درايف الحصري للبريميوم</b>\n"
                f"📂 <b>المجلد:</b> {safe_folder_html}\n"
                f"📄 <b>{safe_fname_html}</b>\n"
                f"📦 <b>الحجم:</b> {sz_str}"
                if lang == "ar"
                else
                f"⭐ <b>Premium Drive File</b>\n"
                f"📂 <b>Folder:</b> {safe_folder_html}\n"
                f"📄 <b>{safe_fname_html}</b>\n"
                f"📦 <b>Size:</b> {sz_str}"
            )
            send_document(local_path, caption=caption, reply_markup=reply_markup, chat_id=chat_id)

        if message_id:
            clear_reply_markup(chat_id, message_id)
    except Exception as e:
        print("Error downloading premium file:", e)
        safe_e = _safe_err_html(e)
        err_msg = (
            f"❌ تعذر تحميل الملف: {safe_e}"
            if lang == "ar"
            else f"❌ Failed to download file: {safe_e}"
        )
        send(err_msg, chat_id=chat_id)


_in_flight_recordings = set()
_recording_lock = threading.Lock()


def _lookup_recording_info(file_id, creds=None, lang="en"):
    """Resolve recording metadata from local recordings cache or Google Drive API."""
    import recordings_manager
    from googleapiclient.discovery import build

    rec_info = recordings_manager.get_recording_info(file_id)
    if rec_info:
        return rec_info
    try:
        if not creds:
            creds = get_credentials()
        drive_svc = build("drive", "v3", credentials=creds)
        meta = drive_svc.files().get(
            fileId=file_id,
            fields="id, name, mimeType, size, webViewLink, parents"
        ).execute()
        fname = meta.get("name", "")
        sz = int(meta.get("size") or 0)
        inferred_subj = recordings_manager.infer_recording_subject_key(fname, meta.get("parents"))
        return {
            "file_id": meta.get("id"),
            "filename": fname,
            "title": recordings_manager.clean_recording_title(fname),
            "size_bytes": sz,
            "size_mb": round(sz / (1024 * 1024), 1),
            "is_large": sz > recordings_manager.TELEGRAM_MAX_FILE_BYTES,
            "webViewLink": meta.get("webViewLink") or f"https://drive.google.com/file/d/{meta.get('id')}/view",
            "subject_key": inferred_subj,
            "subject_name": i18n.get_subject_display_name(inferred_subj, lang),
        }
    except Exception as e:
        print("Drive file lookup error:", e)
        return None


def _download_drive_file_to_path(file_id, dest_path, expected_size=0, chunk_bytes=8 * 1024 * 1024, creds=None):
    """Download a Google Drive binary file to dest_path unless already completely present."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload

    need_download = (not os.path.exists(dest_path)) or (expected_size > 0 and os.path.getsize(dest_path) < expected_size)
    if not need_download:
        return dest_path

    if not creds:
        creds = get_credentials()
    drive_svc = build("drive", "v3", credentials=creds)
    request = drive_svc.files().get_media(fileId=file_id)
    with open(dest_path, "wb") as f:
        downloader = MediaIoBaseDownload(f, request, chunksize=chunk_bytes)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest_path


def _is_vercel_worker_offload_needed():
    """Return True when running inside Vercel Serverless without inline worker override."""
    return (
        (os.environ.get("VERCEL") == "1" or os.environ.get("VERCEL_ENV") is not None)
        and not os.environ.get("QUESTIONS_WORKER_INLINE")
        and not os.environ.get("RECORDINGS_WORKER_INLINE")
        and not os.environ.get("REC_TRANSCRIBE_INLINE")
    )


def _recording_not_found_markup(lang):
    return {
        "inline_keyboard": [
            [{"text": i18n.t("btn_another_recording", lang), "callback_data": "nav:rec_subjects"}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
        ]
    }


def handle_recording_selection(file_id, message_id=None, chat_id=None, creds=None, user_id=None):
    """Show action choices (Transcribe with AI / Send audio / Drive / Back) for ANY recording."""
    import recordings_manager

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = user_id or target_chat
    lang = i18n.get_user_lang(uid)
    key = (target_chat, f"sel_{file_id}")

    with _recording_lock:
        if key in _in_flight_recordings:
            return
        _in_flight_recordings.add(key)

    try:
        rec_info = _lookup_recording_info(file_id, creds=creds, lang=lang)
        if not rec_info:
            show_screen(target_chat, i18n.t("rec_not_found", lang), _recording_not_found_markup(lang), incoming_message_id=message_id)
            return

        subj_key = rec_info.get("subject_key", "pharma2")
        clean_title = rec_info.get("title", "Lecture Recording")
        size_mb = rec_info.get("size_mb", 0)
        is_large = bool(rec_info.get("is_large") or rec_info.get("size_bytes", 0) > recordings_manager.TELEGRAM_MAX_FILE_BYTES)
        drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view")

        if is_large:
            prompt_body = i18n.t("rec_large_prompt", lang)
            audio_btn = {"text": i18n.t("btn_send_audio_parts", lang), "callback_data": f"rec_split:{file_id}"}
        else:
            prompt_body = i18n.t("rec_small_prompt", lang)
            audio_btn = {"text": i18n.t("btn_send_audio_file", lang), "callback_data": f"rec_dl:{file_id}"}

        prompt_text = f"🎧 <b>{clean_title}</b> ({size_mb} MB)\n\n{prompt_body}"
        prompt_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                [audio_btn],
                [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
            ]
        }
        show_screen(target_chat, prompt_text, prompt_markup, incoming_message_id=message_id)

    finally:
        with _recording_lock:
            _in_flight_recordings.discard(key)


def handle_recording_download(file_id, message_id=None, chat_id=None, creds=None, user_id=None):
    """Download and send a <= 50 MB audio recording directly to Telegram."""
    import recordings_manager

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = user_id or target_chat
    lang = i18n.get_user_lang(uid)
    key = (target_chat, f"dl_{file_id}")

    with _recording_lock:
        if key in _in_flight_recordings:
            return
        _in_flight_recordings.add(key)

    dest_path = None
    status_msg_id = None
    try:
        rec_info = _lookup_recording_info(file_id, creds=creds, lang=lang)
        if not rec_info:
            show_screen(target_chat, i18n.t("rec_not_found", lang), _recording_not_found_markup(lang), incoming_message_id=message_id)
            return

        if rec_info.get("is_large") or rec_info.get("size_bytes", 0) > recordings_manager.TELEGRAM_MAX_FILE_BYTES:
            with _recording_lock:
                _in_flight_recordings.discard(key)
            return handle_recording_split_delivery(file_id, message_id=message_id, chat_id=target_chat, creds=creds, user_id=uid)

        subj_key = rec_info.get("subject_key", "pharma2")
        subj_name = i18n.get_subject_display_name(subj_key, lang)
        clean_title = rec_info.get("title", "Lecture Recording")
        size_mb = rec_info.get("size_mb", 0)

        if message_id:
            clear_reply_markup(target_chat, message_id)
            clear_active_menu(target_chat, message_id)

        job_nav_gen = get_nav_generation(target_chat)
        status_msg_id = send(i18n.t("preparing_recording", lang, title=clean_title), chat_id=target_chat)

        dest_filename = rec_info.get("filename") or f"{clean_title}.m4a"
        dest_filename = re.sub(r'[\/:*?"<>|]', '_', dest_filename)
        dest_path = os.path.join(tempfile.gettempdir(), f"rec_{file_id}_{dest_filename}")

        try:
            _download_drive_file_to_path(file_id, dest_path, expected_size=0, chunk_bytes=2 * 1024 * 1024, creds=creds)

            current_nav_gen = get_nav_generation(target_chat)
            user_navigated_away = (current_nav_gen != job_nav_gen)

            nav_buttons = [
                [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                [{"text": i18n.t("btn_another_recording", lang), "callback_data": f"rec_subj:{subj_key}"}],
                [{"text": i18n.t("btn_lecture_summaries", lang), "callback_data": f"subj:{subj_key}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"},
                ],
            ]
            final_markup = None if user_navigated_away else {"inline_keyboard": nav_buttons}
            caption = f"🎧 {subj_name} · {clean_title} ({size_mb} MB)"

            delivered_id = send_audio(
                dest_path,
                caption=caption,
                title=clean_title,
                performer=f"{subj_name} - Cairo University",
                reply_markup=final_markup,
                chat_id=target_chat,
            )
            if not delivered_id:
                delivered_id = send_document(
                    dest_path,
                    caption=caption,
                    reply_markup=final_markup,
                    chat_id=target_chat,
                )

            if status_msg_id:
                delete_message(target_chat, status_msg_id)
                status_msg_id = None

            if delivered_id and final_markup and isinstance(delivered_id, int):
                set_active_menu(target_chat, delivered_id)

        except Exception as dl_err:
            print(f"Error delivering recording {file_id}:", dl_err)
            if status_msg_id:
                delete_message(target_chat, status_msg_id)
                status_msg_id = None

            drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view")
            fail_text = i18n.t("rec_fail_notice", lang, clean_title=clean_title, error=dl_err)
            fail_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                    [{"text": i18n.t("btn_retry", lang), "callback_data": f"rec_dl:{file_id}"}],
                    [{"text": i18n.t("btn_another_recording", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                ]
            }
            show_screen(target_chat, fail_text, fail_markup)

    finally:
        if dest_path and os.path.exists(dest_path):
            try:
                os.unlink(dest_path)
            except Exception:
                pass
        with _recording_lock:
            _in_flight_recordings.discard(key)


def _build_transcript_nav_markup(file_id, subj_key, is_large, lang, include_raw_txt=True):
    rows = []
    if include_raw_txt:
        rows.append([{"text": i18n.t("btn_raw_transcript_txt", lang), "callback_data": f"rec_tr_txt:{file_id}"}])
    audio_cb = f"rec_split:{file_id}" if is_large else f"rec_dl:{file_id}"
    audio_lbl = i18n.t("btn_send_audio_parts" if is_large else "btn_send_audio_file", lang)
    rows.append([{"text": audio_lbl, "callback_data": audio_cb}])
    rows.append([{"text": i18n.t("btn_another_recording", lang), "callback_data": f"rec_subj:{subj_key}"}])
    rows.append([{"text": i18n.t("btn_lecture_summaries", lang), "callback_data": f"subj:{subj_key}"}])
    rows.append([
        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"},
    ])
    return {"inline_keyboard": rows}


def handle_recording_transcription(
    file_id,
    message_id=None,
    chat_id=None,
    creds=None,
    user_id=None,
    force_regen=False,
    existing_status_msg_id=None,
):
    """
    Transcribe any lecture recording (<= 50 MB or > 50 MB) via FFmpeg speech chunking +
    Groq Whisper + clinical structuring, build a simple numbered transcript PDF, send the
    PDF with inline action buttons, and cache results.
    """
    import audio_transcriber
    import pdf_generator
    import recordings_manager
    import question_job

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = user_id or target_chat
    lang = i18n.get_user_lang(uid)
    key = (target_chat, f"tr_{file_id}")

    with _recording_lock:
        if key in _in_flight_recordings:
            return False
        _in_flight_recordings.add(key)

    dest_orig_path = None
    pdf_path = None
    status_msg_id = existing_status_msg_id
    rec_info = None

    try:
        rec_info = _lookup_recording_info(file_id, creds=creds, lang=lang)
        if not rec_info:
            show_screen(target_chat, i18n.t("rec_not_found", lang), _recording_not_found_markup(lang), incoming_message_id=message_id)
            return False

        subj_key = rec_info.get("subject_key", "pharma2")
        subj_name = i18n.get_subject_display_name(subj_key, lang)
        clean_title = rec_info.get("title", "Lecture Recording")
        size_mb = rec_info.get("size_mb", 0)
        is_large = bool(rec_info.get("is_large") or rec_info.get("size_bytes", 0) > recordings_manager.TELEGRAM_MAX_FILE_BYTES)
        drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view")

        # 0. Instant Fast Path: cached Telegram PDF file_id + raw text
        cached = None if force_regen else get_cached_transcript_entry(file_id)
        if cached and cached.get("pdf_tg_file_id") and cached.get("version") == audio_transcriber.TRANSCRIPT_VERSION:
            if message_id:
                clear_reply_markup(target_chat, message_id)
                clear_active_menu(target_chat, message_id)

            has_raw = bool(cached.get("raw_text_b64") or cached.get("raw_txt_tg_file_id"))
            nav_markup = _build_transcript_nav_markup(file_id, subj_key, is_large, lang, include_raw_txt=has_raw)
            caption = i18n.t(
                "rec_transcript_caption",
                lang,
                title=clean_title,
                subject_name=subj_name,
                duration=cached.get("duration_str") or "N/A",
            )
            delivered_pdf_id = send_audio_by_file_id(
                cached["pdf_tg_file_id"],
                kind="document",
                caption=caption,
                reply_markup=nav_markup,
                chat_id=target_chat,
            )
            if delivered_pdf_id:
                if isinstance(delivered_pdf_id, int):
                    set_active_menu(target_chat, delivered_pdf_id)

                if status_msg_id:
                    delete_message(target_chat, status_msg_id)
                    status_msg_id = None
                return True

        # 1. On Vercel Serverless, offload uncached transcription to GitHub Actions worker
        if _is_vercel_worker_offload_needed():
            if message_id:
                clear_reply_markup(target_chat, message_id)
                clear_active_menu(target_chat, message_id)

            if (os.environ.get("GH_DISPATCH_TOKEN") or "").strip():
                prep_msg_id = send(i18n.t("rec_transcribe_preparing", lang, title=clean_title), chat_id=target_chat)
                dispatch_subj = f"rec_tr_force:{subj_key}" if force_regen else f"rec_tr:{subj_key}"
                ok, _reason = question_job.dispatch_worker({
                    "file_id": str(file_id),
                    "subj_key": dispatch_subj,
                    "chat_id": str(target_chat),
                    "user_id": str(uid),
                    "lang": str(lang),
                    "target_questions": str(prep_msg_id or 0),
                    "allow_broad": "1" if force_regen else "0",
                    "request_id": question_job.new_request_id(),
                })
                if ok:
                    return True
                if prep_msg_id:
                    delete_message(target_chat, prep_msg_id)

            blocker_text = (
                f"📝 <b>{clean_title}</b> ({size_mb} MB)\n\n"
                f"{i18n.t('rec_transcribe_serverless_blocker', lang, title=clean_title, size_mb=size_mb)}"
            )
            blocker_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                    [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                ]
            }
            show_screen(target_chat, blocker_text, blocker_markup, incoming_message_id=message_id)
            return False

        # 2. Persistent runner / GitHub Actions worker: download, transcribe, structure, PDF, cache
        if message_id:
            clear_reply_markup(target_chat, message_id)
            clear_active_menu(target_chat, message_id)

        if not status_msg_id:
            status_msg_id = send(i18n.t("rec_transcribe_preparing", lang, title=clean_title), chat_id=target_chat)

        last_progress_ts = [0.0]

        def _update_progress(stage_label, force=False):
            if not status_msg_id:
                return
            now_t = time.time()
            if not force and (now_t - last_progress_ts[0]) < 3.5:
                return
            last_progress_ts[0] = now_t
            edit_message_text_raw(
                target_chat,
                status_msg_id,
                i18n.t("rec_transcribe_progress", lang, title=clean_title, stage=stage_label),
            )

        def _pipeline_progress(stage, idx, total):
            if stage == "prepare":
                _update_progress("preparing compressed speech chunks", force=True)
            elif stage == "transcribe":
                _update_progress(f"recognizing speech (chunk {idx}/{total})", force=(idx == 1 or idx == total))
            elif stage == "structure":
                _update_progress(f"organizing & repairing medical terms ({idx}/{total})", force=(idx == 1 or idx == total))

        raw_fname = rec_info.get("filename") or f"{clean_title}.m4a"
        safe_fname = re.sub(r'[\/:*?"<>|]', '_', raw_fname)
        dest_orig_path = os.path.join(tempfile.gettempdir(), f"rec_tr_{file_id}_{safe_fname}")

        _update_progress("downloading recording from Drive", force=True)
        expected_size = rec_info.get("size_bytes", 0)
        _download_drive_file_to_path(file_id, dest_orig_path, expected_size=expected_size, creds=creds)

        transcript_data = audio_transcriber.transcribe_recording_pipeline(
            dest_orig_path,
            file_id=str(file_id),
            title=clean_title,
            subj_key=subj_key,
            api_key=GROQ_KEY or None,
            progress_callback=_pipeline_progress,
        )

        _update_progress("formatting lecture transcript PDF", force=True)
        safe_pdf_title = re.sub(r'[\/:*?"<>|]', '_', clean_title).strip() or "Lecture_Transcript"
        pdf_path = os.path.join(tempfile.gettempdir(), f"{safe_pdf_title} — AI Transcript.pdf")
        pdf_meta = {
            "title": clean_title,
            "subject": transcript_data.get("subject_name") or i18n.get_subject_display_name(subj_key, "en"),
            "size_mb": size_mb,
        }
        pdf_generator.build_transcript_pdf(pdf_path, pdf_meta, transcript_data)

        dur_str = transcript_data.get("duration_str") or "N/A"
        raw_text = transcript_data.get("raw_transcript") or ""
        raw_b64 = audio_transcriber.compress_text_b64(raw_text) if raw_text else ""

        nav_markup = _build_transcript_nav_markup(file_id, subj_key, is_large, lang, include_raw_txt=bool(raw_b64))
        caption = i18n.t(
            "rec_transcript_caption",
            lang,
            title=clean_title,
            subject_name=subj_name,
            duration=dur_str,
        )

        try:
            send_chat_action(target_chat, "upload_document")
        except Exception:
            pass

        _last_upload_meta.file_id = None
        delivered_pdf_id = send_document(
            pdf_path,
            caption=caption,
            reply_markup=nav_markup,
            chat_id=target_chat,
        )
        if not delivered_pdf_id:
            raise RuntimeError(f"Telegram Bot API failed to upload transcript PDF for {clean_title}")

        up_fid, up_kind = get_last_uploaded_file_id()

        if isinstance(delivered_pdf_id, int):
            set_active_menu(target_chat, delivered_pdf_id)

        if up_fid:
            save_cached_transcript_entry(str(file_id), {
                "file_id": str(file_id),
                "title": clean_title,
                "subject_key": subj_key,
                "duration_str": dur_str,
                "duration_sec": transcript_data.get("duration_sec", 0),
                "model": transcript_data.get("model", ""),
                "version": transcript_data.get("version", audio_transcriber.TRANSCRIPT_VERSION),
                "partial": bool(transcript_data.get("partial")),
                "pdf_tg_file_id": up_fid,
                "kind": up_kind or "document",
                "preview_en": "",
                "preview_ar": "",
                "raw_text_b64": raw_b64,
                "updated_at": time.time(),
            })

        if status_msg_id:
            delete_message(target_chat, status_msg_id)
            status_msg_id = None
        return True

    except Exception as tr_err:
        safe_err = privacy_filter.sanitize_text(ai_resilience.sanitize_sensitive_details(str(tr_err)))
        print(f"Error transcribing recording {file_id}:", safe_err)
        if status_msg_id:
            delete_message(target_chat, status_msg_id)
            status_msg_id = None

        drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view") if rec_info else f"https://drive.google.com/file/d/{file_id}/view"
        clean_title = rec_info.get("title", "Lecture Recording") if rec_info else "Lecture Recording"
        subj_key = rec_info.get("subject_key", "pharma2") if rec_info else "pharma2"

        fail_text = i18n.t("rec_transcribe_fail_notice", lang, clean_title=clean_title, error=safe_err[:280])
        fail_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"rec_tr:{file_id}"}],
                [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
            ]
        }
        show_screen(target_chat, fail_text, fail_markup)
        return False

    finally:
        for p in (dest_orig_path, pdf_path):
            if p and os.path.exists(p):
                try:
                    os.unlink(p)
                except Exception:
                    pass
        with _recording_lock:
            _in_flight_recordings.discard(key)


def handle_recording_raw_text(file_id, message_id=None, chat_id=None, creds=None, user_id=None):
    """Send cached verbatim timestamped raw speech transcript as a UTF-8 .txt file."""
    import audio_transcriber
    import recordings_manager

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = user_id or target_chat
    lang = i18n.get_user_lang(uid)
    key = (target_chat, f"tr_txt_{file_id}")

    with _recording_lock:
        if key in _in_flight_recordings:
            return False
        _in_flight_recordings.add(key)

    txt_path = None
    try:
        rec_info = _lookup_recording_info(file_id, creds=creds, lang=lang)
        cached = get_cached_transcript_entry(file_id)

        subj_key = (cached or {}).get("subject_key") or (rec_info or {}).get("subject_key") or "pharma2"
        subj_name = i18n.get_subject_display_name(subj_key, lang)
        clean_title = (rec_info or {}).get("title") or (cached or {}).get("title") or "Lecture Recording"
        dur_str = (cached or {}).get("duration_str") or "N/A"
        is_large = bool(
            (rec_info or {}).get("is_large")
            or ((rec_info or {}).get("size_bytes", 0) > recordings_manager.TELEGRAM_MAX_FILE_BYTES)
        )

        if not cached or not (cached.get("raw_txt_tg_file_id") or cached.get("raw_text_b64")):
            miss_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                    [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                ]
            }
            show_screen(target_chat, i18n.t("rec_transcribe_txt_missing", lang), miss_markup)
            return False

        caption = i18n.t(
            "rec_raw_txt_caption",
            lang,
            title=clean_title,
            subject_name=subj_name,
            duration=dur_str,
        )
        nav_markup = _build_transcript_nav_markup(file_id, subj_key, is_large, lang, include_raw_txt=False)

        if cached.get("raw_txt_tg_file_id"):
            delivered_id = send_audio_by_file_id(
                cached["raw_txt_tg_file_id"],
                kind="document",
                caption=caption,
                reply_markup=nav_markup,
                chat_id=target_chat,
            )
            if delivered_id:
                return True

        raw_text = audio_transcriber.decompress_text_b64(cached.get("raw_text_b64", ""))
        if not raw_text.strip():
            show_screen(target_chat, i18n.t("rec_transcribe_txt_missing", lang), nav_markup)
            return False

        safe_title = re.sub(r'[\/:*?"<>|]', '_', clean_title).strip() or "Lecture_Recording"
        txt_path = os.path.join(tempfile.gettempdir(), f"{safe_title} — Raw Speech Transcript.txt")
        header = (
            f"Lecture: {clean_title}\n"
            f"Subject: {subj_name}\n"
            f"Duration: {dur_str}\n"
            f"Model: {cached.get('model') or 'whisper-large-v3'}\n"
            f"Note: Raw verbatim timestamped Whisper output (mixed spoken Arabic + English terms).\n"
            + ("=" * 68)
            + "\n\n"
        )
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(header + raw_text)

        _last_upload_meta.file_id = None
        delivered_id = send_document(txt_path, caption=caption, reply_markup=nav_markup, chat_id=target_chat)
        if delivered_id:
            up_fid, _ = get_last_uploaded_file_id()
            if up_fid:
                updated = dict(cached)
                updated["raw_txt_tg_file_id"] = up_fid
                save_cached_transcript_entry(str(file_id), updated)
            return True
        return False

    finally:
        if txt_path and os.path.exists(txt_path):
            try:
                os.unlink(txt_path)
            except Exception:
                pass
        with _recording_lock:
            _in_flight_recordings.discard(key)


def handle_recording_split_delivery(file_id, message_id=None, chat_id=None, creds=None, user_id=None, force_resend=False, existing_status_msg_id=None):
    """
    Handles splitting and sequential delivery of audio recordings >50 MB into independently
    playable parts below Telegram's 50 MB bot limit.
    """
    import audio_splitter
    import question_job

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = user_id or target_chat
    lang = i18n.get_user_lang(uid)
    key = (target_chat, f"split_{file_id}")

    with _recording_lock:
        if key in _in_flight_recordings:
            return
        _in_flight_recordings.add(key)

    dest_orig_path = None
    generated_parts = []
    status_msg_id = existing_status_msg_id
    rec_info = None

    try:
        rec_info = _lookup_recording_info(file_id, creds=creds, lang=lang)
        if not rec_info:
            show_screen(target_chat, i18n.t("rec_not_found", lang), _recording_not_found_markup(lang), incoming_message_id=message_id)
            return

        subj_key = rec_info.get("subject_key", "pharma2")
        subj_name = i18n.get_subject_display_name(subj_key, lang)
        clean_title = rec_info.get("title", "Lecture Recording")
        size_mb = rec_info.get("size_mb", 0)
        drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view")

        def _split_final_markup():
            return {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                    [{"text": i18n.t("btn_another_recording", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_lecture_summaries", lang), "callback_data": f"subj:{subj_key}"}],
                    [
                        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
                        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"},
                    ],
                ]
            }

        # 0. Instant Fast Path: Deliver from cached Telegram file_ids if already indexed
        cached_tg_parts = get_cached_recording_parts(file_id)
        if cached_tg_parts:
            if message_id:
                clear_reply_markup(target_chat, message_id)
                clear_active_menu(target_chat, message_id)
            if force_resend:
                clear_delivered_audio_parts(target_chat, file_id)
            delivered_parts = get_delivered_audio_parts(target_chat, file_id)
            all_part_ids = [str(p["part_num"]) for p in cached_tg_parts]
            total_parts_count = len(cached_tg_parts)
            if not force_resend and set(all_part_ids).issubset(delivered_parts):
                if status_msg_id:
                    delete_message(target_chat, status_msg_id)
                    status_msg_id = None
                all_done_text = i18n.t("rec_all_parts_delivered", lang, title=clean_title, total=total_parts_count)
                all_done_markup = {
                    "inline_keyboard": [
                        [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                        [{"text": i18n.t("btn_resend_all", lang), "callback_data": f"rec_split_force:{file_id}"}],
                        [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                        [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                        [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                    ]
                }
                show_screen(target_chat, all_done_text, all_done_markup)
                return

            unsent_cached = [p for p in cached_tg_parts if str(p["part_num"]) not in delivered_parts]
            last_unsent_idx = len(unsent_cached) - 1
            fast_ok = True
            for u_idx, p in enumerate(unsent_cached):
                p_num = str(p["part_num"])
                is_final_part = (u_idx == last_unsent_idx)
                final_markup = _split_final_markup() if is_final_part else None
                caption = f"🎧 <b>{p['title']}</b> ({p['size_mb']} MB)\n{subj_name} · Cairo University"
                delivered_id = send_audio_by_file_id(
                    p["tg_file_id"],
                    kind=p.get("kind", "audio"),
                    caption=caption,
                    title=p["title"],
                    performer=f"{subj_name} - Cairo University",
                    duration=p.get("duration"),
                    reply_markup=final_markup,
                    chat_id=target_chat,
                )
                if not delivered_id:
                    fast_ok = False
                    break
                record_delivered_audio_part(target_chat, file_id, p_num)
                if is_final_part and final_markup and isinstance(delivered_id, int):
                    set_active_menu(target_chat, delivered_id)
            if fast_ok:
                if status_msg_id:
                    delete_message(target_chat, status_msg_id)
                    status_msg_id = None
                return

        # 1. Check if running on Vercel serverless (offload to GitHub Actions background worker if configured)
        if _is_vercel_worker_offload_needed():
            if (os.environ.get("GH_DISPATCH_TOKEN") or "").strip():
                if message_id:
                    clear_reply_markup(target_chat, message_id)
                    clear_active_menu(target_chat, message_id)
                prep_msg_id = send(i18n.t("rec_preparing_parts", lang, title=clean_title), chat_id=target_chat)
                dispatch_subj = f"rec_split_force:{subj_key}" if force_resend else f"rec_split:{subj_key}"
                ok, reason = question_job.dispatch_worker({
                    "file_id": str(file_id),
                    "subj_key": dispatch_subj,
                    "chat_id": str(target_chat),
                    "user_id": str(uid),
                    "lang": str(lang),
                    "target_questions": str(prep_msg_id or 0),
                    "allow_broad": "1" if force_resend else "0",
                    "request_id": question_job.new_request_id(),
                })
                if ok:
                    return
                if prep_msg_id:
                    delete_message(target_chat, prep_msg_id)

            blocker_text = (
                f"🎧 <b>{clean_title}</b> ({size_mb} MB)\n\n"
                f"{i18n.t('rec_serverless_blocker', lang, title=clean_title, size_mb=size_mb)}"
            )
            blocker_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                    [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                    [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                ]
            }
            show_screen(target_chat, blocker_text, blocker_markup, incoming_message_id=message_id)
            return

        # 2. Running in persistent runner or background worker: Execute download, split, and delivery
        if message_id:
            clear_reply_markup(target_chat, message_id)
            clear_active_menu(target_chat, message_id)

        if force_resend:
            clear_delivered_audio_parts(target_chat, file_id)

        delivered_parts = get_delivered_audio_parts(target_chat, file_id)

        if not status_msg_id:
            status_msg_id = send(i18n.t("rec_preparing_parts", lang, title=clean_title), chat_id=target_chat)

        raw_fname = rec_info.get("filename") or f"{clean_title}.m4a"
        safe_fname = re.sub(r'[\/:*?"<>|]', '_', raw_fname)
        dest_orig_path = os.path.join(tempfile.gettempdir(), f"rec_orig_{file_id}_{safe_fname}")

        expected_size = rec_info.get("size_bytes", 0)
        _download_drive_file_to_path(file_id, dest_orig_path, expected_size=expected_size, chunk_bytes=8 * 1024 * 1024, creds=creds)

        generated_parts = audio_splitter.split_audio_into_parts(
            dest_orig_path,
            base_title=clean_title,
            output_dir=tempfile.gettempdir(),
        )

        all_part_ids = [str(p["part_num"]) for p in generated_parts]
        total_parts_count = len(generated_parts)

        if not force_resend and set(all_part_ids).issubset(delivered_parts):
            if status_msg_id:
                delete_message(target_chat, status_msg_id)
                status_msg_id = None
            all_done_text = i18n.t("rec_all_parts_delivered", lang, title=clean_title, total=total_parts_count)
            all_done_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                    [{"text": i18n.t("btn_resend_all", lang), "callback_data": f"rec_split_force:{file_id}"}],
                    [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                    [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                    [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
                ]
            }
            show_screen(target_chat, all_done_text, all_done_markup)
            return

        unsent_parts = [p for p in generated_parts if str(p["part_num"]) not in delivered_parts]
        last_unsent_idx = len(unsent_parts) - 1

        for u_idx, p in enumerate(unsent_parts):
            p_num = str(p["part_num"])
            is_final_part = (u_idx == last_unsent_idx)

            if status_msg_id:
                edit_message_text_raw(
                    target_chat,
                    status_msg_id,
                    i18n.t("rec_part_delivering", lang, title=clean_title, part=p_num, total=total_parts_count),
                )

            final_markup = _split_final_markup() if is_final_part else None
            caption = f"🎧 <b>{p['title']}</b> ({p['size_mb']} MB)\n{subj_name} · Cairo University"

            _last_upload_meta.file_id = None
            delivered_id = send_audio(
                p["path"],
                caption=caption,
                title=p["title"],
                performer=f"{subj_name} - Cairo University",
                duration=p.get("duration"),
                reply_markup=final_markup,
                chat_id=target_chat,
            )

            if not delivered_id:
                delivered_id = send_document(
                    p["path"],
                    caption=caption,
                    reply_markup=final_markup,
                    chat_id=target_chat,
                )

            if not delivered_id:
                raise RuntimeError(f"Telegram Bot API failed to upload {p['title']}")

            up_fid, up_kind = get_last_uploaded_file_id()
            if up_fid:
                part_meta = {
                    "part_num": p_num,
                    "total_parts": total_parts_count,
                    "title": p["title"],
                    "size_mb": p["size_mb"],
                    "duration": p.get("duration"),
                    "tg_file_id": up_fid,
                    "kind": up_kind,
                }
                save_cached_recording_parts(file_id, clean_title, [part_meta], total_parts=total_parts_count)

            record_delivered_audio_part(target_chat, file_id, p_num)

            if is_final_part and final_markup and isinstance(delivered_id, int):
                set_active_menu(target_chat, delivered_id)

            time.sleep(1.2)

        if status_msg_id:
            delete_message(target_chat, status_msg_id)
            status_msg_id = None
        return True

    except Exception as split_err:
        print(f"Error delivering recording parts for {file_id}:", split_err)
        if status_msg_id:
            delete_message(target_chat, status_msg_id)
            status_msg_id = None

        drive_url = rec_info.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view") if rec_info else f"https://drive.google.com/file/d/{file_id}/view"
        clean_title = rec_info.get("title", "Lecture Recording") if rec_info else "Lecture Recording"
        subj_key = rec_info.get("subject_key", "pharma2") if rec_info else "pharma2"

        fail_text = i18n.t("rec_fail_notice", lang, clean_title=clean_title, error=split_err)
        fail_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"rec_split:{file_id}"}],
                [{"text": i18n.t("btn_transcribe_recording", lang), "callback_data": f"rec_tr:{file_id}"}],
                [{"text": i18n.t("btn_open_in_drive", lang), "url": drive_url}],
                [{"text": i18n.t("btn_recordings", lang), "callback_data": f"rec_subj:{subj_key}"}],
                [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}],
            ]
        }
        show_screen(target_chat, fail_text, fail_markup)
        return False

    finally:
        if generated_parts:
            audio_splitter.cleanup_audio_parts(generated_parts)
        if dest_orig_path and os.path.exists(dest_orig_path):
            try:
                os.unlink(dest_orig_path)
            except Exception:
                pass
        with _recording_lock:
            _in_flight_recordings.discard(key)



def show_lecture_menu(subj_key, page=0, message_id=None, chat_id=None, creds=None, force_reload=False, user_id=None):
    import lecture_summarizer
    lang = i18n.get_user_lang(user_id or chat_id)
    subj = lecture_summarizer.SUBJECT_COURSES.get(subj_key.lower())
    if not subj:
        send(f"⚠️ Unknown subject '{subj_key}'", chat_id=chat_id)
        return

    try:
        if not creds:
            creds = get_credentials()
        subj_low = subj_key.lower()
        need_drive = subj_low in ("community", "comm") or str(subj["course_id"]) == "887017640772"
        need_gmail = (subj_low in ("pharma2", "pharma", "pharmacology") or str(subj["course_id"]) == "887363802493") and has_gmail_scope(creds)
        classroom = build_google_service("classroom", "v1", creds=creds)
        drive = None
        if need_drive:
            try:
                drive = build_google_service("drive", "v3", creds=creds)
            except Exception:
                pass
        gmail = None
        if need_gmail:
            try:
                gmail = build_google_service("gmail", "v1", creds=creds)
            except Exception:
                pass
        candidates = _get_menu_candidates_cached(
            subj_key, classroom, subj["course_id"], gmail_service=gmail, drive_service=drive, force_reload=force_reload
        )
        text, markup = lecture_summarizer.build_lecture_menu(subj_key, candidates, page=page, lang=lang)
        show_screen(chat_id, text, markup, incoming_message_id=message_id)
    except Exception as e:
        print(f"Error building lecture menu for {subj_key}:", e)
        subj_disp = i18n.get_subject_display_name(subj_key, lang)
        err_text = f"⚠️ Could not load lectures for {subj_disp}: {e}" if lang == "en" else f"⚠️ تعذر تحميل محاضرات {subj_disp}: {e}"
        err_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"ref:{subj_key.lower()}:0"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, err_text, err_markup, incoming_message_id=message_id)


# ---------------------------------------------------------------------------
# Olive Seed (🫒 Olive Seed / 🫒 بذرة الزتونة) UI & Handlers
# ---------------------------------------------------------------------------

def show_olive_subject_menu(message_id=None, chat_id=None, user_id=None):
    import olive_seed
    lang = i18n.get_user_lang(user_id or chat_id)
    text = i18n.t("choose_olive_subject_title", lang)
    markup = olive_seed.get_olive_subjects_markup(lang=lang)
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def show_olive_lecture_menu(subj_key, page=0, message_id=None, chat_id=None, creds=None, force_reload=False, user_id=None):
    import lecture_summarizer
    import olive_seed
    lang = i18n.get_user_lang(user_id or chat_id)
    subj = lecture_summarizer.SUBJECT_COURSES.get((subj_key or "").lower())
    if not subj:
        send(f"⚠️ Unknown subject '{subj_key}'", chat_id=chat_id)
        return

    try:
        if not creds:
            creds = get_credentials()
        subj_low = (subj_key or "").lower()
        need_drive = subj_low in ("community", "comm") or str(subj["course_id"]) == "887017640772"
        need_gmail = (subj_low in ("pharma2", "pharma", "pharmacology") or str(subj["course_id"]) == "887363802493") and has_gmail_scope(creds)
        classroom = build_google_service("classroom", "v1", creds=creds)
        drive = None
        if need_drive:
            try:
                drive = build_google_service("drive", "v3", creds=creds)
            except Exception:
                pass
        gmail = None
        if need_gmail:
            try:
                gmail = build_google_service("gmail", "v1", creds=creds)
            except Exception:
                pass
        candidates = _get_menu_candidates_cached(
            subj_key, classroom, subj["course_id"], gmail_service=gmail, drive_service=drive, force_reload=force_reload
        )
        text, markup = olive_seed.build_olive_lecture_menu(subj_key, candidates, page=page, lang=lang)
        show_screen(chat_id, text, markup, incoming_message_id=message_id)
    except Exception as e:
        print(f"Error building Olive Seed lecture menu for {subj_key}:", e)
        subj_disp = i18n.get_subject_display_name(subj_key, lang)
        err_text = f"⚠️ Could not load lectures for {subj_disp}: {e}" if lang == "en" else f"⚠️ تعذر تحميل محاضرات {subj_disp}: {e}"
        err_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_retry", lang), "callback_data": f"olive_ref:{subj_key.lower()}:0"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, err_text, err_markup, incoming_message_id=message_id)


def show_olive_confirmation(subj_key, file_id, ts, message_id=None, chat_id=None, creds=None, user_id=None):
    import lecture_summarizer
    import olive_seed
    lang = i18n.get_user_lang(user_id or chat_id)
    current_time = time.time()
    if ts and (current_time - ts > 86400):
        exp_text = f"<b>{i18n.t('menu_expired', lang)}</b>\n\n{i18n.t('choose_olive_subject_title', lang)}"
        exp_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"olive_subj:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, exp_text, exp_markup, incoming_message_id=message_id)
        return

    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))
    text, markup = olive_seed.build_olive_confirmation_screen(subj_key, file_id, clean_title, ts=ts, lang=lang)
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_olive_seed_generation(
    subj_key,
    file_id,
    ts,
    message_id=None,
    chat_id=None,
    creds=None,
    user_id=None,
    force_refresh=False,
    force_partial=False,
    retry_unresolved=False
):
    import lecture_summarizer
    import olive_seed
    import user_allowance_manager

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = str(user_id or target_chat).strip()
    lang = i18n.get_user_lang(uid)

    # 1. Check expiration (24h)
    current_time = time.time()
    if ts and (current_time - ts > 86400):
        exp_text = f"<b>{i18n.t('menu_expired', lang)}</b>\n\n{i18n.t('choose_olive_subject_title', lang)}"
        exp_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"olive_subj:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(target_chat, exp_text, exp_markup, incoming_message_id=message_id)
        return

    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))
    mtime_key = str(cand_info.get("date") or "recent")[:10]

    # 2. Check valid Olive Seed cache BEFORE checking allowance or billable provider
    d_cache = durable_cache.get_durable_cache()
    prov_status = olive_seed.check_image_provider_status()
    img_cfg_id = prov_status.get("config_id", "unconfigured")
    cached_ext = d_cache.get_extraction(file_id, mtime_key)
    source_rev_hash = (cached_ext or {}).get("content_hash") or mtime_key

    cached_olive = None
    if not force_refresh:
        cached_olive = d_cache.get_olive_seed(
            file_id=file_id,
            source_revision_hash=source_rev_hash,
            lang=lang,
            brief_version=olive_seed.OLIVE_BRIEF_VERSION,
            image_config_id=img_cfg_id,
            template_version=olive_seed.OLIVE_TEMPLATE_VERSION
        )
        if not cached_olive:
            # Also check if any valid cached Olive Seed exists for this exact lecture + language + source revision
            any_olive = d_cache.get_any_olive_seed(file_id, lang=lang)
            if any_olive and any_olive.get("lang") == lang and (
                not cached_ext or any_olive.get("source_revision_hash") == str(source_rev_hash)[:24]
            ):
                cached_olive = any_olive

    # If valid cached image exists, deliver immediately with 0 allowance consumed!
    if cached_olive and os.path.exists(str(cached_olive.get("image_path"))):
        if message_id:
            clear_reply_markup(target_chat, message_id)
            clear_active_menu(target_chat, message_id)
        caption, final_markup = olive_seed.build_olive_delivery_caption_and_markup(
            subj_key, file_id, clean_title, lang=lang, include_hq_button=True
        )
        photo_id = send_photo(cached_olive["image_path"], caption=caption, reply_markup=final_markup, chat_id=target_chat)
        if isinstance(photo_id, int):
            set_active_menu(target_chat, photo_id)
        return

    # 3. Check image provider configuration BEFORE consuming allowance
    if not prov_status.get("configured"):
        unavail_text, unavail_markup = olive_seed.build_olive_unavailable_screen(
            subj_key, file_id, clean_title, reason_code=prov_status.get("reason", "MISSING_IMAGE_PROVIDER"), lang=lang, ts=ts
        )
        show_screen(target_chat, unavail_text, unavail_markup, incoming_message_id=message_id)
        return

    # 4. Check & reserve separate Olive Seed allowance
    allowance_mgr = user_allowance_manager.get_user_allowance_manager()
    idemp_key = f"olive_{subj_key.lower()}_{file_id}_{lang}"
    allowed, res_id, status_dict = allowance_mgr.reserve_olive_slot(uid, idemp_key)
    if not allowed and not retry_unresolved:
        next_slot = status_dict.get("next_slot_available_at") or (time.time() + 3600)
        blocked_text = user_allowance_manager.format_olive_blocked_message(next_slot, lang=lang)
        ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
        has_saved = d_cache.has_saved_summary(file_id)
        blocked_markup = user_allowance_manager.format_olive_blocked_markup(subj_key, file_id, ts_hex, has_saved=has_saved, lang=lang)
        show_screen(target_chat, blocked_text, blocked_markup, incoming_message_id=message_id)
        return

    # 5. Job Queue Check (prevent duplicate taps & isolate per-user jobs)
    queue = job_queue.get_job_queue()
    acquired, reason, job_id = queue.try_acquire_slot(uid, file_id, job_type="olive_seed", lang=lang)
    if not acquired:
        if res_id:
            allowance_mgr.release_olive_slot(res_id, reason="queue_busy")
        if reason == "DUPLICATE_ACTIVE":
            dup_msg = "⏳ طلب بذرة الزتونة لنفس المحاضرة قيد التجهيز حاليًا..." if lang == "ar" else "⏳ An Olive Seed request for this lecture is already in progress..."
            send(dup_msg, chat_id=target_chat)
            return
        elif reason == "USER_BUSY":
            busy_msg = "⏳ لديك طلب قيد التجهيز بالفعل. يرجى الانتظار حتى يكتمل." if lang == "ar" else "⏳ You already have an active generation job in progress. Please wait for it to complete."
            send(busy_msg, chat_id=target_chat)
            return

    rem = status_dict.get("remaining", 0)
    max_w = status_dict.get("max_per_window", user_allowance_manager.OLIVE_SEED_MAX_PER_WINDOW)
    is_prem = status_dict.get("is_premium", user_allowance_manager.is_premium_user(uid))
    loading_text = user_allowance_manager.format_olive_allowance_notice(rem, max_per_window=max_w, lang=lang, is_premium=is_prem)
    loading_msg_id = message_id
    if message_id:
        edit_message_text_raw(target_chat, message_id, loading_text, reply_markup=None)
        clear_reply_markup(target_chat, message_id)
    else:
        loading_msg_id = send(loading_text, chat_id=target_chat)

    clear_active_menu(target_chat, loading_msg_id)
    job_nav_gen = get_nav_generation(target_chat)

    concurrency_acquired = False
    try:
        concurrency_acquired = queue.acquire_concurrency_token(timeout=40.0)
        if not creds:
            creds = get_credentials()
        classroom = build("classroom", "v1", credentials=creds)
        drive = build("drive", "v3", credentials=creds)
        gmail = None
        try:
            gmail = build("gmail", "v1", credentials=creds)
        except Exception:
            pass

        res = olive_seed.process_olive_seed_lecture(
            classroom, drive,
            subject_key=subj_key,
            target_file_id=file_id,
            gmail_service=gmail,
            lang=lang,
            force_refresh=force_refresh,
            force_partial=force_partial,
            retry_unresolved=retry_unresolved
        )
        queue.finish_job(job_id, success=True)

        # Unreadable pages limitation notice before proceeding
        if res.get("status") == "needs_unreadable_choice":
            if res_id:
                allowance_mgr.release_olive_slot(res_id, reason="unreadable_choice")
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            unreadable_pages = res.get("unreadable_pages", [])
            total_p = res.get("total_pages", 0)
            read_cnt = res.get("extracted_pages_count", max(0, total_p - len(unreadable_pages)))
            import source_coverage_engine
            ranges = source_coverage_engine.format_page_ranges(unreadable_pages)
            pages_str = ("، ".join(ranges[:8]) if lang == "ar" else ", ".join(ranges[:8]))

            if lang == "ar":
                unreadable_text = (
                    f"⚠️ <b>تنبيه قراءة المصدر · بذرة الزتونة</b>\n\n"
                    f"اتقرت <b>{read_cnt}</b> صفحة بنجاح من أصل <b>{total_p}</b> في محاضرة <b>{clean_title}</b>.\n"
                    f"الصفحات اللي محتاجة مراجعة بصرية: <b>{pages_str}</b>.\n\n"
                    "تحب نحاول نقرأ الصفحات دي تاني ولا نكمل الصورة بالأجزاء المقروءة؟"
                )
            else:
                unreadable_text = (
                    f"⚠️ <b>Source Reading Notice · Olive Seed</b>\n\n"
                    f"Successfully read <b>{read_cnt}</b> of <b>{total_p}</b> pages in <b>{clean_title}</b>.\n"
                    f"Pages with unresolved visual elements: <b>{pages_str}</b>.\n\n"
                    "Would you like to retry reading those pages or continue with the readable sections?"
                )
            unreadable_markup = {
                "inline_keyboard": [
                    [{"text": "🔄 Retry reading pages" if lang == "en" else "🔄 حاول تقرأ الصفحات دي تاني", "callback_data": f"olive_reread:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": "⚠️ Continue with readable pages" if lang == "en" else "⚠️ كمّل بالصفحات المقروءة", "callback_data": f"olive_part:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"olive_subj:{subj_key.lower()}"}],
                    [{"text": i18n.t("btn_cancel", lang), "callback_data": "olive_cancel"}]
                ]
            }
            show_screen(target_chat, unreadable_text, unreadable_markup, incoming_message_id=loading_msg_id)
            return

        # Provider unavailable or quota exhausted
        if res.get("status") == "unavailable":
            if res_id:
                allowance_mgr.release_olive_slot(res_id, reason=res.get("reason_code", "unavailable"))
            unavail_text, unavail_markup = olive_seed.build_olive_unavailable_screen(
                subj_key, file_id, clean_title, reason_code=res.get("reason_code", "PROVIDER_ERROR"), lang=lang, ts=ts
            )
            show_screen(target_chat, unavail_text, unavail_markup, incoming_message_id=loading_msg_id)
            return

        # Success! Mark allowance counted if not served from cache
        if res_id:
            if res.get("from_cache"):
                allowance_mgr.release_olive_slot(res_id, reason="served_from_cache")
            else:
                allowance_mgr.mark_olive_counted(res_id)

        user_navigated_away = (get_nav_generation(target_chat) != job_nav_gen)
        caption, nav_markup = olive_seed.build_olive_delivery_caption_and_markup(
            subj_key, file_id, res.get("title") or clean_title, lang=lang, include_hq_button=True
        )
        final_markup = None if user_navigated_away else nav_markup

        photo_msg_id = send_photo(
            res["image_path"],
            caption=caption,
            reply_markup=final_markup,
            chat_id=target_chat
        )
        if loading_msg_id:
            delete_message(target_chat, loading_msg_id)

        if final_markup and isinstance(photo_msg_id, int):
            set_active_menu(target_chat, photo_msg_id)

    except Exception as e:
        queue.finish_job(job_id, success=False, error_msg=str(e))
        if res_id:
            try:
                allowance_mgr.release_olive_slot(res_id, reason=str(e))
            except Exception:
                pass
        print(f"Error processing Olive Seed for {file_id}:", e)
        ai_resilience.get_ai_manager().record_pipeline_error("olive_seed", e)
        unavail_text, unavail_markup = olive_seed.build_olive_unavailable_screen(
            subj_key, file_id, clean_title, reason_code="PROVIDER_ERROR", lang=lang, ts=ts
        )
        show_screen(target_chat, unavail_text, unavail_markup, incoming_message_id=loading_msg_id)
    finally:
        if concurrency_acquired:
            queue.release_concurrency_token()
        queue.finish_job(job_id, success=False, error_msg="unhandled_exit")


def handle_olive_hq_download(subj_key, file_id, message_id=None, chat_id=None, user_id=None):
    """
    Sends the exact same generated Olive Seed image as a full-quality document
    without regenerating it or consuming allowance.
    """
    import olive_seed
    import lecture_summarizer

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = str(user_id or target_chat).strip()
    lang = i18n.get_user_lang(uid)

    d_cache = durable_cache.get_durable_cache()
    cached = d_cache.get_any_olive_seed(file_id, lang=lang)
    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = (cached or {}).get("title") or lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))

    img_path = (cached or {}).get("image_path")
    if not img_path or not os.path.exists(img_path):
        err_msg = "⚠️ الصورة المحفوظة غير متاحة حاليًا. اضغط لتوليدها من جديد." if lang == "ar" else "⚠️ Cached image file is no longer on disk. Tap below to regenerate."
        ts_hex = f"{int(time.time()):x}"
        markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_olive_generate", lang), "callback_data": f"olive_gen:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                [{"text": i18n.t("btn_another_lecture", lang), "callback_data": f"olive_subj:{subj_key.lower()}"}],
                [{"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"}, {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
            ]
        }
        show_screen(target_chat, err_msg, markup, incoming_message_id=message_id)
        return

    # Keep only ONE active navigation menu: strip keyboard from the preview photo message
    if message_id:
        clear_reply_markup(target_chat, message_id)
        clear_active_menu(target_chat, message_id)

    caption, final_markup = olive_seed.build_olive_delivery_caption_and_markup(
        subj_key, file_id, clean_title, lang=lang, include_hq_button=False
    )
    doc_id = send_document(img_path, caption=caption, reply_markup=final_markup, chat_id=target_chat)
    if isinstance(doc_id, int):
        set_active_menu(target_chat, doc_id)


def show_help_menu(message_id=None, chat_id=None, user_id=None):
    lang = i18n.get_user_lang(user_id or chat_id)
    help_msg = (
        f"{i18n.t('help_title', lang)}\n\n"
        f"{i18n.t('help_body', lang)}"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": i18n.t("btn_lecture_summaries", lang), "callback_data": "nav:subjects"},
                {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
            ]
        ]
    }
    return show_screen(chat_id, help_msg, markup, incoming_message_id=message_id)


# ---------------------------------------------------------------------------
# Feedback Feature UI & Handlers
# ---------------------------------------------------------------------------

def show_feedback_menu(message_id=None, chat_id=None, user_id=None):
    """Presents the initial feedback category picker."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    text = i18n.t("feedback_menu_title", lang)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_fb_suggest", lang), "callback_data": "fb:cat:suggest"}],
            [{"text": i18n.t("btn_fb_problem", lang), "callback_data": "fb:cat:problem"}],
            [{"text": i18n.t("btn_fb_rate", lang), "callback_data": "fb:cat:rate"}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_feedback_category_selection(category: str, message_id=None, chat_id=None, user_id=None):
    """Starts session and prompts user for text message or star rating."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)

    if category in ("suggest", "suggestion"):
        feedback_manager.start_session(uid, "suggestion")
        text = i18n.t("fb_prompt_suggest", lang)
        markup = {
            "inline_keyboard": [
                [
                    {"text": i18n.t("btn_fb_back", lang), "callback_data": "nav:feedback"},
                    {"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}
                ]
            ]
        }
        return show_screen(chat_id, text, markup, incoming_message_id=message_id)

    elif category in ("problem", "report"):
        feedback_manager.start_session(uid, "problem")
        text = i18n.t("fb_prompt_problem", lang)
        markup = {
            "inline_keyboard": [
                [
                    {"text": i18n.t("btn_fb_back", lang), "callback_data": "nav:feedback"},
                    {"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}
                ]
            ]
        }
        return show_screen(chat_id, text, markup, incoming_message_id=message_id)

    elif category == "rate":
        text = i18n.t("fb_rate_title", lang)
        markup = {
            "inline_keyboard": [
                [
                    {"text": "1 ⭐", "callback_data": "fb:rate:1"},
                    {"text": "2 ⭐", "callback_data": "fb:rate:2"},
                    {"text": "3 ⭐", "callback_data": "fb:rate:3"},
                    {"text": "4 ⭐", "callback_data": "fb:rate:4"},
                    {"text": "5 ⭐", "callback_data": "fb:rate:5"}
                ],
                [
                    {"text": i18n.t("btn_fb_back", lang), "callback_data": "nav:feedback"},
                    {"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}
                ]
            ]
        }
        return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_feedback_rating_chosen(rating: int, message_id=None, chat_id=None, user_id=None):
    """Records rating in session and offers optional comment or immediate submit."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    feedback_manager.start_session(uid, "rating", rating=rating)

    text = i18n.t("fb_rate_chosen", lang, stars=rating)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_fb_add_comment", lang), "callback_data": "fb:rate_comment"}],
            [{"text": i18n.t("btn_fb_submit_no_comment", lang), "callback_data": "fb:submit_now"}],
            [{"text": i18n.t("btn_fb_back", lang), "callback_data": "fb:cat:rate"}]
        ]
    }
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_feedback_rate_comment_prompt(message_id=None, chat_id=None, user_id=None):
    """Sets session step to await optional comment for rating."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    feedback_manager.update_session(uid, step="awaiting_rate_comment")

    text = i18n.t("fb_rate_comment_prompt", lang)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_fb_submit_no_comment", lang), "callback_data": "fb:submit_now"}],
            [
                {"text": i18n.t("btn_fb_back", lang), "callback_data": "fb:rate_options"},
                {"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}
            ]
        ]
    }
    return show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_feedback_text_input(raw_text: str, chat_id=None, user_id=None):
    """Called when user sends text message while in feedback session."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    sess = feedback_manager.get_session(uid)
    if not sess:
        return False

    clean_text = (raw_text or "").strip()
    if len(clean_text) > feedback_manager.MAX_FEEDBACK_TEXT_LEN:
        send(i18n.t("fb_too_long", lang), chat_id=chat_id)
        return True

    # Update session draft
    feedback_manager.update_session(uid, draft_text=clean_text, step="preview")

    # Render preview
    cat = sess.get("category", "suggestion")
    cat_label = i18n.t(f"fb_cat_{cat}", lang)
    rating = sess.get("rating")
    rating_line = f"<b>Rating:</b> {rating} ⭐\n" if rating else ""
    if lang == "ar" and rating:
        rating_line = f"<b>التقييم:</b> {rating} ⭐\n"

    safe_preview = feedback_manager.safe_text_preview(clean_text)
    preview_msg = i18n.t("fb_preview_title", lang, cat=cat_label, rating_line=rating_line, text=safe_preview)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_fb_send", lang), "callback_data": "fb:submit_now"}],
            [{"text": i18n.t("btn_fb_edit", lang), "callback_data": "fb:edit"}],
            [{"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}]
        ]
    }
    show_screen(chat_id, preview_msg, markup)
    return True


def handle_feedback_submit(message_id=None, chat_id=None, user_id=None):
    """Durably commits feedback and presents confirmation."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    sess = feedback_manager.get_session(uid)

    if not sess:
        send(i18n.t("menu_expired", lang), chat_id=chat_id)
        show_main_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    cat = sess.get("category", "suggestion")
    rating = sess.get("rating")
    draft_text = sess.get("draft_text")

    success, record, err = feedback_manager.save_feedback(
        category=cat,
        rating=rating,
        text=draft_text,
        user_id=uid
    )

    if not success:
        if err.startswith("cooldown:"):
            rem_sec = err.split(":")[1]
            send(i18n.t("fb_cooldown", lang, sec=rem_sec), chat_id=chat_id)
            return
        elif err == "duplicate":
            # If already saved, treat as success rather than an error
            feedback_manager.clear_session(uid)
            text = i18n.t("fb_submitted_thanks", lang)
            markup = {"inline_keyboard": [[{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]]}
            show_screen(chat_id, text, markup, incoming_message_id=message_id)
            return
        else:
            # Storage error -> show retry
            text = i18n.t("fb_storage_error", lang)
            markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_retry", lang), "callback_data": "fb:submit_now"}],
                    [{"text": i18n.t("btn_cancel", lang), "callback_data": "fb:cancel"}]
                ]
            }
            show_screen(chat_id, text, markup, incoming_message_id=message_id)
            return

    # Success: display thank-you screen
    feedback_manager.clear_session(uid)
    text = i18n.t("fb_submitted_thanks", lang)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }
    show_screen(chat_id, text, markup, incoming_message_id=message_id)

    # Private owner notification (non-blocking, never fails the user if notification fails)
    if CHAT_ID and uid != CHAT_ID and record:
        try:
            notif_msg = feedback_manager.format_owner_notification(record)
            send(notif_msg, chat_id=CHAT_ID)
        except Exception as e:
            print("Owner feedback alert notice:", e)


def handle_feedback_edit(message_id=None, chat_id=None, user_id=None):
    """Allows user to edit feedback text draft."""
    uid = str(user_id or chat_id).strip()
    sess = feedback_manager.get_session(uid)
    if not sess:
        show_feedback_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return
    cat = sess.get("category", "suggestion")
    if cat == "rating":
        handle_feedback_rate_comment_prompt(message_id=message_id, chat_id=chat_id, user_id=uid)
    else:
        handle_feedback_category_selection(cat, message_id=message_id, chat_id=chat_id, user_id=uid)


def handle_feedback_cancel(message_id=None, chat_id=None, user_id=None):
    """Cancels active feedback session and returns to main menu."""
    uid = str(user_id or chat_id).strip()
    lang = i18n.get_user_lang(uid)
    feedback_manager.clear_session(uid)
    text = i18n.t("fb_cancelled", lang)
    markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }
    show_screen(chat_id, text, markup, incoming_message_id=message_id)


def handle_owner_feedback_review(page: int = 0, message_id=None, chat_id=None, user_id=None):
    """Owner-only screen for reviewing submitted feedback."""
    uid = str(user_id or chat_id).strip()
    if CHAT_ID and uid != CHAT_ID:
        send("⛔ Unauthorized: This view is restricted to the bot administrator.", chat_id=chat_id)
        return
    fbs = feedback_manager.get_all_feedbacks(limit=5, offset=page * 5)
    stats = feedback_manager.get_feedback_stats()
    text, markup = feedback_manager.format_owner_review_page(fbs, stats, page=page)
    show_screen(chat_id, text, markup, incoming_message_id=message_id)


def show_generation_options(subj_key, file_id, ts, message_id=None, chat_id=None, creds=None, user_id=None):
    import time
    import lecture_summarizer

    lang = i18n.get_user_lang(user_id or chat_id)

    # 1. Check expiration (24h = 86400s)
    current_time = time.time()
    if ts and (current_time - ts > 86400):
        exp_text = (
            f"<b>{i18n.t('menu_expired', lang)}</b>\n\n"
            f"{i18n.t('choose_subject_title', lang)}"
        )
        exp_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, exp_text, exp_markup, incoming_message_id=message_id)
        return

    # 2. Get title from cache or fallback
    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))
    subj_disp = i18n.get_subject_display_name(subj_key, lang)

    ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"

    prompt_text = i18n.t("generation_options_title", lang, clean_title=clean_title)
    prompt_markup = {
        "inline_keyboard": [
            [{"text": i18n.t("btn_summary_and_questions", lang), "callback_data": f"gb:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_summary_only", lang), "callback_data": f"gs:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_get_original_lecture", lang), "callback_data": f"orig:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
            [{"text": i18n.t("btn_cancel", lang), "callback_data": "nav:cancel"}]
        ]
    }
    return show_screen(chat_id, prompt_text, prompt_markup, incoming_message_id=message_id)


def show_friendly_ai_unavailable_screen(subj_key, file_id, clean_title, lang="en", message_id=None, chat_id=None, include_questions=False):
    """
    Renders friendly unavailable screen matching exact requirements:
    English: '⚠️ AI generation is temporarily unavailable. You can still download the lecture or open a saved summary.'
    Egyptian Arabic: '⚠️ توليد الملخصات بالـ AI مش متاح مؤقتًا. تقدر تنزّل المحاضرة أو تفتح ملخص محفوظ لو موجود.'
    Offers only working actions: [ 📄 Saved summary ] (if exists), [ 📎 Original lecture ], [ 🔄 Retry ], [ 🏠 Main menu ]
    """
    d_cache = durable_cache.get_durable_cache()
    ai_mgr = ai_resilience.get_ai_manager()
    has_saved = d_cache.has_saved_summary(file_id)

    if lang == "ar":
        unavailable_text = "⚠️ توليد الملخصات بالـ AI مش متاح مؤقتًا. تقدر تنزّل المحاضرة أو تفتح ملخص محفوظ لو موجود."
    else:
        unavailable_text = "⚠️ AI generation is temporarily unavailable. You can still download the lecture or open a saved summary."

    buttons = []
    # 1. [ 📄 Saved summary ] ONLY if a saved summary exists!
    if has_saved:
        btn_sum_text = "📄 ملخص محفوظ" if lang == "ar" else "📄 Saved summary"
        buttons.append([{"text": btn_sum_text, "callback_data": f"sum_saved:{subj_key.lower()}:{file_id}"}])

    # 2. [ 📎 Original lecture ]
    btn_orig_text = "📎 المحاضرة الأصلية" if lang == "ar" else "📎 Original lecture"
    buttons.append([{"text": btn_orig_text, "callback_data": f"orig:{subj_key.lower()}:{file_id}"}])

    # 3. [ 🔄 Retry ]
    ts_hex = f"{int(time.time()):x}"
    btn_retry_text = "🔄 إعادة المحاولة" if lang == "ar" else "🔄 Retry"
    q_flag = "1" if include_questions else "0"
    buttons.append([{"text": btn_retry_text, "callback_data": f"lec_retry:{subj_key.lower()}:{file_id}:{ts_hex}:{q_flag}"}])

    # 4. [ 🏠 Main menu ]
    btn_main_text = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main menu"
    buttons.append([{"text": btn_main_text, "callback_data": "nav:main"}])

    markup = {"inline_keyboard": buttons}
    show_screen(chat_id, unavailable_text, markup, incoming_message_id=message_id)


def handle_saved_summary_delivery(subj_key, file_id, message_id=None, chat_id=None, creds=None, user_id=None):
    """Delivers previously generated and saved summary companion directly without AI generation."""
    import lecture_summarizer
    import pdf_generator
    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)
    d_cache = durable_cache.get_durable_cache()
    saved = d_cache.get_any_saved_summary(file_id, lang=lang)
    if not saved or not saved.get("structured_content"):
        fail_msg = "⚠️ لم يتم العثور على ملخص محفوظ لهذه المحاضرة." if lang == "ar" else "⚠️ No saved summary found for this lecture."
        show_screen(chat_id, fail_msg, {"inline_keyboard": [[{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]]}, incoming_message_id=message_id)
        return

    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = saved.get("title") or lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))
    subj = lecture_summarizer.SUBJECT_COURSES.get(subj_key.lower(), {})
    subj_disp = i18n.get_subject_display_name(subj_key, lang)

    # Re-render PDF if missing from disk (e.g. wiped /tmp), zero AI needed!
    pdf_path = saved.get("pdf_path")
    needs_rerender = (saved.get("pdf_renderer_version") != getattr(pdf_generator, "PDF_RENDERER_VERSION", "v2_unicode_glyph_safe"))
    if not pdf_path or not os.path.exists(pdf_path) or needs_rerender:
        clean_file_title = re.sub(r'[\\/*?:"<>|]', "", clean_title).strip()
        summary_pdf_name = f"{subj.get('display_name', subj_key)} — {clean_file_title} — Summary.pdf"
        dest_pdf_path = os.path.join(lecture_summarizer.CACHE_DIR, summary_pdf_name)
        meta = {
            "title": clean_title,
            "subject": subj.get("display_name", subj_key),
            "course": f"{subj.get('code', '')} - {subj.get('display_name', '')}",
            "date": str(saved.get("mtime", "Recent"))[:10],
            "link": saved.get("link", ""),
            "source_file": f"{clean_title}.pdf",
            "subject_key": subj_key.lower()
        }
        try:
            pdf_generator.build_lecture_pdf(dest_pdf_path, meta, saved["structured_content"], lang="en")
            pdf_path = dest_pdf_path
        except Exception as e:
            print("Error re-rendering saved summary PDF:", e)

    if message_id:
        clear_reply_markup(chat_id, message_id)
        clear_active_menu(chat_id, message_id)

    nav_buttons = [
        [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
        [{"text": i18n.t("btn_lecture_recordings", lang), "callback_data": f"rec_subj:{subj_key.lower()}"}],
        [{"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"}, {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
    ]
    markup = {"inline_keyboard": nav_buttons}
    badge = "💾 ملخص محفوظ" if lang == "ar" else "💾 Saved Summary"
    caption = f"{subj_disp} · {clean_title}\n{i18n.t('summary_ready', lang)} · {badge}"
    doc_id = send_document(pdf_path, caption=caption, reply_markup=markup, chat_id=chat_id)
    if isinstance(doc_id, int):
        set_active_menu(chat_id, doc_id)


def handle_owner_ai_status(chat_id=None, user_id=None):
    """Renders owner-only system and AI status view."""
    uid = str(user_id or chat_id).strip()
    if CHAT_ID and uid != CHAT_ID:
        send("⛔ Unauthorized: This status view is restricted to the bot owner.", chat_id=chat_id)
        return

    ai_mgr = ai_resilience.get_ai_manager()
    cache = durable_cache.get_durable_cache()
    queue = job_queue.get_job_queue()

    avail, pause_reason, rem_sec = ai_mgr.is_ai_available()
    circuit_str = "🟢 Healthy (Closed)" if avail else f"🔴 Paused (Open: {pause_reason})"
    if rem_sec and rem_sec > 0:
        circuit_str += f" — Resets in ~{int(rem_sec//60)}m"

    last_succ = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ai_mgr.last_success_time))} UTC" if ai_mgr.last_success_time else "None yet"
    last_err = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ai_mgr.last_error_time))} UTC" if ai_mgr.last_error_time else "None"
    last_err_detail = ai_resilience.sanitize_sensitive_details(ai_mgr.last_error_msg or "None")
    last_pipe_time = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ai_mgr.last_pipeline_error_time))} UTC" if getattr(ai_mgr, 'last_pipeline_error_time', 0) else "None"
    last_pipe_err = ai_resilience.sanitize_sensitive_details(getattr(ai_mgr, 'last_pipeline_error', '') or "None")
    last_pipe_stage = getattr(ai_mgr, 'last_pipeline_stage', '') or "None"
    env_key_configured = "Yes (env)" if bool(os.environ.get("GROQ_API_KEY", "").strip()) else ("Yes (fallback)" if ai_mgr.primary_provider.is_available() else "No")

    c_stats = cache.get_stats()
    q_stats = queue.get_queue_stats()

    status_text = (
        "🤖 <b>AI & System Status (Owner Only)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Primary Provider:</b> {ai_mgr.primary_provider.name}\n"
        f"• <b>GROQ_API_KEY Configured:</b> {env_key_configured}\n"
        f"• <b>Candidate Models:</b> {', '.join(ai_mgr.primary_provider.get_candidate_models())}\n"
        f"• <b>Last Used Model:</b> {ai_mgr.last_used_model or 'None yet'}\n"
        f"• <b>Circuit Breaker:</b> {circuit_str}\n"
        f"• <b>Last Success:</b> {last_succ}\n"
        f"• <b>Last Provider Error:</b> {last_err} ({ai_mgr.last_error_kind.value if ai_mgr.last_error_kind else 'None'}) — {last_err_detail}\n"
        f"• <b>Last Pipeline Exception:</b> {last_pipe_time} [{last_pipe_stage}] — {last_pipe_err}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Queue Concurrency:</b> {q_stats['active_jobs_count']} / {q_stats['max_concurrency']} active\n"
        f"• <b>Active Users:</b> {q_stats['active_users_count']}\n"
        f"• <b>Max Transient Retries:</b> {q_stats['max_retries']}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Cache Hit Ratio:</b> {c_stats['hit_ratio_percent']}% ({c_stats['hits']} hits / {c_stats['misses']} misses)\n"
        f"• <b>Cached Summaries:</b> {c_stats['cached_summaries_count']}\n"
        f"• <b>Cached Question Sets:</b> {c_stats['cached_questions_count']}\n"
        f"• <b>Cached Extractions:</b> {c_stats['cached_extractions_count']}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Secondary Fallback:</b> Disabled (Awaiting explicit owner approval)\n"
        f"• <b>Host Hardware:</b> AMD Ryzen 7 5700X (8C/16T), 16GB RAM, AMD Radeon RX 6600 (8GB VRAM)\n"
    )
    send(status_text, chat_id=chat_id)


def _fetch_remote_reminders_subscribers(opener=None):
    """Best-effort live fetch of reminders.json from GitHub on serverless runtimes
    so /stats reflects newly synced subscribers even before the next deploy."""
    if not (os.environ.get("VERCEL") or os.environ.get("STATS_FETCH_REMOTE") == "1"):
        return None
    repo = (os.environ.get("GH_REPO") or "ahmed3ozgy123-eng/classroom-bot").strip()
    ref = (os.environ.get("GH_REF") or "main").strip()
    url = f"https://api.github.com/repos/{repo}/contents/reminders.json?ref={ref}"
    headers = {
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ClassroomBot/1.0",
    }
    token = (os.environ.get("GH_DISPATCH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with (opener or urllib.request.urlopen)(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("subscribers"), dict):
            return data
    except Exception:
        pass
    return None


def handle_owner_stats(chat_id=None, user_id=None):
    """Owner-only subscriber statistics view (aggregate counts only, no raw IDs)."""
    uid = str(user_id or chat_id or "").strip()
    owner_id = str(CHAT_ID or "").strip()
    if not owner_id or uid != owner_id:
        send("⛔ Unauthorized: This view is restricted to the bot owner.", chat_id=chat_id)
        return

    lang = i18n.get_user_lang(uid)
    rem = load_reminders()
    source_label = "reminders.json"
    remote_rem = _fetch_remote_reminders_subscribers()
    if remote_rem:
        merged_subs = dict(remote_rem.get("subscribers") or {})
        local_subs = rem.get("subscribers") or {}
        for k, v in local_subs.items():
            if k not in merged_subs:
                merged_subs[k] = v
            elif isinstance(v, dict) and isinstance(merged_subs.get(k), dict):
                l_ts = max(float(v.get("updated_at") or 0), float(v.get("last_seen") or 0))
                r_ts = max(float(merged_subs[k].get("updated_at") or 0), float(merged_subs[k].get("last_seen") or 0))
                if l_ts > r_ts:
                    merged_subs[k] = v
        rem = dict(rem)
        rem["enabled"] = bool(remote_rem.get("enabled", rem.get("enabled", True)))
        rem["subscribers"] = merged_subs
        source_label = "GitHub live + local"

    subs = rem.get("subscribers") if isinstance(rem.get("subscribers"), dict) else {}
    total = len(subs)
    active_count = sum(1 for v in subs.values() if isinstance(v, dict) and v.get("enabled", True))
    paused_count = total - active_count

    now_ts = time.time()
    seen_24h = 0
    seen_7d = 0
    for v in subs.values():
        if not isinstance(v, dict):
            continue
        ts = max(float(v.get("last_seen") or 0), float(v.get("updated_at") or 0))
        if ts > 0:
            age = now_ts - ts
            if age <= 86400:
                seen_24h += 1
            if age <= 7 * 86400:
                seen_7d += 1

    extra_count = len(_parse_extra_broadcast_chat_ids())
    prem_count = len(user_allowance_manager.get_premium_user_ids())
    global_on = bool(rem.get("enabled", True))

    if lang == "ar":
        sw_txt = "🟢 مفعّل" if global_on else "🔴 متوقف"
        msg = (
            "📊 <b>إحصائيات مستخدمي البوت (للمالك فقط)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"• 👥 <b>إجمالي المسجلين:</b> {total}\n"
            f"• ✅ <b>مفعّل لهم التنبيهات:</b> {active_count}\n"
            f"• 🔕 <b>موقوفين (/reminders off):</b> {paused_count}\n"
            f"• 🕒 <b>نشطين آخر 24 ساعة:</b> {seen_24h}\n"
            f"• 📅 <b>نشطين آخر 7 أيام:</b> {seen_7d}\n"
            f"• 👑 <b>مستخدمي البريميوم:</b> {prem_count}\n"
            f"• 📣 <b>قنوات/معرفات بث إضافية:</b> {extra_count}\n"
            f"• ⚡ <b>حالة البث العام:</b> {sw_txt}\n"
            f"• 🗂 <b>المصدر:</b> <code>{source_label}</code>\n\n"
            "ℹ️ <i>العدد يضم كل من أرسل رسالة أو ضغط زرًا بعد تفعيل المزامنة التلقائية.</i>"
        )
    else:
        sw_txt = "🟢 Enabled" if global_on else "🔴 Disabled"
        msg = (
            "📊 <b>Bot Subscriber Stats (Owner Only)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"• 👥 <b>Total recorded:</b> {total}\n"
            f"• ✅ <b>Alerts enabled:</b> {active_count}\n"
            f"• 🔕 <b>Opted out (/reminders off):</b> {paused_count}\n"
            f"• 🕒 <b>Active (last 24h):</b> {seen_24h}\n"
            f"• 📅 <b>Active (last 7d):</b> {seen_7d}\n"
            f"• 👑 <b>Premium users:</b> {prem_count}\n"
            f"• 📣 <b>Extra broadcast targets:</b> {extra_count}\n"
            f"• ⚡ <b>Global broadcast switch:</b> {sw_txt}\n"
            f"• 🗂 <b>Source:</b> <code>{source_label}</code>\n\n"
            "ℹ️ <i>Counts include users who interacted after automatic subscriber sync was enabled.</i>"
        )
    send(msg, chat_id=chat_id)


def handle_page_details(subj_key, file_id, ts, message_id=None, chat_id=None, user_id=None):
    import time
    import lecture_summarizer
    import durable_cache
    import source_coverage_engine

    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)
    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))
    ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"

    d_cache = durable_cache.get_durable_cache()
    manifest = d_cache.get_extraction(file_id, cand_info.get("date", "")[:10]) or {}
    unreadable = manifest.get("unreadable_pages", [])
    unresolved_details = manifest.get("unresolved_details", {})
    total_p = manifest.get("total_pages", len(unreadable))
    read_cnt = manifest.get("extracted_pages_count", max(0, total_p - len(unreadable)))

    lines = []
    if lang == "ar":
        lines.append(f"📋 <b>تفاصيل صفحات محاضرة: {clean_title}</b>\n")
        lines.append(f"• إجمالي الصفحات: <b>{total_p}</b>")
        lines.append(f"• صفحات مقروءة بنجاح: <b>{read_cnt}</b>")
        lines.append(f"• صفحات محتاجة مراجعة: <b>{len(unreadable)}</b>\n")
        lines.append("<b>حالة كل صفحة:</b>")
        for p in unreadable[:15]:
            det = unresolved_details.get(p, {}) or unresolved_details.get(str(p), {})
            reason = det.get("reason", "رسومات بيانية أو جداول بصرية")
            lines.append(f"• صفحة <b>{p}</b>: {reason}")
        if len(unreadable) > 15:
            lines.append(f"• <i>...وغيرها ({len(unreadable)-15} صفحة أخرى)</i>")
    else:
        lines.append(f"📋 <b>Page Details for: {clean_title}</b>\n")
        lines.append(f"• Total pages: <b>{total_p}</b>")
        lines.append(f"• Successfully read: <b>{read_cnt}</b>")
        lines.append(f"• Needing review: <b>{len(unreadable)}</b>\n")
        lines.append("<b>Page-by-page status:</b>")
        for p in unreadable[:15]:
            det = unresolved_details.get(p, {}) or unresolved_details.get(str(p), {})
            reason = det.get("reason", "Visual diagrams or tables")
            lines.append(f"• Page <b>{p}</b>: {reason}")
        if len(unreadable) > 15:
            lines.append(f"• <i>...and {len(unreadable)-15} more pages</i>")

    det_text = "\n".join(lines)
    det_markup = {
        "inline_keyboard": [
            [{"text": "🔄 Retry reading these pages" if lang == "en" else "🔄 حاول تقرأ الصفحات دي تاني", "callback_data": f"re_read:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": "⚠️ Continue with partial summary" if lang == "en" else "⚠️ كمّل بملخص جزئي", "callback_data": f"gen_part:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_back", lang), "callback_data": f"subj:{subj_key.lower()}"}],
            [{"text": i18n.t("btn_cancel", lang), "callback_data": "nav:cancel"}]
        ]
    }
    show_screen(chat_id, det_text, det_markup, incoming_message_id=message_id)


def handle_lecture_selection(subj_key, file_id, ts, include_questions=False, target_questions=30, message_id=None, chat_id=None, creds=None, user_id=None, force_refresh=False, force_partial=False, allow_broad=False, retry_unresolved=False):
    import time
    import shutil
    import lecture_summarizer

    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)

    # 1. Check expiration (24h = 86400s)
    current_time = time.time()
    if ts and (current_time - ts > 86400):
        exp_text = (
            f"<b>{i18n.t('menu_expired', lang)}</b>\n\n"
            f"{i18n.t('choose_subject_title', lang)}"
        )
        exp_markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, exp_text, exp_markup, incoming_message_id=message_id)
        return

    # 2. Get readable display title
    sel_cache = lecture_summarizer.load_selection_cache()
    cand_info = sel_cache.get(file_id, {})
    clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))

    # 2.3 Check cache before consuming allowance
    import durable_cache
    import user_allowance_manager
    d_cache = durable_cache.get_durable_cache()
    cached_sum = d_cache.get_summary(file_id, cand_info.get("date", "")[:10], lang="en")
    summary_cached = bool(cached_sum and cached_sum.get("structured_content"))
    cached_q = d_cache.get_questions(file_id, cand_info.get("date", "")[:10], lang="en", target_count=target_questions) if include_questions else None
    questions_cached = bool(
        include_questions and cached_q and cached_q.get("questions_data")
        and cached_q.get("count") == target_questions
        and len(set(q.get("answer") for q in (cached_q.get("questions_data") or []) if isinstance(q, dict))) == 4
        and cached_q.get("pdf_path") and os.path.exists(cached_q["pdf_path"])
    )

    # Summary generation slot is only consumed if a new summary will actually be generated
    will_generate_summary = force_refresh or not summary_cached
    res_id = None
    allowance_mgr = user_allowance_manager.get_user_allowance_manager()

    if will_generate_summary:
        idemp_key = f"sum_{subj_key.lower()}_{file_id}_{lang}"
        allowed, res_id, status_dict = allowance_mgr.reserve_slot(uid, idemp_key)
        if not allowed and not retry_unresolved:
            next_slot = status_dict.get("next_slot_available_at")
            blocked_text = user_allowance_manager.format_blocked_message(next_slot, lang=lang)
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            has_saved = d_cache.has_saved_summary(file_id)
            blocked_markup = user_allowance_manager.format_blocked_markup(subj_key, file_id, ts_hex, has_saved=has_saved, lang=lang)
            show_screen(chat_id, blocked_text, blocked_markup, incoming_message_id=message_id)
            return

        rem = status_dict.get("remaining", 0)
        is_prem = status_dict.get("is_premium", user_allowance_manager.is_premium_user(uid))
        allowance_notice = user_allowance_manager.format_allowance_notice(rem, lang=lang, is_premium=is_prem) if not retry_unresolved else None
    else:
        allowance_notice = None

    # 2.5 Job Queue Check (Per-user rate limit & duplicate tap prevention)
    queue = job_queue.get_job_queue()
    job_type = "both" if include_questions else "summary"
    acquired, reason, job_id = queue.try_acquire_slot(uid, file_id, job_type=job_type, lang=lang)
    if not acquired:
        if res_id:
            allowance_mgr.release_slot(res_id, reason="queue_busy")
        if reason == "DUPLICATE_ACTIVE":
            dup_msg = "⏳ طلبك لنفس المحاضرة قيد التجهيز حاليًا..." if lang == "ar" else "⏳ An identical request for this lecture is already in progress..."
            send(dup_msg, chat_id=chat_id)
            return
        elif reason == "USER_BUSY":
            busy_msg = "⏳ لديك طلب قيد التجهيز بالفعل. يرجى الانتظار حتى يكتمل." if lang == "ar" else "⏳ You already have an active generation job in progress. Please wait for it to complete."
            send(busy_msg, chat_id=chat_id)
            return

    # 3. Loading animation until PDF sent, then it disappears
    loading_msg_id = message_id
    loading_text = allowance_notice or i18n.t("loading", lang)
    if message_id:
        edit_message_text_raw(chat_id, message_id, loading_text, reply_markup=None)
        clear_reply_markup(chat_id, message_id)
    else:
        loading_msg_id = send(loading_text, chat_id=chat_id)

    # Clear active menu since buttons are removed while job is running
    clear_active_menu(chat_id, loading_msg_id)
    job_nav_gen = get_nav_generation(chat_id)

    # Start animated loading worker
    stop_loading, loading_thread = start_loading_animation(chat_id, loading_msg_id, clean_title)

    # 4. Process lecture
    concurrency_acquired = False
    try:
        concurrency_acquired = queue.acquire_concurrency_token(timeout=40.0)
        if not creds:
            creds = get_credentials()
        classroom = build("classroom", "v1", credentials=creds)
        drive = build("drive", "v3", credentials=creds)
        gmail = None
        try:
            gmail = build("gmail", "v1", credentials=creds)
        except Exception:
            pass
        import question_job
        offload_questions = bool(
            include_questions
            and question_job.should_offload()
            and os.environ.get("GH_DISPATCH_TOKEN")
            and not questions_cached
        )
        res = lecture_summarizer.process_subject_lecture(
            classroom, drive,
            subject_key=subj_key,
            target_file_id=file_id,
            include_questions=(include_questions and not offload_questions),
            target_questions=target_questions,
            gmail_service=gmail,
            lang=lang,
            force_refresh=force_refresh,
            force_partial=force_partial,
            allow_broad=allow_broad,
            user_id=uid,
            reservation_id=res_id,
            retry_unresolved=retry_unresolved
        )
        queue.finish_job(job_id, success=True)

        # 4.5. Check if source has unreadable or uncertain visual pages
        if res.get("needs_unreadable_choice"):
            stop_loading.set()
            loading_thread.join(timeout=1.0)
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            unreadable_pages = res.get("unreadable_pages", [])
            total_p = res.get("total_pages", 0)
            read_cnt = res.get("extracted_pages_count", max(0, total_p - len(unreadable_pages)))
            unresolved_details = res.get("unresolved_details", {})

            # Format consecutive pages into ranges e.g. 12–14, 20, 25
            import source_coverage_engine
            ranges = source_coverage_engine.format_page_ranges(unreadable_pages)
            if len(ranges) <= 8:
                pages_str = "، ".join(ranges) if lang == "ar" else ", ".join(ranges)
            else:
                pages_str = "، ".join(ranges[:8]) + (" وغيرها" if lang == "ar" else ", and more")

            # Determine primary failure reason
            has_quota = any(d.get("category") == "quota_exhausted" for d in unresolved_details.values())
            has_timeout = any(d.get("category") == "timeout" for d in unresolved_details.values())
            has_proc_err = any(d.get("category") == "processing_error" for d in unresolved_details.values())

            if has_quota:
                primary_reason = "نفاد حصة الـ AI مؤقتًا" if lang == "ar" else "AI quota temporarily exhausted"
            elif has_timeout:
                primary_reason = "انتهت مهلة استجابة الـ AI" if lang == "ar" else "AI request timed out"
            elif has_proc_err:
                primary_reason = "خطأ مؤقت أثناء معالجة الصفحة" if lang == "ar" else "Temporary error while processing page"
            else:
                primary_reason = "رسومات بيانية أو جداول بصرية محتاجة تحليل دقيق" if lang == "ar" else "Visual diagrams or tables requiring detailed interpretation"

            unreadable_text = (
                f"⚠️ <b>Source Processing Notice</b>\n\n"
                f"Successfully read <b>{read_cnt}</b> of <b>{total_p}</b> pages in <b>{clean_title}</b>.\n"
                f"Pages needing review: <b>{pages_str}</b>.\n\n"
                f"<b>Reason:</b> {primary_reason}.\n\n"
                "How would you like to proceed?"
            ) if lang == "en" else (
                f"⚠️ <b>لسه فيه صفحات محتاجة مراجعة</b>\n\n"
                f"اتقرت <b>{read_cnt}</b> صفحة بنجاح من أصل <b>{total_p}</b> في محاضرة <b>{clean_title}</b>.\n"
                f"الصفحات اللي فيها مشكلة: <b>{pages_str}</b>.\n\n"
                f"<b>السبب:</b> {primary_reason}.\n\n"
                "تحب تعمل إيه دلوقتي؟"
            )

            unreadable_markup = {
                "inline_keyboard": [
                    [{"text": "🔄 Retry reading these pages" if lang == "en" else "🔄 حاول تقرأ الصفحات دي تاني", "callback_data": f"re_read:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": "⚠️ Continue with partial summary" if lang == "en" else "⚠️ كمّل بملخص جزئي", "callback_data": f"gen_part:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": "📋 Page details" if lang == "en" else "📋 تفاصيل الصفحات", "callback_data": f"pg_det:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_cancel", lang), "callback_data": "nav:cancel"}]
                ]
            }
            show_screen(chat_id, unreadable_text, unreadable_markup, incoming_message_id=loading_msg_id)
            return

        # 4.6. Check if lecture has more topics than 30 questions can test
        if res.get("needs_question_choice"):
            stop_loading.set()
            loading_thread.join(timeout=1.0)
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            full_cnt = res.get("full_topic_count", 0)
            untested = res.get("untested_topics", [])
            untested_str = ", ".join(untested[:3])
            if len(untested) > 3:
                untested_str += f"... (+{len(untested)-3} more)"

            q_choice_text = (
                f"ℹ️ <b>Comprehensive Topic Coverage</b>\n\n"
                f"'{clean_title}' contains {full_cnt} distinct topics. A 30-question set will leave {len(untested)} topics untested ({untested_str}).\n\n"
                f"Choose your revision mode:"
            ) if lang == "en" else (
                f"ℹ️ <b>تغطية موضوعات المحاضرة</b>\n\n"
                f"محاضرة '{clean_title}' فيها {full_cnt} موضوع منفصل. سقف الـ ٣٠ سؤال هيسيب {len(untested)} موضوعات بدون اختبار ({untested_str}).\n\n"
                f"اختار نظام المراجعة المفضل ليك:"
            )
            q_choice_markup = {
                "inline_keyboard": [
                    [{"text": "📝 30 questions — broad revision" if lang == "en" else "📝 ٣٠ سؤال — مراجعة عامة", "callback_data": f"gb_broad:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": f"🎯 Full topic coverage — {full_cnt} questions" if lang == "en" else f"🎯 تغطية كاملة لكل الموضوعات — {full_cnt} سؤال", "callback_data": f"gb_full:{full_cnt}:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_cancel", lang), "callback_data": "nav:cancel"}]
                ]
            }
            show_screen(chat_id, q_choice_text, q_choice_markup, incoming_message_id=loading_msg_id)
            return

        # 5. Check if source was too short for 30 questions
        if res.get("limited_source"):
            stop_loading.set()
            loading_thread.join(timeout=1.0)
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            w_cnt = res.get("word_count", 0)
            p_cnt = res.get("page_count", 1)
            lim_text = (
                f"⚠️ <b>{i18n.t('error_generic', lang)}</b>\n\n"
                f"'{clean_title}' contains limited text ({w_cnt} words, {p_cnt} page/slide), "
                "which is insufficient to generate 30 distinct practice questions without padding or repetition.\n\n"
                "A focused set of 10 practice questions can be reliably generated from this material."
            ) if lang == "en" else (
                f"⚠️ <b>المحتوى محدود</b>\n\n"
                f"محاضرة '{clean_title}' فيها كلام قليل ({w_cnt} كلمة، {p_cnt} صفحة/شريحة)، "
                "وده مش كفاية لتوليد ٣٠ سؤال مختلفين من غير تكرار.\n\n"
                "ممكن نولد ١٠ أسئلة مركزة بدقة من المحتوى ده."
            )
            lim_markup = {
                "inline_keyboard": [
                    [{"text": "📝 Summary + 10 questions" if lang == "en" else "📝 الملخص + ١٠ أسئلة", "callback_data": f"gl:10:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_summary_only", lang), "callback_data": f"gs:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                    [{"text": i18n.t("btn_cancel", lang), "callback_data": "nav:cancel"}]
                ]
            }
            show_screen(chat_id, lim_text, lim_markup, incoming_message_id=loading_msg_id)
            return

        # 6. Delivery
        user_navigated_away = (get_nav_generation(chat_id) != job_nav_gen)

        subj_disp = i18n.get_subject_display_name(subj_key, lang)
        emoji = lecture_summarizer.SUBJECT_EMOJIS.get(subj_key.lower(), "📚")

        # Compact navigation menu: exactly one active menu on final output
        nav_buttons = [
            [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
            [{"text": i18n.t("btn_lecture_recordings", lang), "callback_data": f"rec_subj:{subj_key.lower()}"}],
            [
                {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
            ]
        ]
        final_markup = None if user_navigated_away else {"inline_keyboard": nav_buttons}

        # 7. Document captions: short, uncluttered, mobile-friendly
        summary_caption = f"{subj_disp} · {clean_title}\n{i18n.t('summary_ready', lang)}"
        if res.get("from_cache"):
            summary_caption += f" · {i18n.t('cached_badge', lang)}"

        if include_questions and res.get("questions_pdf_path") and os.path.exists(res["questions_pdf_path"]):
            # Summary + Practice Questions delivery
            q_cnt = res.get("questions_count", target_questions)
            questions_caption = f"📝 {q_cnt} أسئلة تدريب · الإجابات متضمنة" if lang == "ar" else f"📝 {q_cnt} practice questions · Answers included"

            send_document(res["pdf_path"], caption=summary_caption, chat_id=chat_id)
            q_doc_res = send_document(res["questions_pdf_path"], caption=questions_caption, reply_markup=final_markup, chat_id=chat_id)
            if final_markup:
                if isinstance(q_doc_res, int):
                    set_active_menu(chat_id, q_doc_res)
                elif not q_doc_res:
                    fallback_id = send("Choose your next step 👇" if lang == "en" else "اختار الخطوة الجاية 👇", reply_markup=final_markup, chat_id=chat_id)
                    if fallback_id:
                        set_active_menu(chat_id, fallback_id)

        else:
            # Summary only (or question generation encountered an error)
            if include_questions and res.get("questions_error"):
                send_document(res["pdf_path"], caption=summary_caption, chat_id=chat_id)

                ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
                fail_q_text = (
                    f"⚠️ <b>Practice questions notice:</b>\n"
                    f"Your summary companion has been delivered above, but the practice questions could not be prepared ({res['questions_error']}).\n\n"
                    "Tap below to retry question generation:"
                ) if lang == "en" else (
                    f"⚠️ <b>تنبيه أسئلة التدريب:</b>\n"
                    f"الملخص وصلك فوق تمام، لكن تعذر تجهيز أسئلة التدريب ({res['questions_error']}).\n\n"
                    "اضغط تحت لتجربة توليد الأسئلة مرة تانية:"
                )
                fail_buttons = [
                    [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                    [
                        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                    ]
                ]
                show_screen(chat_id, fail_q_text, {"inline_keyboard": fail_buttons})
            else:
                sum_doc_res = send_document(res["pdf_path"], caption=summary_caption, reply_markup=final_markup, chat_id=chat_id)
                if final_markup:
                    if isinstance(sum_doc_res, int):
                        set_active_menu(chat_id, sum_doc_res)
                    elif not sum_doc_res:
                        fallback_id = send("Choose your next step 👇" if lang == "en" else "اختار الخطوة الجاية 👇", reply_markup=final_markup, chat_id=chat_id)
                        if fallback_id:
                            set_active_menu(chat_id, fallback_id)
                if offload_questions:
                    worker_inputs = {
                        "file_id": file_id,
                        "subj_key": subj_key.lower(),
                        "chat_id": chat_id,
                        "user_id": uid,
                        "lang": lang,
                        "target_questions": str(target_questions),
                        "allow_broad": "1" if allow_broad else "0",
                        "request_id": question_job.new_request_id(),
                    }
                    dispatched, disp_reason = question_job.dispatch_worker(worker_inputs)
                    if dispatched:
                        q_wait_msg = (
                            f"⏳ جاري تجهيز {target_questions} سؤال تدريب في الخلفية... هتوصلك هنا أول ما تجهز (~دقيقة أو دقيقتين)."
                            if lang == "ar"
                            else f"⏳ Preparing {target_questions} practice questions in background... They will arrive in ~1-2 minutes."
                        )
                        send(q_wait_msg, chat_id=chat_id)
                    else:
                        ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
                        fail_disp_msg = (
                            "⚠️ Practice questions notice: Could not dispatch background generator right now. Tap below to retry:"
                            if lang == "en"
                            else "⚠️ تنبيه أسئلة التدريب: تعذر بدء تجهيز الأسئلة في الخلفية حاليًا. اضغط إعادة المحاولة:"
                        )
                        fail_buttons = [
                            [{"text": i18n.t("btn_retry", lang), "callback_data": f"rq:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                            [{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                        ]
                        send(fail_disp_msg, reply_markup={"inline_keyboard": fail_buttons}, chat_id=chat_id)

        stop_loading.set()
        loading_thread.join(timeout=1.0)
        if loading_msg_id:
            delete_message(chat_id, loading_msg_id)

        if res.get("temp_dir"):
            shutil.rmtree(res["temp_dir"], ignore_errors=True)

    except ValueError as ve:
        queue.finish_job(job_id, success=False, error_msg=str(ve))
        if res_id:
            try:
                allowance_mgr.release_slot(res_id, reason=str(ve))
            except Exception:
                pass
        stop_loading.set()
        loading_thread.join(timeout=1.0)
        err_msg = str(ve)
        if "Summary generation allowance" in err_msg:
            st_now = allowance_mgr.get_allowance_status(uid)
            next_slot = st_now.get("next_slot_available_at")
            blocked_text = user_allowance_manager.format_blocked_message(next_slot, lang=lang)
            ts_hex = f"{int(ts):x}" if ts else f"{int(time.time()):x}"
            has_saved = d_cache.has_saved_summary(file_id)
            blocked_markup = user_allowance_manager.format_blocked_markup(subj_key, file_id, ts_hex, has_saved=has_saved, lang=lang)
            show_screen(chat_id, blocked_text, blocked_markup, incoming_message_id=loading_msg_id)
        elif "validation" in err_msg.lower() or "substantive" in err_msg.lower():
            ai_resilience.get_ai_manager().record_pipeline_error("summary_validation", ve)
            show_friendly_ai_unavailable_screen(subj_key, file_id, clean_title, lang=lang, message_id=loading_msg_id, chat_id=chat_id, include_questions=include_questions)
        else:
            ai_resilience.get_ai_manager().record_pipeline_error("lecture_value_error", ve)
            fail_text = f"⚠️ <b>Processing Notice:</b>\n{err_msg}" if lang == "en" else f"⚠️ <b>تنبيه:</b>\n{err_msg}"
            fail_buttons = []
            link = cand_info.get("link")
            if link and str(link).startswith("http"):
                fail_buttons.append([{"text": i18n.t("btn_open_in_drive", lang), "url": str(link)}])
            fail_buttons.append([{"text": i18n.t("btn_choose_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}])
            fail_buttons.append([
                {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
            ])
            show_screen(chat_id, fail_text, {"inline_keyboard": fail_buttons}, incoming_message_id=loading_msg_id)

    except Exception as e:
        queue.finish_job(job_id, success=False, error_msg=str(e))
        if res_id:
            try:
                allowance_mgr.release_slot(res_id, reason=str(e))
            except Exception:
                pass
        stop_loading.set()
        loading_thread.join(timeout=1.0)
        print(f"Error processing selected lecture {file_id}:", e)
        ai_resilience.get_ai_manager().record_pipeline_error("process_subject_lecture", e)
        # Render friendly unavailable screen with only working buttons (Saved summary, Original lecture, Retry, Main menu)
        show_friendly_ai_unavailable_screen(subj_key, file_id, clean_title, lang=lang, message_id=loading_msg_id, chat_id=chat_id, include_questions=include_questions)

    finally:
        if concurrency_acquired:
            queue.release_concurrency_token()



def handle_get_original_pdf(subj_key, file_id, ts=None, message_id=None, chat_id=None, creds=None, user_id=None):
    """
    Downloads and sends the authentic original lecture PDF directly as a Telegram document.
    - Resolves the exact lecture selected in this menu without choosing newest at download time.
    - Zero AI calls: Does not generate summaries, practice questions, or call Groq AI.
    - Preserves the original file untouched and unmodified.
    - Sent to the authorized requesting chat_id / user_id.
    - Provides a compact post-delivery menu:
      [ 📄 Summary options ] (reopens choices for that exact lecture)
      [ 📚 Another lecture ]
      [ ⬅️ Subjects ] [ 🏠 Main menu ]
    """
    import time
    import lecture_summarizer
    from googleapiclient.discovery import build

    target_chat = str(chat_id or CHAT_ID).strip()
    uid = str(user_id or target_chat).strip()
    lang = i18n.get_user_lang(uid)

    # In-flight protection against duplicate taps
    key = (target_chat, f"orig_{file_id}")
    with _recording_lock:
        if key in _in_flight_recordings:
            return
        _in_flight_recordings.add(key)

    try:
        # 1. Clear previous active menu keyboard
        if message_id:
            clear_reply_markup(target_chat, message_id)
            clear_active_menu(target_chat, message_id)

        sel_cache = lecture_summarizer.load_selection_cache()
        cand_info = sel_cache.get(file_id, {})
        if not cand_info:
            d_cache = durable_cache.get_durable_cache()
            saved = d_cache.get_any_saved_summary(file_id, lang=lang)
            if saved:
                cand_info = {
                    "title": saved.get("title"),
                    "filename": f"{saved.get('title')}.pdf",
                    "link": saved.get("link")
                }

        clean_title = lecture_summarizer.clean_display_title(cand_info.get("title"), cand_info.get("filename"))

        if ts:
            if isinstance(ts, str):
                ts_hex = ts
            else:
                try:
                    ts_hex = f"{int(ts):x}"
                except Exception:
                    ts_hex = f"{int(time.time()):x}"
        else:
            ts_hex = f"{int(time.time()):x}"

        # 2. Check if orig_pdf_path exists in CACHE_DIR (preserve .pptx extension when downloading authentic .pptx slides)
        raw_orig_fname = cand_info.get("filename") or f"{clean_title}.pdf"
        safe_fname = re.sub(r"[^\w\.\-]", "_", raw_orig_fname)
        orig_pdf_name = f"Original_{file_id}_{safe_fname}"
        if not orig_pdf_name.lower().endswith((".pdf", ".pptx")):
            orig_pdf_name += ".pdf"
        orig_pdf_path = os.path.join(lecture_summarizer.CACHE_DIR, orig_pdf_name)

        # Check cache index for cached orig_pdf_path
        if not os.path.exists(orig_pdf_path):
            cache = lecture_summarizer.load_cache()
            for k, v in cache.items():
                if k.startswith(f"{file_id}_") and isinstance(v, dict):
                    c_orig = v.get("orig_pdf_path")
                    if c_orig and os.path.exists(c_orig):
                        orig_pdf_path = c_orig
                        break

        download_error = None
        # If still not found, download the authentic original directly without AI or modification
        if not os.path.exists(orig_pdf_path):
            try:
                if not creds:
                    creds = get_credentials()
                if str(file_id).startswith("gmail_"):
                    gmail = build("gmail", "v1", credentials=creds)
                    lecture_summarizer.ensure_gmail_lecture_pdf(gmail, {"file_id": file_id, "filename": safe_fname}, orig_pdf_path)
                elif str(file_id).startswith("flip_") or "fliphtml5" in str(cand_info.get("link", "")).lower():
                    lecture_summarizer.convert_fliphtml5_to_pdf(cand_info.get("link"), orig_pdf_path, title=clean_title)
                else:
                    drive = build("drive", "v3", credentials=creds)
                    # Check size before downloading to respect Telegram 50 MB bot limit
                    try:
                        meta = drive.files().get(fileId=file_id, fields="size, webViewLink").execute()
                        f_size = int(meta.get("size") or 0)
                        if f_size > 49 * 1024 * 1024:
                            download_error = "FILE_TOO_LARGE"
                    except Exception:
                        pass
                    if not download_error:
                        lecture_summarizer.download_drive_file(drive, file_id, orig_pdf_path, max_size_mb=49)
            except Exception as e:
                download_error = str(e)
                print(f"Could not retrieve original PDF for {file_id}:", e)

        # 3. Delivery on success
        if os.path.exists(orig_pdf_path) and os.path.getsize(orig_pdf_path) > 0 and not download_error:
            caption = i18n.t("orig_lecture_caption", lang, title=clean_title)
            nav_markup = {
                "inline_keyboard": [
                    [{"text": i18n.t("btn_summary_options", lang), "callback_data": f"lec:{subj_key.lower()}:{file_id}:{ts_hex}"}],
                    [{"text": i18n.t("btn_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}],
                    [
                        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                    ]
                ]
            }
            doc_res = send_document(
                orig_pdf_path,
                caption=caption,
                reply_markup=nav_markup,
                chat_id=target_chat
            )
            if isinstance(doc_res, int):
                set_active_menu(target_chat, doc_res)
            return

        # 4. Delivery error screen with touch retry and back options
        link = cand_info.get("link")
        safe_link = privacy_filter.inspect_and_sanitize_link(str(link)) if link else None

        fail_buttons = [
            [{"text": i18n.t("btn_retry", lang), "callback_data": f"orig:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_summary_options", lang), "callback_data": f"lec:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": i18n.t("btn_another_lecture", lang), "callback_data": f"subj:{subj_key.lower()}"}]
        ]
        if safe_link:
            fail_buttons.insert(1, [{"text": i18n.t("btn_open_in_drive", lang), "url": safe_link}])
        fail_buttons.append([
            {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
            {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
        ])

        if download_error == "FILE_TOO_LARGE":
            if lang == "ar":
                notice_text = f"⚠️ <b>حجم المحاضرة الأصلية كبير على تيليجرام (أكبر من 50 ميجا):</b> {clean_title}\n\nتقدر تفتحها أو تنزلها مباشرة عبر درايف بالزرار اللي تحت:"
            else:
                notice_text = f"⚠️ <b>Original lecture file exceeds Telegram bot limit (50 MB):</b> {clean_title}\n\nYou can access and view it directly in Google Drive below:"
        else:
            if lang == "ar":
                notice_text = f"⚠️ <b>تعذر تنزيل المحاضرة الأصلية مباشرة:</b> {clean_title}\n\nتقدر تعيد المحاولة أو تختار خطوة تانية بالأسفل:"
            else:
                notice_text = f"⚠️ <b>Could not download the original lecture directly:</b> {clean_title}\n\nYou can retry or choose an option below:"

        show_screen(target_chat, notice_text, {"inline_keyboard": fail_buttons}, incoming_message_id=message_id)

    finally:
        with _recording_lock:
            _in_flight_recordings.discard(key)


def dispatch_callback(cb_data, message_id=None, chat_id=None, creds=None, user_id=None):
    data_str = (cb_data or "").strip()
    if not data_str:
        return

    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)

    # Language selection: lang:<lang_code>
    if data_str.startswith("lang:"):
        parts = data_str.split(":")
        selected_lang = parts[1].strip().lower() if len(parts) > 1 else "en"
        i18n.save_user_language(uid, selected_lang)
        # Update persistent reply keyboard in the selected language
        send(i18n.t("start_welcome", selected_lang), reply_markup=get_reply_keyboard(selected_lang), chat_id=chat_id)
        # Redraw main menu in place in the selected language
        show_main_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # Language switch prompt: nav:language
    if data_str == "nav:language":
        show_language_picker(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # 0. Get original lecture PDF on demand: orig:<subj_key>:<file_id> or orig:<subj_key>:<file_id>:<ts_hex>
    # Also support gorig:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("orig:") or data_str.startswith("gorig:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1]
            file_id = parts[2]
            ts = parts[3] if len(parts) > 3 else "0"
            handle_get_original_pdf(subj_key, file_id, ts=ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
            return

    # 0.5. Saved summary delivery: sum_saved:<subj_key>:<file_id>
    if data_str.startswith("sum_saved:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1]
            file_id = parts[2]
            handle_saved_summary_delivery(subj_key, file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
            return

    # 0.6. Retry lecture generation: lec_retry:<subj_key>:<file_id>:<ts_hex>[:<q_flag>]
    if data_str.startswith("lec_retry:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except Exception:
                ts = 0
            include_q = (parts[4] == "1") if len(parts) >= 5 else False
            ai_mgr = ai_resilience.get_ai_manager()
            avail, reason, rem_sec = ai_mgr.is_ai_available()
            if not avail:
                # If pause is a short transient cooldown (<= 60s) and not a permanent credential/billing block, allow explicit user retry
                if (rem_sec is not None and rem_sec <= 60.0) and ai_mgr.last_error_kind not in (
                    ai_resilience.AIErrorKind.BILLING_RESTRICTION,
                    ai_resilience.AIErrorKind.INVALID_CREDENTIALS
                ):
                    ai_mgr.reset_circuit_breaker()
                else:
                    retry_wait_msg = "⚠️ توليد الـ AI غير متاح حاليًا بسبب تجاوز الحد اليومي. يرجى المحاولة لاحقًا." if lang == "ar" else "⚠️ AI generation is currently paused due to daily quota exhaustion. Please try again later."
                    if rem_sec and rem_sec > 0:
                        retry_wait_msg += f" (تقريبًا بعد {max(1, int(rem_sec//60))} دقيقة)" if lang == "ar" else f" (Resets in ~{max(1, int(rem_sec//60))} minutes)"
                    send(retry_wait_msg, chat_id=chat_id)
                    return
            handle_lecture_selection(subj_key, file_id, ts, include_questions=include_q, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
            return

    # Register user as active reminder subscriber
    cid_cb = str(chat_id or uid or "").strip()
    if cid_cb:
        register_reminder_subscriber(cid_cb, user_id=uid)

    # Reminders callbacks
    if data_str in ["nav:reminders", "reminders:menu"]:
        show_reminders_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str.startswith("reminders:"):
        action = data_str.split(":", 1)[1].strip()
        set_user_reminders_enabled(chat_id or uid, action == "on")
        show_reminders_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # Premium Drive callbacks
    if data_str in ["nav:premium_drive", "prem_nav:refresh"]:
        show_premium_drive_menu(folder_id="root", page=0, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds, force_refresh=(data_str == "prem_nav:refresh"))
        return

    if data_str.startswith("prem_nav:refresh:"):
        f_id = data_str.split(":", 2)[2].strip()
        show_premium_drive_menu(folder_id=f_id, page=0, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds, force_refresh=True)
        return

    if data_str.startswith("prem_fold:"):
        f_id = data_str.split(":", 1)[1].strip()
        show_premium_drive_menu(folder_id=f_id, page=0, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds)
        return

    if data_str.startswith("prem_fp:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            f_id = parts[1]
            try:
                p_num = max(0, int(parts[2]))
            except (ValueError, TypeError):
                p_num = 0
            show_premium_drive_menu(folder_id=f_id, page=p_num, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds)
        return

    if data_str.startswith("prem_page:"):
        try:
            page_num = max(0, int(data_str.split(":", 1)[1]))
        except (ValueError, TypeError):
            page_num = 0
        show_premium_drive_menu(folder_id="root", page=page_num, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds)
        return

    if data_str.startswith("prem_dl:"):
        file_id = data_str.split(":", 1)[1].strip()
        handle_premium_file_download(file_id, message_id=message_id, chat_id=chat_id, user_id=uid, creds=creds)
        return

    # 1. Command callback (e.g. cmd:/quiz, cmd:/reminders)
    if data_str.startswith("cmd:"):
        cmd_text = data_str[4:].strip()
        clear_t = None
        if message_id:
            clear_active_menu(chat_id, message_id)
            clear_t = threading.Thread(target=clear_reply_markup, args=(chat_id, message_id), daemon=True)
            clear_t.start()
        try:
            dispatch_command(cmd_text, creds=creds, chat_id=chat_id, user_id=uid)
        finally:
            if clear_t is not None:
                clear_t.join(timeout=2.0)
        return

    # 2. Navigation callbacks
    if data_str == "nav:main":
        show_main_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "nav:subjects":
        show_subject_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "nav:olive_subjects":
        show_olive_subject_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "olive_cancel":
        cancel_text = i18n.t("olive_cancelled", lang)
        cancel_markup = {
            "inline_keyboard": [
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, cancel_text, cancel_markup, incoming_message_id=message_id)
        return

    if data_str.startswith("olive_subj:"):
        subj_key = data_str.split(":", 1)[1].strip()
        show_olive_lecture_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if data_str.startswith("olive_p:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1].strip()
            try:
                page = int(parts[2])
            except ValueError:
                page = 0
            show_olive_lecture_menu(subj_key, page=page, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if data_str.startswith("olive_ref:"):
        parts = data_str.split(":")
        subj_key = parts[1] if len(parts) > 1 else ""
        show_olive_lecture_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, force_reload=True, user_id=uid)
        return

    if data_str.startswith("olive_lec:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except ValueError:
                ts = 0
            show_olive_confirmation(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if data_str.startswith("olive_gen:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except ValueError:
                ts = 0
            handle_olive_seed_generation(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if data_str.startswith("olive_reread:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except ValueError:
                ts = 0
            handle_olive_seed_generation(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid, retry_unresolved=True)
        return

    if data_str.startswith("olive_part:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except ValueError:
                ts = 0
            handle_olive_seed_generation(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid, force_partial=True)
        return

    if data_str.startswith("olive_hq:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1]
            file_id = parts[2]
            handle_olive_hq_download(subj_key, file_id, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "nav:help":
        show_help_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "nav:feedback":
        show_feedback_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # Feedback feature actions
    if data_str.startswith("fb:cat:"):
        cat = data_str[7:].strip()
        handle_feedback_category_selection(cat, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str.startswith("fb:rate:"):
        try:
            stars = int(data_str[8:].strip())
        except (ValueError, TypeError):
            stars = 5
        handle_feedback_rating_chosen(stars, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "fb:rate_comment":
        handle_feedback_rate_comment_prompt(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "fb:rate_options":
        sess = feedback_manager.get_session(uid)
        stars = sess.get("rating", 5) if sess else 5
        handle_feedback_rating_chosen(stars, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "fb:submit_now":
        handle_feedback_submit(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "fb:edit":
        handle_feedback_edit(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str == "fb:cancel":
        handle_feedback_cancel(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # Owner review callbacks
    if data_str.startswith("fb_rev:page:"):
        parts = data_str.split(":")
        try:
            p = int(parts[2])
        except (IndexError, ValueError):
            p = 0
        handle_owner_feedback_review(page=p, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    if data_str.startswith("fb_rev:ack:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            f_id = parts[2]
            try:
                p = int(parts[3]) if len(parts) > 3 else 0
            except (IndexError, ValueError):
                p = 0
            feedback_manager.mark_feedback_reviewed(f_id)
            handle_owner_feedback_review(page=p, message_id=message_id, chat_id=chat_id, user_id=uid)
            return

    if data_str == "nav:rec_subjects":
        show_recordings_subject_menu(message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # Recordings subject selection: rec_subj:<subject_key>
    if data_str.startswith("rec_subj:"):
        subj_key = data_str[9:].strip()
        show_recordings_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # Recordings page pagination: rec_p:<subj_key>:<page>
    if data_str.startswith("rec_p:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1]
            try:
                page = int(parts[2])
            except ValueError:
                page = 0
            show_recordings_menu(subj_key, page=page, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # Recordings refresh: rec_ref:<subj_key>
    if data_str.startswith("rec_ref:"):
        parts = data_str.split(":")
        subj_key = parts[1] if len(parts) > 1 else ""
        show_recordings_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, force_refresh=True, user_id=uid)
        return

    # Large recording split into audio parts: rec_split:<file_id> or rec_split_force:<file_id>
    if data_str.startswith("rec_split:") or data_str.startswith("rec_split_force:"):
        parts = data_str.split(":")
        force = (parts[0] == "rec_split_force")
        file_id = parts[1] if len(parts) > 1 else ""
        if file_id:
            handle_recording_split_delivery(file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid, force_resend=force)
        return

    # Raw verbatim transcript .txt download: rec_tr_txt:<file_id>
    if data_str.startswith("rec_tr_txt:"):
        parts = data_str.split(":")
        file_id = parts[1] if len(parts) > 1 else ""
        if file_id:
            handle_recording_raw_text(file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # AI transcription of any recording: rec_tr:<file_id> or rec_tr_force:<file_id>
    if data_str.startswith("rec_tr:") or data_str.startswith("rec_tr_force:"):
        parts = data_str.split(":")
        force_regen = (parts[0] == "rec_tr_force")
        file_id = parts[1] if len(parts) > 1 else ""
        if file_id:
            handle_recording_transcription(file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid, force_regen=force_regen)
        return

    # Direct audio download for <= 50 MB recordings: rec_dl:<file_id> or rec_retry:<file_id>
    if data_str.startswith("rec_dl:") or data_str.startswith("rec_retry:"):
        parts = data_str.split(":")
        file_id = parts[1] if len(parts) > 1 else ""
        if file_id:
            handle_recording_download(file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # Recording action options menu: rec:<file_id>
    if data_str.startswith("rec:"):
        parts = data_str.split(":")
        file_id = parts[1] if len(parts) > 1 else ""
        if file_id:
            handle_recording_selection(file_id, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if data_str == "nav:cancel":
        cancel_text = i18n.t("selection_cancelled", lang)
        cancel_markup = {
            "inline_keyboard": [
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        show_screen(chat_id, cancel_text, cancel_markup, incoming_message_id=message_id)
        return

    # 3. Subject selection callback: subj:<subject_key>
    if data_str.startswith("subj:"):
        subj_key = data_str[5:].strip()
        show_lecture_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 3.5 Lecture list pagination callback: lec_p:<subject_key>:<page>
    if data_str.startswith("lec_p:"):
        parts = data_str.split(":")
        if len(parts) >= 3:
            subj_key = parts[1].strip()
            try:
                page = int(parts[2])
            except ValueError:
                page = 0
            show_lecture_menu(subj_key, page=page, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 4. Refresh lectures callback: ref:<subject_key>:<ts_hex>
    if data_str.startswith("ref:"):
        parts = data_str.split(":")
        subj_key = parts[1] if len(parts) > 1 else ""
        show_lecture_menu(subj_key, page=0, message_id=message_id, chat_id=chat_id, creds=creds, force_reload=True, user_id=uid)
        return

    # 5. Lecture selected from list -> Show generation preference menu!
    # lec:<subject_key>:<file_id>:<ts_hex>
    if data_str.startswith("lec:"):
        parts = data_str.split(":")
        if len(parts) >= 4:
            subj_key = parts[1]
            file_id = parts[2]
            try:
                ts = int(parts[3], 16)
            except ValueError:
                ts = 0
            show_generation_options(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 6. Generation option: Summary + 30 questions
    # gb:<subj_key>:<file_id>:<ts_hex> or gen:both:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gb:") or data_str.startswith("gen:both:"):
        parts = data_str.split(":")
        subj_key = parts[-3]
        file_id = parts[-2]
        try:
            ts = int(parts[-1], 16)
        except ValueError:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=True, target_questions=30, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 7. Generation option: Summary only
    # gs:<subj_key>:<file_id>:<ts_hex> or gen:sum:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gs:") or data_str.startswith("gen:sum:"):
        parts = data_str.split(":")
        subj_key = parts[-3]
        file_id = parts[-2]
        try:
            ts = int(parts[-1], 16)
        except ValueError:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=False, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 8. Generation option: Limited questions (e.g. 10 questions)
    # gl:<cnt>:<subj_key>:<file_id>:<ts_hex> or gen:lim:<cnt>:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gl:") or data_str.startswith("gen:lim:"):
        parts = data_str.split(":")
        try:
            cnt = int(parts[1]) if parts[0] == "gl" else int(parts[2])
        except Exception:
            cnt = 10
        subj_key = parts[-3]
        file_id = parts[-2]
        try:
            ts = int(parts[-1], 16)
        except ValueError:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=True, target_questions=cnt, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 9. Retry questions option: rq:<subj_key>:<file_id>:<ts_hex> or retry_q:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("rq:") or data_str.startswith("retry_q:"):
        parts = data_str.split(":")
        subj_key = parts[-3]
        file_id = parts[-2]
        try:
            ts = int(parts[-1], 16)
        except ValueError:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=True, target_questions=30, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 10. Retry reading unreadable pages: re_read:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("re_read:"):
        parts = data_str.split(":")
        subj_key = parts[1]
        file_id = parts[2]
        try:
            ts = int(parts[3], 16)
        except Exception:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=False, force_refresh=False, retry_unresolved=True, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 10.5 Page details inspection: pg_det:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("pg_det:"):
        parts = data_str.split(":")
        subj_key = parts[1]
        file_id = parts[2]
        try:
            ts = int(parts[3], 16)
        except Exception:
            ts = 0
        handle_page_details(subj_key, file_id, ts, message_id=message_id, chat_id=chat_id, user_id=uid)
        return

    # 11. Continue with partial labelled result: gen_part:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gen_part:"):
        parts = data_str.split(":")
        subj_key = parts[1]
        file_id = parts[2]
        try:
            ts = int(parts[3], 16)
        except Exception:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=False, force_partial=True, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 12. Broad revision 30 questions: gb_broad:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gb_broad:"):
        parts = data_str.split(":")
        subj_key = parts[1]
        file_id = parts[2]
        try:
            ts = int(parts[3], 16)
        except Exception:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=True, target_questions=30, allow_broad=True, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # 13. Full topic coverage N questions: gb_full:<cnt>:<subj_key>:<file_id>:<ts_hex>
    if data_str.startswith("gb_full:"):
        parts = data_str.split(":")
        try:
            cnt = int(parts[1])
        except Exception:
            cnt = 30
        subj_key = parts[2]
        file_id = parts[3]
        try:
            ts = int(parts[4], 16)
        except Exception:
            ts = 0
        handle_lecture_selection(subj_key, file_id, ts, include_questions=True, target_questions=cnt, allow_broad=True, message_id=message_id, chat_id=chat_id, creds=creds, user_id=uid)
        return

    # Default fallback: route slash commands only; never treat unknown stale button payloads as typed text
    if data_str.startswith("/"):
        dispatch_command(data_str, creds=creds, chat_id=chat_id, user_id=uid)
    else:
        print(f"Ignoring unknown callback payload: {data_str[:64]}")



def handle_legacy_lecture_command(command_text, chat_id=None, user_id=None):
    import shutil
    import lecture_summarizer
    uid = user_id or chat_id
    lang = i18n.get_user_lang(uid)
    parts = command_text.strip().split()
    cmd = parts[0].lstrip("/").lower()
    subcmd = parts[1].lower() if len(parts) > 1 else ""

    if cmd not in lecture_summarizer.SUBJECT_COURSES:
        return

    subj_info = lecture_summarizer.SUBJECT_COURSES[cmd]
    clean_sub_name = i18n.get_subject_display_name(cmd, lang)
    creds = get_credentials()
    classroom = build("classroom", "v1", credentials=creds)
    drive = build("drive", "v3", credentials=creds)
    gmail = None
    try:
        gmail = build("gmail", "v1", credentials=creds)
    except Exception:
        pass

    # Subcommand: list
    if subcmd == "list":
        send(f"🔍 Searching for recent candidate lecture materials in {clean_sub_name}...", chat_id=chat_id)
        candidates = lecture_summarizer.find_candidate_lectures(classroom, subj_info["course_id"], subject_key=cmd, gmail_service=gmail, drive_service=drive)
        if not candidates:
            send(i18n.t("no_lectures_found", lang), chat_id=chat_id)
            return

        lines = [f"📚 All Lectures ({len(candidates)}) — {clean_sub_name}", ""]
        for idx, c in enumerate(candidates, 1):
            d_str = c["date"][:10] if c.get("date") else "Recent"
            lines.append(f"[{idx}] {c['title']} ({d_str})")
        lines.append("")
        lines.append(f"To summarize a specific lecture, send:\n/{cmd} lecture <number>")
        send("\n".join(lines), chat_id=chat_id)
        return

    # Subcommand: lecture <number>
    lecture_idx = 1
    if subcmd == "lecture" and len(parts) > 2:
        try:
            lecture_idx = int(parts[2])
        except ValueError:
            lecture_idx = 1

    force_refresh = (subcmd == "refresh")

    loading_msg_id = send(i18n.t("loading", lang), chat_id=chat_id)
    stop_loading, loading_thread = start_loading_animation(chat_id, loading_msg_id, clean_sub_name)

    try:
        res = lecture_summarizer.process_subject_lecture(classroom, drive, cmd, lecture_idx, force_refresh=force_refresh, gmail_service=gmail, lang=lang, user_id=user_id)
        clean_title = lecture_summarizer.clean_display_title(res.get("title"), res.get("filename"))
        emoji = lecture_summarizer.SUBJECT_EMOJIS.get(cmd.lower(), "📚")
        summary_caption = f"{emoji} {clean_sub_name} · {clean_title}\n{i18n.t('summary_ready', lang)}"
        if res.get("from_cache"):
            summary_caption += f" · ⚡ {i18n.t('cached_badge', lang)}"
        send_document(res["pdf_path"], caption=summary_caption, chat_id=chat_id)
        stop_loading.set()
        loading_thread.join(timeout=1.0)
        if loading_msg_id:
            delete_message(chat_id, loading_msg_id)
        if res.get("temp_dir"):
            shutil.rmtree(res["temp_dir"], ignore_errors=True)
    except Exception as e:
        stop_loading.set()
        loading_thread.join(timeout=1.0)
        if loading_msg_id:
            delete_message(chat_id, loading_msg_id)
        print(f"Lecture processing error for {cmd}:", e)
        send(i18n.t("error_prefix", lang, error=_safe_err_html(e)), chat_id=chat_id)


NEAR_COMMANDS = [
    {
        "title": "🐀 Pharma II (/pharma2)",
        "title_ar": "🐀 فارما 2 (Pharma II)",
        "command": "/pharma2",
        "callback": "subj:pharma2",
        "keywords": ["pharma2", "pharma", "pharmacology", "pharma ii", "pharmacology 2", "pharmacology ii", "dr nada", "nada sallam", "antiepileptics", "antiepileptic", "epilepsy", "seizures", "seizure", "aeds", "antipsychotics", "antidepressants", "anxiolytics", "فارما", "فارماكولوجي", "فارما 2", "صرع", "تشنجات"]
    },
    {
        "title": "🦠 Microbiology (/micro)",
        "title_ar": "🦠 ميكروبيولوجي (Microbiology)",
        "command": "/micro",
        "callback": "subj:micro",
        "keywords": ["micro", "microbiology", "microbio", "micro biology", "bacteria", "virology", "microbial", "ميكرو", "ميكروبيولوجي", "بكتيريا", "فيروسات"]
    },
    {
        "title": "🪱 Parasitology (/para)",
        "title_ar": "🪱 باراسيتولوجي (Parasitology)",
        "command": "/para",
        "callback": "subj:para",
        "keywords": ["para", "parasitology", "parasite", "parasites", "worms", "helminths", "protozoa", "بارا", "باراسيتولوجي", "طفيليات", "ديدان"]
    },
    {
        "title": "🏥 Community Pharmacy (/community)",
        "title_ar": "🏥 كوميونيتي (Community Pharmacy)",
        "command": "/community",
        "callback": "subj:community",
        "keywords": ["community", "community pharmacy", "comm", "otc", "dispensing", "symptoms in the pharmacy", "minor ailments", "respiratory tract", "headache", "gastrointestinal", "acne", "eczema", "athlete's foot", "dandruff", "musculoskeletal", "ppc 501", "ppc501", "كوميونيتي", "صيدلة مجتمع", "صيدلية المجتمع", "صيدلية", "صداع", "كحة"]
    },
    {
        "title": "🌿 Phytochemistry (/phytochem)",
        "title_ar": "🌿 فيتوكيمستري (Phytochemistry)",
        "command": "/phytochem",
        "callback": "subj:phytochem",
        "keywords": ["phytochem", "phytochemistry", "phyto", "herbal", "pharmacognosy", "carbohydrates", "medicinal plants", "فيتو", "فيتوكيمستري", "عقاقير", "أعشاب"]
    },
    {
        "title": "💊 Dosage Forms 3 (/ptc505)",
        "title_ar": "💊 دوزج 3 (Dosage Forms 3)",
        "command": "/ptc505",
        "callback": "subj:ptc505",
        "keywords": ["ptc505", "ptc", "dosage forms", "dosage forms 3", "dosage 3", "dosage", "pharmaceutics", "suppositories", "دوزج", "صيدلانيات", "اشكال صيدلية", "تحاميل", "لبوس"]
    },
    {
        "title": "📝 Nearest Quiz (/quiz)",
        "title_ar": "📝 أقرب كويز (/quiz)",
        "command": "/quiz",
        "callback": "cmd:/quiz",
        "keywords": ["quiz", "quizzes", "nearest quiz", "exam", "exams", "test", "midterm", "finals", "schedule", "deadlines", "كويز", "امتحان", "ميدترم", "اختبار", "جدول"]
    },
    {
        "title": "📚 Lecture Summaries",
        "title_ar": "📚 ملخصات المحاضرات",
        "command": "/lectures",
        "callback": "nav:subjects",
        "keywords": ["lectures", "lecture", "lecture summaries", "summaries", "summary", "subjects", "study", "materials", "محاضرات", "ملخصات", "ملخص", "محاضرة"]
    },
    {
        "title": "🫒 Olive Seed",
        "title_ar": "🫒 بذرة الزتونة",
        "command": "/olive",
        "callback": "nav:olive_subjects",
        "keywords": ["olive", "olive seed", "oliveseed", "visual summary", "infographic", "بذرة الزتونة", "الزتونة", "زتونة", "بذرة"]
    },
    {
        "title": "🎧 Lecture Recordings (/recordings)",
        "title_ar": "🎧 تسجيلات المحاضرات (/recordings)",
        "command": "/recordings",
        "callback": "nav:rec_subjects",
        "keywords": ["recordings", "recording", "records", "record", "audio", "voice", "listen", "lecture recordings", "lecture records", "m4a", "sound", "mp3", "تسجيلات", "تسجيل", "فويس", "صوت", "ريكورد"]
    },
    {
        "title": "🔄 Auto-Refresh All (/refresh)",
        "title_ar": "🔄 تحديث تلقائي (/refresh)",
        "command": "/refresh",
        "callback": "cmd:/refresh",
        "keywords": ["refresh", "reload", "check", "check new", "update", "sync", "new content", "auto refresh", "scan", "auto-refresh", "تحديث", "ريفريش", "تحديث تلقائي"]
    },
    {
        "title": "🔔 Reminders (/reminders)",
        "title_ar": "🔔 تنبيهات المواعيد (/reminders)",
        "command": "/reminders",
        "callback": "cmd:/reminders",
        "keywords": ["reminders", "reminder", "remind", "deadline reminders", "deadlines", "alerts", "notifications", "تنبيهات", "تذكير", "مواعيد"]
    },
    {
        "title": "🌐 Language Settings (/language)",
        "title_ar": "🌐 تغيير اللغة (/language)",
        "command": "/language",
        "callback": "nav:language",
        "keywords": ["language", "lang", "arabic", "english", "egyptian", "لغة", "اللغة", "عربي", "انجليزي", "تغيير اللغة", "اختار اللغة"]
    },
    {
        "title": "❓ Help & Commands (/help)",
        "title_ar": "❓ المساعدة ودليل الأوامر (/help)",
        "command": "/help",
        "callback": "nav:help",
        "keywords": ["help", "commands", "instructions", "how to use", "info", "مساعدة", "اوامر", "شرح"]
    },
    {
        "title": "🏠 Main Menu (/start)",
        "title_ar": "🏠 القائمة الرئيسية (/start)",
        "command": "/start",
        "callback": "nav:main",
        "keywords": ["start", "menu", "main menu", "home", "ابدأ", "القائمة", "الرئيسية", "ستارت"]
    }
]


def find_nearest_commands(query, top_n=3):
    """
    Finds the nearest bot commands matching the user query using prefix,
    substring, and sequence similarity.
    """
    import difflib
    q = (query or "").strip().lower()
    q = re.sub(r"^[!/]+", "", q).strip()
    if not q:
        return []

    scored = []
    for item in NEAR_COMMANDS:
        best_score = 0.0
        clean_cmd = item["command"].lstrip("/")
        if q == clean_cmd:
            best_score = 1.0
        else:
            for kw in item["keywords"]:
                if q == kw:
                    best_score = max(best_score, 0.99)
                elif kw.startswith(q) or q.startswith(kw):
                    ratio = min(len(q), len(kw)) / max(len(q), len(kw))
                    score = 0.85 + (0.12 * ratio)
                    best_score = max(best_score, score)
                elif q in kw:
                    best_score = max(best_score, 0.80)
                else:
                    sim = difflib.SequenceMatcher(None, q, kw).ratio()
                    if sim > 0.55:
                        best_score = max(best_score, sim * 0.88)

        title_clean = item["title"].lower()
        if q in title_clean:
            best_score = max(best_score, 0.82)
        else:
            sim_t = difflib.SequenceMatcher(None, q, title_clean).ratio()
            if sim_t > 0.55:
                best_score = max(best_score, sim_t * 0.82)

        if best_score >= 0.50:
            scored.append((best_score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored:
        return []

    top_score = scored[0][0]
    filtered = []
    for score, item in scored:
        if top_score >= 0.88:
            if score >= max(0.65, top_score - 0.25):
                filtered.append(item)
        else:
            if score >= 0.50:
                filtered.append(item)
        if len(filtered) >= top_n:
            break

    return filtered


def handle_nearest_command(query, chat_id=None, creds=None, user_id=None):
    """
    Displays the nearest matching command(s) as tap-to-execute interactive buttons.
    """
    import html
    lang = i18n.get_user_lang(user_id or chat_id)
    matches = find_nearest_commands(query)
    if not matches:
        text = i18n.t("unknown_command", lang)
        markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_summaries", lang), "callback_data": "nav:subjects"}],
                [{"text": i18n.t("btn_quiz", lang), "callback_data": "cmd:/quiz"}],
                [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
            ]
        }
    else:
        text = "🔍 " + i18n.t("did_you_mean", lang)
        buttons = []
        for m in matches:
            btn_title = m["title_ar"] if lang == "ar" and "title_ar" in m else m["title"]
            buttons.append([{"text": btn_title, "callback_data": m["callback"]}])
        buttons.append([
            {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:subjects"},
            {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
        ])
        markup = {"inline_keyboard": buttons}

    show_screen(chat_id, text, markup)


def dispatch_command(raw_text, data=None, creds=None, chat_id=None, user_id=None):
    import lecture_summarizer
    text = (raw_text or "").strip()
    cmd_lower = text.lower()
    if cmd_lower.startswith("/") and "@" in cmd_lower.split()[0]:
        parts_cmd = text.split(None, 1)
        base_cmd = parts_cmd[0].split("@", 1)[0]
        text = f"{base_cmd} {parts_cmd[1]}" if len(parts_cmd) > 1 else base_cmd
        cmd_lower = text.lower()
    cmd_word = cmd_lower.split()[0].lstrip("/") if cmd_lower.startswith("/") else ""

    uid = user_id or chat_id
    cid_cmd = str(chat_id or uid or "").strip()
    if cid_cmd:
        register_reminder_subscriber(cid_cmd, user_id=uid)

    # If the user has not selected a language yet, prompt the language picker first
    if not i18n.has_user_set_lang(uid):
        show_language_picker(message_id=None, chat_id=chat_id, user_id=uid)
        return

    lang = i18n.get_user_lang(uid)

    # Clear feedback session if the user executes standard navigation or commands
    if text.startswith("/") or cmd_lower in [
        "📄 lecture summaries", "📚 lecture summaries", "lecture summaries", "summaries", "📚", "📄",
        "📄 ملخصات المحاضرات", "📚 ملخصات المحاضرات", "ملخصات المحاضرات", "ملخصات", "المحاضرات",
        "🫒 olive seed", "olive seed", "🫒 بذرة الزتونة", "بذرة الزتونة", "الزتونة", "زتونة", "🫒",
        "🎧 lecture recordings", "lecture recordings", "recordings", "records", "🎧",
        "🎧 تسجيلات المحاضرات", "تسجيلات المحاضرات", "تسجيلات", "تسجيل", "ريكوردات",
        "❓ help", "help", "/help", "❓ المساعدة", "المساعدة", "مساعدة", "دليل",
        "/language", "/lang", "language", "lang", "🌐 language", "🌐 تغيير اللغة", "تغيير اللغة", "اللغة", "اختار اللغة",
        "🏠 main menu", "main menu", "menu", "الرئيسية", "القائمة الرئيسية",
        "📝 nearest quiz", "📝 أقرب كويز", "أقرب كويز", "اقرب كويز", "كويز",
        "🔄 auto-refresh", "🔄 تحديث تلقائي", "تحديث", "تحديث تلقائي",
        "💬 feedback", "💬 رأيك يهمنا", "رأي", "رأيك يهمنا",
        "feedback review", "مراجعة الملاحظات", "حالة الذكاء الاصطناعي", "حالة الـ ai"
    ]:
        feedback_manager.clear_session(uid)

    # Feedback direct command
    if cmd_lower in ["/feedback", "feedback", "رأي", "رأيك يهمنا", "💬 feedback", "💬 رأيك يهمنا"]:
        show_feedback_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    # Owner-only feedback review command
    if cmd_lower in ["/feedback_review", "/feedbacks", "feedback review", "مراجعة الملاحظات"]:
        handle_owner_feedback_review(page=0, message_id=None, chat_id=chat_id, user_id=uid)
        return

    # Touch Navigation button from Persistent Reply Keyboard
    if cmd_lower in [
        "📄 lecture summaries", "📚 lecture summaries", "lecture summaries", "summaries", "📚", "📄",
        "📄 ملخصات المحاضرات", "📚 ملخصات المحاضرات", "ملخصات المحاضرات", "ملخصات", "المحاضرات"
    ]:
        show_subject_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in [
        "🫒 olive seed", "olive seed", "/olive", "/oliveseed", "🫒",
        "🫒 بذرة الزتونة", "بذرة الزتونة", "الزتونة", "زتونة"
    ]:
        show_olive_subject_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in [
        "🎧 lecture recordings", "lecture recordings", "recordings", "records", "🎧", "/recordings", "/records",
        "🎧 تسجيلات المحاضرات", "تسجيلات المحاضرات", "تسجيلات", "تسجيل", "ريكوردات"
    ]:
        show_recordings_subject_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in ["❓ help", "help", "/help", "❓ المساعدة", "المساعدة", "مساعدة", "دليل"]:
        show_help_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in ["/language", "/lang", "language", "lang", "🌐 language", "🌐 تغيير اللغة", "تغيير اللغة", "اللغة", "اختار اللغة"]:
        show_language_picker(message_id=None, chat_id=chat_id, user_id=uid)
        return

    # Owner-only AI status view
    if cmd_lower in ["/ai_status", "/aistatus", "ai status", "حالة الذكاء الاصطناعي", "حالة الـ ai"]:
        handle_owner_ai_status(chat_id=chat_id, user_id=uid)
        return

    # Owner-only subscriber stats view
    if cmd_lower in ["/stats", "stats", "/users", "الاحصائيات", "الإحصائيات", "احصائيات", "إحصائيات", "عدد المستخدمين"]:
        handle_owner_stats(chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in ["/refresh", "refresh", "sync", "update", "check new", "تحديث", "تحديث تلقائي", "🔄 auto-refresh", "🔄 تحديث تلقائي"]:
        send(i18n.t("refresh_scanning_all", lang), chat_id=chat_id)
        res = run_auto_refresh(force=True, chat_id=chat_id)
        cnt = res.get("alerts_count", 0)
        stats = res.get("stats", {})
        if lang == "ar":
            status_msg = (
                "✅ <b>تم التحديث التلقائي بنجاح!</b>\n\n"
                f"• 📚 <b>الكلاس روم:</b> مفحوص ({stats.get('classroom', 0)} عنصر)\n"
                f"• ✉️ <b>الجيميل:</b> تم الفحص\n"
                f"• 📅 <b>التقويم:</b> مفحوص ({stats.get('calendar', 0)} ميعاد)\n"
                f"• 🎧 <b>جوجل درايف:</b> مفحوص ({stats.get('drive', 0)} ملف)\n\n"
            )
            if cnt == 0:
                status_msg += "✨ كل حاجة متحدثة تمام! مفيش أي إشعارات جديدة."
            else:
                status_msg += f"📬 تم إرسال {cnt} إشعار جديد فوق!"
        else:
            status_msg = (
                "✅ <b>Auto-Refresh Completed!</b>\n\n"
                f"• 📚 <b>Classrooms:</b> Scanned ({stats.get('classroom', 0)} items indexed)\n"
                f"• ✉️ <b>Gmail:</b> Checked\n"
                f"• 📅 <b>Calendar:</b> Scanned ({stats.get('calendar', 0)} events indexed)\n"
                f"• 🎧 <b>Google Drive:</b> Scanned ({stats.get('drive', 0)} files indexed)\n\n"
            )
            if cnt == 0:
                status_msg += "✨ Everything is up to date! No new unnotified items."
            else:
                status_msg += f"📬 Delivered {cnt} new alert notification(s) above!"
        send(status_msg, chat_id=chat_id)
        return

    if cmd_lower.startswith("/start"):
        clear_active_menu(chat_id)
        send(i18n.t("start_welcome", lang), reply_markup=get_reply_keyboard(lang), chat_id=chat_id)
        show_main_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower.startswith("/quiz") or cmd_lower in ["كويز", "أقرب كويز", "اقرب كويز", "📝 أقرب كويز", "📝 nearest quiz"]:
        try:
            if not creds:
                creds = get_credentials()
            if not data:
                can_prefetch_cal = (
                    type(creds).__name__ == "Credentials"
                    and quiz_reply.__module__ == __name__
                    and load_classroom.__module__ == __name__
                )
                service = build_google_service("classroom", "v1", creds=creds)
                with ThreadPoolExecutor(max_workers=3) as q_ex:
                    fut_status = q_ex.submit(send, i18n.t("looking_for_quiz", lang), chat_id=chat_id)
                    fut_cls = q_ex.submit(load_classroom, service)
                    fut_cal = (
                        q_ex.submit(from_calendar, creds, dt.datetime.now(dt.timezone.utc))
                        if can_prefetch_cal
                        else None
                    )
                    fut_status.result()
                    data = fut_cls.result()
                    if fut_cal is not None:
                        try:
                            _CAL_PREFETCH_TLS.cal_res = (id(creds), time.monotonic(), fut_cal.result())
                        except Exception:
                            _CAL_PREFETCH_TLS.cal_res = None
            else:
                send(i18n.t("looking_for_quiz", lang), chat_id=chat_id)
            reply, markup = quiz_reply(data, creds, lang=lang)
            send(reply, reply_markup=markup, chat_id=chat_id)
        except Exception as e:
            _CAL_PREFETCH_TLS.cal_res = None
            print("Quiz reply error:", e)
            send(f"Error fetching quiz: {_safe_err_html(e)}", chat_id=chat_id)
        return

    # Subject command (e.g. /pharma2, /pharma, /micro, etc.)
    if cmd_word in lecture_summarizer.SUBJECT_COURSES:
        parts = text.split()
        subcmd = parts[1].lower() if len(parts) > 1 else ""
        if subcmd in ["lecture", "refresh", "list"]:
            handle_legacy_lecture_command(text, chat_id=chat_id, user_id=uid)
        else:
            show_lecture_menu(cmd_word, message_id=None, chat_id=chat_id, creds=creds, user_id=uid)
        return

    if cmd_lower in ["/reminders on", "تشغيل التنبيهات"]:
        set_user_reminders_enabled(chat_id or uid, True)
        send(i18n.t("reminders_on", lang), chat_id=chat_id)
        return

    if cmd_lower in ["/reminders off", "إيقاف التنبيهات", "ايقاف التنبيهات"]:
        set_user_reminders_enabled(chat_id or uid, False)
        send(i18n.t("reminders_off", lang), chat_id=chat_id)
        return

    if cmd_lower.startswith("/reminders") or cmd_lower in ["تنبيهات", "التنبيهات"]:
        show_reminders_menu(message_id=None, chat_id=chat_id, user_id=uid)
        return

    if cmd_lower in ["/premium_files", "/vault", "/pfiles"]:
        show_premium_drive_menu(page=0, message_id=None, chat_id=chat_id, user_id=uid, creds=creds)
        return

    if cmd_lower.startswith("/premium") or cmd_lower.startswith("/membership") or cmd_lower in ["بريميوم", "عضوية", "العضوية", "خطتي"]:
        parts = text.split()
        subcmd = parts[1].lower() if len(parts) > 1 else ""
        target_uid = parts[2].strip() if len(parts) > 2 else ""

        # Owner administration of premium users
        is_owner = (CHAT_ID and str(uid) == str(CHAT_ID))
        if is_owner and subcmd in ["add", "إضافة"]:
            if target_uid:
                user_allowance_manager.add_premium_user(target_uid)
                send(f"✅ User <code>{target_uid}</code> added to exclusive premium users (unlimited AI access).", chat_id=chat_id)
            else:
                send("Usage: <code>/premium add &lt;telegram_id&gt;</code>", chat_id=chat_id)
            return

        if is_owner and subcmd in ["remove", "حذف"]:
            if target_uid:
                user_allowance_manager.remove_premium_user(target_uid)
                send(f"ℹ️ User <code>{target_uid}</code> removed from premium users.", chat_id=chat_id)
            else:
                send("Usage: <code>/premium remove &lt;telegram_id&gt;</code>", chat_id=chat_id)
            return

        if is_owner and subcmd in ["list", "قائمة"]:
            p_ids = sorted(list(user_allowance_manager.get_premium_user_ids()))
            msg = "👑 <b>Exclusive Premium Users:</b>\n\n"
            for p in p_ids:
                msg += f"• <code>{p}</code>\n"
            send(msg, chat_id=chat_id)
            return

        # View own membership status
        is_prem = user_allowance_manager.is_premium_user(uid)
        sum_st = user_allowance_manager.get_user_allowance_manager().get_allowance_status(uid)
        olive_st = user_allowance_manager.get_user_allowance_manager().get_olive_allowance_status(uid)

        if is_prem:
            if lang == "ar":
                prem_msg = (
                    "👑 <b>عضوية بريميوم مميزة (حساب استثنائي)</b>\n\n"
                    f"• <b>المعرف:</b> <code>{uid}</code>\n"
                    "• <b>الحالة:</b> نشط (وصول غير محدود لجميع أدوات الذكاء الاصطناعي) ✨\n"
                    "• <b>ملخصات المحاضرات والكويزات:</b> غير محدود ♾️\n"
                    "• <b>صور بذرة الزتونة:</b> غير محدود ♾️\n\n"
                    "حسابك يتمتع بصلاحية استخدام غير محدودة دون التقيد بالحد الأقصى (محاولتين كل ٦ ساعات)."
                )
            else:
                prem_msg = (
                    "👑 <b>Exclusive Premium Membership</b>\n\n"
                    f"• <b>Telegram ID:</b> <code>{uid}</code>\n"
                    "• <b>Status:</b> Active (Unlimited Access) ✨\n"
                    "• <b>Lecture Summaries & Quizzes:</b> Unlimited generations ♾️\n"
                    "• <b>Olive Seed Visual Overviews:</b> Unlimited generations ♾️\n\n"
                    "Your account has unrestricted access to all generative AI features without the standard 2-uses/6h window limit."
                )
        else:
            rem_s = sum_st.get("remaining", 0)
            rem_o = olive_st.get("remaining", 0)
            if lang == "ar":
                prem_msg = (
                    "👤 <b>العضوية العادية (Standard)</b>\n\n"
                    f"• <b>المعرف:</b> <code>{uid}</code>\n"
                    f"• <b>ملخصات المحاضرات:</b> متبقي {rem_s} من أصل ٢ في نافذة الـ ٦ ساعات\n"
                    f"• <b>صور بذرة الزتونة:</b> متبقي {rem_o} من أصل ٢ في نافذة الـ ٦ ساعات\n"
                    "• <b>تنزيل المحاضرات الأصلية والتسجيلات:</b> غير محدود ♾️\n"
                )
            else:
                prem_msg = (
                    "👤 <b>Standard Membership</b>\n\n"
                    f"• <b>Telegram ID:</b> <code>{uid}</code>\n"
                    f"• <b>Lecture Summaries:</b> {rem_s} of 2 available in current 6h window\n"
                    f"• <b>Olive Seed Overviews:</b> {rem_o} of 2 available in current 6h window\n"
                    "• <b>Original PDF Downloads & Recordings:</b> Unlimited ♾️\n"
                )
        send(prem_msg, chat_id=chat_id)
        return

    # If user is actively in a feedback session awaiting text message or comment:
    if feedback_manager.is_in_feedback_session(uid):
        handle_feedback_text_input(text, chat_id=chat_id, user_id=uid)
        return

    # Nearest command fallback: match user text against nearest commands and display interactive buttons
    handle_nearest_command(text, chat_id=chat_id, creds=creds, user_id=uid)



def main():
    import lecture_summarizer
    creds = get_credentials()
    service = build("classroom", "v1", credentials=creds)
    data = load_classroom(service)
    now = dt.datetime.now(dt.timezone.utc)

    # 1) Auto-refresh Classrooms, Calendar, Drive, and Gmail
    try:
        res = run_auto_refresh()
        print(f"Auto-refresh complete: {res.get('status')} (alerts: {res.get('alerts_count', 0)})")
    except Exception as e:
        print("Auto-refresh error:", e)

    # 2) Commands Menu Registration
    try:
        cmds = json.dumps([
            {"command": "quiz", "description": "Nearest quiz and schedule"},
            {"command": "recordings", "description": "Downloadable lecture recordings"},
            {"command": "refresh", "description": "Auto-refresh Classroom, Gmail, Calendar & Drive"},
            {"command": "language", "description": "Change language (English / Egyptian Arabic)"},
            {"command": "pharma2", "description": "Pharma II lecture summary & PDF"},
            {"command": "micro", "description": "Microbiology lecture summary & PDF"},
            {"command": "para", "description": "Parasitology lecture summary & PDF"},
            {"command": "community", "description": "Community Pharmacy summary & PDF"},
            {"command": "phytochem", "description": "Phytochemistry summary & PDF"},
            {"command": "ptc505", "description": "Dosage Forms 3 summary & PDF"},
            {"command": "reminders", "description": "Manage deadline reminders"},
            {"command": "premium", "description": "Membership & AI allowance status"},
            {"command": "help", "description": "Show available commands"}
        ])
        urllib.request.urlopen(f"{TG}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "default"})}).encode())
        urllib.request.urlopen(f"{TG}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "all_private_chats"})}).encode())
        urllib.request.urlopen(f"{TG}/setChatMenuButton",
                                urllib.parse.urlencode({"menu_button": json.dumps({"type": "commands"})}).encode())
    except Exception as e:
        print("menu error:", e)

    offset = 0
    if os.path.exists(OFFSET_FILE):
        with open(OFFSET_FILE) as f:
            offset = json.load(f)
    for u in get_updates(offset):
        offset = u["update_id"] + 1

        cb = u.get("callback_query")
        if cb:
            msg_obj = cb.get("message") or {}
            cid = str(msg_obj.get("chat", {}).get("id", "")).strip()
            msg_id = msg_obj.get("message_id")
            from_obj = cb.get("from") or {}
            uid = str(from_obj.get("id") or cid).strip()
            answer_callback_query(cb.get("id"))
            cb_data = cb.get("data", "")
            if not i18n.has_user_set_lang(uid) and not cb_data.startswith("lang:"):
                show_language_picker(message_id=msg_id, chat_id=cid, user_id=uid)
                continue
            dispatch_callback(cb_data, message_id=msg_id, chat_id=cid, creds=creds, user_id=uid)
            continue

        msg = u.get("message") or {}
        cid = str(msg.get("chat", {}).get("id", "")).strip()
        from_obj = msg.get("from") or {}
        uid = str(from_obj.get("id") or cid).strip()
        text = (msg.get("text") or "").strip()
        if text:
            dispatch_command(text, data=data, creds=creds, chat_id=cid, user_id=uid)

    with open(OFFSET_FILE, "w") as f:
        json.dump(offset, f)
    print("Commands handled.")


if __name__ == "__main__":
    main()


