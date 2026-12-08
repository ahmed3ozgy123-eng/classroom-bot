"""
recordings_manager.py
=====================
Google Drive Lecture Recordings Management for Cairo University Pharmacy Bot.
Handles safe recursive discovery, readable title normalization, pagination (5/page),
50MB delivery limit detection, and caching for Semester 5 lecture audio recordings.
"""

import os
import re
import json
import time
import tempfile
import threading
from googleapiclient.discovery import build

ROOT_RECORDINGS_FOLDER_ID = "1dNqNo3azbKjy51Xpn7IUPdPpjE3LrqVB"  # Semester 5

# Explicit mapping of subject keys to their "Lectures records" Drive folders
SUBJECT_RECORDING_FOLDERS = {
    "pharma2": {
        "subject_name": "Pharma II",
        "folder_id": "1_tHzuTP0uE3Vru5OBgpb36sd4yhiPh8x",  # Semester 5/Pharmacology 2/Lectures records
        "parent_folder_id": "1Kza8wymuQkWnIl7BfDbwQg3d-ScbG9zK",
        "emoji": "🐀"
    },
    "micro": {
        "subject_name": "Microbiology",
        "folder_id": "1QQyz9riiQpWxg6YVnllHTTGKEOvlo6ZP",  # Semester 5/Microbiology/Lectures records
        "parent_folder_id": "1A9k8yPDvKI0GE-L6PoawpPwTgjddlnvR",
        "emoji": "🦠"
    },
    "para": {
        "subject_name": "Parasitology",
        "folder_id": "1Vw1Hr4Ypxdcu3EuJ00lpGlrEmo_akM5T",  # Semester 5/Parasitology/Lectures records
        "parent_folder_id": "1dko1q0WFNwtr_NUobjd2pFCmbkGOiRlK",
        "emoji": "🪱"
    },
    "community": {
        "subject_name": "Community Pharmacy",
        "folder_id": "1ZDT8RT1vz2G-sLWv5I9DM_1a69TSaZ2U",  # Semester 5/Community Pharmacy Practice/Lectures records
        "parent_folder_id": "11mIzwbq94VPqWOkWMZaMTGJ4XlgXjEKA",
        "emoji": "🏥"
    },
    "phytochem": {
        "subject_name": "Phytochemistry",
        "folder_id": "1TxU-SXAOtN0g6S0gL-SqR75s61nfJG5g",  # Semester 5/Phytochemistry I/Lectures records
        "parent_folder_id": "1Wif0npGA_N1E-ebaw5o6VpNo816xdGMu",
        "emoji": "🌿"
    },
    "ptc505": {
        "subject_name": "Dosage Forms 3",
        "folder_id": "1jgPR1Zb10tfOQUBVFgU_kmpQXoFuDISm",  # Semester 5/Dosage Forms 3/Lectures records
        "parent_folder_id": "1cZDoq_nyq9BDpzJKQXiZve7m5GdVBRvS",
        "emoji": "💊"
    }
}

# Aliases
SUBJECT_RECORDING_FOLDERS["pharma"] = SUBJECT_RECORDING_FOLDERS["pharma2"]
SUBJECT_RECORDING_FOLDERS["pharmacology"] = SUBJECT_RECORDING_FOLDERS["pharma2"]
SUBJECT_RECORDING_FOLDERS["microbiology"] = SUBJECT_RECORDING_FOLDERS["micro"]
SUBJECT_RECORDING_FOLDERS["parasitology"] = SUBJECT_RECORDING_FOLDERS["para"]
SUBJECT_RECORDING_FOLDERS["comm"] = SUBJECT_RECORDING_FOLDERS["community"]
SUBJECT_RECORDING_FOLDERS["phyto"] = SUBJECT_RECORDING_FOLDERS["phytochem"]
SUBJECT_RECORDING_FOLDERS["dosage3"] = SUBJECT_RECORDING_FOLDERS["ptc505"]
SUBJECT_RECORDING_FOLDERS["dosage"] = SUBJECT_RECORDING_FOLDERS["ptc505"]

RECORDINGS_CACHE_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_recordings_cache.json")
TRANSCRIPTS_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcripts_index.json")
TRANSCRIPTS_INDEX_TMP = os.path.join(tempfile.gettempdir(), "classroom_bot_transcripts_index.json")
TELEGRAM_MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MB Bot API hard limit


