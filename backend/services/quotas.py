"""Shared daily limits for paid extraction and chat.

Production reserves the user bucket and the application bucket in one Postgres
transaction (supabase/security_controls.sql), so two API instances cannot pass
the limit. Development uses one in-process store. If the shared store cannot
reserve a unit, paid work stops instead of running unlimited.
"""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime, timezone

IMPORT_BUCKET = "import"
AI_BUCKET = "ai"
GLOBAL_BUCKET = "global"
GLOBAL_USER = "00000000-0000-0000-0000-000000000000"
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class QuotaExceeded(Exception):
    def __init__(self, bucket: str):
        self.bucket = bucket
        super().__init__("You have reached today's limit for this action. Try again tomorrow.")


class FeaturesDisabled(Exception):
    pass


class QuotaStoreUnavailable(Exception):
    pass


class SharedUsageStore:
    """Process-local stand-in for the Postgres reservation transaction."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, str, str], int] = {}

    def reset(self) -> None:
        with self._lock:
            self._rows.clear()

    def used(self, user_id: str, bucket: str, window: str | None = None) -> int:
        key = (user_id, bucket, window or _window())
        with self._lock:
            return self._rows.get(key, 0)

    def reserve(self, user_id: str, bucket: str, limit: int, global_limit: int, window: str | None = None) -> int:
        day = window or _window()
        user_key = (user_id, bucket, day)
        global_key = (GLOBAL_USER, GLOBAL_BUCKET, day)
        with self._lock:
            user_used = self._rows.get(user_key, 0)
            global_used = self._rows.get(global_key, 0)
            if user_used + 1 > limit:
                return -1
            if global_used + 1 > global_limit:
                return -2
            self._rows[user_key] = user_used + 1
            self._rows[global_key] = global_used + 1
            return self._rows[user_key]


_MEMORY = SharedUsageStore()


def reset_for_tests() -> None:
    _MEMORY.reset()


def _limit(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(1, min(value, 100_000))


def limits_for(bucket: str) -> int:
    if bucket == IMPORT_BUCKET:
        return _limit("QUOTA_IMPORTS_PER_DAY", 20)
    if bucket == AI_BUCKET:
        return _limit("QUOTA_AI_PER_DAY", 40)
    return _limit("QUOTA_GLOBAL_PER_DAY", 500)


def _window() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _use_shared_store() -> bool:
    choice = (os.environ.get("QUOTA_STORE") or "").strip().lower()
    if choice == "memory":
        return False
    if choice == "supabase":
        return True
    return (os.environ.get("ENV") or "").strip().lower() == "production"


def _apply_result(value, bucket: str) -> None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, str) and value.lstrip("-").isdigit():
        value = int(value)
    if value == -1:
        raise QuotaExceeded(bucket)
    if value == -2:
        raise QuotaExceeded(GLOBAL_BUCKET)
    if not isinstance(value, int) or value < 1:
        raise QuotaStoreUnavailable()


def _reserve_supabase(user_id: str, bucket: str) -> None:
    if not _UUID.fullmatch(user_id):
        raise QuotaStoreUnavailable()
    from main import get_supabase

    try:
        result = get_supabase().rpc(
            "reserve_api_usage",
            {
                "p_user_id": user_id,
                "p_bucket": bucket,
                "p_window": _window(),
                "p_limit": limits_for(bucket),
                "p_global_limit": limits_for(GLOBAL_BUCKET),
            },
        ).execute()
    except Exception as exc:
        raise QuotaStoreUnavailable() from exc
    _apply_result(getattr(result, "data", None), bucket)


def reserve(user_id: str, bucket: str) -> None:
    """Count one paid action for this user and for the whole application."""
    if (os.environ.get("EXPENSIVE_FEATURES_ENABLED") or "1").strip().lower() in {"0", "false", "off"}:
        raise FeaturesDisabled()
    actor = (user_id or "").strip() or "anonymous"
    if _use_shared_store():
        _reserve_supabase(actor, bucket)
        return
    _apply_result(_MEMORY.reserve(actor, bucket, limits_for(bucket), limits_for(GLOBAL_BUCKET)), bucket)


def reserve_in_store(store: SharedUsageStore, user_id: str, bucket: str, limit: int, global_limit: int) -> None:
    """Test helper: two callers that share `store` share one counter."""
    _apply_result(store.reserve(user_id, bucket, limit, global_limit), bucket)
