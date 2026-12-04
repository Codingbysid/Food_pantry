"""Reject uploads that are not small JPEG, PNG, or WebP images."""
from __future__ import annotations

MAX_IMAGE_BYTES = 5_000_000
MAX_IMAGES = 4


class UploadRejected(ValueError):
    pass


def validate_image(data: bytes, declared_type: str | None = None) -> str:
    if not data:
        raise UploadRejected("The image was empty.")
    if len(data) > MAX_IMAGE_BYTES:
        raise UploadRejected("Each image must be 5 MB or smaller.")
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    declared = (declared_type or "").lower()
    if "svg" in declared or data.lstrip()[:5].lower().startswith(b"<svg") or data.lstrip()[:15].lower().startswith(b"<?xml"):
        raise UploadRejected("SVG and other active files are not accepted.")
    raise UploadRejected("Upload a JPEG, PNG, or WebP image.")