def clean_recording_title(raw_name: str) -> str:
    """
    Normalizes Drive recording file names into clean, student-friendly titles:
    e.g. 'Pharma 2 L2 pt 1.m4a' -> 'Lecture 2 (Part 1)'
    e.g. 'Community lec 3.m4a' -> 'Lecture 3'
    e.g. 'Ph. Micro L1.m4a' -> 'Lecture 1'
    """
    clean = re.sub(r"\.(m4a|mp3|mp4|wav|ogg|aac)$", "", raw_name, flags=re.I).strip()
    clean = re.sub(r"[_]+", " ", clean)

    # Detect lecture number and part
    # Patterns: 'L 2 pt 2', 'L2 pt 1', 'L3', 'lec 1', 'Lec1', 'L 1'
    lec_match = re.search(r"\b(?:lec|l)\s*([0-9]+)\b", clean, flags=re.I)
    pt_match = re.search(r"\b(?:pt|part)\s*([0-9]+)\b", clean, flags=re.I)

    if lec_match:
        lec_num = lec_match.group(1)
        tail = clean[lec_match.end():].strip()
        if pt_match:
            pt_num = pt_match.group(1)
            return f"Lecture {lec_num} (Part {pt_num})"
        # Preserve meaningful topic label after lecture number (e.g., HTN, Heart Failure)
        topic = re.sub(r"^[-—–:\s]+", "", tail).strip()
        if topic.startswith("(") and topic.endswith(")"):
            topic = topic[1:-1].strip()
        if topic and re.search(r"[A-Za-z\u0600-\u06FF]{2,}", topic):
            # Preserve all-caps acronyms like HTN, CNS, COPD; title-case lowercase multi-word phrases
            words = topic.split()
            fmt_words = [
                w if (w.isupper() and len(w) <= 6) else w.capitalize()
                for w in words
            ]
            topic_fmt = " ".join(fmt_words)
            return f"Lecture {lec_num} — {topic_fmt}"
        return f"Lecture {lec_num}"

    # Fallback to sanitized raw title
    clean = re.sub(r"^(?:pharma\s*2|community\s*ph\.|community|parasitology|para|micro|dosage\s*3|phyto)\s*", "", clean, flags=re.I).strip()
    return clean or raw_name


def sort_key_for_recording(item: dict):
    """Sort recordings logically: Lecture 1 before Lecture 2 (Part 1) before Lecture 2 (Part 2) before Lecture 3."""
    title = item.get("title", "")
    fname = item.get("filename", "")
    comb = f"{title} {fname}"

    lec_m = re.search(r"\b(?:lecture|lec|l)\s*([0-9]+)\b", comb, flags=re.I)
    pt_m = re.search(r"\b(?:part|pt)\s*([0-9]+)\b", comb, flags=re.I)

    lec_no = int(lec_m.group(1)) if lec_m else 99
    pt_no = int(pt_m.group(1)) if pt_m else 0
    return (lec_no, pt_no, item.get("date", ""))


_rec_cache_lock = threading.Lock()
_mem_rec_cache = None
_mem_rec_cache_path = None
_mem_rec_cache_mtime = None


