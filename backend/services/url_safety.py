"""Validate Instagram references and pin outbound fetches away from internal networks."""
from __future__ import annotations

import ipaddress
import socket
import ssl
from typing import Callable
from urllib.parse import urljoin, urlparse

_SHORTCODE = r"[A-Za-z0-9_-]{3,32}"
_INSTAGRAM_HOSTS = {"instagram.com", "instagr.am", "www.instagram.com", "www.instagr.am", "m.instagram.com"}
_MEDIA_HOST_SUFFIXES = (
    "instagram.com",
    "cdninstagram.com",
    "fbcdn.net",
    "fbsbx.com",
)

ResolveFn = Callable[[str], list[str]]
ExchangeFn = Callable[[str, str, int, str, dict[str, str]], tuple[int, dict[str, str], bytes]]


class UnsafeURL(ValueError):
    """The reference is not a supported public Instagram URL."""


def canonicalize_instagram_url(url: str) -> str:
    """Return https://www.instagram.com/{reel|p}/{shortcode}/ or raise UnsafeURL."""
    original = url or ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in original):
        raise UnsafeURL("Instagram link is empty or contains control characters.")
    raw = original.strip()
    if not raw:
        raise UnsafeURL("Instagram link is empty or contains control characters.")
    if "\\" in raw or raw.lower().startswith(("javascript:", "data:", "file:", "ftp:")):
        raise UnsafeURL("Unsupported Instagram link.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise UnsafeURL("Instagram links must use HTTPS.")
    if parsed.username or parsed.password:
        raise UnsafeURL("Instagram links must not include credentials.")
    if parsed.port not in (None, 443):
        raise UnsafeURL("Instagram links must not include a custom port.")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or _is_ip_literal(host) or host not in _INSTAGRAM_HOSTS:
        raise UnsafeURL("Only instagram.com and instagr.am links are accepted.")

    segments = [segment for segment in (parsed.path or "").split("/") if segment]
    shortcode = ""
    kind = ""
    if len(segments) >= 3 and segments[0].lower() == "share" and segments[1].lower() in {"reel", "reels", "p"}:
        kind = "p" if segments[1].lower() == "p" else "reel"
        shortcode = segments[2]
    elif len(segments) >= 2 and segments[0].lower() in {"reel", "reels", "p"}:
        kind = "p" if segments[0].lower() == "p" else "reel"
        shortcode = segments[1]
    elif len(segments) >= 3 and segments[1].lower() in {"reel", "reels", "p"}:
        kind = "p" if segments[1].lower() == "p" else "reel"
        shortcode = segments[2]
    else:
        raise UnsafeURL("Only Instagram reel and post links are accepted.")

    import re

    if not re.fullmatch(_SHORTCODE, shortcode):
        raise UnsafeURL("That Instagram link does not include a supported post id.")
    return f"https://www.instagram.com/{kind}/{shortcode}/"


def _is_ip_literal(host: str) -> bool:
    candidate = host.strip("[]")
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return True


def _blocked_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or ip in ipaddress.ip_network("169.254.0.0/16")
        or ip in ipaddress.ip_network("100.64.0.0/10")
        or ip in ipaddress.ip_network("0.0.0.0/8")
    )


def _default_resolve(hostname: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURL("Could not resolve the media host.") from exc
    addresses = []
    for info in infos:
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    return addresses


def _bounded_exchange(max_bytes: int) -> ExchangeFn:
    def exchange(hostname: str, ip: str, port: int, path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        import http.client

        context = ssl.create_default_context()
        sock = socket.create_connection((ip, port), timeout=8)
        try:
            tls = context.wrap_socket(sock, server_hostname=hostname)
        except Exception:
            sock.close()
            raise
        try:
            conn = http.client.HTTPSConnection(hostname, port, timeout=8, context=context)
            conn.sock = tls
            conn.request("GET", path or "/", headers=headers)
            response = conn.getresponse()
            status = response.status
            response_headers = {key.lower(): value for key, value in response.headers.items()}
            remaining = max_bytes + 1
            chunks: list[bytes] = []
            while remaining > 0:
                piece = response.read(min(65_536, remaining))
                if not piece:
                    break
                chunks.append(piece)
                remaining -= len(piece)
            conn.close()
            return status, response_headers, b"".join(chunks)
        finally:
            try:
                tls.close()
            except Exception:
                pass

    return exchange


def host_is_allowed(host: str, allow_suffixes: tuple[str, ...] = _MEDIA_HOST_SUFFIXES) -> bool:
    name = (host or "").strip("[]").rstrip(".").lower()
    return bool(name) and any(name == suffix or name.endswith("." + suffix) for suffix in allow_suffixes)


def pinned_address(host: str, port: int, resolve: ResolveFn | None = None) -> str:
    """Return one public address for an allowlisted HTTPS host, or raise UnsafeURL."""
    if port != 443:
        raise UnsafeURL("Downloads must use port 443.")
    name = (host or "").strip("[]").rstrip(".").lower()
    if not name or _is_ip_literal(name) or not host_is_allowed(name):
        raise UnsafeURL("Download host is not on the allowlist.")
    addresses = (resolve or _default_resolve)(name)
    if not addresses or any(_blocked_ip(address) for address in addresses):
        raise UnsafeURL("Download host resolved to a blocked network.")
    return addresses[0]


def assert_public_https(url: str, *, allow_suffixes: tuple[str, ...], resolve: ResolveFn | None = None) -> tuple[str, str, list[str]]:
    """Validate a provider media URL and return hostname, request target, and pinned IPs."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() != "https":
        raise UnsafeURL("Media URLs must use HTTPS.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise UnsafeURL("Media URLs must not include credentials or a custom port.")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or _is_ip_literal(host):
        raise UnsafeURL("Media URLs must use an approved hostname.")
    if not host_is_allowed(host, allow_suffixes):
        raise UnsafeURL("Media host is not on the allowlist.")
    resolver = resolve or _default_resolve
    addresses = resolver(host)
    if not addresses or any(_blocked_ip(address) for address in addresses):
        raise UnsafeURL("Media host resolved to a blocked network.")
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return host, path, addresses


def safe_get(
    url: str,
    *,
    allow_suffixes: tuple[str, ...] = _MEDIA_HOST_SUFFIXES,
    max_bytes: int = 8_000_000,
    max_redirects: int = 2,
    resolve: ResolveFn | None = None,
    exchange: ExchangeFn | None = None,
) -> bytes:
    """Fetch HTTPS bytes from an allowlisted host, pinned to public IPs, with a size cap."""
    current = url
    sender = exchange or _bounded_exchange(max_bytes)
    for _hop in range(max_redirects + 1):
        host, path, addresses = assert_public_https(current, allow_suffixes=allow_suffixes, resolve=resolve)
        # Connect to the first resolved public address so a later DNS answer cannot retarget the dial.
        status, headers, body = sender(
            host,
            addresses[0],
            443,
            path,
            {"User-Agent": "PantryFetcher/1.0", "Accept": "*/*"},
        )
        if status in {301, 302, 303, 307, 308}:
            location = headers.get("location") or ""
            if not location:
                raise UnsafeURL("Redirect was missing a location.")
            current = urljoin(current, location)
            continue
        if status >= 400:
            raise UnsafeURL("Media host rejected the download.")
        if len(body) > max_bytes:
            raise UnsafeURL("Media download exceeded the size limit.")
        return body[:max_bytes]
    raise UnsafeURL("Too many redirects.")
