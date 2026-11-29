from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException

from auth import get_current_user_id
from schemas_pantry import (
    CookConfirmRequest,
    CookUndoRequest,
    DeficitShoppingRequest,
    MealPlanRequest,
    StockAmountRequest,
)
from services.inventory import confirm_cook, plan_meal, requirement_key, undo_cook, visible_to
from services.pantry_parser import detect_storage
from services.quantity import (
    QuantityError,
    add_amounts,
    canonical_unit,
    format_decimal,
    normalize_storage_amount,
    parse_item_input,
    stock_fields_from_input,
    D,
)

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
def add_stock_route(item_id: str, body: StockAmountRequest, user_id: Optional[str] = Depends(get_current_user_id)):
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
def set_remaining_route(item_id: str, body: StockAmountRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    supabase = _supabase()
    row = _find_item(supabase, item_id, user_id)
    try:
        fields = stock_fields_from_input({"tracking_mode": "exact", "quantity": body.quantity, "unit": body.unit})
    except QuantityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row.update(fields)
    return _save_item(supabase, row)


@router.post("/pantry/{item_id}/mark-out")
def mark_out_route(item_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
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
def quantity_check(body: MealPlanRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    pantry = _owned_pantry(_supabase(), user_id)
    ingredients = [item.model_dump() for item in body.ingredients]
    return plan_meal(ingredients, pantry, body.recipe_servings, body.servings, user_id)


@router.post("/pantry/cook/preview")
def cook_preview(body: MealPlanRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    pantry = _owned_pantry(_supabase(), user_id)
    plan = plan_meal([item.model_dump() for item in body.ingredients], pantry, body.recipe_servings, body.servings, user_id)
    for line in plan["lines"]:
        if line["tracking_mode"] == "exact" and not line.get("unit_mismatch") and line.get("required_quantity"):
            prop_qty, prop_unit = normalize_storage_amount(
                line["required_quantity"],
                line["required_unit"] or line.get("available_unit") or "",
            )
            line["proposed_usage"] = prop_qty
            line["proposed_unit"] = prop_unit
        else:
            line["proposed_usage"] = None
            line["proposed_unit"] = line.get("available_unit") if line["tracking_mode"] == "exact" else None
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
def cook_confirm(body: CookConfirmRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    effective_key = (body.cook_event_id or body.idempotency_key or "").strip()
    if not effective_key:
        raise HTTPException(status_code=422, detail="A cook_event_id is required to confirm deductions.")
    supabase = _supabase()

    owned_rows = _owned_pantry(supabase, user_id)
    owned = {str(row.get("id")): row for row in owned_rows}
    pre_snapshots = [
        {
            "pantry_item_id": row.get("id"),
            "tracking_mode": row.get("tracking_mode") or (
                "exact" if row.get("quantity") not in (None, "") and row.get("unit") else "approximate"
            ),
            "quantity": str(row.get("quantity")) if row.get("quantity") not in (None, "") else None,
            "unit": row.get("unit"),
            "stock_status": row.get("stock_status"),
            "quantity_label": row.get("quantity_label"),
        }
        for line in body.lines
        if not line.skip and (row := owned.get(str(line.pantry_item_id))) is not None
    ]

    # Try RPC first. A number is only a deduction when that pantry row is exact.
    lines_rpc = []
    has_exact_status_override = False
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
            raw_usage_unit = line.usage_unit or row.get("unit")
            try:
                norm_usage_qty, norm_usage_unit = normalize_storage_amount(line.usage_quantity, raw_usage_unit)
            except QuantityError:
                norm_usage_qty, norm_usage_unit = line.usage_quantity, raw_usage_unit
            line_dict["op"] = "deduct"
            line_dict["quantity"] = norm_usage_qty
            line_dict["unit"] = norm_usage_unit
        elif exact and line.approximate_status in {"low", "out"}:
            has_exact_status_override = True
            line_dict["op"] = "unchanged"
        elif line.approximate_status and line.approximate_status != "unchanged":
            line_dict["op"] = "status"
            line_dict["status"] = line.approximate_status
        else:
            line_dict["op"] = "unchanged"
        lines_rpc.append(line_dict)

    if not has_exact_status_override:
        try:
            rpc_res = supabase.rpc(
                "inventory_apply",
                {
                    "p_user_id": user_id,
                    "p_key": effective_key,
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
                rpc_event_id = data.get("event_id") or effective_key
                if data.get("status") == "applied" and pre_snapshots:
                    try:
                        ev_rows = (
                            supabase.table("inventory_events")
                            .select("*")
                            .eq("id", rpc_event_id)
                            .execute()
                            .data
                            or []
                        )
                        if ev_rows:
                            merged_payload = {**(ev_rows[0].get("payload") or {}), "snapshots": pre_snapshots}
                            supabase.table("inventory_events").update({"payload": merged_payload}).eq("id", rpc_event_id).execute()
                    except Exception:
                        pass
                return {
                    "status": data.get("status"),
                    "event_id": rpc_event_id,
                    "cook_event_id": rpc_event_id,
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
        result = confirm_cook(
            items,
            events,
            {
                "idempotency_key": effective_key,
                "cook_event_id": body.cook_event_id or effective_key,
                "lines": [line.model_dump() for line in body.lines],
            },
            user_id,
        )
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
        "cook_event_id": result["event_id"],
        "items": [row for row in items if any(str(row.get("id")) == str(line.pantry_item_id) for line in body.lines)],
    }


def _execute_cook_undo(cook_event_id: str, user_id: Optional[str]) -> dict:
    clean_id = (cook_event_id or "").strip()
    if not clean_id:
        raise HTTPException(status_code=422, detail="A cook_event_id is required to undo.")
    supabase = _supabase()

    # Resolve real event UUID if caller passed idempotency_key / cook_event_id
    resolved_rpc_id = clean_id
    try:
        ev_rows = [
            row
            for row in (supabase.table("inventory_events").select("*").execute().data or [])
            if visible_to(row, user_id)
            and (str(row.get("id")) == clean_id or str(row.get("idempotency_key")) == clean_id)
            and row.get("event_type") != "cook_undo"
        ]
        if ev_rows and ev_rows[0].get("id"):
            resolved_rpc_id = str(ev_rows[0]["id"])
    except Exception:
        pass

    # Try RPC first
    try:
        rpc_res = supabase.rpc(
            "inventory_undo",
            {
                "p_user_id": user_id,
                "p_event_id": resolved_rpc_id,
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
            return {
                "status": data.get("status"),
                "event_id": data.get("event_id"),
                "cook_event_id": resolved_rpc_id,
                "items": _owned_pantry(supabase, user_id),
            }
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
        result = undo_cook(items, events, clean_id, user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if result["status"] == "conflict":
        raise HTTPException(status_code=409, detail=result["conflicts"][0]["reason"] if result["conflicts"] else "Undo needs another look.")
    _persist(supabase, items, events, result)
    return {
        "status": result["status"],
        "event_id": result["event_id"],
        "cook_event_id": resolved_rpc_id,
        "items": items,
    }


@router.post("/pantry/cook/undo")
def cook_undo(body: CookUndoRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    return _execute_cook_undo(body.event_id, user_id)


@router.post("/inventory/cook-events/{cook_event_id}/undo")
def cook_event_undo(cook_event_id: str, user_id: Optional[str] = Depends(get_current_user_id)):
    return _execute_cook_undo(cook_event_id, user_id)


@router.post("/shopping-list/from-deficits")
def add_deficits(body: DeficitShoppingRequest, user_id: Optional[str] = Depends(get_current_user_id)):
    from routes_shopping import filter_recipe_shopping_lines

    filtered_dicts = filter_recipe_shopping_lines([item.model_dump() for item in body.lines])
    if not filtered_dicts:
        return {"items": []}

    supabase = _supabase()
    existing = [
        row
        for row in (supabase.table("shopping_list").select("*").execute().data or [])
        if visible_to(row, user_id)
    ]
    source_recipe_id = (body.recipe_id or "").strip() or None
    saved = []
    for line_dict in filtered_dicts:
        raw_name = " ".join((line_dict.get("name") or "").split())
        if not raw_name:
            continue
        raw_req_qty = line_dict.get("required_quantity")
        raw_req_unit = line_dict.get("required_unit")
        raw_purchase_qty = line_dict.get("purchase_quantity")
        if raw_purchase_qty in (None, ""):
            raw_purchase_qty = raw_req_qty
        raw_purchase_unit = line_dict.get("purchase_unit") or raw_req_unit
        try:
            parsed = parse_item_input(raw_name, quantity=raw_purchase_qty, unit=raw_purchase_unit)
        except QuantityError:
            parsed = {
                "name": raw_name,
                "tracking_mode": "approximate",
                "quantity": None,
                "unit": canonical_unit(raw_purchase_unit),
                "quantity_label": str(raw_purchase_qty or "enough"),
            }
        clean_name = parsed["name"]
        req_unit = canonical_unit(raw_req_unit) or parsed["unit"]
        purchase_unit = canonical_unit(raw_purchase_unit) or parsed["unit"]

        is_exact = False
        dec_purchase = None
        dec_required = None
        eff_purchase_qty = raw_purchase_qty if raw_purchase_qty not in (None, "") else parsed["quantity"]
        if eff_purchase_qty not in (None, "") and purchase_unit:
            try:
                norm_pq, norm_pu = normalize_storage_amount(eff_purchase_qty, purchase_unit)
                dec_purchase = D(norm_pq)
                purchase_unit = norm_pu
                eff_req_qty = raw_req_qty if raw_req_qty not in (None, "") else eff_purchase_qty
                norm_rq, norm_ru = normalize_storage_amount(eff_req_qty, req_unit or norm_pu)
                dec_required = D(norm_rq)
                req_unit = norm_ru
                is_exact = True
            except QuantityError:
                is_exact = False

        key = requirement_key(source_recipe_id or "manual", body.servings, clean_name, req_unit, body.occasion_id, user_id)

        match = next((row for row in existing if row.get("requirement_key") == key and not row.get("checked")), None)
        if match and not body.combine and not body.occasion_id:
            if is_exact and dec_purchase is not None and dec_required is not None:
                match["required_quantity"] = format_decimal(dec_required)
                match["required_unit"] = req_unit
                match["purchase_quantity"] = format_decimal(dec_purchase)
                match["purchase_unit"] = purchase_unit
                match["quantity"] = format_decimal(dec_purchase)
                match["unit"] = purchase_unit
                match["quantity_label"] = f"{match['purchase_quantity']} {purchase_unit}".strip()
                match["tracking_mode"] = "exact"
            else:
                match["quantity_label"] = str(raw_purchase_qty or raw_req_qty or parsed["quantity_label"] or "enough")
                match["tracking_mode"] = "approximate"
            match["recipe_servings"] = body.servings
            updated = supabase.table("shopping_list").update(
                {
                    "required_quantity": match.get("required_quantity"),
                    "required_unit": match.get("required_unit"),
                    "purchase_quantity": match.get("purchase_quantity"),
                    "purchase_unit": match.get("purchase_unit"),
                    "quantity": match.get("quantity"),
                    "unit": match.get("unit"),
                    "quantity_label": match["quantity_label"],
                    "tracking_mode": match["tracking_mode"],
                    "recipe_servings": body.servings,
                }
            ).eq("id", match["id"]).execute()
            saved.extend(updated.data or [match])
            continue
        if match and body.combine and is_exact and dec_required is not None:
            try:
                total, unit = add_amounts(match.get("required_quantity"), match.get("required_unit"), str(dec_required), req_unit)
                match["required_quantity"] = total
                match["required_unit"] = unit
                match["purchase_quantity"] = total
                match["purchase_unit"] = unit
                match["quantity"] = total
                match["unit"] = unit
                match["quantity_label"] = f"{total} {unit}".strip()
                updated = supabase.table("shopping_list").update(
                    {
                        "required_quantity": total,
                        "required_unit": unit,
                        "purchase_quantity": total,
                        "purchase_unit": unit,
                        "quantity": total,
                        "unit": unit,
                        "quantity_label": match["quantity_label"],
                    }
                ).eq("id", match["id"]).execute()
                saved.extend(updated.data or [match])
                continue
            except QuantityError:
                pass

        item_storage = detect_storage(clean_name)
        if is_exact and dec_purchase is not None and dec_required is not None:
            row = {
                "name": clean_name,
                "quantity_label": f"{format_decimal(dec_purchase)} {purchase_unit}".strip() if purchase_unit else format_decimal(dec_purchase),
                "quantity": format_decimal(dec_purchase),
                "unit": purchase_unit,
                "required_quantity": format_decimal(dec_required),
                "required_unit": req_unit,
                "purchase_quantity": format_decimal(dec_purchase),
                "purchase_unit": purchase_unit,
                "tracking_mode": "exact",
                "storage": item_storage,
                "requirement_key": key,
                "recipe_servings": body.servings,
                "source_recipe_id": source_recipe_id,
                "checked": False,
            }
        else:
            row = {
                "name": clean_name,
                "quantity_label": str(raw_purchase_qty or raw_req_qty or parsed["quantity_label"] or "enough"),
                "quantity": None,
                "unit": None,
                "required_quantity": None,
                "required_unit": req_unit,
                "purchase_quantity": None,
                "purchase_unit": purchase_unit,
                "tracking_mode": "approximate",
                "storage": item_storage,
                "requirement_key": key,
                "recipe_servings": body.servings,
                "source_recipe_id": source_recipe_id,
                "checked": False,
            }
        if user_id:
            row["user_id"] = user_id
        inserted = supabase.table("shopping_list").insert(row).execute().data or []
        existing.extend(inserted)
        saved.extend(inserted)
    return {"items": saved}
