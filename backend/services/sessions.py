"""Track logout-all timestamps. Access tokens issued at or before that time are rejected.

Supabase refresh tokens are revoked through the Auth admin API. An access token
that was already issued can still verify locally until its exp claim, unless this
revocation stamp is checked. Across multiple API instances the stamp is stored
in auth_session_revocations. Until that table exists, only the instance that
handled logout-all has the stamp.
"""
from __future__ import annotations

import os
import threading
import time

from fastapi import HTTPException

_LOCK = threading.Lock()
_REVOKED_AT: dict[str, int] = {}
_UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


def reset_for_tests() -> None:
    with _LOCK:
        _REVOKED_AT.clear()


def revoke(user_id: str) -> int:
    stamp = int(time.time())
    with _LOCK:
        _REVOKED_AT[user_id] = stamp
    _write_remote(user_id, stamp)
    return stamp


def enforce(user_id: str, issued_at: int | None) -> None:
    stamp = _revoked_at(user_id)
    if stamp is None:
        return
    if issued_at is None or issued_at <= stamp:
        raise HTTPException(
            status_code=401,
            detail="This session has ended. Sign in again.",
            headers=_UNAUTHORIZED,
        )


def _revoked_at(user_id: str) -> int | None:
    with _LOCK:
        local = _REVOKED_AT.get(user_id)
    remote = _read_remote(user_id)
    if local is None:
        return remote
    if remote is None:
        return local
    return max(local, remote)


def _production() -> bool:
    return (os.environ.get("ENV") or "").strip().lower() == "production"


def _read_remote(user_id: str) -> int | None:
    if not _production():
        return None
    try:
        from main import get_supabase

        result = (
            get_supabase()
            .table("auth_session_revocations")
            .select("revoked_at")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        rows = result.data
        if not isinstance(rows, list) or not rows:
            return None
        raw = rows[0].get("revoked_at")
        return int(raw) if raw is not None else None
    except Exception:
        return None


def _write_remote(user_id: str, stamp: int) -> None:
    if not _production():
        return
    try:
        from main import get_supabase

        get_supabase().table("auth_session_revocations").upsert(
            {"user_id": user_id, "revoked_at": stamp},
            on_conflict="user_id",
        ).execute()
    except Exception:
        return
