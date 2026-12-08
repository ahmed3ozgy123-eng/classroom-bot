"""
job_queue.py
=============
Reliable, bounded job queue with:
1. Bounded concurrency (max 2 concurrent AI generation jobs).
2. Per-user request limit (max 1 active generation job per user).
3. Duplicate job prevention for repeated button taps.
4. Documented retry policy (transient: 2 retries; quota/billing: 0 retries).
5. Safe state recovery after worker restarts.
"""

import os
import json
import time
import threading
from enum import Enum
from typing import Optional, Dict, Any, Tuple, Set

MAX_CONCURRENT_JOBS = 2
MAX_TRANSIENT_RETRIES = 2
STATE_FILE = "state.json"


class JobStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"


class JobQueueController:
    """Manages execution concurrency, per-user limits, and deduplication."""

    def __init__(self, state_file: str = STATE_FILE):
        self.state_file = state_file
        self._semaphore = threading.BoundedSemaphore(value=MAX_CONCURRENT_JOBS)
        self._lock = threading.Lock()

        # {user_id: job_id}
        self._active_user_jobs: Dict[str, str] = {}
        # {job_id: {job_meta}}
        self._active_jobs: Dict[str, Dict[str, Any]] = {}
        # {job_key: job_id}
        self._dedup_keys: Dict[str, str] = {}

        self._recover_stale_jobs_on_startup()

    def _recover_stale_jobs_on_startup(self):
        """
        Cleans up orphaned 'running' jobs left behind if a previous worker
        crashed or restarted, ensuring users are never permanently blocked.
        """
        if not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            jobs = data.get("jobs", {})
            modified = False
            for jid, jinfo in list(jobs.items()):
                if isinstance(jinfo, dict) and jinfo.get("status") == JobStatus.RUNNING.value:
                    jinfo["status"] = JobStatus.FAILED.value
                    jinfo["error"] = "Worker restarted while job was in progress."
                    modified = True
            if modified:
                with open(self.state_file, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
        except Exception as e:
            print("Notice recovering stale jobs on startup:", e)

    def _persist_job(self, job_id: str, job_info: Dict[str, Any]):
        try:
            curr = {}
            if os.path.exists(self.state_file):
                try:
                    with open(self.state_file, "r", encoding="utf-8") as f:
                        curr = json.load(f)
                except Exception:
                    curr = {}
            if not isinstance(curr, dict):
                curr = {}
            jobs = curr.setdefault("jobs", {})
            jobs[job_id] = {
                "user_id": job_info.get("user_id"),
                "file_id": job_info.get("file_id"),
                "subject_key": job_info.get("subject_key"),
                "job_type": job_info.get("job_type"),
                "status": job_info.get("status"),
                "started_at": job_info.get("started_at"),
                "error": job_info.get("error")
            }
            # Keep only the last 30 jobs
            if len(jobs) > 30:
                oldest_keys = list(jobs.keys())[:-30]
                for ok in oldest_keys:
                    del jobs[ok]

            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(curr, f, indent=2)
        except OSError:
            pass
        except Exception as e:
            print("Notice persisting job state:", e)

    def try_acquire_slot(
        self,
        user_id: str,
        file_id: str,
        job_type: str = "summary",
        lang: str = "en"
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Attempts to acquire execution permission for a user request.
        Returns: (accepted, reason_or_code, job_id)
        - accepted=True: User may proceed to run job.
        - accepted=False, reason="USER_BUSY": User already has an active generation job.
        - accepted=False, reason="DUPLICATE_ACTIVE": This exact job is already running.
        """
        s_user = str(user_id).strip()
        job_key = f"{s_user}:{file_id}:{job_type}:{lang}"

        with self._lock:
            # Check duplicate button tap
            if job_key in self._dedup_keys:
                return (False, "DUPLICATE_ACTIVE", self._dedup_keys[job_key])

            # Check per-user single active job limit
            if s_user in self._active_user_jobs:
                return (False, "USER_BUSY", self._active_user_jobs[s_user])

            job_id = f"job_{int(time.time()*1000)}_{s_user[:6]}"
            job_info = {
                "job_id": job_id,
                "user_id": s_user,
                "file_id": file_id,
                "job_type": job_type,
                "lang": lang,
                "status": JobStatus.RUNNING.value,
                "started_at": time.time(),
                "job_key": job_key
            }

            self._active_user_jobs[s_user] = job_id
            self._active_jobs[job_id] = job_info
            self._dedup_keys[job_key] = job_id
            self._persist_job(job_id, job_info)

            return (True, "OK", job_id)

    def acquire_concurrency_token(self, timeout: float = 40.0) -> bool:
        """Acquires a concurrency slot from the global bounded pool."""
        return self._semaphore.acquire(timeout=timeout)

    def release_concurrency_token(self):
        """Releases concurrency slot back to pool."""
        try:
            self._semaphore.release()
        except ValueError:
            pass

    def finish_job(self, job_id: str, success: bool = True, error_msg: Optional[str] = None):
        """Marks a job as finished and frees up user and deduplication slots."""
        with self._lock:
            job_info = self._active_jobs.pop(job_id, None)
            if not job_info:
                return

            s_user = job_info.get("user_id")
            if s_user and self._active_user_jobs.get(s_user) == job_id:
                del self._active_user_jobs[s_user]

            job_key = job_info.get("job_key")
            if job_key and self._dedup_keys.get(job_key) == job_id:
                del self._dedup_keys[job_key]

            job_info["status"] = JobStatus.COMPLETED.value if success else JobStatus.FAILED.value
            if error_msg:
                job_info["error"] = str(error_msg)[:120]

            self._persist_job(job_id, job_info)

    def get_queue_stats(self) -> Dict[str, Any]:
        """Returns non-sensitive queue metrics for owner status."""
        with self._lock:
            return {
                "active_jobs_count": len(self._active_jobs),
                "active_users_count": len(self._active_user_jobs),
                "max_concurrency": MAX_CONCURRENT_JOBS,
                "max_retries": MAX_TRANSIENT_RETRIES
            }


# Global singleton queue instance
_GLOBAL_QUEUE: Optional[JobQueueController] = None

def get_job_queue() -> JobQueueController:
    global _GLOBAL_QUEUE
    if _GLOBAL_QUEUE is None:
        _GLOBAL_QUEUE = JobQueueController()
    return _GLOBAL_QUEUE
