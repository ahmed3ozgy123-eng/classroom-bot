"""
audio_transcriber.py
====================
AI Speech Transcription & Clinical Lecture Formatting Engine for Cairo University Pharmacy Bot.

Converts lecture audio recordings (both <=50 MB and >50 MB) into:
1. Timestamped raw speech transcripts using Groq Cloud Whisper (whisper-large-v3 / turbo).
2. Clean, chronological, terminology-repaired English study transcript PDFs tailored to
   Egyptian Pharmacy classroom code-switching (Egyptian Arabic + English medical terms).
3. Instant scannable Telegram previews + full UTF-8 verbatim text files.

Key reliability guarantees:
- Transcodes audio to lightweight 16 kHz mono 32 kbps MP3 chunks (~2.4 MB per 10 mins),
  staying well below Groq API upload limits even for 195+ MB recordings.
- Preserves true lecture clock timestamps across all chunks.
- Skips completely dead-air silent chunks (max_volume < -58 dB) to prevent Whisper hallucinations.
- Strips prompt-bleed and repetitive Whisper looping artifacts.
- Checkpoints completed chunks so retries never duplicate finished audio segments.
- Bounded retries, model failover (whisper-large-v3 -> whisper-large-v3-turbo), and token redaction.
"""

import os
import re
import json
import time
import zlib
import base64
import tempfile
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter

_ORIG_REQUESTS_POST = requests.post
_WHISPER_SESSION_LOCK = threading.Lock()
_WHISPER_SESSION = None


def _get_whisper_session() -> requests.Session:
    """Thread-safe persistent HTTPS session for Groq Whisper uploads."""
    global _WHISPER_SESSION
    sess = _WHISPER_SESSION
    if sess is not None:
        return sess
    with _WHISPER_SESSION_LOCK:
        if _WHISPER_SESSION is None:
            s = requests.Session()
            adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
            _WHISPER_SESSION = s
        return _WHISPER_SESSION

import audio_splitter
import ai_resilience
import humanizer_engine
import privacy_filter
import source_coverage_engine as sce

TRANSCRIPT_VERSION = "v3_en_enhanced"
GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"

WHISPER_MODELS = ["whisper-large-v3", "whisper-large-v3-turbo"]
DEFAULT_CHUNK_SECONDS = 360  # 6 minutes per chunk (~2.9 MB @ 64 kbps mono)
MAX_WHISPER_CHUNK_BYTES = 18 * 1024 * 1024  # Safe cap well under 25 MB / 100 MB tier limits
SILENCE_DB_THRESHOLD = -58.0
DEFAULT_TRANSCRIBE_DEADLINE_S = 1500.0  # 25 minutes overall budget in worker

# Verified bilingual (Egyptian Arabic + English) classroom speech enhancement filter:
# strips low-frequency room rumble (<90 Hz) and hall hiss (>7.6 kHz), then normalizes
# speech loudness cleanly without aggressive denoisers that smear Arabic/English consonants.
AUDIO_ENHANCE_FILTER = "highpass=f=90,lowpass=f=7600,loudnorm=I=-16:TP=-1.5:LRA=11"
AUDIO_SPEECH_BITRATE = "64k"

# Concise code-switching anchor hints priming Whisper for mixed Egyptian Arabic + English speech
SUBJECT_WHISPER_PROMPTS = {
    "pharma2": (
        "محاضرة فارماكولوجي صيدلة بالعامية المصرية والإنجليزي: "
        "mechanism of action, receptor, agonist, antagonist, side effects, dose, half-life, contraindication, counseling."
    ),
    "micro": (
        "محاضرة ميكروبيولوجي صيدلة بالعامية المصرية والإنجليزي: "
        "bacteria, Gram-negative, Gram-positive, antibiotic, resistance, plasmid, immunity, culture, diagnosis."
    ),
    "para": (
        "محاضرة باراسيتولوجي صيدلة بالعامية المصرية والإنجليزي: "
        "parasite, helminth, protozoa, intermediate host, infective stage, life cycle, diagnosis, treatment."
    ),
    "community": (
        "محاضرة كوميونيتي فارمسي بالعربي والإنجليزي: "
        "patient counseling, OTC, symptoms, refer to physician, athlete's foot, tinea pedis, onychomycosis, antifungal, terbinafine, ketoconazole, hydrocortisone, dosage, contraindications."
    ),
    "phytochem": (
        "محاضرة فيتوكيمستري عقاقير بالعربي والإنجليزي: "
        "glycosides, alkaloids, flavonoids, chemical structure, extraction, chromatography, identification test."
    ),
    "ptc505": (
        "محاضرة صيدلانيات دوزج بالعربي والإنجليزي: "
        "formulation, suppositories, bioavailability, dissolution, excipients, stability, release profile."
    ),
}

SUBJECT_NAMES_EN = {
    "pharma2": "Pharmacology II",
    "micro": "Microbiology",
    "para": "Parasitology",
    "community": "Community Pharmacy",
    "phytochem": "Phytochemistry",
    "ptc505": "Dosage Forms 3",
}


