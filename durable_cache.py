"""
durable_cache.py
================
Reliable, partitioned durable caching for:
1. Extracted lecture manifests and OCR results.
2. Structured lecture summaries and overviews.
3. Structured practice question sets.
4. Rendered PDFs with direct re-render from cached structured data.
5. In-flight request deduplication and cache telemetry.
"""

import os
import re
import json
import time
import tempfile
import threading
import hashlib
from typing import Optional, Dict, Any, Tuple, List

# Primary persistent cache file
DURABLE_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lecture_cache.json")
FALLBACK_CACHE_FILE = os.path.join(tempfile.gettempdir(), "lecture_cache_fallback.json")

CURRENT_CACHE_SCHEMA = "v2_substantive_verified"
DEFAULT_PROMPT_VERSION = "v10_humanized_english"
DEFAULT_MODEL_ID = "openai/gpt-oss-20b"


def is_valid_substantive_summary(entry: Any) -> bool:
    """Verifies that cached summary contains substantive explanations, zero placeholders, and English content."""
    if not entry or not isinstance(entry, dict):
        return False
    if entry.get("lang") == "ar":
        return False
    content = entry.get("structured_content") or entry.get("summary_content") or entry.get("content")
    if not content or not isinstance(content, dict):
        if "topics" in entry and isinstance(entry.get("topics"), list):
            content = entry
        else:
            return False
    topics = content.get("topics") or []
    if not topics:
        return False
    # Check that content is in English, not old Arabic text
    for t in topics:
        if isinstance(t, dict):
            m = str(t.get("main_idea", ""))
            if sum(1 for c in m if '\u0600' <= c <= '\u06FF') > 15:
                return False
    placeholder_terms = ["outlined on page", "key concepts on", "covers theoretical and clinical", "step 1: outlined", "see page"]
    for t in topics:
        if not isinstance(t, dict):
            return False
        m = str(t.get("main_idea", ""))
        how = " ".join(str(x) for x in t.get("how_it_works", []))
        recap = " ".join(str(x) for x in t.get("quick_recap", []))
        combined = f"{m} {how} {recap}".lower()
        if any(pt in combined for pt in placeholder_terms):
            return False
        if "main_idea" in t and len(m.strip()) < 30:
            return False
        if not m and not t.get("title") and not t.get("topic_title"):
            return False
    return True



