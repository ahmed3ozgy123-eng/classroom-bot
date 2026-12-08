"""
premium_drive_manager.py
========================
Manages secret exclusive Google Drive folders and files for Premium users:
- Folder: https://drive.google.com/drive/folders/1JGRDGgsQO9Bfq5uz_l9CIYFcbCz0cVfX
- Automatic background discovery & cache refresh across all subfolders.
- Restricted access guard: only verified premium users can view or download files.
- Interactive bilingual hierarchical menus: Root folders -> Folder files -> Direct PDF download.
"""

import os
import re
import json
import time
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict, Any, Tuple, Optional
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

import privacy_filter
import user_allowance_manager
import i18n

PREMIUM_DRIVE_FOLDER_ID = "1JGRDGgsQO9Bfq5uz_l9CIYFcbCz0cVfX"
CACHE_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_premium_drive_cache.json")
DOWNLOADS_DIR = os.path.join(tempfile.gettempdir(), "classroom_bot_premium_downloads")
CACHE_TTL_SECONDS = 300  # 5 minutes cache TTL
ITEMS_PER_PAGE = 5
TELEGRAM_MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MB Telegram Bot API limit

_cache_lock = threading.Lock()
_mem_tree_cache: Optional[Dict[str, Any]] = None
_mem_tree_cache_file: Optional[str] = None
_ORIG_BUILD = build

# Standard subject sort order matching classroom curriculum
SUBJECT_ORDER = ["pharma2", "micro", "para", "phytochem", "ptc505", "community"]


def format_size(size_bytes: int) -> str:
    """Formats file size into human-readable string (KB or MB)."""
    try:
        b = int(size_bytes or 0)
    except Exception:
        b = 0
    if b < 1024 * 1024:
        kb = max(0.1, round(b / 1024, 1))
        return f"{kb} KB"
    mb = round(b / (1024 * 1024), 1)
    return f"{mb} MB"


def clean_file_title(raw_name: str) -> str:
    """Cleans file name for concise, readable button labels."""
    clean = re.sub(r"\.pdf$", "", raw_name, flags=re.I).strip()
    clean = re.sub(r"[_]+", " ", clean).strip()
    return clean or raw_name


def sort_key_for_file(item: Dict[str, Any]):
    """
    Sorts files naturally by lecture/part numbers:
    Lecture 1 before Lecture 2 before Lecture 3, etc.
    """
    name = item.get("name", "")
    match = re.search(r"\b(?:lec|lecture|l)\s*([0-9]+)\b", name, re.I)
    if match:
        return (0, int(match.group(1)), name.lower())
    return (1, 0, name.lower())


def map_folder_to_subject_key(name: str) -> Optional[str]:
    """Maps drive folder names to i18n subject keys."""
    low = name.lower().strip()
    if "pharma" in low:
        return "pharma2"
    if "micro" in low:
        return "micro"
    if "para" in low:
        return "para"
    if "phyto" in low:
        return "phytochem"
    if "dosage" in low or "ptc" in low or "forms" in low:
        return "ptc505"
    if "comm" in low:
        return "community"
    return None


def get_folder_display_title(name: str, lang: str = "en") -> str:
    """Returns bilingual display title for a folder."""
    subj_key = map_folder_to_subject_key(name)
    if subj_key:
        return i18n.get_subject_display_name(subj_key, lang)
    return f"📁 {name}"


def get_folder_button_label(name: str, file_count: int, lang: str = "en") -> str:
    """Builds clean inline keyboard button label with file count."""
    title = get_folder_display_title(name, lang)
    return f"{title} ({file_count})"


def sort_key_for_folder(fold: Dict[str, Any]):
    """Sorts folders by standard subject curriculum order, then alphabetical."""
    name = fold.get("name", "")
    subj_key = map_folder_to_subject_key(name)
    if subj_key and subj_key in SUBJECT_ORDER:
        return (0, SUBJECT_ORDER.index(subj_key), name.lower())
    return (1, 0, name.lower())


