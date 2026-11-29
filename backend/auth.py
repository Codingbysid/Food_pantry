"""Authentication and user resolution dependency for FastAPI routes."""
from functools import lru_cache
import os
from typing import Optional

from fastapi import Header, HTTPException
import jwt

DEV_ENVS = {"development", "test"}
ALLOWED_ALGORITHMS = {"HS256", "ES256", "RS256"}
_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _get_env() -> str:
    return (os.environ.get("ENV") or "").strip().lower()


def _is_production() -> bool:
    return _get_env() == "production"


def _allow_dev_user_header() -> bool:
    return _get_env() in DEV_ENVS


@lru_cache(maxsize=4)
def _jwk_client(jwks_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_url)


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def _verify_bearer_token(token: str) -> str:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from exc

    alg = header.get("alg")
    if alg not in ALLOWED_ALGORITHMS:
        raise HTTPException(
            status_code=401,
            detail="Unsupported token algorithm.",
            headers=_UNAUTHORIZED_HEADERS,
        )

    payload: Optional[dict] = None
    jwt_secret = (os.environ.get("SUPABASE_JWT_SECRET") or "").strip()
    supabase_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")

    if alg == "HS256" and jwt_secret:
        try:
            payload = jwt.decode(
                token,
                jwt_secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub"], "verify_exp": True, "verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=401,
                detail="Authentication token has expired.",
                headers=_UNAUTHORIZED_HEADERS,
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise HTTPException(
                status_code=401,
                detail="Invalid authentication token.",
                headers=_UNAUTHORIZED_HEADERS,
            ) from exc
    elif alg in ("ES256", "RS256") and supabase_url:
        jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
        try:
            signing_key = _jwk_client(jwks_url).get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                options={"require": ["exp", "sub"], "verify_exp": True, "verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=401,
                detail="Authentication token has expired.",
                headers=_UNAUTHORIZED_HEADERS,
            ) from exc
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
            raise HTTPException(
                status_code=401,
                detail="Invalid authentication token.",
                headers=_UNAUTHORIZED_HEADERS,
            ) from exc

    if payload is not None:
        if "aud" in payload and payload["aud"] != "authenticated":
            raise HTTPException(
                status_code=401,
                detail="Invalid authentication token audience.",
                headers=_UNAUTHORIZED_HEADERS,
            )
        sub = str(payload.get("sub") or "").strip()
        if not sub:
            raise HTTPException(
                status_code=401,
                detail="Authentication token missing subject.",
                headers=_UNAUTHORIZED_HEADERS,
            )
        return sub

    # Fallback: verify token via Supabase Auth API when no local key is configured.
    try:
        from main import get_supabase

        response = get_supabase().auth.get_user(token)
        user = getattr(response, "user", None)
        user_id = getattr(user, "id", None) if user is not None else None
        if user_id and str(user_id).strip():
            return str(user_id).strip()
    except Exception as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from exc

    raise HTTPException(
        status_code=401,
        detail="Invalid or expired authentication token.",
        headers=_UNAUTHORIZED_HEADERS,
    )


def get_current_user_id(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Optional[str]:
    """Resolve the current user ID cleanly across production and development/test environments.

    - Any provided Authorization header is strictly verified via PyJWT or Supabase Auth.
    - When ENV=production, missing or unverified credentials raise 401 Unauthorized and X-User-Id is ignored.
    - When ENV is development or test, X-User-Id is accepted when no Authorization header is sent.
    """
    if authorization and authorization.strip():
        token = _extract_bearer_token(authorization)
        if not token:
            raise HTTPException(
                status_code=401,
                detail="Invalid authorization header.",
                headers=_UNAUTHORIZED_HEADERS,
            )
        return _verify_bearer_token(token)

    if _is_production():
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers=_UNAUTHORIZED_HEADERS,
        )

    if _allow_dev_user_header() and x_user_id and x_user_id.strip():
        return x_user_id.strip()

    return None
