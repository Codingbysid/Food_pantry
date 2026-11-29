from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import get_current_user_id
from services.inventory import visible_to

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
    dietary_rules: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    custom_categories: list[str] = Field(default_factory=lambda: DEFAULT_CATEGORIES.copy())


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


@router.delete("/account")
def delete_user_account(user_id: Optional[str] = Depends(get_current_user_id)):
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail="Authentication required to delete an account.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        _supabase().auth.admin.delete_user(user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Could not delete account. Please try again.") from exc
    return {"deleted": user_id}
