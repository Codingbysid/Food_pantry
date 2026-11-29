from typing import Literal, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from schemas_pantry import ShoppingItemUpdate, ShoppingTransferRequest
from services.identity import identity, matching_items
from services.inventory import restock, visible_to
from services.quantity import QuantityError, stock_fields_from_input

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


def _user(user_id: Optional[str]) -> Optional[str]:
    text = (user_id or "").strip()
    return text or None


def _clean_name(value: str) -> str:
    return " ".join((value or "").strip().split())


def _infer_use_soon(name: str, storage: StorageLocation) -> bool:
    if storage != "fridge":
        return False
    lowered = name.lower()
    return any(token in lowered for token in PERISHABLES)


@router.get("/shopping-list")
def list_shopping_items(x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    result = _supabase().table("shopping_list").select("*").order("created_at").execute()
    return [row for row in (result.data or []) if visible_to(row, user_id)]


@router.patch("/shopping-list/{item_id}")
def patch_shopping_item(item_id: str, body: ShoppingItemUpdate, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    current = supabase.table("shopping_list").select("*").eq("id", item_id).execute().data or []
    if not current or not visible_to(current[0], user_id):
        raise HTTPException(status_code=404, detail="Shopping item not found.")
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="No shopping list changes were sent.")
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"] or "")
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="An item needs a name.")

    result = supabase.table("shopping_list").update(changes).eq("id", item_id).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Shopping item not found.")
    return rows[0]


class CreateShoppingItemRequest(BaseModel):
    name: str = Field(..., min_length=1)
    quantity: Optional[str | int | float] = None
    unit: Optional[str] = None
    brand_variant: Optional[str] = None
    storage: Optional[StorageLocation] = None


@router.post("/shopping-list")
def create_shopping_item(body: CreateShoppingItemRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    clean_name = _clean_name(body.name)
    if not clean_name:
        raise HTTPException(status_code=422, detail="An item needs a name.")

    qty = str(body.quantity).strip() if body.quantity not in (None, "") else None
    unit = (body.unit or "").strip() or None
    label = f"{qty} {unit}".strip() if qty and unit else (qty or "enough")
    tracking_mode = "exact" if qty and unit else "approximate"

    row = {
        "name": clean_name,
        "quantity_label": label,
        "quantity": qty,
        "unit": unit,
        "tracking_mode": tracking_mode,
        "stock_status": "enough",
        "brand_variant": _clean_name(body.brand_variant or "") or None,
        "storage": body.storage or "pantry",
        "checked": False,
    }
    if user_id:
        row["user_id"] = user_id
    supabase = _supabase()
    res = supabase.table("shopping_list").insert(row).execute()
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=502, detail="Could not create shopping item.")
    return rows[0]


