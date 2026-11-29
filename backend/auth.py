"""Authentication and user resolution dependency for FastAPI routes."""
import base64
import json
from typing import Optional
from fastapi import Header


def get_current_user_id(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Optional[str]:
    """Resolve user ID from either X-User-Id header or Authorization Bearer JWT.

    Returns None if no user identification is present (preserving unauthenticated access
    for anonymous users and unit tests).
    """
    if x_user_id and x_user_id.strip():
        return x_user_id.strip()
    if authorization and authorization.strip().startswith("Bearer "):
        token = authorization.strip()[7:].strip()
        try:
            parts = token.split(".")
            if len(parts) >= 2:
                padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
                payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
                sub = payload.get("sub")
                if sub:
                    return str(sub).strip()
        except Exception:
            pass
    return None
