"""Keep yt-dlp from dialing internal networks or arbitrary hosts.

The guard is thread-local. Other threads keep the normal socket behavior.
"""
from __future__ import annotations

import socket
import threading

import yt_dlp

from services.url_safety import UnsafeURL, pinned_address

_STATE = threading.local()
_INSTALL_LOCK = threading.Lock()
_ORIGINAL_CREATE = None
_INSTALLED = False


def _request_url(req) -> str:
    if isinstance(req, str):
        return req
    url = getattr(req, "url", None)
    if isinstance(url, str) and url:
        return url
    full = getattr(req, "full_url", None)
    if isinstance(full, str) and full:
        return full
    raise UnsafeURL("Download request did not include a URL.")


def _strip_authorization(req) -> None:
    headers = getattr(req, "headers", None)
    if isinstance(headers, dict):
        for key in list(headers):
            if key.lower() == "authorization":
                headers.pop(key, None)


def _guarded_create_connection(address, *args, **kwargs):
    if not getattr(_STATE, "active", False):
        return _ORIGINAL_CREATE(address, *args, **kwargs)
    host = address[0]
    port = address[1] if len(address) > 1 else 443
    try:
        ip = pinned_address(str(host), int(port))
    except (TypeError, ValueError) as exc:
        raise UnsafeURL("Download destination was rejected.") from exc
    pinned = (ip, port, *tuple(address[2:]))
    return _ORIGINAL_CREATE(pinned, *args, **kwargs)


def _install() -> None:
    global _ORIGINAL_CREATE, _INSTALLED
    with _INSTALL_LOCK:
        if _INSTALLED:
            return
        _ORIGINAL_CREATE = socket.create_connection
        socket.create_connection = _guarded_create_connection
        _INSTALLED = True


class _Guard:
    def __enter__(self):
        _install()
        self._previous = getattr(_STATE, "active", False)
        _STATE.active = True
        return self

    def __exit__(self, *_exc):
        _STATE.active = self._previous
        return False


class GuardedYoutubeDL(yt_dlp.YoutubeDL):
    """Instagram downloader that checks every connection before it is opened."""

    def urlopen(self, req):
        from services.url_safety import assert_public_https

        url = _request_url(req)
        # Reject the URL before yt-dlp follows redirects inside its HTTP handler.
        assert_public_https(url, allow_suffixes=("instagram.com", "cdninstagram.com", "fbcdn.net", "fbsbx.com"))
        _strip_authorization(req)
        with _Guard():
            return super().urlopen(req)