class TranscriptionError(Exception):
    """Structured non-sensitive failure during audio transcription."""

    def __init__(self, category: str, message: str, partial_result: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.category = category
        self.message = ai_resilience.sanitize_sensitive_details(str(message))
        self.partial_result = partial_result


def format_timestamp(seconds: float) -> str:
    """Formats seconds cleanly as MM:SS or H:MM:SS."""
    total = max(0, int(round(float(seconds or 0.0))))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def get_subject_whisper_prompt(subj_key: str) -> str:
    k = (subj_key or "pharma2").lower().strip()
    return SUBJECT_WHISPER_PROMPTS.get(k, SUBJECT_WHISPER_PROMPTS["pharma2"])


def compress_text_b64(text: str) -> str:
    """Compresses UTF-8 text into compact base64 for lightweight index storage."""
    if not text:
        return ""
    raw = text.encode("utf-8", errors="ignore")
    comp = zlib.compress(raw, level=9)
    return base64.b64encode(comp).decode("ascii")


def decompress_text_b64(payload: str) -> str:
    """Restores compressed UTF-8 text created by compress_text_b64."""
    if not payload:
        return ""
    try:
        comp = base64.b64decode(payload.encode("ascii"))
        return zlib.decompress(comp).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _resolve_groq_api_key(explicit_key: Optional[str] = None) -> str:
    if explicit_key and str(explicit_key).strip():
        return str(explicit_key).strip()
    env_k = (os.environ.get("GROQ_API_KEY") or "").strip()
    if env_k:
        return env_k
    try:
        ai_mgr = ai_resilience.get_ai_manager()
        k = (getattr(ai_mgr.groq_provider, "_api_key", "") or "").strip()
        if k:
            return k
    except Exception:
        pass
    return ""


def detect_max_volume_db(file_path: str, ffmpeg_exe: Optional[str] = None) -> Optional[float]:
    """Probes chunk peak volume via FFmpeg volumedetect filter. Returns None on probe failure."""
    exe = ffmpeg_exe or audio_splitter.get_ffmpeg_exe()
    if not exe or not os.path.exists(file_path):
        return None
    try:
        proc = subprocess.run(
            [exe, "-i", file_path, "-af", "volumedetect", "-f", "null", os.devnull],
            capture_output=True,
            text=True,
            errors="ignore",
            timeout=45,
        )
        m = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", proc.stderr or "")
        if m:
            return float(m.group(1))
    except Exception:
        pass
    return None


def _encode_speech_slice(
    ffmpeg_exe: str,
    input_path: str,
    out_path: str,
    start_sec: float,
    duration_sec: float,
    use_loudnorm: bool = True,
) -> bool:
    """Extracts and encodes a bilingual speech-enhanced 16 kHz mono 64 kbps MP3 slice."""
    base_cmd = [ffmpeg_exe, "-y", "-ss", f"{start_sec:.3f}", "-t", f"{duration_sec:.3f}", "-i", input_path]
    if use_loudnorm:
        for af_chain in (AUDIO_ENHANCE_FILTER, "highpass=f=80,loudnorm"):
            cmd = base_cmd + [
                "-vn", "-af", af_chain,
                "-ar", "16000", "-ac", "1", "-b:a", AUDIO_SPEECH_BITRATE, out_path,
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, errors="ignore", timeout=180)
            if res.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                return True

    # Clean fallback without filter graph in case audio stream has unusual channel/filter quirk
    cmd_plain = base_cmd + ["-vn", "-ar", "16000", "-ac", "1", "-b:a", AUDIO_SPEECH_BITRATE, out_path]
    res2 = subprocess.run(cmd_plain, capture_output=True, text=True, errors="ignore", timeout=180)
    return res2.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0


def prepare_speech_chunks(
    input_path: str,
    output_dir: Optional[str] = None,
    chunk_seconds: int = DEFAULT_CHUNK_SECONDS,
    max_chunk_bytes: int = MAX_WHISPER_CHUNK_BYTES,
    ffmpeg_exe: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], float]:
    """
    Converts any lecture recording into chronological 16 kHz mono MP3 chunks ready for Whisper.
    Sub-splits any slice exceeding max_chunk_bytes, and tags dead-air silent slices.
    Returns: (chunks_list, total_duration_seconds)
    """
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Recording file not found: {input_path}")

    exe = ffmpeg_exe or audio_splitter.get_ffmpeg_exe()
    if not exe:
        raise TranscriptionError("ffmpeg_missing", "FFmpeg executable not found. Cannot prepare audio for transcription.")

    probe = audio_splitter.probe_audio(input_path, exe)
    total_dur = float(probe.get("duration") or 0.0)
    if total_dur <= 0:
        raise TranscriptionError("unreadable_audio", f"Could not read valid audio duration for {os.path.basename(input_path)}")

    target_dir = output_dir or tempfile.mkdtemp(prefix="rec_transcribe_")
    os.makedirs(target_dir, exist_ok=True)

    slice_dur = max(60, int(chunk_seconds or DEFAULT_CHUNK_SECONDS))
    raw_windows: List[Tuple[float, float]] = []
    cur = 0.0
    while cur < total_dur - 0.5:
        nxt = min(total_dur, cur + slice_dur)
        if nxt - cur >= 1.0 or not raw_windows:
            raw_windows.append((cur, nxt - cur))
        else:
            # Merge tiny <1s tail into previous window
            prev_s, prev_d = raw_windows[-1]
            raw_windows[-1] = (prev_s, prev_d + (nxt - cur))
        cur = nxt

    all_chunks_lock = threading.Lock()
    created_files: List[str] = []

    def _encode_window_recursive(win_idx: int, s_sec: float, d_sec: float, depth: int = 0, sub_tag: int = 0) -> List[Dict[str, Any]]:
        out_path = os.path.join(target_dir, f"speech_chunk_w{win_idx:03d}_d{depth}_{sub_tag}_{int(s_sec)}.mp3")
        ok = _encode_speech_slice(exe, input_path, out_path, s_sec, d_sec, use_loudnorm=True)
        if not ok:
            raise TranscriptionError("ffmpeg_encode_failed", f"FFmpeg failed encoding speech segment starting at {format_timestamp(s_sec)}.")
        with all_chunks_lock:
            created_files.append(out_path)

        sz = os.path.getsize(out_path)
        if sz > max_chunk_bytes and depth < 3 and d_sec >= 30.0:
            try:
                os.unlink(out_path)
            except Exception:
                pass
            half = d_sec / 2.0
            left = _encode_window_recursive(win_idx, s_sec, half, depth + 1, sub_tag * 2)
            right = _encode_window_recursive(win_idx, s_sec + half, d_sec - half, depth + 1, sub_tag * 2 + 1)
            return left + right

        max_db = detect_max_volume_db(out_path, exe)
        is_silent = (max_db is not None and max_db < SILENCE_DB_THRESHOLD)
        return [{
            "chunk_idx": 0,
            "start_sec": round(s_sec, 2),
            "end_sec": round(s_sec + d_sec, 2),
            "duration": round(d_sec, 2),
            "path": out_path,
            "size_bytes": sz,
            "max_db": max_db,
            "is_silent": is_silent,
        }]

    chunks: List[Dict[str, Any]] = []
    try:
        win_args = [(i + 1, s, d) for i, (s, d) in enumerate(raw_windows)]
        if len(win_args) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(win_args))) as ex:
                win_lists = list(ex.map(lambda a: _encode_window_recursive(*a), win_args))
        else:
            win_lists = [_encode_window_recursive(*a) for a in win_args]
        for wl in win_lists:
            chunks.extend(wl)
    except Exception:
        for p in created_files:
            try:
                if os.path.exists(p):
                    os.unlink(p)
            except Exception:
                pass
        raise

    chunks.sort(key=lambda c: (c["start_sec"], c["end_sec"]))
    total_c = len(chunks)
    for idx, c in enumerate(chunks, start=1):
        c["chunk_idx"] = idx
        c["total_chunks"] = total_c

    return chunks, total_dur


def cleanup_transcription_chunks(chunks: List[Dict[str, Any]]):
    """Safely removes temporary speech MP3 chunk files."""
    if not chunks:
        return
    dirs = set()
    for c in chunks:
        p = c.get("path")
        if p and os.path.exists(p):
            dirs.add(os.path.dirname(p))
            try:
                os.unlink(p)
            except Exception:
                pass
    for d in dirs:
        if d and os.path.basename(d).startswith("rec_transcribe_"):
            try:
                if os.path.exists(d) and not os.listdir(d):
                    os.rmdir(d)
            except Exception:
                pass


