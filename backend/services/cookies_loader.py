import base64
import os
import tempfile

RUNTIME_COOKIE_PATH = os.path.join(tempfile.gettempdir(), "yt_dlp_ig_cookies.txt")


def get_ytdlp_cookiefile() -> str | None:
    """Write Netscape cookies from YT_DLP_COOKIES_B64 to a 0600 temp file.

    Returns None when the variable is unset or the value is not valid base64.
    Callers must not include the path or file contents in client errors.
    """
    encoded = os.getenv("YT_DLP_COOKIES_B64", "").strip()
    if not encoded:
        return None

    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception:
        return None

    if not raw:
        return None

    fd = os.open(RUNTIME_COOKIE_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)

    return RUNTIME_COOKIE_PATH
