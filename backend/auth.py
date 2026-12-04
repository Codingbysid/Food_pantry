"""Authentication and user resolution dependency for FastAPI routes."""
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
import os
from typing import Optional

from fastapi import Header, HTTPException
import jwt

DEV_ENVS = {"development", "test"}
ALLOWED_ALGORITHMS = {"HS256", "ES256", "RS256"}
_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: Optional[str]
    issued_at: Optional[int]


_principal: ContextVar[Optional[Principal]] = ContextVar("pantry_principal", default=None)


def current_principal() -> Optional[Principal]:
    return _principal.get()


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


def _expected_issuer() -> Optional[str]:
    supabase_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    if not supabase_url:
        return None
    return f"{supabase_url}/auth/v1"


def _audience_ok(audience) -> bool:
    if audience == "authenticated":
        return True
    return isinstance(audience, list) and "authenticated" in audience and "anon" not in audience


def _reject_untrusted_claims(payload: dict) -> None:
    if not _audience_ok(payload.get("aud")):
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token audience.",
            headers=_UNAUTHORIZED_HEADERS,
        )
    issuer = _expected_issuer()
    if issuer and payload.get("iss") != issuer:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token issuer.",
            headers=_UNAUTHORIZED_HEADERS,
        )
    role = payload.get("role")
    if role is not None and role != "authenticated":
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token.",
            headers=_UNAUTHORIZED_HEADERS,
        )


def _principal_from_payload(payload: dict) -> Principal:
    _reject_untrusted_claims(payload)
    sub = str(payload.get("sub") or "").strip()
    if not sub:
        raise HTTPException(
            status_code=401,
            detail="Authentication token missing subject.",
            headers=_UNAUTHORIZED_HEADERS,
        )
    email = payload.get("email")
    email = str(email).strip() if isinstance(email, str) and email.strip() else None
    issued_at = payload.get("iat")
    try:
        issued = int(issued_at) if issued_at is not None else None
    except (TypeError, ValueError):
        issued = None
    return Principal(user_id=sub, email=email, issued_at=issued)


def _verify_bearer_token(token: str) -> Principal:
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
    issuer = _expected_issuer()
    required = ["exp", "sub", "aud"] + (["iss"] if issuer else [])
    decode_options = {"require": required, "verify_exp": True, "verify_aud": True}

    decode_kwargs = {
        "algorithms": [alg],
        "audience": "authenticated",
        "options": decode_options,
    }
    if issuer:
        decode_kwargs["issuer"] = issuer

    if alg == "HS256" and jwt_secret:
        try:
            payload = jwt.decode(token, jwt_secret, **decode_kwargs)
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
            payload = jwt.decode(token, signing_key.key, **decode_kwargs)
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
        return _principal_from_payload(payload)

    # Fallback when this process has neither the JWT secret nor a JWKS URL.
    # The Auth API result is the identity. Unverified claims are still checked
    # so a token minted for another audience or project is not accepted.
    try:
        unverified = jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from exc
    if not isinstance(unverified, dict):
        raise HTTPException(status_code=401, detail="Invalid authentication token.", headers=_UNAUTHORIZED_HEADERS)
    _reject_untrusted_claims(unverified)
    try:
        from main import get_supabase

        response = get_supabase().auth.get_user(token)
        user = getattr(response, "user", None)
        user_id = getattr(user, "id", None) if user is not None else None
        if user_id and str(user_id).strip():
            email = getattr(user, "email", None) or unverified.get("email")
            issued = unverified.get("iat")
            try:
                issued_at = int(issued) if issued is not None else None
            except (TypeError, ValueError):
                issued_at = None
            return Principal(
                user_id=str(user_id).strip(),
                email=str(email).strip() if isinstance(email, str) and email.strip() else None,
                issued_at=issued_at,
            )
    except HTTPException:
        raise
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
        principal = _verify_bearer_token(token)
        from services.sessions import enforce

        enforce(principal.user_id, principal.issued_at)
        _principal.set(principal)
        return principal.user_id

    _principal.set(None)
    if _is_production():
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers=_UNAUTHORIZED_HEADERS,
        )

    if _allow_dev_user_header() and x_user_id and x_user_id.strip():
        return x_user_id.strip()

    return None
