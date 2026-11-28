from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from schemas_pantry import (
    CookConfirmRequest,
    CookUndoRequest,
    DeficitShoppingRequest,
    MealPlanRequest,
    StockAmountRequest,
)
from services.inventory import confirm_cook, plan_meal, requirement_key, undo_cook, visible_to
from services.quantity import QuantityError, add_amounts, format_decimal, stock_fields_from_input, D

router = APIRouter()


def _supabase():
    from main import get_supabase

    return get_supabase()


def _user(user_id: Optional[str]) -> Optional[str]:
    text = (user_id or "").strip()
    return text or None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _owned_pantry(supabase, user_id: Optional[str]) -> list[dict]:
    rows = supabase.table("pantry_items").select("*").execute().data or []
    return [row for row in rows if visible_to(row, user_id)]


def _find_item(supabase, item_id: str, user_id: Optional[str]) -> dict:
    rows = supabase.table("pantry_items").select("*").eq("id", item_id).execute().data or []
    row = rows[0] if rows else None
    if row is None or not visible_to(row, user_id):
        raise HTTPException(status_code=404, detail="Pantry item not found.")
    return row


def _save_item(supabase, row: dict) -> dict:
    changes = {
        "tracking_mode": row.get("tracking_mode"),
        "quantity": row.get("quantity"),
        "unit": row.get("unit"),
        "stock_status": row.get("stock_status"),
        "quantity_label": row.get("quantity_label"),
        "quantity_needs_review": row.get("quantity_needs_review", False),
        "updated_at": _now(),
    }
    result = supabase.table("pantry_items").update(changes).eq("id", row["id"]).execute()
    return (result.data or [row])[0]