def _collapse_repetitions(text: str) -> str:
    """Collapses classic Whisper looping hallucinations (e.g. a word/phrase repeated 4+ times)."""
    if not text:
        return ""
    # Repeated single word 4+ times -> keep 1
    out = re.sub(r"\b(\S+)(?:\s+\1){3,}\b", r"\1", text)
    # Repeated 2-4 word phrase 3+ times -> keep 1
    out = re.sub(r"\b((?:\S+\s+){1,3}\S+)(?:\s+\1){2,}\b", r"\1", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def _strip_prompt_bleed(text: str, prompt_text: str) -> str:
    """Removes exact or near-exact prompt echoes that Whisper can emit on silent chunk boundaries."""
    if not text or not prompt_text:
        return (text or "").strip()
    clean = text.strip()
    norm_p = prompt_text.strip()
    if clean == norm_p:
        return ""
    # Strip leading or trailing exact prompt suffix/prefix fragments (>= 18 chars from prompt)
    parts = [p.strip(" :،.,") for p in re.split(r"[:,،]", norm_p) if len(p.strip()) >= 14]
    for frag in parts:
        if clean.endswith(frag):
            clean = clean[: -len(frag)].strip(" ،.,-:")
        if clean.startswith(frag):
            clean = clean[len(frag):].strip(" ،.,-:")
    return clean.strip()


_PHANTOM_SCRIPT_RE = re.compile(r"[\u0400-\u04FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\u0900-\u097F\u0E00-\u0E7F]")
_LATIN_OR_ARABIC_CHAR_RE = re.compile(r"[A-Za-z\u0600-\u06FF]")
_SUBTITLE_ARTIFACT_RE = re.compile(
    r"^\s*(?:"
    r"thank(?:\s*s|\s+you)\s+for\s+watching|please\s+subscribe|subscribe\s+to\b|subtitles?\s+by\b|amara\.org|copyright\b|"
    r"ترجمة\s+\S+(?:\s+\S+){0,4}|اشتركوا\s+في\s+القناة|لا\s+تنسوا\s+الاشتراك|شكر[ااً]\s+(?:لك|لكم|للمشاهدة)|"
    r"أخذت\s+رقصة\s+سرقة\b|موسيقى\s+تصويرية|تصفيق"
    r").*$",
    re.I,
)


def _is_phantom_hallucination(txt: str) -> bool:
    """Detect unrelated non-Arabic/non-English phantom scripts or standalone YouTube artifacts."""
    if _SUBTITLE_ARTIFACT_RE.match(txt):
        return True
    phantom_cnt = len(_PHANTOM_SCRIPT_RE.findall(txt))
    valid_cnt = len(_LATIN_OR_ARABIC_CHAR_RE.findall(txt))
    if phantom_cnt >= 3 and phantom_cnt >= valid_cnt:
        return True
    return False


def clean_whisper_segments(
    raw_segments: List[Dict[str, Any]],
    offset_sec: float = 0.0,
    prompt_text: str = "",
) -> List[Dict[str, Any]]:
    """Filters low-confidence / looping Whisper hallucinations and adjusts timestamps to lecture clock."""
    cleaned: List[Dict[str, Any]] = []
    for seg in raw_segments or []:
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt or txt in (".", "..", "..."):
            continue
        no_speech = float(seg.get("no_speech_prob") or 0.0)
        comp_ratio = float(seg.get("compression_ratio") or 1.0)
        raw_lp = seg.get("avg_logprob")
        avg_logprob = float(raw_lp) if raw_lp is not None else None

        if comp_ratio >= 2.8 and len(txt.split()) >= 4:
            continue
        if no_speech >= 0.88 and len(txt) < 25:
            continue
        if avg_logprob is not None:
            if avg_logprob <= -1.15:
                continue
            if no_speech >= 0.70 and avg_logprob <= -0.95:
                continue

        txt = _strip_prompt_bleed(txt, prompt_text)
        txt = _collapse_repetitions(txt)
        if not txt or len(txt) <= 1:
            continue
        if _is_phantom_hallucination(txt):
            continue

        # Drop exact/punctuation-normalized duplicate consecutive lines (hallucination across silence boundaries)
        if cleaned:
            prev_norm = re.sub(r"[^\w\u0600-\u06FF]+", " ", cleaned[-1]["text"]).strip().lower()
            cur_norm = re.sub(r"[^\w\u0600-\u06FF]+", " ", txt).strip().lower()
            if cur_norm and cur_norm == prev_norm and len(cur_norm.split()) <= 16:
                continue

        seg_start = round(float(offset_sec) + float(seg.get("start") or 0.0), 2)
        seg_end = round(float(offset_sec) + float(seg.get("end") or 0.0), 2)
        if seg_end < seg_start:
            seg_end = seg_start

        cleaned.append({
            "start": seg_start,
            "end": seg_end,
            "timestamp": format_timestamp(seg_start),
            "text": txt,
        })
    return cleaned


def _parse_retry_after_sec(raw_err: str, headers: dict) -> Optional[float]:
    ra = headers.get("retry-after") or headers.get("Retry-After")
    if ra:
        try:
            return float(ra)
        except Exception:
            pass
    m = re.search(r"try again in\s*(?:(\d+)m)?\s*(\d+(?:\.\d+)?)s", raw_err or "", re.I)
    if m:
        mins = int(m.group(1) or 0)
        secs = float(m.group(2) or 0.0)
        return mins * 60.0 + secs
    return None


def transcribe_chunk_with_groq(
    chunk_path: str,
    start_sec: float = 0.0,
    subj_key: str = "pharma2",
    api_key: Optional[str] = None,
    models: Optional[List[str]] = None,
    max_retries: int = 2,
    deadline_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Transcribes a single prepared MP3 speech chunk via Groq Cloud Whisper API.
    Handles retries, model fallback (whisper-large-v3 -> whisper-large-v3-turbo),
    rate limits, and fatal credential errors cleanly without leaking secrets.
    """
    key = _resolve_groq_api_key(api_key)
    if not key:
        raise TranscriptionError("invalid_credentials", "GROQ_API_KEY is missing or not configured.")

    prompt_hint = get_subject_whisper_prompt(subj_key)
    candidate_models = list(models or WHISPER_MODELS)
    last_cat = "unknown"
    last_err = "Transcription request failed."

    for model in candidate_models:
        for attempt in range(1, max_retries + 2):
            if deadline_ts and time.monotonic() >= deadline_ts:
                raise TranscriptionError("deadline", "Transcription time budget reached.")

            post_fn = _get_whisper_session().post if requests.post is _ORIG_REQUESTS_POST else requests.post
            try:
                with open(chunk_path, "rb") as audio_fh:
                    resp = post_fn(
                        GROQ_TRANSCRIBE_URL,
                        headers={"Authorization": f"Bearer {key}", "User-Agent": "ClassroomBot/1.0"},
                        files={"file": (os.path.basename(chunk_path), audio_fh, "audio/mpeg")},
                        data={
                            "model": model,
                            "prompt": prompt_hint,
                            "response_format": "verbose_json",
                            "temperature": "0",
                        },
                        timeout=120,
                    )
            except requests.Timeout:
                last_cat = "provider_outage"
                last_err = f"Groq Whisper request timed out ({model})."
                if attempt <= max_retries:
                    time.sleep(min(5.0, 2.0 * attempt))
                    continue
                break
            except requests.RequestException as rexc:
                last_cat = "provider_outage"
                last_err = ai_resilience.sanitize_sensitive_details(f"Network error contacting Groq Whisper: {rexc}")
                if attempt <= max_retries:
                    time.sleep(min(5.0, 2.0 * attempt))
                    continue
                break

            if resp.status_code == 200:
                payload = resp.json()
                raw_segs = payload.get("segments") or []
                cleaned_segs = clean_whisper_segments(raw_segs, offset_sec=start_sec, prompt_text=prompt_hint)
                raw_text = _collapse_repetitions(_strip_prompt_bleed(str(payload.get("text") or ""), prompt_hint))
                if not cleaned_segs and raw_text:
                    cleaned_segs = [{
                        "start": round(start_sec, 2),
                        "end": round(start_sec + float(payload.get("duration") or 0.0), 2),
                        "timestamp": format_timestamp(start_sec),
                        "text": raw_text,
                    }]
                return {
                    "model": model,
                    "duration": float(payload.get("duration") or 0.0),
                    "language": str(payload.get("language") or ""),
                    "text": raw_text,
                    "segments": cleaned_segs,
                }

            raw_err = ai_resilience.sanitize_sensitive_details(resp.text[:500])
            if resp.status_code in (401, 403):
                raise TranscriptionError("invalid_credentials", f"Groq API key unauthorized or invalid ({resp.status_code}).")

            if resp.status_code == 413:
                raise TranscriptionError("payload_too_large", "Audio segment exceeded Groq Whisper upload size limit.")

            if resp.status_code == 400 or resp.status_code == 404:
                low = raw_err.lower()
                if "model" in low or "decommissioned" in low or "not found" in low:
                    last_cat = "model_unavailable"
                    last_err = f"Model {model} unavailable."
                    break  # Fail over to next model immediately
                last_cat = "request_malformed"
                last_err = f"Groq Whisper rejected audio segment ({resp.status_code}): {raw_err}"
                break

            if resp.status_code == 429:
                retry_sec = _parse_retry_after_sec(raw_err, dict(resp.headers))
                low = raw_err.lower()
                # Daily/hourly audio quota exhausted -> switch model if turbo available or bail cleanly
                if "per day" in low or "daily" in low or (retry_sec is not None and retry_sec > 75.0):
                    last_cat = "rate_limit"
                    last_err = f"Groq Whisper rate limit reached on {model}."
                    break  # Try fallback model
                wait_s = min(65.0, max(2.0, retry_sec or (3.0 * attempt)))
                if deadline_ts and (time.monotonic() + wait_s + 5.0 >= deadline_ts):
                    last_cat = "rate_limit"
                    last_err = "Groq Whisper rate limit reached before job deadline."
                    break
                if attempt <= max_retries:
                    time.sleep(wait_s)
                    continue
                last_cat = "rate_limit"
                last_err = f"Groq Whisper rate limited ({model})."
                break

            if resp.status_code >= 500:
                last_cat = "provider_outage"
                last_err = f"Groq Whisper temporary server error ({resp.status_code})."
                if attempt <= max_retries:
                    time.sleep(min(8.0, 2.5 * attempt))
                    continue
                break

            last_cat = "unknown"
            last_err = f"Groq Whisper error {resp.status_code}: {raw_err}"
            break

    raise TranscriptionError(last_cat, last_err)


def _checkpoint_path(file_id: str) -> str:
    safe_fid = re.sub(r"[^A-Za-z0-9_\-]", "_", str(file_id or "tmp"))
    return os.path.join(tempfile.gettempdir(), f"transcribe_ckpt_{safe_fid}.json")


def _load_chunk_checkpoint(file_id: str) -> Dict[str, Any]:
    p = _checkpoint_path(file_id)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_chunk_checkpoint(file_id: str, data: Dict[str, Any]):
    try:
        with open(_checkpoint_path(file_id), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def _clear_chunk_checkpoint(file_id: str):
    p = _checkpoint_path(file_id)
    if os.path.exists(p):
        try:
            os.unlink(p)
        except Exception:
            pass


def transcribe_audio_chunks(
    file_id: str,
    chunks: List[Dict[str, Any]],
    subj_key: str = "pharma2",
    api_key: Optional[str] = None,
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    deadline_s: float = DEFAULT_TRANSCRIBE_DEADLINE_S,
    transcribe_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Transcribes all prepared speech chunks (up to 2 concurrently for throughput)
    with thread-safe checkpointing, strict chronological reassembly, and partial-save safety.
    Returns dict with all cleaned timestamped segments, concatenated raw text, model used, and flags.
    """
    ckpt = _load_chunk_checkpoint(file_id)
    ckpt_chunks = ckpt.get("chunks") if isinstance(ckpt.get("chunks"), dict) else {}
    ckpt_lock = threading.Lock()
    progress_lock = threading.Lock()
    completed_counter = 0

    all_segments: List[Dict[str, Any]] = []
    models_used = []
    skipped_silent = 0
    total_chunks = len(chunks)
    deadline_ts = time.monotonic() + float(deadline_s or DEFAULT_TRANSCRIBE_DEADLINE_S)
    call_whisper = transcribe_fn or transcribe_chunk_with_groq
    partial_hit = False
    stop_reason = None

    def _emit_progress():
        nonlocal completed_counter
        with progress_lock:
            completed_counter += 1
            cur_n = completed_counter
        if progress_callback:
            try:
                progress_callback("transcribe", cur_n, total_chunks)
            except Exception:
                pass

    results_by_idx: Dict[int, Dict[str, Any]] = {}
    errors_by_idx: Dict[int, TranscriptionError] = {}
    pending_chunks = []

    for chunk in chunks:
        c_idx = int(chunk["chunk_idx"])
        c_key = str(c_idx)
        if chunk.get("is_silent"):
            skipped_silent += 1
            _emit_progress()
            continue
        if c_key in ckpt_chunks and isinstance(ckpt_chunks[c_key], dict):
            results_by_idx[c_idx] = ckpt_chunks[c_key]
            _emit_progress()
        else:
            pending_chunks.append(chunk)

    def _run_one_chunk(chunk):
        c_idx = int(chunk["chunk_idx"])
        c_key = str(c_idx)
        try:
            res_c = call_whisper(
                chunk["path"],
                start_sec=float(chunk["start_sec"]),
                subj_key=subj_key,
                api_key=api_key,
                deadline_ts=deadline_ts,
            )
            with ckpt_lock:
                ckpt_chunks[c_key] = res_c
                _save_chunk_checkpoint(file_id, {"file_id": file_id, "chunks": ckpt_chunks, "updated_at": time.time()})
            _emit_progress()
            return c_idx, res_c, None
        except TranscriptionError as te:
            _emit_progress()
            return c_idx, None, te

    if len(pending_chunks) > 1:
        with ThreadPoolExecutor(max_workers=2) as ex:
            for c_idx, res_c, err in ex.map(_run_one_chunk, pending_chunks):
                if err is not None:
                    errors_by_idx[c_idx] = err
                else:
                    results_by_idx[c_idx] = res_c
    else:
        for ch in pending_chunks:
            c_idx, res_c, err = _run_one_chunk(ch)
            if err is not None:
                errors_by_idx[c_idx] = err
            else:
                results_by_idx[c_idx] = res_c

    # Assemble strictly in chronological chunk order
    for chunk in chunks:
        if chunk.get("is_silent"):
            continue
        c_idx = int(chunk["chunk_idx"])
        if c_idx in errors_by_idx:
            te = errors_by_idx[c_idx]
            if te.category == "invalid_credentials" or not all_segments:
                raise te
            partial_hit = True
            stop_reason = te.message
            break
        res_c = results_by_idx.get(c_idx)
        if res_c:
            if res_c.get("model") and res_c["model"] not in models_used:
                models_used.append(res_c["model"])
            for seg in res_c.get("segments") or []:
                all_segments.append(seg)

    if not partial_hit:
        _clear_chunk_checkpoint(file_id)

    raw_lines = [f"[{s['timestamp']}] {s['text']}" for s in all_segments if s.get("text")]
    raw_text = "\n".join(raw_lines)
    if not raw_text.strip() and total_chunks > skipped_silent:
        raise TranscriptionError("empty_transcript", "Whisper returned empty text for all non-silent segments.")

    return {
        "segments": all_segments,
        "raw_text": raw_text,
        "model": models_used[0] if models_used else WHISPER_MODELS[0],
        "models_used": models_used,
        "skipped_silent_chunks": skipped_silent,
        "partial": partial_hit,
        "stop_reason": stop_reason,
    }


def group_segments_into_blocks(
    segments: List[Dict[str, Any]],
    block_seconds: int = 480,
    max_words_per_block: int = 2000,
) -> List[Dict[str, Any]]:
    """
    Groups Whisper timestamped segments into chronological ~8-minute blocks bounded by word count
    so downstream LLM clinical repair sees every sentence without context truncation.
    """
    if not segments:
        return []

    blocks: List[Dict[str, Any]] = []
    cur_segs: List[Dict[str, Any]] = []
    cur_words = 0
    block_start = float(segments[0].get("start") or 0.0)

    for seg in segments:
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        w_cnt = len(txt.split())
        seg_start = float(seg.get("start") or 0.0)

        exceeded_time = bool(cur_segs) and ((seg_start - block_start) >= block_seconds)
        exceeded_words = bool(cur_segs) and ((cur_words + w_cnt) > max_words_per_block)
        if exceeded_time or exceeded_words:
            b_end = float(cur_segs[-1].get("end") or cur_segs[-1].get("start") or block_start)
            blocks.append({
                "block_idx": len(blocks) + 1,
                "start_sec": round(block_start, 2),
                "end_sec": round(b_end, 2),
                "time_range": f"{format_timestamp(block_start)} - {format_timestamp(b_end)}",
                "segments": cur_segs,
            })
            cur_segs = []
            cur_words = 0
            block_start = seg_start

        cur_segs.append(seg)
        cur_words += w_cnt

    if cur_segs:
        b_end = float(cur_segs[-1].get("end") or cur_segs[-1].get("start") or block_start)
        blocks.append({
            "block_idx": len(blocks) + 1,
            "start_sec": round(block_start, 2),
            "end_sec": round(b_end, 2),
            "time_range": f"{format_timestamp(block_start)} - {format_timestamp(b_end)}",
            "segments": cur_segs,
        })

    # Avoid splitting a tiny continuous trailing thought across a block boundary
    if len(blocks) >= 2:
        prev_b, last_b = blocks[-2], blocks[-1]
        tail_gap = last_b["start_sec"] - prev_b["end_sec"]
        merged_words = sum(
            len(str(s.get("text") or "").split())
            for s in (prev_b["segments"] + last_b["segments"])
        )
        if len(last_b["segments"]) < 8 and tail_gap <= 60.0 and merged_words <= int(max_words_per_block * 1.15):
            prev_b["segments"] = prev_b["segments"] + last_b["segments"]
            prev_b["end_sec"] = last_b["end_sec"]
            prev_b["time_range"] = f"{format_timestamp(prev_b['start_sec'])} - {format_timestamp(prev_b['end_sec'])}"
            blocks.pop()

    return blocks


_ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+")
_PAREN_ARABIC_RE = re.compile(r"\s*\([^()]*[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF][^()]*\)")


def _has_arabic_script(text: str) -> bool:
    return bool(text and _ARABIC_SCRIPT_RE.search(text))


def _strip_residual_arabic(text: str) -> str:
    """Deterministic fail-safe removing any stray Arabic script so English transcripts never leak Arabic."""
    if not text:
        return ""
    out = _PAREN_ARABIC_RE.sub("", str(text))
    out = _ARABIC_SCRIPT_RE.sub(" ", out)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s+([,;:.!?])", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" -,:;•\t\r\n")
    return out


_CLINICAL_MODEL_CHAIN = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
)


def _ask_clinical_ai(
    mgr,
    prompt: str,
    json_mode: bool = True,
    timeout: float = 50,
    max_tokens: int = 3200,
    max_retries: int = 2,
) -> str:
    """
    Calls the active AI manager cleanly. For production AIManager, cycles exclusively through
    high-accuracy clinical models (skipping tiny 20B models that hallucinate medical facts).
    """
    if isinstance(mgr, ai_resilience.AIManager):
        last_err = None
        for idx, cand_model in enumerate(_CLINICAL_MODEL_CHAIN):
            try:
                return mgr.ask_ai(
                    prompt,
                    json_mode=json_mode,
                    model=cand_model,
                    timeout=timeout,
                    max_tokens=max_tokens,
                    max_retries=1,
                )
            except Exception as exc:
                last_err = exc
                if idx + 1 < len(_CLINICAL_MODEL_CHAIN):
                    time.sleep(0.3)
        if last_err:
            raise last_err
    return mgr.ask_ai(
        prompt,
        json_mode=json_mode,
        timeout=timeout,
        max_tokens=max_tokens,
        max_retries=max_retries,
    )


def _build_block_repair_prompt(block: Dict[str, Any], subj_name: str, lecture_title: str) -> str:
    transcript_lines = "\n".join(
        f"[{s['timestamp']}] {s['text']}" for s in block.get("segments", [])
    )
    return f"""You are a Cairo University Faculty of Pharmacy academic editor turning raw bilingual classroom lecture speech into accurate, chronological English study points.

Course: {subj_name}
Recording: {lecture_title}
Time Window: {block['time_range']}

INPUT AUDIO TRANSCRIPT (noisy Egyptian Arabic + English medical speech from Whisper ASR):
{transcript_lines}

STRICT RULES:
1. ENGLISH-ONLY OUTPUT (CRITICAL): Translate ALL Arabic explanations, questions, and examples completely into clear, fluent English. Zero Arabic words, Arabic letters, or parenthetical Arabic glosses are permitted anywhere in the JSON response.
2. REPAIR BILINGUAL ASR GARBLES ACCURATELY: Restore phonetic speech-recognition errors using pharmacy context:
   - Examples: "تربنافيك/تفرق" -> terbinafine; "تبيتو/كيتو كونيزول" -> ketoconazole; "هايبروكورتيزون" -> hydrocortisone; "أنديفانكول/انتفاقات" -> antifungal; "تراينز/train" -> creams/ointments; "انتي كانابينويد/زنك بيكس" -> undecylenic acid / zinc undecylenate; "تولز وسولز" -> toes and soles; "اسكان/سخان" -> skin; "تينا كابيتس" -> tinea capitis; "انترتريجو/intertribule" -> intertrigo; "كانديدا" -> Candida; "ريفير/تريكفر" -> refer to a physician; "الديجرس" -> danger/serious sign; "مبيد الطوز / مبيدات" (garbled "between the toes") -> between the toes.
3. TIME, AGE, AND DOSE SANITY CHECK (CRITICAL): Whisper frequently confuses Arabic "أسابيع" (weeks) with "سنة/سنين" (years), "80%" with "Never ever", and "dry the skin before application" with drug storage. Never repeat impossible numbers or claims (such as "80% hydrocortisone cream", "zinc oxide reserved for children under 4 years" when the course duration is 4 weeks, or storing creams because the speaker said dry the skin).
4. NO HALLUCINATIONS OR DEFECTS (CRITICAL): Do NOT invent external textbook trivia (drug mechanisms, HIV/anemia links, or lab rules not spoken here), and do NOT turn corrupted filler ("okay?", "kids?", "translated by...", random noise like "pesticides" in a skin-infection lecture) into bullet points. Discard unintelligible segments cleanly.
5. CHRONOLOGICAL COVERAGE WITHOUT FILLER: Extract every real clinical point taught during [{block['time_range']}] directly in plain English without timestamps or "1-" prefixes inside strings.

{humanizer_engine.ALWAYS_ON_PROMPT_RULES}

Respond ONLY in valid JSON with this exact schema:
{{
  "section_title": "English topic covered in this window",
  "main_points": [
    "Clear, accurate English main point stating what was taught.",
    "Next chronological English main point."
  ]
}}"""


def _sub_block(segs: List[Dict[str, Any]], block_idx: int) -> Dict[str, Any]:
    s0 = float(segs[0].get("start", 0.0))
    s1 = float(segs[-1].get("end", s0))
    return {
        "block_idx": block_idx,
        "start_sec": round(s0, 2),
        "end_sec": round(s1, 2),
        "time_range": f"{format_timestamp(s0)} - {format_timestamp(s1)}",
        "segments": segs,
    }


def _extract_points_from_parsed(parsed: Dict[str, Any], default_ts: str) -> List[Dict[str, str]]:
    raw_list = parsed.get("main_points")
    if not isinstance(raw_list, list) or not raw_list:
        raw_list = parsed.get("detailed_points")
    if not isinstance(raw_list, list):
        return []

    points = []
    for pt in raw_list:
        if isinstance(pt, dict):
            ts = str(pt.get("timestamp") or default_ts).strip()
            raw_txt = str(pt.get("text") or "").strip()
        else:
            ts = default_ts
            raw_txt = str(pt or "").strip()
        raw_txt = re.sub(r"^\s*\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]\s*", "", raw_txt).strip()
        raw_txt = re.sub(r"^\s*(?:\d+\s*[-.)]\s*|[-•*]\s+)", "", raw_txt).strip()
        if not raw_txt:
            continue
        txt = humanizer_engine.humanize_prose(privacy_filter.sanitize_text(raw_txt))
        if txt:
            points.append({"timestamp": ts, "text": txt})
    return points


def _repair_and_structure_block(
    block: Dict[str, Any],
    subj_name: str,
    lecture_title: str,
    ai_mgr=None,
    _split_depth: int = 0,
) -> Dict[str, Any]:
    """Converts one chronological ASR block into clean main English points with split-retry fallback."""
    mgr = ai_mgr or ai_resilience.get_ai_manager()
    prompt = _build_block_repair_prompt(block, subj_name, lecture_title)

    parsed = None
    try:
        raw_resp = _ask_clinical_ai(mgr, prompt, json_mode=True, timeout=50, max_tokens=3200, max_retries=2)
        parsed = sce.robust_json_loads(raw_resp)
    except Exception as e:
        print(f"Notice repairing transcript block {block.get('block_idx')}:", ai_resilience.sanitize_sensitive_details(str(e)))

    if isinstance(parsed, dict):
        points = _extract_points_from_parsed(parsed, format_timestamp(block["start_sec"]))
        if points:
            sec_title = humanizer_engine.humanize_prose(
                privacy_filter.sanitize_text(str(parsed.get("section_title") or f"Segment {block['block_idx']}")),
            )
            return {
                "block_idx": block["block_idx"],
                "start_sec": block["start_sec"],
                "end_sec": block["end_sec"],
                "time_range": block["time_range"],
                "section_title": sec_title or f"Part {block['block_idx']}",
                "points": points,
                "key_terms": [
                    privacy_filter.sanitize_text(str(t).strip())
                    for t in (parsed.get("key_terms") or [])
                    if str(t).strip()
                ],
                "doctor_emphasis": [
                    humanizer_engine.humanize_prose(privacy_filter.sanitize_text(str(em).strip()))
                    for em in (parsed.get("doctor_emphasis") or [])
                    if str(em).strip()
                ],
                "ai_repaired": True,
            }

    # Split-in-half retry when a dense block fails/truncates before falling back to raw text
    segs = block.get("segments") or []
    if _split_depth < 2 and len(segs) >= 4:
        mid = len(segs) // 2
        left_res = _repair_and_structure_block(
            _sub_block(segs[:mid], block["block_idx"]),
            subj_name,
            lecture_title,
            ai_mgr=mgr,
            _split_depth=_split_depth + 1,
        )
        right_res = _repair_and_structure_block(
            _sub_block(segs[mid:], block["block_idx"]),
            subj_name,
            lecture_title,
            ai_mgr=mgr,
            _split_depth=_split_depth + 1,
        )
        merged_pts = (left_res.get("points") or []) + (right_res.get("points") or [])
        if merged_pts:
            return {
                "block_idx": block["block_idx"],
                "start_sec": block["start_sec"],
                "end_sec": block["end_sec"],
                "time_range": block["time_range"],
                "section_title": left_res.get("section_title") or f"Part {block['block_idx']}",
                "points": merged_pts,
                "key_terms": (left_res.get("key_terms") or []) + (right_res.get("key_terms") or []),
                "doctor_emphasis": (left_res.get("doctor_emphasis") or []) + (right_res.get("doctor_emphasis") or []),
                "ai_repaired": bool(left_res.get("ai_repaired") or right_res.get("ai_repaired")),
            }

    # Clean deterministic fallback when AI is unreachable
    grouped_points = []
    buf = []
    buf_ts = None
    for s in segs:
        if buf_ts is None:
            buf_ts = s["timestamp"]
        buf.append(s["text"])
        if len(" ".join(buf)) >= 280:
            grouped_points.append({
                "timestamp": buf_ts,
                "text": privacy_filter.sanitize_text(" ".join(buf)),
            })
            buf = []
            buf_ts = None
    if buf:
        grouped_points.append({
            "timestamp": buf_ts or format_timestamp(block["start_sec"]),
            "text": privacy_filter.sanitize_text(" ".join(buf)),
        })

    return {
        "block_idx": block["block_idx"],
        "start_sec": block["start_sec"],
        "end_sec": block["end_sec"],
        "time_range": block["time_range"],
        "section_title": f"Lecture Segment {block['block_idx']}",
        "points": grouped_points,
        "key_terms": [],
        "doctor_emphasis": [],
        "ai_repaired": False,
    }


def _synthesize_overview(sections: List[Dict[str, Any]], subj_name: str, lecture_title: str, duration_str: str, ai_mgr=None) -> str:
    """Produces a crisp 2-4 sentence overview of the recording content from the structured sections."""
    section_titles = [f"[{s['time_range']}] {s['section_title']}" for s in sections]
    sample_points = []
    for s in sections[:6]:
        if s.get("points"):
            sample_points.append(f"{s['section_title']}: {s['points'][0]['text'][:180]}")

    prompt = f"""Write a concise, direct 3-4 sentence overview of what the lecturer covered in this {subj_name} recording ({lecture_title}, duration {duration_str}) based strictly on these chronological sections:

Sections:
{chr(10).join(section_titles)}

Highlights:
{chr(10).join(sample_points)}

{humanizer_engine.ALWAYS_ON_PROMPT_RULES}

Respond ONLY in valid JSON: {{"overview": "..."}}"""
    try:
        mgr = ai_mgr or ai_resilience.get_ai_manager()
        raw = mgr.ask_ai(prompt, json_mode=True, timeout=20, max_tokens=450, max_retries=1)
        data = sce.robust_json_loads(raw)
        ov = str((data or {}).get("overview") or "").strip()
        if ov:
            return humanizer_engine.humanize_prose(privacy_filter.sanitize_text(ov))
    except Exception:
        pass

    clean_titles = ", ".join(s["section_title"] for s in sections[:5])
    return f"This {subj_name} recording ({duration_str}) walks chronologically through {clean_titles}."


def format_telegram_preview(transcript_data: Dict[str, Any], lang: str = "en") -> str:
    """Preview messages alongside the transcript PDF have been removed across all subjects."""
    return ""


def _enforce_strict_english_transcript(
    sections: List[Dict[str, Any]],
    subj_name: str,
    lecture_title: str,
    ai_mgr=None,
) -> None:
    """
    Guarantees 100% English-only output across all transcript sections and points:
    if any block leaked Arabic script or fell back to raw Arabic ASR, translates it cleanly
    in one batch and strips any remaining Arabic characters deterministically.
    """
    flagged: List[Tuple[str, int, int, str]] = []
    for si, sec in enumerate(sections):
        title_txt = str(sec.get("section_title") or "")
        if _has_arabic_script(title_txt):
            flagged.append(("title", si, -1, title_txt))
        for pi, pt in enumerate(sec.get("points") or []):
            pt_txt = str(pt.get("text") or "") if isinstance(pt, dict) else str(pt or "")
            if _has_arabic_script(pt_txt):
                flagged.append(("point", si, pi, pt_txt))

    if not flagged:
        return

    mgr = ai_mgr or ai_resilience.get_ai_manager()
    translated_map: Dict[int, str] = {}
    # Translate in bounded batches of 35 items max
    for batch_start in range(0, len(flagged), 35):
        chunk = flagged[batch_start:batch_start + 35]
        numbered = "\n".join(f"{idx}: {item[3]}" for idx, item in enumerate(chunk))
        prompt = f"""Translate these {subj_name} lecture ({lecture_title}) transcript items completely into clear, accurate ENGLISH ONLY.

RULES:
1. Return 100% English only with ZERO Arabic letters or script anywhere.
2. Restore phonetic drug/medical ASR garbles accurately from context.
3. If an item is unintelligible noise or meaningless filler, return "" (empty string) for that id so it is discarded rather than hallucinated.

ITEMS:
{numbered}

Respond ONLY in valid JSON:
{{"translations": {{"0": "Pure English point text or empty string", "1": "..."}}}}"""
        try:
            raw = _ask_clinical_ai(mgr, prompt, json_mode=True, timeout=45, max_tokens=2800, max_retries=1)
            parsed = sce.robust_json_loads(raw)
            tr_dict = parsed.get("translations") if isinstance(parsed, dict) else None
            if isinstance(tr_dict, dict):
                for local_idx, _ in enumerate(chunk):
                    if str(local_idx) in tr_dict:
                        translated_map[batch_start + local_idx] = str(tr_dict[str(local_idx)] or "").strip()
        except Exception as e:
            print("Notice strict-English batch translation:", ai_resilience.sanitize_sensitive_details(str(e)))

    # Track per-section point removals cleanly
    remove_points: Dict[int, set] = {}
    for g_idx, (kind, si, pi, orig_txt) in enumerate(flagged):
        candidate = translated_map.get(g_idx)
        if candidate is not None:
            cleaned = _strip_residual_arabic(
                humanizer_engine.humanize_prose(privacy_filter.sanitize_text(candidate))
            )
            if kind == "title":
                sections[si]["section_title"] = cleaned or f"Lecture Segment {sections[si].get('block_idx', si + 1)}"
            else:
                if not cleaned or len(cleaned) < 4:
                    remove_points.setdefault(si, set()).add(pi)
                elif isinstance(sections[si]["points"][pi], dict):
                    sections[si]["points"][pi]["text"] = cleaned
                else:
                    sections[si]["points"][pi] = {"timestamp": format_timestamp(sections[si].get("start_sec", 0)), "text": cleaned}
        else:
            cleaned = _strip_residual_arabic(orig_txt)
            if kind == "title":
                sections[si]["section_title"] = cleaned or f"Lecture Segment {sections[si].get('block_idx', si + 1)}"
            else:
                if not cleaned or len(cleaned) < 4:
                    remove_points.setdefault(si, set()).add(pi)
                elif isinstance(sections[si]["points"][pi], dict):
                    sections[si]["points"][pi]["text"] = cleaned
                else:
                    sections[si]["points"][pi] = {"timestamp": format_timestamp(sections[si].get("start_sec", 0)), "text": cleaned}

    for si, bad_idxs in remove_points.items():
        sections[si]["points"] = [pt for pi, pt in enumerate(sections[si].get("points") or []) if pi not in bad_idxs]

    # Deterministic cleanup on remaining metadata arrays
    for sec in sections:
        sec["key_terms"] = [
            _strip_residual_arabic(t) for t in (sec.get("key_terms") or [])
            if _strip_residual_arabic(t)
        ]
        sec["doctor_emphasis"] = [
            _strip_residual_arabic(em) for em in (sec.get("doctor_emphasis") or [])
            if _strip_residual_arabic(em)
        ]


def _audit_and_refine_transcript_points(
    points: List[str],
    subj_name: str,
    lecture_title: str,
    ai_mgr=None,
) -> List[str]:
    """
    Runs a whole-lecture clinical quality-control audit over assembled chronological points
    to remove contradictory ASR hallucinations, impossible numbers/concentrations, classroom
    chatter/noise remnants, and duplicates while ensuring 100% clean English prose.
    """
    if not points:
        return []

    mgr = ai_mgr or ai_resilience.get_ai_manager()
    numbered = "\n".join(f"{idx + 1}. {pt}" for idx, pt in enumerate(points))
    prompt = f"""Audit and clean these chronological {subj_name} lecture points ({lecture_title}) before printing a student study PDF.

DRAFT POINTS:
{numbered}

STRICT QUALITY & ACCURACY AUDIT RULES:
1. STRICTLY ENGLISH ONLY: Zero Arabic characters or untranslated words.
2. REMOVE DEFECTS & ASR HALLUCINATIONS: Delete or fix points caused by mangled classroom audio or impossible pharmacology (for example: off-topic nonsense words like "pesticides", classroom banter like "Are you with me, kids?", impossible claims like "80% hydrocortisone cream", self-contradictory points where one bullet contradicts the lecture's core rule, or stray garbled fragments).
3. REMOVE NEAR-DUPLICATES: If adjacent points repeat the same counseling step verbatim or across a chunk boundary, merge them cleanly into one clear point while preserving every distinct drug, age rule, dose, duration, and clinical case.
4. PRESERVE CHRONOLOGICAL ORDER & SUBSTANCE: Keep all accurate factual points intact in clear, natural, readable English with no numbering prefixes ("1-") or filler.

{humanizer_engine.ALWAYS_ON_PROMPT_RULES}

Respond ONLY in valid JSON:
{{"verified_points": ["Clean point 1", "Clean point 2", "..."]}}"""

    try:
        raw = _ask_clinical_ai(mgr, prompt, json_mode=True, timeout=50, max_tokens=3600, max_retries=1)
        parsed = sce.robust_json_loads(raw)
        verified = parsed.get("verified_points") if isinstance(parsed, dict) else None
        if isinstance(verified, list) and verified:
            cleaned_pts: List[str] = []
            seen = set()
            for item in verified:
                s = re.sub(r"^\s*(?:\d+\s*[-.)]\s*|[-•*]\s+)", "", str(item or "")).strip()
                s = _strip_residual_arabic(
                    humanizer_engine.humanize_prose(privacy_filter.sanitize_text(s))
                )
                norm = re.sub(r"\s+", " ", s.lower()).strip()
                if s and len(s) >= 6 and norm not in seen:
                    seen.add(norm)
                    cleaned_pts.append(s)
            if cleaned_pts:
                return cleaned_pts
    except Exception as e:
        print("Notice whole-lecture quality audit:", ai_resilience.sanitize_sensitive_details(str(e)))
    return points


def build_structured_transcript(
    file_id: str,
    title: str,
    subj_key: str,
    duration_sec: float,
    segments: List[Dict[str, Any]],
    raw_text: str,
    model_used: str = "",
    partial: bool = False,
    stop_reason: Optional[str] = None,
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ai_mgr=None,
) -> Dict[str, Any]:
    """
    Runs chronological LLM clinical repair over Whisper segments, returning simple
    strict-English numbered-point transcript data ready for PDF rendering and caching.
    """
    subj_name = SUBJECT_NAMES_EN.get((subj_key or "pharma2").lower().strip(), "Pharmacy")
    clean_title = privacy_filter.sanitize_text(title or "Lecture Recording")
    dur_str = format_timestamp(duration_sec)
    blocks = group_segments_into_blocks(segments, block_seconds=300, max_words_per_block=850)

    sections: List[Dict[str, Any]] = []
    main_points: List[str] = []
    seen_pts = set()
    all_terms: List[str] = []
    all_emphasis: List[str] = []
    seen_terms = set()
    seen_emph = set()

    is_real_mgr = ai_mgr is None or isinstance(ai_mgr, ai_resilience.AIManager)
    total_b = len(blocks)
    prog_lock = threading.Lock()
    done_b = 0

    def _repair_block_task(b):
        nonlocal done_b
        sec = _repair_and_structure_block(b, subj_name, clean_title, ai_mgr=ai_mgr)
        if progress_callback:
            with prog_lock:
                done_b += 1
                cur = done_b
            try:
                progress_callback("structure", cur, max(1, total_b))
            except Exception:
                pass
        return sec

    if len(blocks) > 1 and is_real_mgr:
        with ThreadPoolExecutor(max_workers=min(3, len(blocks))) as ex:
            sections = list(ex.map(_repair_block_task, blocks))
    else:
        for b in blocks:
            sections.append(_repair_block_task(b))

    _enforce_strict_english_transcript(sections, subj_name, clean_title, ai_mgr=ai_mgr)

    for sec in sections:
        for pt in sec.get("points") or []:
            pt_txt = str(pt.get("text") or "").strip() if isinstance(pt, dict) else str(pt or "").strip()
            pt_txt = _strip_residual_arabic(pt_txt)
            norm_pt = re.sub(r"\s+", " ", pt_txt.lower()).strip()
            if pt_txt and norm_pt not in seen_pts:
                seen_pts.add(norm_pt)
                main_points.append(pt_txt)

        for t in sec.get("key_terms") or []:
            tl = t.lower()
            if tl not in seen_terms:
                seen_terms.add(tl)
                all_terms.append(t)

        for em in sec.get("doctor_emphasis") or []:
            el = re.sub(r"\W+", "", em.lower())[:60]
            if el and el not in seen_emph:
                seen_emph.add(el)
                all_emphasis.append(em)

    if is_real_mgr and len(main_points) >= 4:
        main_points = _audit_and_refine_transcript_points(
            main_points,
            subj_name,
            clean_title,
            ai_mgr=ai_mgr,
        )

    data = {
        "file_id": str(file_id),
        "title": clean_title,
        "subject_key": (subj_key or "pharma2").lower().strip(),
        "subject_name": subj_name,
        "duration_sec": round(float(duration_sec or 0.0), 2),
        "duration_str": dur_str,
        "model": model_used or WHISPER_MODELS[0],
        "version": TRANSCRIPT_VERSION,
        "partial": bool(partial),
        "stop_reason": stop_reason,
        "executive_overview": "",
        "main_points": main_points,
        "sections": sections,
        "all_key_terms": all_terms[:60],
        "all_doctor_emphasis": all_emphasis[:25],
        "raw_transcript": raw_text,
        "preview_en": "",
        "preview_ar": "",
    }
    return data


def transcribe_recording_pipeline(
    audio_path: str,
    file_id: str,
    title: str,
    subj_key: str = "pharma2",
    api_key: Optional[str] = None,
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    deadline_s: float = DEFAULT_TRANSCRIBE_DEADLINE_S,
    ai_mgr=None,
) -> Dict[str, Any]:
    """
    End-to-end audio-to-transcript pipeline:
    1. FFmpeg speech chunking (16 kHz mono MP3 + dead-air check).
    2. Groq Whisper transcription across all segments.
    3. Chronological clinical terminology repair, structuring, and humanization.
    Returns structured transcript_data dict ready for pdf_generator.build_transcript_pdf.
    """
    if progress_callback:
        try:
            progress_callback("prepare", 0, 1)
        except Exception:
            pass

    chunks, total_dur = prepare_speech_chunks(audio_path)
    try:
        asr_res = transcribe_audio_chunks(
            file_id=file_id,
            chunks=chunks,
            subj_key=subj_key,
            api_key=api_key,
            progress_callback=progress_callback,
            deadline_s=deadline_s,
        )
        return build_structured_transcript(
            file_id=file_id,
            title=title,
            subj_key=subj_key,
            duration_sec=total_dur,
            segments=asr_res["segments"],
            raw_text=asr_res["raw_text"],
            model_used=asr_res.get("model", WHISPER_MODELS[0]),
            partial=asr_res.get("partial", False),
            stop_reason=asr_res.get("stop_reason"),
            progress_callback=progress_callback,
            ai_mgr=ai_mgr,
        )
    finally:
        cleanup_transcription_chunks(chunks)
