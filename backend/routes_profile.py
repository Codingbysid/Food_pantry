from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

DEFAULT_CATEGORIES = ["High protein", "Quick dinners", "Indian", "Want to try"]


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


def _get_or_create_profile() -> dict:
    supabase = _supabase()
    existing = supabase.table("user_profile").select("*").limit(1).execute()
    rows = existing.data or []
    if rows:
        return rows[0]

    inserted = (
        supabase.table("user_profile")
        .insert(
            {
                "dietary_rules": [],
                "allergies": [],
                "custom_categories": DEFAULT_CATEGORIES,
            }
        )
        .execute()
    )
    created = inserted.data or []
    if not created:
        raise HTTPException(status_code=502, detail="Could not create a kitchen profile.")
    return created[0]


@router.get("/profile")
def get_user_profile():
    return _get_or_create_profile()


@router.put("/profile")
def update_user_profile(payload: UserProfileUpdate):
    existing = _get_or_create_profile()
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
