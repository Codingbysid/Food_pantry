"""Pantry changes that can be previewed, confirmed once, and undone.

Deduction happens only inside confirm_cook. A second call with the same key
returns the first result. Undo adds back the deducted amount; it does not
restore an old snapshot over later purchases.
"""

from typing import Optional
from uuid import uuid4

from services.identity import identity, matching_items
from services.quantity import (
    QuantityError,
    add_amounts,
    assess_stock,
    display_stock,
    format_decimal,
    parse_recipe_amount,
    same_batch,
    scale_amount,
    stock_fields_from_input,
    subtract_amounts,
    D,
)


def owner_of(row: dict) -> Optional[str]:
    value = row.get("user_id")
    if value in (None, ""):
        return None
    return str(value)


def visible_to(row: dict, user_id: Optional[str]) -> bool:
    return owner_of(row) == (str(user_id) if user_id else None)


def require_owner(row: dict, user_id: Optional[str]) -> None:
    if not visible_to(row, user_id):
        raise PermissionError("That pantry item belongs to someone else.")


def _sync_label(row: dict) -> dict:
    row["quantity_label"] = display_stock(row) if row.get("tracking_mode") == "exact" else (
        row.get("quantity_label") or row.get("stock_status") or "enough"
    )
    if row.get("tracking_mode") == "exact":
        row["quantity_label"] = f"{row['quantity']} {row['unit']}"
    return row


def add_stock(row: dict, quantity, unit: str, user_id: Optional[str] = None) -> dict:
    require_owner(row, user_id)
    if row.get("tracking_mode") != "exact" or row.get("quantity") in (None, "") or not row.get("unit"):
        raise QuantityError("This item is not tracked with a number. Set the remaining amount instead of adding to it.")
    amount, resolved = add_amounts(row["quantity"], row["unit"], quantity, unit)
    row["quantity"] = amount
    row["unit"] = resolved
    if D(amount) == 0:
        row["stock_status"] = "out"
    elif row.get("stock_status") == "out":
        row["stock_status"] = "enough"
    _sync_label(row)
    return row


def set_remaining(row: dict, quantity, unit: str, user_id: Optional[str] = None) -> dict:
    require_owner(row, user_id)
    fields = stock_fields_from_input({"tracking_mode": "exact", "quantity": quantity, "unit": unit, "stock_status": row.get("stock_status")})
    row.update(fields)
    return row


def set_approximate(row: dict, status: str, user_id: Optional[str] = None) -> dict:
    require_owner(row, user_id)
    if status not in {"enough", "low", "out"}:
        raise QuantityError("Choose enough, low, or out.")
    row["tracking_mode"] = "approximate"
    row["quantity"] = None
    row["unit"] = None
    row["stock_status"] = status
    row["quantity_needs_review"] = False
    row["quantity_label"] = status
    return row


def mark_out(row: dict, user_id: Optional[str] = None) -> dict:
    require_owner(row, user_id)
    if row.get("tracking_mode") == "exact" and row.get("unit"):
        row["quantity"] = "0"
        row["stock_status"] = "out"
        row["quantity_label"] = f"0 {row['unit']}"
        return row
    return set_approximate(row, "out", user_id)


def _line_requirement(ingredient: dict, recipe_servings, chosen_servings) -> Optional[tuple[str, str]]:
    parsed = parse_recipe_amount(ingredient.get("quantity"), ingredient.get("unit"))
    if parsed is None:
        return None
    if chosen_servings is None or recipe_servings is None or str(chosen_servings) == str(recipe_servings):
        return parsed
    try:
        return scale_amount(parsed[0], parsed[1], recipe_servings, chosen_servings)
    except QuantityError:
        return None


