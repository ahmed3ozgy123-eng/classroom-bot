"""
user_allowance_manager.py
=========================
Per-user lecture summary generation allowance manager for Cairo University Pharmacy Bot.

Enforces:
1. Rolling 6-hour window: At most 2 new lecture-summary generation jobs per Telegram user across all subjects combined.
2. Identifies user by numeric Telegram user ID.
3. Atomic reservation before job enqueueing with idempotency keys to prevent race conditions and duplicate button taps.
4. Slot lifecycle:
   - Queued job reserves a slot.
   - Cancellation or rejection before AI work begins releases the reservation.
   - Once AI generation starts, slot is marked counted and remains counted even if later delivery fails.
   - Retries of the same job reuse the counted slot without extra consumption.
5. Cache-first guarantee: Cached summaries do not consume an allowance slot.
6. Persistent, thread-safe, and process-safe SQLite database with ACID transactions and WAL mode.
7. Bilingual messaging (English & Egyptian Arabic) with Africa/Cairo time formatting.
"""

import os
import sys
import re
import json
import time
import uuid
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple, Callable, Set

# Constants
MAX_SUMMARY_JOBS_PER_WINDOW = 2
WINDOW_SECONDS = 6 * 3600  # 6 hours in seconds (21,600s)
RESERVATION_TTL_SECONDS = 900  # 15 minutes TTL for unconfirmed reservations

# Separately configurable Olive Seed allowance
OLIVE_SEED_MAX_PER_WINDOW = int(os.environ.get("OLIVE_SEED_MAX_PER_WINDOW", "2"))
OLIVE_SEED_WINDOW_SECONDS = int(os.environ.get("OLIVE_SEED_WINDOW_SECONDS", str(6 * 3600)))

# Exclusive Premium Users with unlimited generative AI allowance
DEFAULT_PREMIUM_USER_IDS: Set[str] = {"8690074390", "8706208586", "7613911341"}

STATUS_RESERVED = "reserved"
STATUS_COUNTED = "counted"
STATUS_RELEASED = "released"

DEFAULT_DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_allowance.db")
FALLBACK_DB_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_user_allowance.db")

# Time provider for controllable test clock
_custom_time_provider: Optional[Callable[[], float]] = None


def get_premium_user_ids() -> Set[str]:
    """
    Returns the set of exclusive premium user IDs that have unlimited
    generative AI generations (summaries, questions, Olive Seed images).
    Sources:
    1. Built-in DEFAULT_PREMIUM_USER_IDS (includes 8690074390)
    2. CHAT_ID environment variable (bot owner)
    3. PREMIUM_USER_IDS environment variable (comma/space-separated)
    4. Persistent state file (state.json -> "premium_users")
    """
    premium: Set[str] = set(DEFAULT_PREMIUM_USER_IDS)

    # Owner from environment
    owner_id = str(os.environ.get("CHAT_ID", "")).strip()
    if owner_id:
        premium.add(owner_id)

    # Environment variable overrides
    env_prem = os.environ.get("PREMIUM_USER_IDS", "")
    if env_prem:
        for p in re.split(r"[,;\s]+", env_prem):
            p_clean = p.strip()
            if p_clean:
                premium.add(p_clean)

    # Persistent state file
    try:
        state_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
        if os.path.exists(state_path):
            with open(state_path, "r", encoding="utf-8") as f:
                sdata = json.load(f)
                if isinstance(sdata, dict):
                    for u in sdata.get("premium_users", []):
                        u_str = str(u).strip()
                        if u_str:
                            premium.add(u_str)
    except Exception:
        pass

    return premium


def is_premium_user(user_id: Any) -> bool:
    """Checks whether user_id belongs to exclusive premium users with unlimited AI generations."""
    if user_id is None:
        return False
    uid = str(user_id).strip()
    if not uid:
        return False
    return uid in get_premium_user_ids()


def add_premium_user(user_id: Any) -> bool:
    """Adds a user to persistent premium users list in state.json."""
    uid = str(user_id).strip()
    if not uid:
        return False
    try:
        state_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
        sdata = {}
        if os.path.exists(state_path):
            with open(state_path, "r", encoding="utf-8") as f:
                sdata = json.load(f)
        if not isinstance(sdata, dict):
            sdata = {}
        p_list = sdata.setdefault("premium_users", [])
        if uid not in p_list:
            p_list.append(uid)
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(sdata, f, indent=2)
        return True
    except Exception as e:
        print(f"Error adding premium user {uid}:", e)
        return False