@router.post("/pantry/{item_id}/add-stock")
def add_stock_route(item_id: str, body: StockAmountRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    row = _find_item(supabase, item_id, user_id)
    if row.get("tracking_mode") != "exact" or row.get("quantity") in (None, "") or not row.get("unit"):
        raise HTTPException(status_code=409, detail="This item is not tracked with a number. Set the remaining amount instead of adding to it.")
    try:
        amount, unit = add_amounts(row["quantity"], row["unit"], body.quantity, body.unit)
    except QuantityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    row["quantity"] = amount
    row["unit"] = unit
    row["tracking_mode"] = "exact"
    row["stock_status"] = "out" if D(amount) == 0 else ("enough" if row.get("stock_status") == "out" else row.get("stock_status") or "enough")
    row["quantity_label"] = f"{amount} {unit}"
    return _save_item(supabase, row)


@router.post("/pantry/{item_id}/set-remaining")
def set_remaining_route(item_id: str, body: StockAmountRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    row = _find_item(supabase, item_id, user_id)
    try:
        fields = stock_fields_from_input({"tracking_mode": "exact", "quantity": body.quantity, "unit": body.unit})
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row.update(fields)
    return _save_item(supabase, row)


@router.post("/pantry/{item_id}/mark-out")
def mark_out_route(item_id: str, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    row = _find_item(supabase, item_id, user_id)
    if row.get("tracking_mode") == "exact" and row.get("unit"):
        row["quantity"] = "0"
        row["stock_status"] = "out"
        row["quantity_label"] = f"0 {row['unit']}"
    else:
        row["tracking_mode"] = "approximate"
        row["quantity"] = None
        row["unit"] = None
        row["stock_status"] = "out"
        row["quantity_label"] = "out"
    return _save_item(supabase, row)


@router.post("/pantry/quantity-check")
def quantity_check(body: MealPlanRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    pantry = _owned_pantry(_supabase(), user_id)
    ingredients = [item.model_dump() for item in body.ingredients]
    return plan_meal(ingredients, pantry, body.recipe_servings, body.servings, user_id)


@router.post("/pantry/cook/preview")
def cook_preview(body: MealPlanRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    pantry = _owned_pantry(_supabase(), user_id)
    plan = plan_meal([item.model_dump() for item in body.ingredients], pantry, body.recipe_servings, body.servings, user_id)
    for line in plan["lines"]:
        if line["tracking_mode"] == "exact" and line.get("required_quantity"):
            line["proposed_usage"] = line["required_quantity"]
            line["proposed_unit"] = line["required_unit"]
        else:
            line["proposed_usage"] = None
            line["proposed_unit"] = None
        line["approximate_status"] = "unchanged"
    return plan


def _persist(supabase, items: list[dict], events: list[dict], result: dict) -> None:
    if result["status"] != "applied":
        return
    event = next(row for row in events if row.get("id") == result["event_id"])
    touched = {delta.get("pantry_item_id") for delta in (event.get("payload") or {}).get("deltas") or []}
    for item in items:
        if str(item.get("id")) not in {str(value) for value in touched}:
            continue
        _save_item(supabase, item)
    stored = supabase.table("inventory_events").select("*").eq("idempotency_key", event["idempotency_key"]).execute().data or []
    if not stored:
        supabase.table("inventory_events").insert(event).execute()


@router.post("/pantry/cook/confirm")
def cook_confirm(body: CookConfirmRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()

    # Try RPC first. A number is only a deduction when that pantry row is exact.
    owned = {str(row.get("id")): row for row in _owned_pantry(supabase, user_id)}
    lines_rpc = []
    for line in body.lines:
        row = owned.get(str(line.pantry_item_id))
        line_dict = {
            "pantry_item_id": line.pantry_item_id,
            "skip": line.skip or row is None,
        }
        if row and row.get("version") is not None and line.expected_quantity not in (None, ""):
            line_dict["expected_version"] = row.get("version")
        exact = row is not None and row.get("tracking_mode") == "exact"
        if exact and line.usage_quantity not in (None, ""):
            line_dict["op"] = "deduct"
            line_dict["quantity"] = line.usage_quantity
            line_dict["unit"] = line.usage_unit or row.get("unit")
        elif line.approximate_status and line.approximate_status != "unchanged":
            line_dict["op"] = "status"
            line_dict["status"] = line.approximate_status
        else:
            line_dict["op"] = "unchanged"
        lines_rpc.append(line_dict)

    try:
        rpc_res = supabase.rpc(
            "inventory_apply",
            {
                "p_user_id": user_id,
                "p_key": body.idempotency_key,
                "p_type": "cook_deduct",
                "p_lines": lines_rpc,
            },
        ).execute()
        if rpc_res.data:
            data = rpc_res.data
            if data.get("status") == "conflict":
                conflicts = data.get("conflicts") or []
                msg = conflicts[0].get("reason") if conflicts else "The pantry changed. Review it and try again."
                raise HTTPException(status_code=409, detail=msg)
            return {
                "status": data.get("status"),
                "event_id": data.get("event_id"),
                "items": data.get("items") or [],
            }
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        # RPC failed or not present, fall back to Python logic
        pass

    items = _owned_pantry(supabase, user_id)
    events = [
        row
        for row in (supabase.table("inventory_events").select("*").execute().data or [])
        if visible_to(row, user_id)
    ]
    try:
        result = confirm_cook(items, events, {"idempotency_key": body.idempotency_key, "lines": [line.model_dump() for line in body.lines]}, user_id)
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if result["status"] == "conflict":
        raise HTTPException(status_code=409, detail=result["conflicts"][0]["reason"] if result["conflicts"] else "The pantry changed. Review it and try again.")
    _persist(supabase, items, events, result)
    return {
        "status": result["status"],
        "event_id": result["event_id"],
        "items": [row for row in items if any(str(row.get("id")) == str(line.pantry_item_id) for line in body.lines)],
    }


@router.post("/pantry/cook/undo")
def cook_undo(body: CookUndoRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()

    # Try RPC first
    try:
        rpc_res = supabase.rpc(
            "inventory_undo",
            {
                "p_user_id": user_id,
                "p_event_id": body.event_id,
            },
        ).execute()
        if rpc_res.data:
            data = rpc_res.data
            if data.get("status") == "not_found":
                raise HTTPException(status_code=404, detail="That pantry update cannot be undone.")
            if data.get("status") == "conflict":
                conflicts = data.get("conflicts") or []
                msg = conflicts[0].get("reason") if conflicts else "Undo needs another look."
                raise HTTPException(status_code=409, detail=msg)
            return {"status": data.get("status"), "event_id": data.get("event_id")}
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        pass

    items = _owned_pantry(supabase, user_id)
    events = [
        row
        for row in (supabase.table("inventory_events").select("*").execute().data or [])
        if visible_to(row, user_id)
    ]
    try:
        result = undo_cook(items, events, body.event_id, user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if result["status"] == "conflict":
        raise HTTPException(status_code=409, detail=result["conflicts"][0]["reason"] if result["conflicts"] else "Undo needs another look.")
    _persist(supabase, items, events, result)
    return {"status": result["status"], "event_id": result["event_id"]}


@router.post("/shopping-list/from-deficits")
def add_deficits(body: DeficitShoppingRequest, x_user_id: Optional[str] = Header(default=None)):
    user_id = _user(x_user_id)
    supabase = _supabase()
    existing = [
        row
        for row in (supabase.table("shopping_list").select("*").execute().data or [])
        if visible_to(row, user_id)
    ]
    saved = []
    for line in body.lines:
        clean_name = " ".join((line.name or "").split())
        if not clean_name:
            continue
        key = requirement_key(body.recipe_id, body.servings, clean_name, line.required_unit, body.occasion_id, user_id)
        purchase_qty = line.purchase_quantity if line.purchase_quantity not in (None, "") else line.required_quantity
        purchase_unit = line.purchase_unit or line.required_unit

        is_exact = False
        dec_purchase = None
        dec_required = None
        if purchase_qty not in (None, ""):
            try:
                dec_purchase = D(purchase_qty)
                dec_required = D(line.required_quantity if line.required_quantity not in (None, "") else purchase_qty)
                is_exact = True
            except QuantityError:
                is_exact = False

        match = next((row for row in existing if row.get("requirement_key") == key and not row.get("checked")), None)
        if match and not body.combine and not body.occasion_id:
            if is_exact and dec_purchase is not None and dec_required is not None:
                match["required_quantity"] = format_decimal(dec_required)
                match["required_unit"] = line.required_unit
                match["purchase_quantity"] = format_decimal(dec_purchase)
                match["purchase_unit"] = purchase_unit
                match["quantity_label"] = f"{match['purchase_quantity']} {purchase_unit}".strip()
                match["tracking_mode"] = "exact"
            else:
                match["quantity_label"] = str(purchase_qty or line.required_quantity or "enough")
                match["tracking_mode"] = "approximate"
            match["recipe_servings"] = body.servings
            updated = supabase.table("shopping_list").update(
                {
                    "required_quantity": match.get("required_quantity"),
                    "required_unit": match.get("required_unit"),
                    "purchase_quantity": match.get("purchase_quantity"),
                    "purchase_unit": match.get("purchase_unit"),
                    "quantity_label": match["quantity_label"],
                    "tracking_mode": match["tracking_mode"],
                    "recipe_servings": body.servings,
                }
            ).eq("id", match["id"]).execute()
            saved.extend(updated.data or [match])
            continue
        if match and body.combine and is_exact and dec_required is not None:
            try:
                total, unit = add_amounts(match.get("required_quantity"), match.get("required_unit"), str(dec_required), line.required_unit)
                match["required_quantity"] = total
                match["required_unit"] = unit
                match["purchase_quantity"] = total
                match["purchase_unit"] = unit
                match["quantity_label"] = f"{total} {unit}".strip()
                updated = supabase.table("shopping_list").update(
                    {
                        "required_quantity": total,
                        "required_unit": unit,
                        "purchase_quantity": total,
                        "purchase_unit": unit,
                        "quantity_label": match["quantity_label"],
                    }
                ).eq("id", match["id"]).execute()
                saved.extend(updated.data or [match])
                continue
            except QuantityError:
                pass

        if is_exact and dec_purchase is not None and dec_required is not None:
            row = {
                "name": clean_name,
                "quantity_label": f"{format_decimal(dec_purchase)} {purchase_unit}".strip() if purchase_unit else format_decimal(dec_purchase),
                "required_quantity": format_decimal(dec_required),
                "required_unit": line.required_unit,
                "purchase_quantity": format_decimal(dec_purchase),
                "purchase_unit": purchase_unit,
                "tracking_mode": "exact",
                "requirement_key": key,
                "recipe_servings": body.servings,
                "source_recipe_id": body.recipe_id,
                "checked": False,
            }
        else:
            row = {
                "name": clean_name,
                "quantity_label": str(purchase_qty or line.required_quantity or "enough"),
                "required_quantity": None,
                "required_unit": line.required_unit,
                "purchase_quantity": None,
                "purchase_unit": purchase_unit,
                "tracking_mode": "approximate",
                "requirement_key": key,
                "recipe_servings": body.servings,
                "source_recipe_id": body.recipe_id,
                "checked": False,
            }
        if user_id:
            row["user_id"] = user_id
        inserted = supabase.table("shopping_list").insert(row).execute().data or []
        existing.extend(inserted)
        saved.extend(inserted)
    return {"items": saved}