def plan_meal(ingredients: list[dict], pantry: list[dict], recipe_servings, chosen_servings, user_id: Optional[str] = None) -> dict:
    """Scale ingredient amounts only. Steps, heat, and timing stay as written."""
    visible = [row for row in pantry if visible_to(row, user_id)]
    totals: dict[str, dict] = {}
    order: list[str] = []
    for ingredient in ingredients:
        name = (ingredient.get("name") or "").strip()
        if not name:
            continue
        key = identity(name)
        if key not in totals:
            totals[key] = {
                "name": name,
                "role": ingredient.get("role") or "core",
                "required": None,
                "unparsed": False,
                "scaled": False,
            }
            order.append(key)
        required = _line_requirement(ingredient, recipe_servings, chosen_servings)
        slot = totals[key]
        if required is None:
            slot["unparsed"] = True
            continue
        if slot["required"] is None:
            slot["required"] = required
        else:
            try:
                slot["required"] = add_amounts(slot["required"][0], slot["required"][1], required[0], required[1])
            except QuantityError:
                slot["unparsed"] = True
        if chosen_servings is not None and recipe_servings is not None and str(chosen_servings) != str(recipe_servings):
            slot["scaled"] = True

    lines = []
    for key in order:
        slot = totals[key]
        owned = matching_items(slot["name"], visible)
        if slot["unparsed"]:
            assessment = assess_stock(None, owned)
        else:
            assessment = assess_stock(slot["required"], owned)
        batch = assessment.get("batch")
        required = None if slot["unparsed"] else slot["required"]
        batch_mode = None
        avail_q = None
        avail_u = None
        if batch:
            batch_mode = batch.get("tracking_mode")
            if (not batch_mode or batch_mode != "exact") and batch.get("quantity") not in (None, "") and batch.get("unit"):
                batch_mode = "exact"
            else:
                batch_mode = batch_mode or "approximate"
            if assessment.get("available"):
                avail_q = assessment["available"]["quantity"]
                avail_u = assessment["available"]["unit"]
            elif batch.get("quantity") not in (None, ""):
                avail_q = str(batch["quantity"])
                avail_u = batch.get("unit")

        lines.append(
            {
                "ingredient": slot["name"],
                "role": slot["role"],
                "state": assessment["state"],
                "detail": assessment["detail"],
                "required_quantity": None if not required else required[0],
                "required_unit": None if not required else required[1],
                "pantry_item_id": None if not batch else batch.get("id"),
                "available_quantity": avail_q,
                "available_unit": avail_u,
                "shortfall_quantity": None if not assessment.get("shortfall") else assessment["shortfall"]["quantity"],
                "shortfall_unit": None if not assessment.get("shortfall") else assessment["shortfall"]["unit"],
                "tracking_mode": batch_mode,
                "stock_status": None if not batch else batch.get("stock_status"),
                "scaled": slot["scaled"] and not slot["unparsed"],
            }
        )
    ready = not any(
        line["role"] != "garnish" and line["state"] != "enough"
        for line in lines
    )
    return {
        "servings": chosen_servings,
        "recipe_servings": recipe_servings,
        "ready": ready,
        "state": "ready" if ready else "check_quantities",
        "unscaled": ["step timing", "oven temperature"],
        "lines": lines,
    }


def scale_recipe(recipe: dict, chosen_servings) -> dict:
    """Copy the recipe with scaled ingredient amounts. Steps, heat, and timing are unchanged."""
    ingredients = []
    for ingredient in recipe.get("ingredients") or []:
        copied = dict(ingredient)
        parsed = parse_recipe_amount(ingredient.get("quantity"), ingredient.get("unit"))
        if parsed is not None and recipe.get("servings") not in (None, chosen_servings):
            try:
                amount, unit = scale_amount(parsed[0], parsed[1], recipe.get("servings"), chosen_servings)
            except QuantityError:
                amount, unit = parsed
            else:
                copied["quantity"] = amount
                copied["unit"] = unit
        ingredients.append(copied)
    return {
        **recipe,
        "ingredients": ingredients,
        "steps": [dict(step) for step in (recipe.get("steps") or [])],
    }


def requirement_key(recipe_id: str, servings, name: str, unit: Optional[str], occasion_id: Optional[str], user_id: Optional[str]) -> str:
    parts = [
        str(user_id or "household"),
        str(recipe_id),
        str(servings),
        identity(name),
        unit or "unspecified",
    ]
    if occasion_id:
        parts.append(str(occasion_id))
    return ":".join(parts)


def _find_event(events: list[dict], key: str) -> Optional[dict]:
    for event in events:
        if event.get("idempotency_key") == key and event.get("status") == "applied":
            return event
    return None