def remove_premium_user(user_id: Any) -> bool:
    """Removes a user from persistent premium users list in state.json."""
    uid = str(user_id).strip()
    if not uid:
        return False
    try:
        state_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
        if os.path.exists(state_path):
            with open(state_path, "r", encoding="utf-8") as f:
                sdata = json.load(f)
            if isinstance(sdata, dict) and "premium_users" in sdata:
                p_list = sdata["premium_users"]
                if uid in p_list:
                    p_list.remove(uid)
                    with open(state_path, "w", encoding="utf-8") as f:
                        json.dump(sdata, f, indent=2)
                    return True
    except Exception:
        pass
    return False


def set_time_provider(provider: Optional[Callable[[], float]]) -> None:
    """Sets a custom time provider function for tests."""
    global _custom_time_provider
    _custom_time_provider = provider


def get_current_time() -> float:
    """Returns current UTC epoch timestamp using custom provider if configured."""
    if _custom_time_provider is not None:
        return float(_custom_time_provider())
    return time.time()


def get_cairo_tz():
    """Returns Africa/Cairo timezone with fallback to UTC+3."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Africa/Cairo")
    except Exception:
        return timezone(timedelta(hours=3))


class UserAllowanceManager:
    """
    Manages per-user summary allowances with atomic reservations,
    idempotency keys, and persistent SQLite storage.
    """

    def __init__(self, db_path: Optional[str] = None):
        self._lock = threading.RLock()
        env_path = os.environ.get("USER_ALLOWANCE_DB_PATH")
        if db_path:
            self.db_path = db_path
        elif env_path:
            self.db_path = env_path
        else:
            self.db_path = DEFAULT_DB_FILE

        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Connects to SQLite with WAL mode and appropriate timeout."""
        try:
            conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.row_factory = sqlite3.Row
            return conn
        except (sqlite3.OperationalError, OSError):
            # Fallback to /tmp if primary directory is read-only (e.g. serverless)
            self.db_path = FALLBACK_DB_FILE
            conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.row_factory = sqlite3.Row
            return conn

    def _init_db(self):
        """Initializes tables and indexes."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS allowance_records (
                            reservation_id TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            idempotency_key TEXT NOT NULL,
                            status TEXT NOT NULL,
                            reserved_at REAL NOT NULL,
                            counted_at REAL,
                            released_at REAL,
                            release_reason TEXT
                        );
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_allowance_user_status ON allowance_records(user_id, status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_allowance_user_idemp ON allowance_records(user_id, idempotency_key);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_allowance_counted_at ON allowance_records(counted_at);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_allowance_reserved_at ON allowance_records(reserved_at);")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS olive_seed_allowance_records (
                            reservation_id TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            idempotency_key TEXT NOT NULL,
                            status TEXT NOT NULL,
                            reserved_at REAL NOT NULL,
                            counted_at REAL,
                            released_at REAL,
                            release_reason TEXT
                        );
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_olive_user_status ON olive_seed_allowance_records(user_id, status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_olive_user_idemp ON olive_seed_allowance_records(user_id, idempotency_key);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_olive_counted_at ON olive_seed_allowance_records(counted_at);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_olive_reserved_at ON olive_seed_allowance_records(reserved_at);")
            finally:
                conn.close()

    def _clean_stale_reservations_locked(self, conn: sqlite3.Connection, now: float) -> None:
        """Marks expired unconfirmed reservations as released."""
        stale_threshold = now - RESERVATION_TTL_SECONDS
        conn.execute("""
            UPDATE allowance_records
            SET status = 'released', released_at = ?, release_reason = 'ttl_expired'
            WHERE status = 'reserved' AND reserved_at < ?;
        """, (now, stale_threshold))

    def get_allowance_status(self, user_id: Any, now: Optional[float] = None) -> Dict[str, Any]:
        """
        Calculates user's remaining allowance and next slot availability.
        Returns:
            {
                "user_id": str,
                "allowed": bool,
                "active_count": int,
                "remaining": int,
                "next_slot_available_at": Optional[float],
                "seconds_until_next_slot": Optional[float]
            }
        """
        if now is None:
            now = get_current_time()
        uid = str(user_id).strip()
        window_start = now - WINDOW_SECONDS

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    self._clean_stale_reservations_locked(conn, now)

                    cur = conn.execute("""
                        SELECT reservation_id, status, reserved_at, counted_at
                        FROM allowance_records
                        WHERE user_id = ? AND (
                            (status = 'counted' AND counted_at >= ?) OR
                            (status = 'reserved' AND reserved_at >= ?)
                        )
                        ORDER BY COALESCE(counted_at, reserved_at) ASC;
                    """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                    rows = cur.fetchall()

                active_count = len(rows)
                is_prem = is_premium_user(uid)
                allowed = is_prem or (active_count < MAX_SUMMARY_JOBS_PER_WINDOW)
                remaining = 999999 if is_prem else max(0, MAX_SUMMARY_JOBS_PER_WINDOW - active_count)

                next_slot_available_at = None
                seconds_until_next_slot = None

                if not allowed and rows:
                    # Oldest active item determines when the first slot frees up
                    oldest_row = rows[0]
                    if oldest_row["status"] == STATUS_COUNTED:
                        next_slot_available_at = oldest_row["counted_at"] + WINDOW_SECONDS
                    else:
                        # Reserved slot will expire or count
                        next_slot_available_at = oldest_row["reserved_at"] + RESERVATION_TTL_SECONDS

                    seconds_until_next_slot = max(0.0, next_slot_available_at - now)

                return {
                    "user_id": uid,
                    "allowed": allowed,
                    "active_count": active_count,
                    "remaining": remaining,
                    "is_premium": is_prem,
                    "max_per_window": "unlimited" if is_prem else MAX_SUMMARY_JOBS_PER_WINDOW,
                    "next_slot_available_at": next_slot_available_at,
                    "seconds_until_next_slot": seconds_until_next_slot
                }
            finally:
                conn.close()

    def reserve_slot(
        self,
        user_id: Any,
        idempotency_key: str,
        now: Optional[float] = None
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        """
        Atomically reserves a summary-generation slot for user.
        Uses BEGIN IMMEDIATE transaction to prevent race conditions.
        Returns:
            (allowed: bool, reservation_id: Optional[str], status_dict: Dict[str, Any])
        """
        if now is None:
            now = get_current_time()
        uid = str(user_id).strip()
        clean_key = str(idempotency_key).strip()
        window_start = now - WINDOW_SECONDS
        is_prem = is_premium_user(uid)

        with self._lock:
            conn = self._get_connection()
            try:
                # Use immediate transaction for atomic read-and-insert
                conn.execute("BEGIN IMMEDIATE;")
                self._clean_stale_reservations_locked(conn, now)

                # 1. Idempotency check: Does active reservation/counted job exist with same key?
                cur = conn.execute("""
                    SELECT reservation_id, status, reserved_at, counted_at
                    FROM allowance_records
                    WHERE user_id = ? AND idempotency_key = ? AND (
                        (status = 'counted' AND counted_at >= ?) OR
                        (status = 'reserved' AND reserved_at >= ?)
                    )
                    LIMIT 1;
                """, (uid, clean_key, window_start, now - RESERVATION_TTL_SECONDS))
                existing = cur.fetchone()

                if existing:
                    # Return existing reservation without consuming an extra slot
                    res_id = existing["reservation_id"]
                    # Calculate status
                    cur_all = conn.execute("""
                        SELECT COUNT(*) as cnt
                        FROM allowance_records
                        WHERE user_id = ? AND (
                            (status = 'counted' AND counted_at >= ?) OR
                            (status = 'reserved' AND reserved_at >= ?)
                        );
                    """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                    cnt = cur_all.fetchone()["cnt"]
                    conn.commit()
                    return True, res_id, {
                        "user_id": uid,
                        "allowed": True,
                        "active_count": cnt,
                        "remaining": 999999 if is_prem else max(0, MAX_SUMMARY_JOBS_PER_WINDOW - cnt),
                        "is_idempotent_reuse": True,
                        "is_premium": is_prem,
                        "max_per_window": "unlimited" if is_prem else MAX_SUMMARY_JOBS_PER_WINDOW
                    }

                # 2. Check current active count
                cur_all = conn.execute("""
                    SELECT reservation_id, status, reserved_at, counted_at
                    FROM allowance_records
                    WHERE user_id = ? AND (
                        (status = 'counted' AND counted_at >= ?) OR
                        (status = 'reserved' AND reserved_at >= ?)
                    )
                    ORDER BY COALESCE(counted_at, reserved_at) ASC;
                """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                rows = cur_all.fetchall()
                active_count = len(rows)

                # Exclusive premium users are never blocked by the window limit
                if not is_prem and active_count >= MAX_SUMMARY_JOBS_PER_WINDOW:
                    # BLOCKED: calculate next available slot
                    oldest_row = rows[0]
                    if oldest_row["status"] == STATUS_COUNTED:
                        next_slot = oldest_row["counted_at"] + WINDOW_SECONDS
                    else:
                        next_slot = oldest_row["reserved_at"] + RESERVATION_TTL_SECONDS

                    conn.commit()
                    return False, None, {
                        "user_id": uid,
                        "allowed": False,
                        "active_count": active_count,
                        "remaining": 0,
                        "is_premium": False,
                        "max_per_window": MAX_SUMMARY_JOBS_PER_WINDOW,
                        "next_slot_available_at": next_slot,
                        "seconds_until_next_slot": max(0.0, next_slot - now),
                        "reason": "LIMIT_EXCEEDED"
                    }

                # 3. Insert new reservation
                res_id = f"res_{uuid.uuid4().hex[:16]}"
                conn.execute("""
                    INSERT INTO allowance_records (
                        reservation_id, user_id, idempotency_key, status, reserved_at
                    ) VALUES (?, ?, ?, ?, ?);
                """, (res_id, uid, clean_key, STATUS_RESERVED, now))
                conn.commit()

                new_count = active_count + 1
                return True, res_id, {
                    "user_id": uid,
                    "allowed": True,
                    "active_count": new_count,
                    "remaining": 999999 if is_prem else max(0, MAX_SUMMARY_JOBS_PER_WINDOW - new_count),
                    "is_idempotent_reuse": False,
                    "is_premium": is_prem,
                    "max_per_window": "unlimited" if is_prem else MAX_SUMMARY_JOBS_PER_WINDOW
                }
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def mark_counted(self, reservation_id: str, now: Optional[float] = None) -> bool:
        """
        Marks reservation as counted (AI generation started).
        Slot remains counted for rolling 6-hour window even if later delivery fails.
        """
        if now is None:
            now = get_current_time()
        res_id = str(reservation_id).strip()

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("""
                        SELECT status FROM allowance_records WHERE reservation_id = ?;
                    """, (res_id,))
                    row = cur.fetchone()
                    if not row:
                        return False
                    if row["status"] == STATUS_COUNTED:
                        return True
                    if row["status"] != STATUS_RESERVED:
                        return False

                    conn.execute("""
                        UPDATE allowance_records
                        SET status = ?, counted_at = ?
                        WHERE reservation_id = ?;
                    """, (STATUS_COUNTED, now, res_id))
                    return True
            finally:
                conn.close()

    def release_slot(self, reservation_id: str, reason: str = "cancelled", now: Optional[float] = None) -> bool:
        """
        Releases reserved slot if cancelled or rejected BEFORE AI starts.
        Cannot release an already counted slot.
        """
        if now is None:
            now = get_current_time()
        res_id = str(reservation_id).strip()

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("""
                        SELECT status FROM allowance_records WHERE reservation_id = ?;
                    """, (res_id,))
                    row = cur.fetchone()
                    if not row:
                        return False
                    if row["status"] == STATUS_COUNTED:
                        # Cannot release already counted AI work
                        return False
                    if row["status"] == STATUS_RELEASED:
                        return True

                    conn.execute("""
                        UPDATE allowance_records
                        SET status = ?, released_at = ?, release_reason = ?
                        WHERE reservation_id = ?;
                    """, (STATUS_RELEASED, now, str(reason)[:80], res_id))
                    return True
            finally:
                conn.close()

    def is_reservation_valid_and_active(self, reservation_id: str, now: Optional[float] = None) -> bool:
        """Checks whether a reservation is active and unexpired."""
        if now is None:
            now = get_current_time()
        res_id = str(reservation_id).strip()

        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.execute("""
                    SELECT status, reserved_at
                    FROM allowance_records
                    WHERE reservation_id = ?;
                """, (res_id,))
                row = cur.fetchone()
                if not row:
                    return False
                if row["status"] == STATUS_COUNTED:
                    return True
                if row["status"] == STATUS_RESERVED:
                    return (now - row["reserved_at"]) <= RESERVATION_TTL_SECONDS
                return False
            finally:
                conn.close()

    def _clean_stale_olive_reservations_locked(self, conn: sqlite3.Connection, now: float) -> None:
        """Marks expired unconfirmed Olive Seed reservations as released."""
        stale_threshold = now - RESERVATION_TTL_SECONDS
        conn.execute("""
            UPDATE olive_seed_allowance_records
            SET status = 'released', released_at = ?, release_reason = 'ttl_expired'
            WHERE status = 'reserved' AND reserved_at < ?;
        """, (now, stale_threshold))

    def get_olive_allowance_status(self, user_id: Any, now: Optional[float] = None) -> Dict[str, Any]:
        """Calculates user's remaining Olive Seed allowance and next slot availability."""
        if now is None:
            now = get_current_time()
        uid = str(user_id).strip()
        max_jobs = max(1, int(os.environ.get("OLIVE_SEED_MAX_PER_WINDOW", str(OLIVE_SEED_MAX_PER_WINDOW))))
        win_sec = max(60, int(os.environ.get("OLIVE_SEED_WINDOW_SECONDS", str(OLIVE_SEED_WINDOW_SECONDS))))
        window_start = now - win_sec
        is_prem = is_premium_user(uid)

        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    self._clean_stale_olive_reservations_locked(conn, now)
                    cur = conn.execute("""
                        SELECT reservation_id, status, reserved_at, counted_at
                        FROM olive_seed_allowance_records
                        WHERE user_id = ? AND (
                            (status = 'counted' AND counted_at >= ?) OR
                            (status = 'reserved' AND reserved_at >= ?)
                        )
                        ORDER BY COALESCE(counted_at, reserved_at) ASC;
                    """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                    rows = cur.fetchall()

                active_count = len(rows)
                allowed = is_prem or (active_count < max_jobs)
                remaining = 999999 if is_prem else max(0, max_jobs - active_count)

                next_slot_available_at = None
                seconds_until_next_slot = None

                if not allowed and rows:
                    oldest_row = rows[0]
                    if oldest_row["status"] == STATUS_COUNTED:
                        next_slot_available_at = oldest_row["counted_at"] + win_sec
                    else:
                        next_slot_available_at = oldest_row["reserved_at"] + RESERVATION_TTL_SECONDS
                    seconds_until_next_slot = max(0.0, next_slot_available_at - now)

                return {
                    "user_id": uid,
                    "allowed": allowed,
                    "active_count": active_count,
                    "remaining": remaining,
                    "is_premium": is_prem,
                    "max_per_window": "unlimited" if is_prem else max_jobs,
                    "window_seconds": win_sec,
                    "next_slot_available_at": next_slot_available_at,
                    "seconds_until_next_slot": seconds_until_next_slot
                }
            finally:
                conn.close()

    def reserve_olive_slot(
        self,
        user_id: Any,
        idempotency_key: str,
        now: Optional[float] = None
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        """Atomically reserves an Olive Seed generation slot for user."""
        if now is None:
            now = get_current_time()
        uid = str(user_id).strip()
        clean_key = str(idempotency_key).strip()
        max_jobs = max(1, int(os.environ.get("OLIVE_SEED_MAX_PER_WINDOW", str(OLIVE_SEED_MAX_PER_WINDOW))))
        win_sec = max(60, int(os.environ.get("OLIVE_SEED_WINDOW_SECONDS", str(OLIVE_SEED_WINDOW_SECONDS))))
        window_start = now - win_sec
        is_prem = is_premium_user(uid)

        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                self._clean_stale_olive_reservations_locked(conn, now)

                cur = conn.execute("""
                    SELECT reservation_id, status, reserved_at, counted_at
                    FROM olive_seed_allowance_records
                    WHERE user_id = ? AND idempotency_key = ? AND (
                        (status = 'counted' AND counted_at >= ?) OR
                        (status = 'reserved' AND reserved_at >= ?)
                    )
                    LIMIT 1;
                """, (uid, clean_key, window_start, now - RESERVATION_TTL_SECONDS))
                existing = cur.fetchone()

                if existing:
                    res_id = existing["reservation_id"]
                    cur_all = conn.execute("""
                        SELECT COUNT(*) as cnt
                        FROM olive_seed_allowance_records
                        WHERE user_id = ? AND (
                            (status = 'counted' AND counted_at >= ?) OR
                            (status = 'reserved' AND reserved_at >= ?)
                        );
                    """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                    cnt = cur_all.fetchone()["cnt"]
                    conn.commit()
                    return True, res_id, {
                        "user_id": uid,
                        "allowed": True,
                        "active_count": cnt,
                        "remaining": 999999 if is_prem else max(0, max_jobs - cnt),
                        "max_per_window": "unlimited" if is_prem else max_jobs,
                        "is_idempotent_reuse": True,
                        "is_premium": is_prem
                    }

                cur_all = conn.execute("""
                    SELECT reservation_id, status, reserved_at, counted_at
                    FROM olive_seed_allowance_records
                    WHERE user_id = ? AND (
                        (status = 'counted' AND counted_at >= ?) OR
                        (status = 'reserved' AND reserved_at >= ?)
                    )
                    ORDER BY COALESCE(counted_at, reserved_at) ASC;
                """, (uid, window_start, now - RESERVATION_TTL_SECONDS))
                rows = cur_all.fetchall()
                active_count = len(rows)

                # Exclusive premium users are never blocked by the window limit
                if not is_prem and active_count >= max_jobs:
                    oldest_row = rows[0]
                    if oldest_row["status"] == STATUS_COUNTED:
                        next_slot = oldest_row["counted_at"] + win_sec
                    else:
                        next_slot = oldest_row["reserved_at"] + RESERVATION_TTL_SECONDS
                    conn.commit()
                    return False, None, {
                        "user_id": uid,
                        "allowed": False,
                        "active_count": active_count,
                        "remaining": 0,
                        "is_premium": False,
                        "max_per_window": max_jobs,
                        "next_slot_available_at": next_slot,
                        "seconds_until_next_slot": max(0.0, next_slot - now),
                        "reason": "LIMIT_EXCEEDED"
                    }

                res_id = f"olive_res_{uuid.uuid4().hex[:16]}"
                conn.execute("""
                    INSERT INTO olive_seed_allowance_records (
                        reservation_id, user_id, idempotency_key, status, reserved_at
                    ) VALUES (?, ?, ?, ?, ?);
                """, (res_id, uid, clean_key, STATUS_RESERVED, now))
                conn.commit()

                new_count = active_count + 1
                return True, res_id, {
                    "user_id": uid,
                    "allowed": True,
                    "active_count": new_count,
                    "remaining": 999999 if is_prem else max(0, max_jobs - new_count),
                    "max_per_window": "unlimited" if is_prem else max_jobs,
                    "is_idempotent_reuse": False,
                    "is_premium": is_prem
                }
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def mark_olive_counted(self, reservation_id: str, now: Optional[float] = None) -> bool:
        """Marks Olive Seed reservation as counted."""
        if now is None:
            now = get_current_time()
        res_id = str(reservation_id).strip()
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("SELECT status FROM olive_seed_allowance_records WHERE reservation_id = ?;", (res_id,))
                    row = cur.fetchone()
                    if not row:
                        return False
                    if row["status"] == STATUS_COUNTED:
                        return True
                    if row["status"] != STATUS_RESERVED:
                        return False
                    conn.execute("""
                        UPDATE olive_seed_allowance_records
                        SET status = ?, counted_at = ?
                        WHERE reservation_id = ?;
                    """, (STATUS_COUNTED, now, res_id))
                    return True
            finally:
                conn.close()

    def release_olive_slot(self, reservation_id: str, reason: str = "cancelled", now: Optional[float] = None) -> bool:
        """Releases reserved Olive Seed slot if cancelled or failed before delivery."""
        if now is None:
            now = get_current_time()
        res_id = str(reservation_id).strip()
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    cur = conn.execute("SELECT status FROM olive_seed_allowance_records WHERE reservation_id = ?;", (res_id,))
                    row = cur.fetchone()
                    if not row:
                        return False
                    if row["status"] == STATUS_COUNTED:
                        return False
                    if row["status"] == STATUS_RELEASED:
                        return True
                    conn.execute("""
                        UPDATE olive_seed_allowance_records
                        SET status = ?, released_at = ?, release_reason = ?
                        WHERE reservation_id = ?;
                    """, (STATUS_RELEASED, now, str(reason)[:80], res_id))
                    return True
            finally:
                conn.close()

    def reset_for_test(self):
        """Clears all records for clean unit test runs."""
        with self._lock:
            conn = self._get_connection()
            try:
                with conn:
                    conn.execute("DELETE FROM allowance_records;")
                    conn.execute("DELETE FROM olive_seed_allowance_records;")
            finally:
                conn.close()


# ---------------------------------------------------------------------------
# Message & Formatting Helpers
# ---------------------------------------------------------------------------

def format_duration(seconds: float, lang: str = "en") -> str:
    """Formats seconds into human-readable duration."""
    sec = max(0, int(seconds))
    h = sec // 3600
    m = int(round((sec % 3600) / 60))
    if m == 60:
        h += 1
        m = 0

    if lang == "ar":
        # Egyptian Arabic duration formatting
        def ar_h(val):
            if val == 1:
                return "ساعة"
            if val == 2:
                return "ساعتين"
            if 3 <= val <= 10:
                return f"{val} ساعات"
            return f"{val} ساعة"

        def ar_m(val):
            if val == 1:
                return "دقيقة"
            if val == 2:
                return "دقيقتين"
            if 3 <= val <= 10:
                return f"{val} دقائق"
            return f"{val} دقيقة"

        if h > 0 and m > 0:
            return f"{ar_h(h)} و {ar_m(m)}"
        elif h > 0:
            return ar_h(h)
        elif m > 1:
            return ar_m(m)
        else:
            return "دقيقة واحدة"

    # English duration formatting
    if h > 0 and m > 0:
        h_str = f"{h} hour" if h == 1 else f"{h} hours"
        m_str = f"{m} minute" if m == 1 else f"{m} minutes"
        return f"{h_str} and {m_str}"
    elif h > 0:
        return f"{h} hour" if h == 1 else f"{h} hours"
    elif m > 1:
        return f"{m} minutes"
    else:
        return "1 minute"


def format_cairo_clock(timestamp: float, lang: str = "en") -> str:
    """Formats epoch timestamp into Africa/Cairo readable clock time."""
    tz = get_cairo_tz()
    dt = datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(tz)
    raw = dt.strftime("%I:%M %p").lstrip("0")
    if lang == "ar":
        return raw.replace("AM", "صباحًا").replace("PM", "مساءً")
    return raw


def format_allowance_notice(remaining: int, lang: str = "en", is_premium: bool = False) -> str:
    """
    Renders notice shown before starting an allowed job:
    For Premium Users:
    English:
    “⏳ Preparing your summary…
    👑 Exclusive Premium Member: Unlimited AI generations”
    Egyptian Arabic:
    “⏳ بجهزلك الملخص…
    👑 عضوية بريميوم مميزة: استخدام غير محدود للذكاء الاصطناعي”

    For Standard Users:
    English:
    “⏳ Preparing your summary…
    You have {rem} of 2 generations left in the current six-hour window.”
    Egyptian Arabic:
    “⏳ بجهزلك الملخص…
    فاضلك محاولة واحدة من أصل اتنين في آخر ٦ ساعات.”
    """
    if is_premium or (isinstance(remaining, (int, float)) and remaining >= 999):
        if lang == "ar":
            return (
                "⏳ <b>بجهزلك الملخص…</b>\n"
                "👑 <i>عضوية بريميوم مميزة: استخدام غير محدود للذكاء الاصطناعي</i>"
            )
        return (
            "⏳ <b>Preparing your summary…</b>\n"
            "👑 <i>Exclusive Premium Member: Unlimited AI generations</i>"
        )

    if lang == "ar":
        if remaining == 1:
            rem_str = "فاضلك محاولة واحدة من أصل اتنين في آخر ٦ ساعات."
        elif remaining == 2:
            rem_str = "فاضلك محاولتين من أصل اتنين في آخر ٦ ساعات."
        else:
            rem_str = "فاضلك ٠ محاولات من أصل اتنين في آخر ٦ ساعات."

        return (
            "⏳ <b>بجهزلك الملخص…</b>\n"
            f"{rem_str}"
        )

    rem_num = max(0, int(remaining))
    return (
        "⏳ <b>Preparing your summary…</b>\n"
        f"You have {rem_num} of 2 generations left in the current six-hour window."
    )


def format_blocked_message(next_slot_available_at: float, now: Optional[float] = None, lang: str = "en") -> str:
    """
    Renders blocked limit message:
    English:
    “⏳ You’ve used your 2 summary generations within the last 6 hours.
    Your next slot opens in [duration], at [Cairo time].
    You can still open saved summaries or download the original lecture.”
    Egyptian Arabic:
    “⏳ استخدمت محاولتين التلخيص المتاحتين خلال آخر ٦ ساعات.
    هتقدر تعمل ملخص جديد كمان [المدة]، الساعة [توقيت القاهرة].
    تقدر لسه تفتح الملخصات المحفوظة أو تنزّل المحاضرة الأصلية.”
    """
    if now is None:
        now = get_current_time()

    delta = max(0.0, next_slot_available_at - now)
    duration_str = format_duration(delta, lang=lang)
    clock_str = format_cairo_clock(next_slot_available_at, lang=lang)

    if lang == "ar":
        return (
            "⏳ <b>استخدمت محاولتين التلخيص المتاحتين خلال آخر ٦ ساعات.</b>\n\n"
            f"هتقدر تعمل ملخص جديد كمان {duration_str}، الساعة {clock_str}.\n"
            "تقدر لسه تفتح الملخصات المحفوظة أو تنزّل المحاضرة الأصلية."
        )

    return (
        "⏳ <b>You’ve used your 2 summary generations within the last 6 hours.</b>\n\n"
        f"Your next slot opens in {duration_str}, at {clock_str}.\n"
        "You can still open saved summaries or download the original lecture."
    )


def format_blocked_markup(subj_key: str, file_id: str, ts_hex: str, has_saved: bool = False, lang: str = "en") -> Dict[str, Any]:
    """
    Builds keyboard buttons when blocked:
    [ 📄 Saved summaries ] (only if saved exists)
    [ 📎 Original lecture ]
    [ 🏠 Main menu ]
    """
    buttons = []
    if has_saved:
        btn_saved_txt = "📄 الملخصات المحفوظة" if lang == "ar" else "📄 Saved summaries"
        buttons.append([{"text": btn_saved_txt, "callback_data": f"sum_saved:{subj_key.lower()}:{file_id}"}])

    btn_orig_txt = "📎 المحاضرة الأصلية" if lang == "ar" else "📎 Original lecture"
    buttons.append([{"text": btn_orig_txt, "callback_data": f"orig:{subj_key.lower()}:{file_id}:{ts_hex}"}])

    btn_menu_txt = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main menu"
    buttons.append([{"text": btn_menu_txt, "callback_data": "nav:main"}])

    return {"inline_keyboard": buttons}


def format_olive_allowance_notice(remaining: int, max_per_window: int = OLIVE_SEED_MAX_PER_WINDOW, lang: str = "en", is_premium: bool = False) -> str:
    """Renders notice shown before starting an allowed Olive Seed generation job."""
    if is_premium or (isinstance(remaining, (int, float)) and remaining >= 999):
        if lang == "ar":
            return (
                "🫒 <b>بنجهزلك صورة بذرة الزتونة…</b>\n"
                "👑 <i>عضوية بريميوم مميزة: استخدام غير محدود لبذرة الزتونة</i>"
            )
        return (
            "🫒 <b>Creating your Olive Seed visual overview…</b>\n"
            "👑 <i>Exclusive Premium Member: Unlimited Olive Seed generations</i>"
        )

    rem_num = max(0, int(remaining))
    if lang == "ar":
        if rem_num == 1:
            rem_str = f"فاضلك محاولة واحدة من أصل {max_per_window} لـ بذرة الزتونة في آخر ٦ ساعات."
        elif rem_num == 2:
            rem_str = f"فاضلك محاولتين من أصل {max_per_window} لـ بذرة الزتونة في آخر ٦ ساعات."
        else:
            rem_str = f"فاضلك {rem_num} محاولات من أصل {max_per_window} لـ بذرة الزتونة في آخر ٦ ساعات."
        return (
            "🫒 <b>بنجهزلك صورة بذرة الزتونة…</b>\n"
            f"{rem_str}"
        )

    return (
        "🫒 <b>Creating your Olive Seed visual overview…</b>\n"
        f"You have {rem_num} of {max_per_window} Olive Seed image generations left in the current six-hour window."
    )


def format_olive_blocked_message(next_slot_available_at: float, now: Optional[float] = None, lang: str = "en") -> str:
    """Renders blocked limit message for Olive Seed without affecting regular lecture summaries."""
    if now is None:
        now = get_current_time()

    delta = max(0.0, next_slot_available_at - now)
    duration_str = format_duration(delta, lang=lang)
    clock_str = format_cairo_clock(next_slot_available_at, lang=lang)
    max_jobs = max(1, int(os.environ.get("OLIVE_SEED_MAX_PER_WINDOW", str(OLIVE_SEED_MAX_PER_WINDOW))))

    if lang == "ar":
        return (
            f"⏳ <b>استخدمت الـ {max_jobs} صور المتاحة في «بذرة الزتونة» خلال آخر ٦ ساعات.</b>\n\n"
            f"هتقدر تعمل صورة جديدة كمان {duration_str}، الساعة {clock_str}.\n"
            "تقدر لسه تفتح ملخصات المحاضرات أو تنزّل المحاضرة الأصلية."
        )

    return (
        f"⏳ <b>You’ve used your {max_jobs} Olive Seed image generations within the last 6 hours.</b>\n\n"
        f"Your next Olive Seed slot opens in {duration_str}, at {clock_str}.\n"
        "You can still use Lecture summaries or download the original lecture."
    )


def format_olive_blocked_markup(subj_key: str, file_id: str, ts_hex: str, has_saved: bool = False, lang: str = "en") -> Dict[str, Any]:
    """Builds keyboard buttons when Olive Seed allowance is reached."""
    buttons = []
    if has_saved:
        btn_saved_txt = "📄 ملخص محفوظ" if lang == "ar" else "📄 Saved summary"
        buttons.append([{"text": btn_saved_txt, "callback_data": f"sum_saved:{subj_key.lower()}:{file_id}"}])

    btn_sum_txt = "📄 ملخصات المحاضرات" if lang == "ar" else "📄 Lecture summaries"
    buttons.append([{"text": btn_sum_txt, "callback_data": f"lec:{subj_key.lower()}:{file_id}:{ts_hex}"}])

    btn_orig_txt = "📎 المحاضرة الأصلية" if lang == "ar" else "📎 Original lecture"
    buttons.append([{"text": btn_orig_txt, "callback_data": f"orig:{subj_key.lower()}:{file_id}:{ts_hex}"}])

    btn_menu_txt = "🏠 القائمة الرئيسية" if lang == "ar" else "🏠 Main menu"
    buttons.append([{"text": btn_menu_txt, "callback_data": "nav:main"}])

    return {"inline_keyboard": buttons}


# Global singleton instance
_GLOBAL_ALLOWANCE_MANAGER: Optional[UserAllowanceManager] = None


def get_user_allowance_manager() -> UserAllowanceManager:
    global _GLOBAL_ALLOWANCE_MANAGER
    if _GLOBAL_ALLOWANCE_MANAGER is None:
        _GLOBAL_ALLOWANCE_MANAGER = UserAllowanceManager()
    return _GLOBAL_ALLOWANCE_MANAGER