@router.delete("/shopping-list/{item_id}")
def delete_shopping_item(item_id: str, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    current = supabase.table("shopping_list").select("*").eq("id", item_id).execute().data or []
    if not current or not visible_to(current[0], user_id):
        raise HTTPException(status_code=404, detail="Shopping item not found.")
    supabase.table("shopping_list").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


@router.post("/shopping-list/move-to-pantry")
def move_shopping_items_to_pantry(payload: MoveToPantryRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    clean_ids = [item_id.strip() for item_id in payload.item_ids if item_id and item_id.strip()]
    if not clean_ids:
        raise HTTPException(status_code=400, detail="At least one valid item_id is required.")

    supabase = _supabase()
    wanted = set(clean_ids)
    fetched = supabase.table("shopping_list").select("*").execute()
    rows_to_move = [row for row in (fetched.data or []) if str(row.get("id")) in wanted]
    if not rows_to_move:
        raise HTTPException(status_code=404, detail="No matching shopping list items found.")

    existing = supabase.table("pantry_items").select("*").execute()
    existing_by_key = {}
    for item in existing.data or []:
        if not item.get("id") or not visible_to(item, user_id):
            continue
        key = (
            identity(item.get("name") or ""),
            item.get("storage") or "pantry",
            _clean_name(item.get("brand_variant") or "").lower(),
            item.get("expiry_date") or None,
        )
        current = existing_by_key.get(key)
        if current is None or (current.get("tracking_mode") != "exact" and item.get("tracking_mode") == "exact"):
            existing_by_key[key] = item

    pending: dict[tuple, dict] = {}
    updated_count = 0
    moved_ids: list[str] = []

    for row in rows_to_move:
        if not visible_to(row, user_id):
            continue
        item_name = _clean_name(row.get("name") or "")
        if not item_name:
            continue
        brand = _clean_name(row.get("brand_variant") or "") or None
        incoming = {
            "name": item_name,
            "quantity_label": (row.get("quantity_label") or "").strip() or None,
            "quantity": row.get("purchase_quantity") if row.get("purchase_quantity") not in (None, "") else row.get("quantity"),
            "unit": row.get("purchase_unit") or row.get("unit"),
            "tracking_mode": row.get("tracking_mode"),
            "storage": payload.storage,
            "brand_variant": brand,
            "is_staple": False,
            "use_soon": _infer_use_soon(item_name, payload.storage),
            "expiry_date": row.get("expiry_date"),
        }
        if not incoming["quantity_label"] and incoming["quantity"] in (None, ""):
            incoming["quantity_label"] = "enough"
        if incoming["quantity"] in (None, "") or not incoming["unit"]:
            try:
                fields = stock_fields_from_input(incoming)
            except QuantityError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            incoming.update(fields)
        key = (identity(item_name), payload.storage, (brand or "").lower(), incoming.get("expiry_date") or None)
        moved_ids.append(str(row["id"]))
        stored = existing_by_key.get(key)
        if key in pending:
            target = pending[key]
        elif stored:
            target = stored
        else:
            target = None
        try:
            action, result = restock(target, incoming, user_id=user_id)
        except QuantityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not user_id:
            result.pop("user_id", None)
        if action == "add" and stored and stored.get("id") and key not in pending:
            supabase.table("pantry_items").update(
                {
                    "quantity": result.get("quantity"),
                    "unit": result.get("unit"),
                    "tracking_mode": "exact",
                    "quantity_label": result.get("quantity_label"),
                    "stock_status": result.get("stock_status") or "enough",
                    "use_soon": bool(stored.get("use_soon")) or incoming["use_soon"],
                }
            ).eq("id", stored["id"]).execute()
            existing_by_key[key] = result
            updated_count += 1
            continue
        if action == "keep":
            continue
        result["use_soon"] = bool((stored or {}).get("use_soon")) or incoming["use_soon"]
        pending[key] = result

    new_rows = []
    for row in pending.values():
        if not user_id:
            row.pop("user_id", None)
        new_rows.append(row)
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


@router.post("/shopping-list/transfer")
def transfer_shopping_items(body: ShoppingTransferRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()

    # Try RPC first if available in database
    lines_payload = [line.model_dump() for line in body.lines]
    try:
        rpc_res = supabase.rpc(
            "shopping_transfer",
            {
                "p_user_id": user_id,
                "p_key": body.idempotency_key,
                "p_lines": lines_payload,
            },
        ).execute()
        if rpc_res.data:
            data = rpc_res.data
            if data.get("status") == "conflict":
                conflicts = data.get("conflicts") or []
                msg = conflicts[0].get("reason") if conflicts else "Transfer conflict."
                raise HTTPException(status_code=409, detail=msg)
            return data
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        # RPC not present or failed, fall back to Python-level atomic execution
        pass

    # Python-level transfer fallback
    events = supabase.table("inventory_events").select("*").eq("idempotency_key", body.idempotency_key).execute().data or []
    if events:
        ev = events[0]
        if ev.get("user_id") != user_id:
            raise HTTPException(status_code=403, detail="Cannot replay that transfer.")
        return {
            "status": "already_applied",
            "event_id": ev.get("id"),
            "moved_item_ids": (ev.get("payload") or {}).get("moved_item_ids", []),
            "inserted_count": (ev.get("payload") or {}).get("inserted_count", 0),
            "updated_count": (ev.get("payload") or {}).get("updated_count", 0),
            "conflicts": [],
            "items": [],
        }

    pantry_rows = [row for row in (supabase.table("pantry_items").select("*").execute().data or []) if visible_to(row, user_id)]
    pantry_by_id = {str(r["id"]): r for r in pantry_rows}

    shop_rows = [row for row in (supabase.table("shopping_list").select("*").execute().data or []) if visible_to(row, user_id)]
    shop_by_id = {str(r["id"]): r for r in shop_rows}

    moved_ids = []
    updated_count = 0
    inserted_rows = []
    deltas = []

    for line in body.lines:
        s_row = shop_by_id.get(str(line.shopping_item_id))
        if not s_row:
            continue
        moved_ids.append(s_row["id"])
        item_name = _clean_name(line.name or s_row.get("name") or "")
        incoming = {
            "name": item_name,
            "tracking_mode": line.tracking_mode or "approximate",
            "quantity": line.quantity,
            "unit": line.unit,
            "stock_status": line.stock_status or "enough",
            "storage": line.storage,
            "brand_variant": _clean_name(line.brand_variant or "") or None,
            "expiry_date": line.expiry_date,
            "use_soon": bool(line.use_soon),
        }
        try:
            fields = stock_fields_from_input(incoming)
        except QuantityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        incoming.update(fields)

        target = None
        if line.target_pantry_item_id and str(line.target_pantry_item_id) in pantry_by_id:
            candidate = pantry_by_id[str(line.target_pantry_item_id)]
            if candidate.get("storage") == incoming["storage"] and (candidate.get("brand_variant") or "").lower() == (incoming["brand_variant"] or "").lower():
                target = candidate
        if not target:
            # Match existing batch
            for cand in pantry_rows:
                if (identity(cand.get("name") or "") == identity(item_name)
                    and cand.get("storage") == incoming["storage"]
                    and (cand.get("brand_variant") or "").lower() == (incoming["brand_variant"] or "").lower()
                    and (cand.get("expiry_date") or None) == (incoming.get("expiry_date") or None)):
                    target = cand
                    break

        action, result = restock(target, incoming, user_id=user_id)
        if not user_id:
            result.pop("user_id", None)
        if action == "add" and target and target.get("id"):
            supabase.table("pantry_items").update({
                "quantity": result.get("quantity"),
                "unit": result.get("unit"),
                "tracking_mode": result.get("tracking_mode"),
                "stock_status": result.get("stock_status"),
                "quantity_label": result.get("quantity_label"),
                "use_soon": bool(target.get("use_soon")) or incoming["use_soon"],
            }).eq("id", target["id"]).execute()
            target.update(result)
            updated_count += 1
            deltas.append({"pantry_item_id": target["id"], "op": "add"})
        else:
            ins = supabase.table("pantry_items").insert(result).execute().data or []
            if ins:
                inserted_rows.append(ins[0])
                pantry_rows.append(ins[0])
                deltas.append({"pantry_item_id": ins[0]["id"], "op": "insert"})

        supabase.table("shopping_list").delete().eq("id", s_row["id"]).execute()

    from uuid import uuid4
    event_id = str(uuid4())
    ev_row = {
        "id": event_id,
        "idempotency_key": body.idempotency_key,
        "event_type": "purchase",
        "status": "applied",
        "payload": {
            "deltas": deltas,
            "moved_item_ids": moved_ids,
            "inserted_count": len(inserted_rows),
            "updated_count": updated_count,
        },
    }
    if user_id:
        ev_row["user_id"] = user_id
    supabase.table("inventory_events").insert(ev_row).execute()

    return {
        "status": "applied",
        "event_id": event_id,
        "moved_item_ids": moved_ids,
        "inserted_count": len(inserted_rows),
        "updated_count": updated_count,
        "conflicts": [],
        "items": inserted_rows,
    }