def confirm_cook(items: list[dict], events: list[dict], command: dict, user_id: Optional[str] = None) -> dict:
    """Apply every line or none. Same idempotency key never deducts twice."""
    key = (command.get("idempotency_key") or "").strip()
    if not key:
        raise QuantityError("A confirmation needs an idempotency key.")
    prior = _find_event(events, key)
    if prior:
        return {"status": "already_applied", "event_id": prior.get("id"), "items": items, "conflicts": []}

    by_id = {str(row.get("id")): row for row in items}
    conflicts = []
    planned = []
    for line in command.get("lines") or []:
        if line.get("skip"):
            continue
        item_id = str(line.get("pantry_item_id") or "")
        row = by_id.get(item_id)
        if row is None or not visible_to(row, user_id):
            conflicts.append({"pantry_item_id": item_id, "reason": "That pantry item is not available."})
            continue
        expected = line.get("expected_quantity")
        if row.get("tracking_mode") == "exact" and expected not in (None, ""):
            if format_decimal(D(row.get("quantity"))) != format_decimal(D(expected)):
                conflicts.append({"pantry_item_id": item_id, "reason": "The amount on hand changed. Review it before updating the pantry."})
                continue
        if row.get("tracking_mode") != "exact":
            status = line.get("approximate_status")
            if status in (None, "", "unchanged"):
                planned.append({"id": item_id, "kind": "unchanged"})
                continue
            if status not in {"enough", "low", "out"}:
                conflicts.append({"pantry_item_id": item_id, "reason": "Choose enough, low, or out."})
                continue
            planned.append({"id": item_id, "kind": "status", "status": status, "previous": row.get("stock_status") or row.get("quantity_label")})
            continue
        usage = line.get("usage_quantity")
        usage_unit = line.get("usage_unit") or row.get("unit")
        if usage in (None, ""):
            planned.append({"id": item_id, "kind": "unchanged"})
            continue
        try:
            remaining, unit = subtract_amounts(row["quantity"], row["unit"], usage, usage_unit)
        except QuantityError as exc:
            conflicts.append({"pantry_item_id": item_id, "reason": str(exc)})
            continue
        planned.append(
            {
                "id": item_id,
                "kind": "deduct",
                "usage_quantity": format_decimal(D(usage)),
                "usage_unit": usage_unit,
                "remaining_quantity": remaining,
                "remaining_unit": unit,
                "previous_quantity": str(row.get("quantity")),
                "previous_unit": row.get("unit"),
            }
        )

    if conflicts:
        return {"status": "conflict", "event_id": None, "items": items, "conflicts": conflicts}

    deltas = []
    for change in planned:
        row = by_id[change["id"]]
        if change["kind"] == "unchanged":
            continue
        if change["kind"] == "status":
            set_approximate(row, change["status"], user_id)
            deltas.append({"pantry_item_id": change["id"], "kind": "status", "previous_status": change["previous"], "status": change["status"]})
            continue
        row["quantity"] = change["remaining_quantity"]
        row["unit"] = change["remaining_unit"]
        row["tracking_mode"] = "exact"
        row["stock_status"] = "out" if D(change["remaining_quantity"]) == 0 else row.get("stock_status") or "enough"
        if row["stock_status"] == "out" and D(change["remaining_quantity"]) > 0:
            row["stock_status"] = "enough"
        if D(change["remaining_quantity"]) > 0 and row.get("stock_status") == "out":
            row["stock_status"] = "enough"
        _sync_label(row)
        deltas.append(
            {
                "pantry_item_id": change["id"],
                "kind": "deduct",
                "quantity": change["usage_quantity"],
                "unit": change["usage_unit"],
            }
        )

    event = {
        "id": command.get("event_id") or str(uuid4()),
        "idempotency_key": key,
        "event_type": "cook_deduct",
        "status": "applied",
        "user_id": user_id,
        "compensates_event_id": None,
        "payload": {"deltas": deltas},
    }
    events.append(event)
    return {"status": "applied", "event_id": event["id"], "items": items, "conflicts": []}


