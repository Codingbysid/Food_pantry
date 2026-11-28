from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from schemas_pantry import ShoppingItemUpdate
from services.identity import identity

router = APIRouter()

StorageLocation = Literal["fridge", "freezer", "pantry"]

PERISHABLES = (
    "milk",
    "yogurt",
    "curd",
    "paneer",
    "chicken",
    "fish",
    "shrimp",
    "cilantro",
    "coriander",
    "mint",
    "spinach",
    "berries",
    "herb",
    "tofu",
)


class MoveToPantryRequest(BaseModel):
    item_ids: list[str] = Field(..., min_length=1)
    storage: StorageLocation = "pantry"


def _supabase():
    from main import get_supabase

    return get_supabase()


def _clean_name(value: str) -> str:
    return " ".join((value or "").strip().split())


def _infer_use_soon(name: str, storage: StorageLocation) -> bool:
    if storage != "fridge":
        return False
    lowered = name.lower()
    return any(token in lowered for token in PERISHABLES)


@router.get("/shopping-list")
def list_shopping_items():
    result = _supabase().table("shopping_list").select("*").order("created_at").execute()
    return result.data or []


@router.patch("/shopping-list/{item_id}")
def patch_shopping_item(item_id: str, body: ShoppingItemUpdate):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="No shopping list changes were sent.")
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"] or "")
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="An item needs a name.")

    result = _supabase().table("shopping_list").update(changes).eq("id", item_id).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Shopping item not found.")
    return rows[0]


@router.post("/shopping-list/move-to-pantry")
def move_shopping_items_to_pantry(payload: MoveToPantryRequest):
    clean_ids = [item_id.strip() for item_id in payload.item_ids if item_id and item_id.strip()]
    if not clean_ids:
        raise HTTPException(status_code=400, detail="At least one valid item_id is required.")

    supabase = _supabase()
    wanted = set(clean_ids)
    fetched = supabase.table("shopping_list").select("*").execute()
    rows_to_move = [row for row in (fetched.data or []) if str(row.get("id")) in wanted]
    if not rows_to_move:
        raise HTTPException(status_code=404, detail="No matching shopping list items found.")

    existing = supabase.table("pantry_items").select("id,name,quantity_label,storage,use_soon,brand_variant").execute()
    existing_by_key = {
        (
            identity(item.get("name") or ""),
            item.get("storage") or "pantry",
            _clean_name(item.get("brand_variant") or "").lower(),
        ): item
        for item in (existing.data or [])
        if item.get("id")
    }

    pending: dict[tuple, dict] = {}
    updated_count = 0
    moved_ids: list[str] = []

    for row in rows_to_move:
        item_name = _clean_name(row.get("name") or "")
        if not item_name:
            continue
        brand = _clean_name(row.get("brand_variant") or "") or None
        qty_label = (row.get("quantity_label") or "").strip() or "enough"
        key = (identity(item_name), payload.storage, (brand or "").lower())
        moved_ids.append(str(row["id"]))
        current = existing_by_key.get(key)
        if current and current.get("id"):
            supabase.table("pantry_items").update(
                {
                    "quantity_label": qty_label,
                    "use_soon": bool(current.get("use_soon")) or _infer_use_soon(item_name, payload.storage),
                }
            ).eq("id", current["id"]).execute()
            updated_count += 1
            continue
        # A second copy of the same formulation is merged into the row waiting to be inserted.
        # A different brand stays on its own key and is never collapsed.
        if key in pending:
            pending[key]["quantity_label"] = qty_label
            continue
        pending[key] = {
            "name": item_name,
            "quantity_label": qty_label,
            "storage": payload.storage,
            "brand_variant": brand,
            "is_staple": False,
            "use_soon": _infer_use_soon(item_name, payload.storage),
            "expiry_date": None,
        }

    new_rows = list(pending.values())
    inserted_rows: list[dict] = []
    if new_rows:
        inserted_rows = supabase.table("pantry_items").insert(new_rows).execute().data or []

    for item_id in moved_ids:
        supabase.table("shopping_list").delete().eq("id", item_id).execute()

    return {
        "moved_count": len(moved_ids),
        "inserted_count": len(inserted_rows),
        "updated_count": updated_count,
        "storage": payload.storage,
        "moved_item_ids": moved_ids,
        "pantry_items": inserted_rows,
    }