class DurableCacheManager:
    """Thread-safe persistent cache manager."""

    def __init__(self, cache_file: Optional[str] = None):
        self._lock = threading.Lock()
        self._in_flight_lock = threading.Lock()
        self._in_flight_jobs: Dict[str, threading.Event] = {}
        self._in_flight_results: Dict[str, Any] = {}
        self._cache_file = cache_file

        self.stats = {
            "hits": 0,
            "misses": 0
        }
        self.extractions: Dict[str, Any] = {}
        self.page_extractions: Dict[str, Any] = {}
        self.summaries: Dict[str, Any] = {}
        self.questions: Dict[str, Any] = {}
        self.olive_seeds: Dict[str, Any] = {}
        self._last_save_ts: float = 0.0

        self._load()

    def _load(self):
        loaded = False
        paths = (self._cache_file,) if self._cache_file else (DURABLE_CACHE_FILE, FALLBACK_CACHE_FILE)
        for path in paths:
            if path and os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        self.extractions.update(data.get("extractions", {}))
                        self.page_extractions.update(data.get("page_extractions", {}))
                        self.summaries.update(data.get("summaries", {}))
                        self.questions.update(data.get("questions", {}))
                        self.olive_seeds.update(data.get("olive_seeds", {}))
                        saved_stats = data.get("stats", {})
                        if isinstance(saved_stats, dict):
                            self.stats["hits"] = int(saved_stats.get("hits", 0))
                            self.stats["misses"] = int(saved_stats.get("misses", 0))
                        loaded = True
                        break
                except Exception as e:
                    print("Notice loading durable cache:", e)

    def _save(self):
        payload = {
            "schema": CURRENT_CACHE_SCHEMA,
            "stats": dict(self.stats),
            "extractions": dict(self.extractions),
            "page_extractions": dict(self.page_extractions),
            "summaries": dict(self.summaries),
            "questions": dict(self.questions),
            "olive_seeds": dict(self.olive_seeds)
        }

        # 1. Primary durable file (compact JSON slashes write latency & disk I/O)
        target_primary = self._cache_file or DURABLE_CACHE_FILE
        try:
            with open(target_primary, "w", encoding="utf-8") as f:
                json.dump(payload, f, separators=(",", ":"), ensure_ascii=False)
        except OSError:
            # Read-only serverless filesystem
            pass
        except Exception as e:
            print("Notice saving durable cache file:", e)

        # 2. Fallback temporary file (only for production default cache)
        if not self._cache_file:
            try:
                with open(FALLBACK_CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump(payload, f, separators=(",", ":"), ensure_ascii=False)
            except Exception:
                pass
        self._last_save_ts = time.time()

    def flush(self):
        """Persist current cache state to disk once after batched updates."""
        with self._lock:
            self._save()

    def record_hit(self):
        with self._lock:
            self.stats["hits"] += 1
            if time.time() - getattr(self, "_last_save_ts", 0.0) >= 15.0:
                self._save()

    def record_miss(self):
        with self._lock:
            self.stats["misses"] += 1
            if time.time() - getattr(self, "_last_save_ts", 0.0) >= 15.0:
                self._save()

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            hits = self.stats["hits"]
            misses = self.stats["misses"]
            total = hits + misses
            ratio = (hits / total * 100.0) if total > 0 else 0.0
            return {
                "hits": hits,
                "misses": misses,
                "total_requests": total,
                "hit_ratio_percent": round(ratio, 1),
                "cached_extractions_count": len(self.extractions),
                "cached_summaries_count": len(self.summaries),
                "cached_questions_count": len(self.questions),
                "cached_olive_seeds_count": len(self.olive_seeds)
            }

    # ------------------------------------------------------------------------
    # EXTRACTIONS
    # ------------------------------------------------------------------------
    def make_extraction_key(self, file_id: str, mtime_or_hash: str) -> str:
        clean_mtime = str(mtime_or_hash or "recent")[:19]
        return f"ext_{file_id}_{clean_mtime}"

    def get_extraction(self, file_id: str, mtime_or_hash: str = "") -> Optional[Dict[str, Any]]:
        key = self.make_extraction_key(file_id, mtime_or_hash)
        with self._lock:
            entry = self.extractions.get(key)
            if entry and isinstance(entry, dict) and "manifest" in entry:
                self.stats["hits"] += 1
                return entry["manifest"]
            # Fallback: check any cached extraction for this file_id
            prefix = f"ext_{file_id}_"
            for k, val in self.extractions.items():
                if k.startswith(prefix) and isinstance(val, dict) and "manifest" in val:
                    self.stats["hits"] += 1
                    return val["manifest"]
        return None

    def save_extraction(self, file_id: str, mtime_or_hash: str, manifest: Dict[str, Any]):
        key = self.make_extraction_key(file_id, mtime_or_hash)
        with self._lock:
            self.extractions[key] = {
                "file_id": file_id,
                "mtime": str(mtime_or_hash)[:19],
                "manifest": manifest,
                "cached_at": time.time()
            }
            self._save()

    def make_page_key(self, content_hash: str, page_num: int, version: str = "v2_target") -> str:
        clean_hash = str(content_hash or "hash")[:16]
        return f"pg_{clean_hash}_{page_num}_{version}"

    def get_page_extraction(self, content_hash: str, page_num: int, version: str = "v2_target") -> Optional[Dict[str, Any]]:
        key = self.make_page_key(content_hash, page_num, version)
        with self._lock:
            entry = self.page_extractions.get(key)
            if entry and isinstance(entry, dict) and entry.get("status") == "resolved":
                self.stats["hits"] += 1
                return entry.get("data")
        return None

    def save_page_extraction(self, content_hash: str, page_num: int, data: Dict[str, Any], version: str = "v2_target", defer_save: bool = False):
        key = self.make_page_key(content_hash, page_num, version)
        with self._lock:
            self.page_extractions[key] = {
                "content_hash": str(content_hash)[:16],
                "page_num": int(page_num),
                "data": data,
                "status": data.get("status", "resolved"),
                "cached_at": time.time()
            }
            if not defer_save:
                self._save()

    # ------------------------------------------------------------------------
    # SUMMARIES
    # ------------------------------------------------------------------------
    def make_summary_key(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str = "en",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ) -> str:
        clean_mtime = str(mtime_or_hash or "recent")[:19]
        return f"sum_{file_id}_{clean_mtime}_{lang}_{prompt_version}_{model_id}"

    def get_summary(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str = "en",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ) -> Optional[Dict[str, Any]]:
        key = self.make_summary_key(file_id, mtime_or_hash, lang, prompt_version, model_id)
        with self._lock:
            entry = self.summaries.get(key)
            if entry and isinstance(entry, dict) and is_valid_substantive_summary(entry):
                self.stats["hits"] += 1
                return entry
            elif entry:
                self.summaries.pop(key, None)
                self._save()
        return None

    def has_saved_summary(self, file_id: str) -> bool:
        """Checks whether ANY valid substantive summary is saved for this lecture file."""
        with self._lock:
            for k, v in list(self.summaries.items()):
                if k.startswith(f"sum_{file_id}_") and isinstance(v, dict):
                    if is_valid_substantive_summary(v):
                        return True
                    else:
                        self.summaries.pop(k, None)
                        self._save()
        return False

    def get_any_saved_summary(self, file_id: str, lang: str = "en") -> Optional[Dict[str, Any]]:
        """Retrieves best available saved summary for this lecture (matching lang if possible)."""
        with self._lock:
            # First look for matching language
            for k, v in list(self.summaries.items()):
                if k.startswith(f"sum_{file_id}_") and f"_{lang}_" in k and isinstance(v, dict):
                    if is_valid_substantive_summary(v):
                        return v
                    else:
                        self.summaries.pop(k, None)
                        self._save()
            # Otherwise return any language saved summary
            for k, v in list(self.summaries.items()):
                if k.startswith(f"sum_{file_id}_") and isinstance(v, dict):
                    if is_valid_substantive_summary(v):
                        return v
                    else:
                        self.summaries.pop(k, None)
                        self._save()
        return None

    def save_summary(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str,
        structured_content: Dict[str, Any],
        overview: str,
        pdf_path: Optional[str] = None,
        orig_pdf_path: Optional[str] = None,
        title: str = "",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ):
        import pdf_generator as _pg
        curr_pdf_ver = getattr(_pg, "PDF_RENDERER_VERSION", "v2_unicode_glyph_safe")
        key = self.make_summary_key(file_id, mtime_or_hash, lang, prompt_version, model_id)
        with self._lock:
            self.summaries[key] = {
                "file_id": file_id,
                "title": title,
                "mtime": str(mtime_or_hash)[:19],
                "lang": lang,
                "prompt_version": prompt_version,
                "model_id": model_id,
                "structured_content": structured_content,
                "overview": overview,
                "pdf_path": pdf_path,
                "pdf_renderer_version": curr_pdf_ver,
                "orig_pdf_path": orig_pdf_path,
                "cached_at": time.time()
            }
            self._save()

    # ------------------------------------------------------------------------
    # QUESTIONS
    # ------------------------------------------------------------------------
    def make_questions_key(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str = "en",
        target_count: int = 30,
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ) -> str:
        clean_mtime = str(mtime_or_hash or "recent")[:19]
        return f"q_{file_id}_{clean_mtime}_{lang}_{target_count}_{prompt_version}_{model_id}"

    def get_questions(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str = "en",
        target_count: int = 30,
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ) -> Optional[Dict[str, Any]]:
        key = self.make_questions_key(file_id, mtime_or_hash, lang, target_count, prompt_version, model_id)
        with self._lock:
            entry = self.questions.get(key)
            if entry and isinstance(entry, dict) and "questions_data" in entry:
                if entry.get("lang") == "ar":
                    return None
                q_list = entry.get("questions_data", [])
                if isinstance(q_list, list) and len(q_list) > 0:
                    for q in q_list[:5]:
                        if isinstance(q, dict):
                            sample_txt = str(q.get("q", "")) + str(q.get("explanation", ""))
                            if sum(1 for c in sample_txt if '\u0600' <= c <= '\u06FF') > 15:
                                return None
                    self.stats["hits"] += 1
                    return entry
        return None

    def save_questions(
        self,
        file_id: str,
        mtime_or_hash: str,
        lang: str,
        target_count: int,
        questions_data: List[Dict[str, Any]],
        pdf_path: Optional[str] = None,
        title: str = "",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        model_id: str = DEFAULT_MODEL_ID
    ):
        key = self.make_questions_key(file_id, mtime_or_hash, lang, target_count, prompt_version, model_id)
        with self._lock:
            self.questions[key] = {
                "file_id": file_id,
                "title": title,
                "mtime": str(mtime_or_hash)[:19],
                "lang": lang,
                "target_count": target_count,
                "prompt_version": prompt_version,
                "model_id": model_id,
                "questions_data": questions_data,
                "count": len(questions_data),
                "pdf_path": pdf_path,
                "pdf_renderer_version": "v2_unicode_glyph_safe",
                "cached_at": time.time()
            }
            self._save()

    # ------------------------------------------------------------------------
    # OLIVE SEED (VISUAL INFOGRAPHIC OVERVIEW)
    # ------------------------------------------------------------------------
    def make_olive_seed_key(
        self,
        file_id: str,
        source_revision_hash: str,
        lang: str = "en",
        brief_version: str = "v5_dense_revision_sheet_brief",
        image_config_id: str = "hybrid_v1",
        template_version: str = "v5_dense_revision_sheet_template"
    ) -> str:
        clean_rev = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", str(source_revision_hash or "recent"))[:24]
        clean_cfg = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", str(image_config_id or "hybrid_v1"))[:32]
        return f"olive_{file_id}_{clean_rev}_{lang}_{brief_version}_{clean_cfg}_{template_version}"

    def get_olive_seed(
        self,
        file_id: str,
        source_revision_hash: str,
        lang: str = "en",
        brief_version: str = "v5_dense_revision_sheet_brief",
        image_config_id: str = "hybrid_v1",
        template_version: str = "v5_dense_revision_sheet_template"
    ) -> Optional[Dict[str, Any]]:
        if not brief_version.startswith("v5_") or not template_version.startswith("v5_"):
            return None
        key = self.make_olive_seed_key(
            file_id, source_revision_hash, lang, brief_version, image_config_id, template_version
        )
        with self._lock:
            entry = self.olive_seeds.get(key)
            if entry and isinstance(entry, dict) and entry.get("brief") and entry.get("image_path"):
                if str(entry.get("brief_version", "")).startswith("v5_") and str(entry.get("template_version", "")).startswith("v5_"):
                    if os.path.exists(str(entry.get("image_path"))) and os.path.getsize(str(entry.get("image_path"))) > 1000:
                        self.stats["hits"] += 1
                        return entry
        return None

    def get_any_olive_seed(self, file_id: str, lang: str = "en") -> Optional[Dict[str, Any]]:
        """Retrieves the latest valid v5 dense revision sheet cached Olive Seed entry for full-quality download without regeneration."""
        with self._lock:
            best_entry = None
            best_ts = -1.0
            for k, v in self.olive_seeds.items():
                if not k.startswith(f"olive_{file_id}_") or not isinstance(v, dict):
                    continue
                if v.get("lang") != lang:
                    continue
                if not str(v.get("brief_version", "")).startswith("v5_") or not str(v.get("template_version", "")).startswith("v5_"):
                    continue
                img_p = str(v.get("image_path") or "")
                if img_p and os.path.exists(img_p) and os.path.getsize(img_p) > 1000:
                    ts = float(v.get("cached_at") or 0.0)
                    if ts >= best_ts:
                        best_ts = ts
                        best_entry = v
            if best_entry:
                self.stats["hits"] += 1
                return best_entry
            # Fallback to any language if requested language isn't found (must still be v5 dense revision sheet)
            for k, v in self.olive_seeds.items():
                if not k.startswith(f"olive_{file_id}_") or not isinstance(v, dict):
                    continue
                if not str(v.get("brief_version", "")).startswith("v5_") or not str(v.get("template_version", "")).startswith("v5_"):
                    continue
                img_p = str(v.get("image_path") or "")
                if img_p and os.path.exists(img_p) and os.path.getsize(img_p) > 1000:
                    ts = float(v.get("cached_at") or 0.0)
                    if ts >= best_ts:
                        best_ts = ts
                        best_entry = v
            return best_entry

    def save_olive_seed(
        self,
        file_id: str,
        source_revision_hash: str,
        lang: str,
        brief: Dict[str, Any],
        image_path: str,
        title: str = "",
        subject_key: str = "",
        brief_version: str = "v5_dense_revision_sheet_brief",
        image_config_id: str = "hybrid_v1",
        template_version: str = "v5_dense_revision_sheet_template",
        validation_report: Optional[Dict[str, Any]] = None
    ):
        key = self.make_olive_seed_key(
            file_id, source_revision_hash, lang, brief_version, image_config_id, template_version
        )
        with self._lock:
            self.olive_seeds[key] = {
                "file_id": file_id,
                "source_revision_hash": str(source_revision_hash)[:24],
                "lang": lang,
                "title": title,
                "subject_key": subject_key,
                "brief_version": brief_version,
                "image_config_id": image_config_id,
                "template_version": template_version,
                "brief": brief,
                "image_path": image_path,
                "validation_report": validation_report or {},
                "cached_at": time.time()
            }
            self._save()

    # ------------------------------------------------------------------------
    # IN-FLIGHT DEDUPLICATION
    # ------------------------------------------------------------------------
    def acquire_in_flight(self, job_key: str) -> Tuple[bool, Optional[threading.Event]]:
        """
        Attempts to acquire execution rights for a specific job key.
        Returns:
            (is_primary_worker, completion_event)
            - If is_primary_worker is True: this worker must execute the job.
            - If False: another worker is currently executing it; wait on completion_event.
        """
        with self._in_flight_lock:
            if job_key in self._in_flight_jobs:
                return (False, self._in_flight_jobs[job_key])

            evt = threading.Event()
            self._in_flight_jobs[job_key] = evt
            return (True, evt)

    def release_in_flight(self, job_key: str, result: Any = None):
        """Signals completion of an in-flight job and releases waiting callers."""
        with self._in_flight_lock:
            evt = self._in_flight_jobs.pop(job_key, None)
            if result is not None:
                self._in_flight_results[job_key] = result
            if evt:
                evt.set()

    def get_in_flight_result(self, job_key: str) -> Any:
        with self._in_flight_lock:
            return self._in_flight_results.pop(job_key, None)


# Global singleton cache instance
_GLOBAL_CACHE: Optional[DurableCacheManager] = None

def get_durable_cache() -> DurableCacheManager:
    global _GLOBAL_CACHE
    if _GLOBAL_CACHE is None:
        _GLOBAL_CACHE = DurableCacheManager()
    return _GLOBAL_CACHE