def undo_cook(items: list[dict], events: list[dict], event_id: str, user_id: Optional[str] = None) -> dict:
    """Add back what that cook used. Later purchases stay in the balance."""
    undo_key = f"undo:{event_id}"
    prior = _find_event(events, undo_key)
    if prior:
        return {"status": "already_applied", "event_id": prior.get("id"), "items": items, "conflicts": []}
    source = next((event for event in events if str(event.get("id")) == str(event_id) and event.get("status") == "applied"), None)
    if source is None or not visible_to(source, user_id):
        raise PermissionError("That pantry update cannot be undone.")
    if any(event.get("compensates_event_id") == source.get("id") and event.get("status") == "applied" for event in events):
        return {"status": "already_applied", "event_id": None, "items": items, "conflicts": []}

    by_id = {str(row.get("id")): row for row in items}
    conflicts = []
    deltas = (source.get("payload") or {}).get("deltas") or []
    for delta in deltas:
        row = by_id.get(str(delta.get("pantry_item_id")))
        if row is None or not visible_to(row, user_id):
            conflicts.append({"pantry_item_id": delta.get("pantry_item_id"), "reason": "The pantry item is gone, so this undo was not applied."})
            continue
        if delta.get("kind") == "status":
            current = (row.get("stock_status") or row.get("quantity_label") or "").lower()
            if current != (delta.get("status") or "").lower():
                conflicts.append({"pantry_item_id": row["id"], "reason": "The status changed after cooking. Undo was not applied."})
        elif row.get("tracking_mode") != "exact":
            conflicts.append({"pantry_item_id": row["id"], "reason": "This item is no longer an exact amount. Undo was not applied."})
    if conflicts:
        return {"status": "conflict", "event_id": None, "items": items, "conflicts": conflicts}

    for delta in deltas:
        row = by_id[str(delta["pantry_item_id"])]
        if delta.get("kind") == "status":
            set_approximate(row, delta.get("previous_status") or "enough", user_id)
            continue
        amount, unit = add_amounts(row["quantity"], row["unit"], delta["quantity"], delta["unit"])
        row["quantity"] = amount
        row["unit"] = unit
        if D(amount) > 0 and row.get("stock_status") == "out":
            row["stock_status"] = "enough"
        _sync_label(row)

    event = {
        "id": str(uuid4()),
        "idempotency_key": undo_key,
        "event_type": "cook_undo",
        "status": "applied",
        "user_id": user_id,
        "compensates_event_id": source.get("id"),
        "payload": {"undo_of": source.get("id")},
    }
    events.append(event)
    return {"status": "applied", "event_id": event["id"], "items": items, "conflicts": []}


def restock(existing: Optional[dict], incoming: dict, user_id: Optional[str] = None) -> tuple[str, Optional[dict]]:
    """Add a purchase onto a compatible exact batch. Never overwrite a number with another number."""
    if existing is not None:
        require_owner(existing, user_id)
    incoming_user = incoming.get("user_id", user_id)
    if user_id and incoming_user and str(incoming_user) != str(user_id):
        raise PermissionError("That purchase belongs to someone else.")
    fields = stock_fields_from_input(incoming)
    if existing is None or not same_batch(existing, incoming):
        created = {"user_id": user_id, **incoming, **fields}
        return "insert", created
    if existing.get("tracking_mode") == "exact" and fields["tracking_mode"] == "exact":
        try:
            amount, unit = add_amounts(existing["quantity"], existing["unit"], fields["quantity"], fields["unit"])
        except QuantityError:
            created = {"user_id": user_id, **incoming, **fields}
            return "insert", created
        existing["quantity"] = amount
        existing["unit"] = unit
        existing["tracking_mode"] = "exact"
        if existing.get("stock_status") == "out" and D(amount) > 0:
            existing["stock_status"] = "enough"
        _sync_label(existing)
        return "add", existing
    if existing.get("tracking_mode") != "exact" and fields["tracking_mode"] == "exact":
        existing["quantity"] = fields["quantity"]
        existing["unit"] = fields["unit"]
        existing["tracking_mode"] = "exact"
        existing["stock_status"] = fields["stock_status"]
        _sync_label(existing)
        return "add", existing
    if existing.get("tracking_mode") != "exact" and fields["tracking_mode"] != "exact":
        existing["stock_status"] = fields["stock_status"]
        _sync_label(existing)
        return "add", existing
    return "keep", existing
