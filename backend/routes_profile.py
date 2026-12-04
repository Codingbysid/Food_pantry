import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from auth import _extract_bearer_token, _verify_bearer_token, get_current_user_id
from services.inventory import visible_to
from services.sessions import revoke

logger = logging.getLogger("pantry.account")

router = APIRouter()

DEFAULT_CATEGORIES = [
    "High protein",
    "Quick dinners",
    "Meal prep",
    "Indian",
    "Indo-Chinese",
    "Breakfast",
    "Snacks",
    "Vegetarian",
    "Comfort food",
    "Desserts",
    "Want to try",
]


class UserProfileUpdate(BaseModel):
    dietary_rules: list[str] = Field(default_factory=list, max_length=40)
    allergies: list[str] = Field(default_factory=list, max_length=40)
    custom_categories: list[str] = Field(default_factory=lambda: DEFAULT_CATEGORIES.copy(), max_length=40)


class DeleteAccountRequest(BaseModel):
    confirmation: str = Field(max_length=20)
    password: str = Field(min_length=1, max_length=200)


def _clean_tags(items: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in items:
        value = " ".join(raw.strip().split())
        if not value:
            continue
        key = value.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(value)
    return cleaned


def _supabase():
    from main import get_supabase

    return get_supabase()


def _get_or_create_profile(user_id: Optional[str] = None) -> dict:
    supabase = _supabase()
    query = supabase.table("user_profile").select("*")
    if user_id:
        query = query.eq("user_id", user_id)
    existing = query.execute()
    rows = [row for row in (existing.data or []) if visible_to(row, user_id)]
    if rows:
        return rows[0]

    profile_data = {
        "dietary_rules": [],
        "allergies": [],
        "custom_categories": DEFAULT_CATEGORIES,
    }
    if user_id:
        profile_data["user_id"] = user_id

    inserted = supabase.table("user_profile").insert(profile_data).execute()
    created = inserted.data or []
    if not created:
        raise HTTPException(status_code=502, detail="Could not create a kitchen profile.")
    return created[0]


@router.get("/profile")
def get_user_profile(user_id: Optional[str] = Depends(get_current_user_id)):
    return _get_or_create_profile(user_id)


@router.put("/profile")
def update_user_profile(payload: UserProfileUpdate, user_id: Optional[str] = Depends(get_current_user_id)):
    existing = _get_or_create_profile(user_id)
    updated = {
        "dietary_rules": _clean_tags(payload.dietary_rules),
        "allergies": _clean_tags(payload.allergies),
        "custom_categories": _clean_tags(payload.custom_categories) or DEFAULT_CATEGORIES,
    }
    result = _supabase().table("user_profile").update(updated).eq("id", existing["id"]).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=502, detail="Could not save the kitchen profile.")
    return rows[0]


@router.post("/account/sessions/revoke")
def revoke_sessions(
    authorization: Optional[str] = Header(default=None),
    user_id: Optional[str] = Depends(get_current_user_id),
):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required.", headers={"WWW-Authenticate": "Bearer"})
    revoke(user_id)
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(None, 1)[1].strip()
    if token:
        try:
            _supabase().auth.admin.sign_out(token, scope="global")
        except Exception:
            logger.info("provider_global_sign_out_failed user_id=%s", user_id)
    return {
        "revoked": True,
        "detail": "Refresh sessions were revoked. An access token already issued can remain usable until it expires, usually within one hour, and this API rejects it once the revocation stamp is visible.",
    }


@router.delete("/account")
async def delete_user_account(request: Request, user_id: Optional[str] = Depends(get_current_user_id)):
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail="Authentication required to delete an account.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = await request.json()
    except Exception:
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Type DELETE and enter your password to confirm.")
    try:
        body = DeleteAccountRequest.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Type DELETE and enter your password to confirm.") from exc
    if body.confirmation != "DELETE":
        raise HTTPException(status_code=400, detail="Type DELETE to confirm account deletion.")
    token = _extract_bearer_token(request.headers.get("authorization"))
    principal = _verify_bearer_token(token) if token else None
    email = principal.email if principal else None
    if not email:
        raise HTTPException(
            status_code=400,
            detail="Sign in again with email and password before deleting this account.",
        )
    try:
        _supabase().auth.sign_in_with_password({"email": email, "password": body.password})
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Password confirmation failed.") from exc
    try:
        _supabase().auth.admin.delete_user(user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Could not delete account. Please try again.") from exc
    return {"deleted": user_id}