def fetch_premium_tree(drive_service, force_refresh: bool = False) -> Dict[str, Any]:
    """
    Fetches hierarchical tree of folders and PDF files from the exclusive Premium Drive folder.
    Utilizes in-memory + local cache with 5-minute TTL unless force_refresh is True.
    """
    global _mem_tree_cache, _mem_tree_cache_file
    now = time.time()
    with _cache_lock:
        if not force_refresh:
            if (
                _mem_tree_cache is not None
                and _mem_tree_cache_file == CACHE_FILE
                and (now - _mem_tree_cache.get("cached_at", 0)) < CACHE_TTL_SECONDS
                and isinstance(_mem_tree_cache.get("folders"), list)
            ):
                return _mem_tree_cache
            if os.path.exists(CACHE_FILE):
                try:
                    with open(CACHE_FILE, "r", encoding="utf-8") as f:
                        cached = json.load(f)
                    if isinstance(cached, dict):
                        cache_time = cached.get("cached_at", 0)
                        if (now - cache_time) < CACHE_TTL_SECONDS and isinstance(cached.get("folders"), list):
                            _mem_tree_cache = cached
                            _mem_tree_cache_file = CACHE_FILE
                            return cached
                except Exception as e:
                    print("Notice reading premium drive cache:", e)

    # 1. Query direct children of root folder
    q_root = f"'{PREMIUM_DRIVE_FOLDER_ID}' in parents and trashed = false"
    try:
        resp = drive_service.files().list(
            q=q_root,
            fields="files(id, name, mimeType, size, webViewLink, createdTime, modifiedTime)",
            orderBy="name asc"
        ).execute()
        root_items = resp.get("files", [])
    except Exception as e:
        print("Error fetching items from premium root folder:", e)
        if _mem_tree_cache is not None and _mem_tree_cache_file == CACHE_FILE:
            return _mem_tree_cache
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"cached_at": now, "root_id": PREMIUM_DRIVE_FOLDER_ID, "folders": [], "root_files": [], "all_files": []}

    raw_folders = [f for f in root_items if f.get("mimeType") == "application/vnd.google-apps.folder"]
    raw_root_files = [f for f in root_items if f.get("mimeType") != "application/vnd.google-apps.folder"]

    creds = getattr(getattr(drive_service, "_http", None), "credentials", None)
    use_parallel_clients = (build is _ORIG_BUILD and creds is not None and len(raw_folders) > 1)
    _tls_drive = threading.local()

    def _fetch_subfolder(fold):
        fold_id = fold.get("id")
        fold_name = fold.get("name", "Subject Folder")
        svc = drive_service
        if use_parallel_clients:
            svc = getattr(_tls_drive, "drive", None)
            if svc is None:
                svc = build("drive", "v3", credentials=creds)
                _tls_drive.drive = svc
        try:
            sub_resp = svc.files().list(
                q=f"'{fold_id}' in parents and trashed = false",
                fields="files(id, name, mimeType, size, webViewLink, createdTime, modifiedTime)",
                orderBy="name asc"
            ).execute()
            sub_items = sub_resp.get("files", [])
        except Exception as se:
            print(f"Error fetching subfolder '{fold_name}' ({fold_id}):", se)
            sub_items = []

        folder_files = []
        for sf in sub_items:
            name = sf.get("name", "Document.pdf")
            mime = sf.get("mimeType", "")
            if mime == "application/pdf" or name.lower().endswith(".pdf"):
                fid = sf.get("id")
                size_bytes = int(sf.get("size") or 0)
                raw_link = sf.get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view"
                safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
                folder_files.append({
                    "id": fid,
                    "name": name,
                    "clean_title": clean_file_title(name),
                    "size": size_bytes,
                    "size_str": format_size(size_bytes),
                    "link": safe_link,
                    "created_time": sf.get("createdTime", ""),
                    "folder_id": fold_id,
                    "folder_name": fold_name
                })

        folder_files.sort(key=sort_key_for_file)
        return {
            "id": fold_id,
            "name": fold_name,
            "file_count": len(folder_files),
            "files": folder_files
        }

    # 2. Query contents for each subfolder (parallel across subfolders when multiple exist)
    parsed_folders = []
    all_files = []
    if len(raw_folders) > 1:
        with ThreadPoolExecutor(max_workers=min(8, len(raw_folders))) as ex:
            parsed_folders = list(ex.map(_fetch_subfolder, raw_folders))
    else:
        for fold in raw_folders:
            parsed_folders.append(_fetch_subfolder(fold))

    for pf in parsed_folders:
        all_files.extend(pf.get("files", []))

    # Sort folders by standard curriculum subject order
    parsed_folders.sort(key=sort_key_for_folder)

    # 3. Process any loose root files
    parsed_root_files = []
    for rf in raw_root_files:
        name = rf.get("name", "Document.pdf")
        mime = rf.get("mimeType", "")
        if mime == "application/pdf" or name.lower().endswith(".pdf"):
            fid = rf.get("id")
            size_bytes = int(rf.get("size") or 0)
            raw_link = rf.get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view"
            safe_link = privacy_filter.inspect_and_sanitize_link(raw_link)
            file_obj = {
                "id": fid,
                "name": name,
                "clean_title": clean_file_title(name),
                "size": size_bytes,
                "size_str": format_size(size_bytes),
                "link": safe_link,
                "created_time": rf.get("createdTime", ""),
                "folder_id": PREMIUM_DRIVE_FOLDER_ID,
                "folder_name": "Root"
            }
            parsed_root_files.append(file_obj)
            all_files.append(file_obj)

    parsed_root_files.sort(key=sort_key_for_file)

    tree = {
        "cached_at": now,
        "root_id": PREMIUM_DRIVE_FOLDER_ID,
        "folders": parsed_folders,
        "root_files": parsed_root_files,
        "all_files": all_files
    }

    # Save to in-memory + local cache (compact JSON for fast disk writes)
    with _cache_lock:
        _mem_tree_cache = tree
        _mem_tree_cache_file = CACHE_FILE
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(tree, f, separators=(",", ":"))
        except Exception as e:
            print("Notice saving premium drive tree cache:", e)

    return tree