def load_recordings_cache():
    global _mem_rec_cache, _mem_rec_cache_path, _mem_rec_cache_mtime
    with _rec_cache_lock:
        if os.path.exists(RECORDINGS_CACHE_FILE):
            try:
                mtime = os.path.getmtime(RECORDINGS_CACHE_FILE)
                if (
                    _mem_rec_cache is not None
                    and _mem_rec_cache_path == RECORDINGS_CACHE_FILE
                    and _mem_rec_cache_mtime == mtime
                ):
                    return _mem_rec_cache
                with open(RECORDINGS_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    _mem_rec_cache = data
                    _mem_rec_cache_path = RECORDINGS_CACHE_FILE
                    _mem_rec_cache_mtime = mtime
                    return data
            except Exception:
                return {}
        return {}


def save_recordings_cache(data):
    global _mem_rec_cache, _mem_rec_cache_path, _mem_rec_cache_mtime
    with _rec_cache_lock:
        try:
            with open(RECORDINGS_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
            _mem_rec_cache = data
            _mem_rec_cache_path = RECORDINGS_CACHE_FILE
            try:
                _mem_rec_cache_mtime = os.path.getmtime(RECORDINGS_CACHE_FILE)
            except Exception:
                _mem_rec_cache_mtime = None
        except Exception as e:
            print("Recordings cache save notice:", e)


def _parse_recording_entries(raw_files, canon_key: str, cfg: dict):
    recordings = []
    for f in raw_files or []:
        fname = f.get("name", "")
        mime = f.get("mimeType", "")
        if mime.startswith("audio/") or mime.startswith("video/") or fname.lower().endswith((".m4a", ".mp3", ".mp4", ".wav", ".aac")):
            size_bytes = int(f.get("size") or 0)
            size_mb = round(size_bytes / (1024 * 1024), 1)
            title = clean_recording_title(fname)
            recordings.append({
                "file_id": f.get("id"),
                "filename": fname,
                "title": title,
                "size_bytes": size_bytes,
                "size_mb": size_mb,
                "is_large": size_bytes > TELEGRAM_MAX_FILE_BYTES,
                "mimeType": mime,
                "webViewLink": f.get("webViewLink") or f"https://drive.google.com/file/d/{f.get('id')}/view",
                "date": f.get("modifiedTime") or f.get("createdTime") or "",
                "subject_key": canon_key,
                "subject_name": cfg["subject_name"]
            })
    recordings.sort(key=sort_key_for_recording)
    return recordings


def update_recordings_cache_batch(folder_files_map: dict):
    """Populate recordings cache for canonical subjects in a single JSON write (used by auto_refresh)."""
    if not folder_files_map:
        return
    cache = dict(load_recordings_cache() or {})
    now = time.time()
    updated = False
    seen_folder_ids = set()
    for canon_key, cfg in SUBJECT_RECORDING_FOLDERS.items():
        fid = cfg["folder_id"]
        if fid in seen_folder_ids or fid not in folder_files_map:
            continue
        seen_folder_ids.add(fid)
        recordings = _parse_recording_entries(folder_files_map[fid], canon_key, cfg)
        cache[canon_key] = {"ts": now, "recordings": recordings}
        for r in recordings:
            cache[r["file_id"]] = r
        updated = True
    if updated:
        save_recordings_cache(cache)


def fetch_subject_recordings(drive_service, subj_key: str, force_refresh=False):
    """
    Fetches the lecture recordings for a subject from its designated Drive folder.
    Uses cached results (TTL 15 mins) unless force_refresh=True.
    """
    canon_key = subj_key.lower().strip()
    cfg = SUBJECT_RECORDING_FOLDERS.get(canon_key)
    if not cfg:
        return []

    cache = load_recordings_cache()
    cached_entry = cache.get(canon_key)
    now = time.time()

    if not force_refresh and cached_entry and isinstance(cached_entry, dict):
        if now - cached_entry.get("ts", 0) < 900:  # 15 minutes TTL
            return cached_entry.get("recordings", [])

    if not drive_service:
        return cached_entry.get("recordings", []) if cached_entry else []

    folder_id = cfg["folder_id"]
    raw_files = []
    page_token = None
    query = f"'{folder_id}' in parents and trashed = false"

    try:
        while True:
            resp = drive_service.files().list(
                q=query,
                fields="nextPageToken, files(id, name, mimeType, size, modifiedTime, createdTime, webViewLink)",
                pageToken=page_token,
                pageSize=100
            ).execute()

            raw_files.extend(resp.get("files", []))

            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        recordings = _parse_recording_entries(raw_files, canon_key, cfg)

        # Update cache
        new_cache = dict(cache)
        new_cache[canon_key] = {
            "ts": now,
            "recordings": recordings
        }
        # Also store individual file info for O(1) lookup
        for r in recordings:
            new_cache[r["file_id"]] = r
        save_recordings_cache(new_cache)

        return recordings

    except Exception as e:
        print(f"Error fetching recordings for {subj_key}:", e)
        return cached_entry.get("recordings", []) if cached_entry else []


def infer_recording_subject_key(filename: str, parents: list = None) -> str:
    """Infers canonical subject key from Drive parent folder IDs or recording filename."""
    if parents:
        for p_id in parents:
            for s_key, cfg in SUBJECT_RECORDING_FOLDERS.items():
                if s_key in ("pharma2", "micro", "para", "community", "phytochem", "ptc505"):
                    if p_id in (cfg.get("folder_id"), cfg.get("parent_folder_id")):
                        return s_key
    low = (filename or "").lower()
    if "micro" in low:
        return "micro"
    if "para" in low:
        return "para"
    if "comm" in low:
        return "community"
    if "phyto" in low:
        return "phytochem"
    if "dosage" in low or "ptc" in low:
        return "ptc505"
    return "pharma2"


def get_recording_info(file_id: str):
    """Retrieves metadata for a specific recording file from cache."""
    cache = load_recordings_cache()
    if file_id in cache and isinstance(cache[file_id], dict):
        return cache[file_id]
    # Search inside subjects
    for k, v in cache.items():
        if isinstance(v, dict) and "recordings" in v:
            for r in v["recordings"]:
                if r.get("file_id") == file_id:
                    return r
    return None


NUM_ICONS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


def build_recordings_menu(subj_key: str, recordings: list, page=0, page_size=5, lang="en"):
    """
    Builds a touch-only paginated recording selection screen (5 recordings per page).
    Fully localized with bilingual subject headers and RTL-friendly phrasing.
    """
    import i18n
    subj_disp = i18n.get_subject_display_name(subj_key, lang)

    if not recordings:
        text = (
            f"<b>{subj_disp}</b>\n\n"
            f"{i18n.t('no_recordings_found', lang)}"
        )
        markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"rec_ref:{subj_key.lower()}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ]
            ]
        }
        return text, markup

    total_recs = len(recordings)
    total_pages = max(1, (total_recs + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * page_size
    page_items = recordings[start_idx : start_idx + page_size]

    if lang == "ar":
        lines = [
            f"🎧 <b>تسجيلات {subj_disp}</b>",
            f"عرض {start_idx + 1}–{min(start_idx + len(page_items), total_recs)} من أصل {total_recs} تسجيل (حسب تسلسل المحاضرات):\n"
        ]
    else:
        lines = [
            f"🎧 <b>{subj_disp} Lecture Recordings</b>",
            f"Showing {start_idx + 1}–{min(start_idx + len(page_items), total_recs)} of {total_recs} recordings (ordered by lecture sequence):\n"
        ]

    # Check cached transcripts index (optional fast read so user sees which lectures are ready instantly)
    transcripts_cached = set()
    for idx_path in (TRANSCRIPTS_INDEX_FILE, TRANSCRIPTS_INDEX_TMP):
        try:
            if idx_path and os.path.exists(idx_path):
                with open(idx_path, "r", encoding="utf-8") as tf:
                    tdata = json.load(tf)
                if isinstance(tdata, dict):
                    transcripts_cached.update(
                        k for k, v in tdata.items() if isinstance(v, dict) and v.get("pdf_tg_file_id")
                    )
        except Exception:
            pass

    any_page_cached = False
    keyboard = []
    for idx, item in enumerate(page_items, start=1):
        num_icon = NUM_ICONS[(idx - 1) % len(NUM_ICONS)]
        t = item["title"]
        sz = f"{item['size_mb']} MB" if item.get("size_mb") else ""
        large_indicator = " ✂️ [>50MB: أجزاء / درايف]" if lang == "ar" and item.get("is_large") else (" ✂️ [>50MB: Parts / Drive]" if item.get("is_large") else "")
        is_tr_cached = item.get("file_id") in transcripts_cached
        if is_tr_cached:
            any_page_cached = True
        tr_indicator = " · 📝⚡" if is_tr_cached else ""

        lines.append(f"{num_icon} <b>{t}</b> ({sz}){large_indicator}{tr_indicator}")

        btn_label = f"{num_icon} {t} ({sz})" if sz else f"{num_icon} {t}"
        # Telegram callback data max 64 bytes: 'rec:' + 33-char file_id = 37 bytes
        keyboard.append([{"text": btn_label[:60], "callback_data": f"rec:{item['file_id']}"}])

    if any_page_cached:
        lines.append("📝⚡ = تفريغ AI جاهز فورًا" if lang == "ar" else "📝⚡ = cached AI transcript")

    choose_text = "\nاختار التسجيل اللي تحب تسمعه أو تفرّغه لنص بالذكاء الاصطناعي 👇" if lang == "ar" else "\nChoose a recording to listen or transcribe with AI 👇"
    lines.append(choose_text)

    # Pagination row
    nav_row = []
    if page > 0:
        nav_row.append({"text": i18n.t("btn_prev", lang), "callback_data": f"rec_p:{subj_key.lower()}:{page - 1}"})
    if page < total_pages - 1:
        nav_row.append({"text": i18n.t("btn_next", lang), "callback_data": f"rec_p:{subj_key.lower()}:{page + 1}"})
    if nav_row:
        keyboard.append(nav_row)

    # Actions row
    keyboard.append([
        {"text": i18n.t("btn_refresh", lang), "callback_data": f"rec_ref:{subj_key.lower()}"},
        {"text": i18n.t("btn_lecture_summaries", lang), "callback_data": f"subj:{subj_key.lower()}"}
    ])
    keyboard.append([
        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:rec_subjects"},
        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
    ])

    return "\n".join(lines), {"inline_keyboard": keyboard}


def get_recordings_subjects_markup(lang="en"):
    """Builds subject selection keyboard specifically for lecture recordings."""
    import i18n
    return {
        "inline_keyboard": [
            [{"text": i18n.get_subject_display_name("pharma2", lang), "callback_data": "rec_subj:pharma2"}],
            [{"text": i18n.get_subject_display_name("micro", lang), "callback_data": "rec_subj:micro"}],
            [{"text": i18n.get_subject_display_name("para", lang), "callback_data": "rec_subj:para"}],
            [{"text": i18n.get_subject_display_name("phytochem", lang), "callback_data": "rec_subj:phytochem"}],
            [{"text": i18n.get_subject_display_name("ptc505", lang), "callback_data": "rec_subj:ptc505"}],
            [{"text": i18n.get_subject_display_name("community", lang), "callback_data": "rec_subj:community"}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }

