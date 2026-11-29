from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from auth import get_current_user_id
from schemas_pantry import ShoppingItemUpdate, ShoppingTransferRequest
from services.identity import identity, is_non_purchasable, is_optional_ingredient, matching_items
from services.inventory import restock, visible_to
from services.pantry_parser import detect_storage
from services.quantity import (
    QuantityError,
    canonical_unit,
    dimension,
    parse_item_input,
    stock_fields_from_input,
)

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


def filter_recipe_shopping_lines(lines: list[dict]) -> list[dict]:
    """Exclude non-purchasable water/ice items and unchecked optional/garnish ingredients."""
    kept: list[dict] = []
    for line in lines:
        name = " ".join((line.get("name") or "").split())
        if not name or is_non_purchasable(name):
            continue
        selected = line.get("selected")
        if selected is False:
            continue
        if selected is None and is_optional_ingredient(name, line.get("role")):
            continue
        kept.append(line)
    return kept


def _infer_use_soon(name: str, storage: StorageLocation) -> bool:
    if storage != "fridge":
        return False
    lowered = name.lower()
    return any(token in lowered for token in PERISHABLES)


@router.get("/shopping-list")
def list_shopping_items(user_id: Optional[str] = Depends(get_current_user_id)):
    result = _supabase().table("shopping_list").select("*").order("created_at").execute()
    return [row for row in (result.data or []) if visible_to(row, user_id)]


@router.patch("/shopping-list/{item_id}")
def patch_shopping_item(item_id: str, body: ShoppingItemUpdate, user_id: Optional[str] = Depends(get_current_user_id)):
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
def create_shopping_item(body: CreateShoppingItemRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    try:
        parsed = parse_item_input(body.name, quantity=body.quantity, unit=body.unit)
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    clean_name = parsed["name"]
    resolved_storage: StorageLocation = body.storage or detect_storage(clean_name)  # type: ignore[assignment]
    is_exact = parsed["tracking_mode"] == "exact"

    row = {
        "name": clean_name,
        "quantity_label": parsed["quantity_label"] or "enough",
        "quantity": parsed["quantity"] if is_exact else None,
        "unit": parsed["unit"] if is_exact else None,
        "purchase_quantity": parsed["quantity"] if is_exact else None,
        "purchase_unit": parsed["unit"] if is_exact else None,
        "tracking_mode": parsed["tracking_mode"],
        "stock_status": parsed["stock_status"] if parsed["stock_status"] in {"enough", "low", "out"} else "enough",
        "brand_variant": _clean_name(body.brand_variant or "") or None,
        "storage": resolved_storage,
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
def delete_shopping_item(item_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = _supabase()
    current = supabase.table("shopping_list").select("*").eq("id", item_id).execute().data or []
    if not current or not visible_to(current[0], user_id):
        raise HTTPException(status_code=404, detail="Shopping item not found.")
    supabase.table("shopping_list").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


@router.post("/shopping-list/move-to-pantry")
def move_shopping_items_to_pantry(payload: MoveToPantryRequest, user_id: Optional[str] = Depends(get_current_user_id)):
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
        raw_name = _clean_name(row.get("name") or "")
        if not raw_name:
            continue
        brand = _clean_name(row.get("brand_variant") or "") or None
        raw_qty = row.get("purchase_quantity") if row.get("purchase_quantity") not in (None, "") else row.get("quantity")
        raw_unit = row.get("purchase_unit") or row.get("unit")
        try:
            parsed = parse_item_input(
                raw_name,
                quantity=raw_qty,
                unit=raw_unit,
                quantity_label=(row.get("quantity_label") or "").strip() or None,
                tracking_mode=row.get("tracking_mode"),
            )
        except QuantityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        item_name = parsed["name"]
        target_storage = row.get("storage") or payload.storage
        if payload.storage and row.get("storage") is None:
            target_storage = payload.storage
        elif payload.storage:
            target_storage = payload.storage
        incoming = {
            "name": item_name,
            "quantity_label": parsed["quantity_label"] or "enough",
            "quantity": parsed["quantity"],
            "unit": parsed["unit"],
            "tracking_mode": parsed["tracking_mode"],
            "stock_status": parsed["stock_status"],
            "storage": target_storage,
            "brand_variant": brand,
            "is_staple": False,
            "use_soon": _infer_use_soon(item_name, target_storage),
            "expiry_date": row.get("expiry_date"),
        }
        key = (identity(item_name), target_storage, (brand or "").lower(), incoming.get("expiry_date") or None)
        moved_ids.append(str(row["id"]))
        stored = existing_by_key.get(key)
        if key in pending:
            target = pending[key]
        elif stored:
            target = stored
        else:
            target = None
        try:
            action, result = restock(
            target,
            incoming,
            user_id=user_id,
            allow_batch_merge=not bool(incoming.get("brand_variant")),
        )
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


def _is_active_pantry_row(row: dict) -> bool:
    status = (row.get("stock_status") or "").strip().lower()
    if status != "out":
        return True
    qty = row.get("quantity")
    try:
        return qty not in (None, "") and float(qty) > 0
    except (TypeError, ValueError):
        return False


def _row_unit_family(row: dict) -> Optional[str]:
    mode = (row.get("tracking_mode") or "").strip().lower()
    is_exact = mode == "exact" or (mode in ("", None) and row.get("quantity") not in (None, "") and bool(row.get("unit")))
    if not is_exact or not row.get("unit"):
        return None
    try:
        return dimension(row["unit"])
    except QuantityError:
        return None


def _pick_pantry_target(
    pantry_rows: list[dict],
    item_name: str,
    storage: str,
    brand: Optional[str],
    expiry_date: Optional[str],
    incoming_mode: str,
    incoming_unit: Optional[str],
    explicit_id: Optional[str] = None,
) -> Optional[dict]:
    pantry_by_id = {str(r["id"]): r for r in pantry_rows if r.get("id") is not None}
    norm_storage = (storage or "pantry").strip().lower()
    brand_key = (brand or "").lower()
    exp_key = expiry_date or None

    if explicit_id and str(explicit_id) in pantry_by_id:
        cand = pantry_by_id[str(explicit_id)]
        if (
            (cand.get("storage") or "pantry").strip().lower() == norm_storage
            and _clean_name(cand.get("brand_variant") or "").lower() == brand_key
            and (cand.get("expiry_date") or None) == exp_key
        ):
            return cand

    inc_family = None
    if incoming_mode == "exact" and incoming_unit:
        try:
            inc_family = dimension(incoming_unit)
        except QuantityError:
            inc_family = None

    candidates = [
        cand
        for cand in pantry_rows
        if identity(cand.get("name") or "") == identity(item_name)
        and (cand.get("storage") or "pantry").strip().lower() == norm_storage
    ]
    if not candidates:
        return None

    exact_batch = [
        cand
        for cand in candidates
        if _clean_name(cand.get("brand_variant") or "").lower() == brand_key
        and (cand.get("expiry_date") or None) == exp_key
    ]
    ordered_exact_batch = sorted(exact_batch, key=lambda c: (0 if _is_active_pantry_row(c) else 1))

    if inc_family:
        for cand in ordered_exact_batch:
            if _row_unit_family(cand) == inc_family:
                return cand
        # Merge into any unit-compatible active row in the same storage location when no conflicting brand was specified
        if not brand_key:
            ordered_all = sorted(candidates, key=lambda c: (0 if _is_active_pantry_row(c) else 1))
            for cand in ordered_all:
                if _row_unit_family(cand) == inc_family:
                    return cand
        for cand in ordered_exact_batch:
            if _row_unit_family(cand) is None and (cand.get("tracking_mode") or "") != "exact":
                return cand
        return None

    for cand in ordered_exact_batch:
        if _row_unit_family(cand) is None and (cand.get("tracking_mode") or "") != "exact":
            return cand
    return ordered_exact_batch[0] if ordered_exact_batch else None


@router.post("/shopping-list/transfer")
def transfer_shopping_items(body: ShoppingTransferRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = _supabase()

    pantry_rows = [row for row in (supabase.table("pantry_items").select("*").execute().data or []) if visible_to(row, user_id)]
    shop_rows = [row for row in (supabase.table("shopping_list").select("*").execute().data or []) if visible_to(row, user_id)]
    shop_by_id = {str(r["id"]): r for r in shop_rows}

    prepared_lines: list[tuple[dict, dict, Optional[dict]]] = []
    rpc_lines_payload: list[dict] = []
    needs_approx_to_exact_upgrade = False

    for line in body.lines:
        s_row = shop_by_id.get(str(line.shopping_item_id))
        raw_name = _clean_name(line.name or (s_row.get("name") if s_row else "") or "")
        raw_qty = line.quantity if line.quantity not in (None, "") else (
            s_row.get("purchase_quantity") if s_row and s_row.get("purchase_quantity") not in (None, "") else (s_row.get("quantity") if s_row else None)
        )
        raw_unit = line.unit or (s_row.get("purchase_unit") if s_row else None) or (s_row.get("unit") if s_row else None)
        raw_mode = line.tracking_mode or (s_row.get("tracking_mode") if s_row else None)
        raw_label = s_row.get("quantity_label") if s_row and line.quantity in (None, "") and line.tracking_mode != "approximate" else None

        if line.tracking_mode == "approximate" and line.quantity in (None, ""):
            raw_qty = None
            raw_unit = None
            raw_label = line.stock_status or "enough"

        try:
            parsed = parse_item_input(
                raw_name or "item",
                quantity=raw_qty,
                unit=raw_unit,
                quantity_label=raw_label,
                tracking_mode=raw_mode,
                stock_status=line.stock_status or "enough",
            )
        except QuantityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        item_name = parsed["name"]
        resolved_storage = line.storage or (s_row.get("storage") if s_row else None) or detect_storage(item_name)
        brand = _clean_name(line.brand_variant or (s_row.get("brand_variant") if s_row else "") or "") or None
        expiry = line.expiry_date or (s_row.get("expiry_date") if s_row else None) or None
        use_soon_flag = bool(line.use_soon) or _infer_use_soon(item_name, resolved_storage)  # type: ignore[arg-type]

        incoming = {
            "name": item_name,
            "tracking_mode": parsed["tracking_mode"],
            "quantity": parsed["quantity"],
            "unit": parsed["unit"],
            "stock_status": parsed["stock_status"] if parsed["stock_status"] in {"enough", "low", "out"} else "enough",
            "quantity_label": parsed["quantity_label"],
            "quantity_needs_review": parsed["quantity_needs_review"],
            "storage": resolved_storage,
            "brand_variant": brand,
            "expiry_date": expiry,
            "use_soon": use_soon_flag,
        }
        target = _pick_pantry_target(
            pantry_rows,
            item_name=item_name,
            storage=resolved_storage,
            brand=brand,
            expiry_date=expiry,
            incoming_mode=incoming["tracking_mode"],
            incoming_unit=incoming["unit"],
            explicit_id=line.target_pantry_item_id,
        )
        if target is not None and target.get("tracking_mode") != "exact" and incoming["tracking_mode"] == "exact":
            needs_approx_to_exact_upgrade = True

        resolved_brand_for_rpc = brand if brand is not None else (target.get("brand_variant") if target else None)
        resolved_expiry_for_rpc = expiry if expiry is not None else (target.get("expiry_date") if target else None)

        prepared_lines.append((s_row, incoming, target))  # type: ignore[arg-type]
        rpc_lines_payload.append(
            {
                "shopping_item_id": line.shopping_item_id,
                "name": item_name,
                "tracking_mode": incoming["tracking_mode"],
                "quantity": incoming["quantity"],
                "unit": incoming["unit"],
                "stock_status": incoming["stock_status"],
                "brand_variant": resolved_brand_for_rpc,
                "storage": resolved_storage,
                "expiry_date": resolved_expiry_for_rpc,
                "use_soon": use_soon_flag,
                "target_pantry_item_id": str(target["id"]) if target and target.get("id") else None,
            }
        )

    # Try RPC first if available in database and no approximate->exact in-place upgrade is required.
    if not needs_approx_to_exact_upgrade:
        try:
            rpc_res = supabase.rpc(
                "shopping_transfer",
                {
                    "p_user_id": user_id,
                    "p_key": body.idempotency_key,
                    "p_lines": rpc_lines_payload,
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
            # RPC not present or failed, fall back to Python-level execution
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

    moved_ids = []
    updated_count = 0
    inserted_rows = []
    affected_rows = []
    deltas = []

    for s_row, incoming, preselected_target in prepared_lines:
        if not s_row:
            continue
        moved_ids.append(s_row["id"])
        target = _pick_pantry_target(
            pantry_rows,
            item_name=incoming["name"],
            storage=incoming["storage"],
            brand=incoming["brand_variant"],
            expiry_date=incoming["expiry_date"],
            incoming_mode=incoming["tracking_mode"],
            incoming_unit=incoming["unit"],
            explicit_id=str(preselected_target["id"]) if preselected_target and preselected_target.get("id") else None,
        )

        action, result = restock(
            target,
            incoming,
            user_id=user_id,
            allow_batch_merge=not bool(incoming.get("brand_variant")),
        )
        if not user_id:
            result.pop("user_id", None)
        if action == "add" and target and target.get("id"):
            updated = supabase.table("pantry_items").update({
                "quantity": result.get("quantity"),
                "unit": result.get("unit"),
                "tracking_mode": result.get("tracking_mode"),
                "stock_status": result.get("stock_status"),
                "quantity_label": result.get("quantity_label"),
                "use_soon": bool(target.get("use_soon")) or incoming["use_soon"],
            }).eq("id", target["id"]).execute().data or []
            target.update(updated[0] if updated else result)
            updated_count += 1
            affected_rows.append(dict(target))
            deltas.append({"pantry_item_id": target["id"], "op": "add"})
        elif action == "keep" and target:
            affected_rows.append(dict(target))
        else:
            ins = supabase.table("pantry_items").insert(result).execute().data or []
            if ins:
                inserted_rows.append(ins[0])
                pantry_rows.append(ins[0])
                affected_rows.append(ins[0])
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
        "items": affected_rows,
    }