# Backward compatibility alias
def fetch_premium_files(drive_service, force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Returns flat list of all premium PDF files across all folders."""
    tree = fetch_premium_tree(drive_service, force_refresh=force_refresh)
    return tree.get("all_files", [])


def get_monitored_drive_folders(drive_service) -> List[Tuple[str, str]]:
    """
    Returns list of (folder_id, label) for all premium folders (root and subfolders)
    to enable automatic refresh monitoring in run_auto_refresh().
    """
    tree = fetch_premium_tree(drive_service)
    monitored = [(PREMIUM_DRIVE_FOLDER_ID, "Premium Files (Root)")]
    for fold in tree.get("folders", []):
        monitored.append((fold["id"], f"Premium Files ({fold['name']})"))
    return monitored


def get_folder_by_id(tree: Dict[str, Any], folder_id: str) -> Optional[Dict[str, Any]]:
    """Finds folder dictionary by ID inside the tree."""
    for fold in tree.get("folders", []):
        if str(fold.get("id")) == str(folder_id):
            return fold
    return None


def get_file_by_id(tree: Dict[str, Any], file_id: str) -> Optional[Dict[str, Any]]:
    """Finds file dictionary by ID across all folders or root files."""
    for f in tree.get("all_files", []):
        if str(f.get("id")) == str(file_id):
            return f
    return None


def build_premium_folders_menu(tree: Dict[str, Any], lang: str = "en") -> Tuple[str, Dict[str, Any]]:
    """
    Renders top-level folders menu listing all subject folders with file counts.
    """
    folders = tree.get("folders", [])
    root_files = tree.get("root_files", [])
    total_files = len(tree.get("all_files", []))

    if lang == "ar":
        text = (
            "⭐ <b>الملفات الحصرية (Exclusive Premium Files)</b>\n\n"
            "📂 <b>المصدر:</b> مجلد درايف الحصري لطلاب البريميوم\n"
            f"📊 <b>إجمالي الملفات:</b> {total_files} في {len(folders)} مجلدات\n\n"
            "📚 <i>اختر المادة لتصفح وتحميل ملفات الـ PDF الحصرية:</i>\n\n"
        )
    else:
        text = (
            "⭐ <b>Exclusive Premium Files</b>\n\n"
            "📂 <b>Source:</b> Premium Users Drive Folder\n"
            f"📊 <b>Total Files:</b> {total_files} in {len(folders)} folders\n\n"
            "📚 <i>Select a subject folder below to browse and download exclusive PDFs:</i>\n\n"
        )

    buttons = []
    # 1. Subject folder buttons
    for fold in folders:
        label = get_folder_button_label(fold["name"], fold.get("file_count", 0), lang)
        buttons.append([{"text": label, "callback_data": f"prem_fold:{fold['id']}"}])

    # 2. Loose root files if any exist
    if root_files:
        section_txt = "📄 ملفات إضافية:" if lang == "ar" else "📄 General Files:"
        text += f"\n<b>{section_txt}</b>\n"
        for rf in root_files:
            btn_text = f"📄 {rf['clean_title']} ({rf['size_str']})"
            buttons.append([{"text": btn_text, "callback_data": f"prem_dl:{rf['id']}"}])

    # 3. Control buttons
    refresh_txt = "🔄 تحديث الملفات" if lang == "ar" else "🔄 Refresh Files"
    main_txt = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main Menu"
    buttons.append([
        {"text": refresh_txt, "callback_data": "prem_nav:refresh"},
        {"text": main_txt, "callback_data": "nav:main"}
    ])

    return text, {"inline_keyboard": buttons}


def build_premium_folder_content_menu(
    folder: Dict[str, Any],
    page: int = 0,
    lang: str = "en"
) -> Tuple[str, Dict[str, Any]]:
    """
    Renders the files view for a specific subject folder.
    Supports pagination, direct download buttons, refresh, and back-to-folders navigation.
    """
    folder_id = folder.get("id", "")
    folder_name = folder.get("name", "Subject")
    files = folder.get("files", [])
    total = len(files)
    total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
    current_page = max(0, min(page, total_pages - 1))

    start_idx = current_page * ITEMS_PER_PAGE
    page_files = files[start_idx:start_idx + ITEMS_PER_PAGE]
    display_title = get_folder_display_title(folder_name, lang)

    if lang == "ar":
        text = (
            f"⭐ <b>الملفات الحصرية: {display_title}</b>\n\n"
            f"📂 <b>المجلد:</b> {folder_name}\n"
        )
        if not files:
            text += (
                f"\n<i>لا توجد ملفات في هذا المجلد حاليًا.</i>\n"
                f"💡 <i>سيتم إضافة الملفات وتحديثها تلقائيًا فور توفرها على درايف.</i>\n\n"
            )
        else:
            text += (
                f"📊 <b>إجمالي الملفات:</b> {total} | <b>صفحة:</b> {current_page + 1} من {total_pages}\n\n"
                f"📄 <i>اضغط على أي ملف لتنزيله مباشرة بصيغة PDF:</i>\n\n"
            )
    else:
        text = (
            f"⭐ <b>Exclusive Premium Files: {display_title}</b>\n\n"
            f"📂 <b>Folder:</b> {folder_name}\n"
        )
        if not files:
            text += (
                f"\n<i>No files found in this folder currently.</i>\n"
                f"💡 <i>New files will be updated automatically as soon as uploaded to Google Drive.</i>\n\n"
            )
        else:
            text += (
                f"📊 <b>Total Files:</b> {total} | <b>Page:</b> {current_page + 1} of {total_pages}\n\n"
                f"📄 <i>Tap any file below to download the PDF directly:</i>\n\n"
            )

    buttons = []
    # Add file download buttons
    for f in page_files:
        btn_text = f"📄 {f['clean_title']} ({f['size_str']})"
        buttons.append([{"text": btn_text, "callback_data": f"prem_dl:{f['id']}"}])

    # Pagination buttons
    nav_row = []
    if current_page > 0:
        prev_txt = "◀️ السابق" if lang == "ar" else "◀️ Previous"
        nav_row.append({"text": prev_txt, "callback_data": f"prem_fp:{folder_id}:{current_page - 1}"})
    if current_page < total_pages - 1:
        next_txt = "التالي ▶️" if lang == "ar" else "Next ▶️"
        nav_row.append({"text": next_txt, "callback_data": f"prem_fp:{folder_id}:{current_page + 1}"})
    if nav_row:
        buttons.append(nav_row)

    # Back to folders button
    back_folders_txt = "🔙 العودة للمجلدات" if lang == "ar" else "🔙 Back to Folders"
    buttons.append([{"text": back_folders_txt, "callback_data": "prem_fold:root"}])

    # Refresh & Main Menu
    refresh_txt = "🔄 تحديث" if lang == "ar" else "🔄 Refresh"
    main_txt = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main Menu"
    buttons.append([
        {"text": refresh_txt, "callback_data": f"prem_nav:refresh:{folder_id}"},
        {"text": main_txt, "callback_data": "nav:main"}
    ])

    return text, {"inline_keyboard": buttons}


# Backward compatibility alias
def build_premium_drive_menu(files: List[Dict[str, Any]], page: int = 0, lang: str = "en") -> Tuple[str, Dict[str, Any]]:
    """Builds a flat list menu for backward compatibility."""
    dummy_folder = {"id": "all", "name": "Premium Files", "files": files}
    return build_premium_folder_content_menu(dummy_folder, page=page, lang=lang)


def download_premium_file(drive_service, file_id: str) -> Tuple[str, str, int]:
    """
    Downloads file from Google Drive into temporary cache.
    Returns: (local_file_path, filename, size_bytes)
    """
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    meta = drive_service.files().get(fileId=file_id, fields="id, name, size").execute()
    fname = meta.get("name", f"premium_file_{file_id}.pdf")
    size_bytes = int(meta.get("size") or 0)

    # Sanitize local file name
    safe_name = re.sub(r'[^\w\-_\.]', '_', fname)
    local_path = os.path.join(DOWNLOADS_DIR, f"{file_id}_{safe_name}")

    if os.path.exists(local_path) and os.path.getsize(local_path) == size_bytes and size_bytes > 0:
        return local_path, fname, size_bytes

    request = drive_service.files().get_media(fileId=file_id)
    with open(local_path, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()

    return local_path, fname, size_bytes
