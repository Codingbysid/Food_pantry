"""Pantry changes that can be previewed, confirmed once, and undone.

Deduction happens only inside confirm_cook. A second call with the same key
returns the first result. Undo adds back the deducted amount; it does not
restore an old snapshot over later purchases.
"""

from typing import Optional
from uuid import uuid4

from services.identity import (
    family_matching_items,
    identity,
    is_non_purchasable,
    is_optional_ingredient,
    matching_items,
)
from services.quantity import (
    QuantityError,
    add_amounts,
    assess_stock,
    display_stock,
    estimate_spice_grams,
    format_decimal,
    from_base,
    has_incompatible_measured_unit,
    is_unspecified_quantity,
    parse_recipe_amount,
    parse_recipe_amount_details,
    same_batch,
    scale_amount,
    stock_fields_from_input,
    subtract_amounts,
    to_base,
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


def compute_shortfall(available_qty, available_unit: Optional[str], usage_qty, usage_unit: Optional[str]) -> Optional[dict]:
    """Return shortfall breakdown when usage exceeds available stock in the same unit family."""
    if available_qty in (None, "") or not available_unit or usage_qty in (None, "") or not usage_unit:
        return None
    try:
        avail_base, avail_family = to_base(available_qty, available_unit)
        usage_base, usage_family = to_base(usage_qty, usage_unit)
    except QuantityError:
        return None
    if avail_family != usage_family or usage_base <= avail_base:
        return None
    amt, unit = from_base(usage_base - avail_base, avail_family)
    qty_str = format_decimal(amt)
    return {"quantity": qty_str, "unit": unit, "display": f"{qty_str} {unit}"}


def _scale_pair(pair: Optional[tuple[str, str]], recipe_servings, chosen_servings) -> Optional[tuple[str, str]]:
    if pair is None:
        return None
    if chosen_servings is None or recipe_servings is None or str(chosen_servings) == str(recipe_servings):
        return pair
    try:
        return scale_amount(pair[0], pair[1], recipe_servings, chosen_servings)
    except QuantityError:
        return None


def _line_requirement(ingredient: dict, recipe_servings, chosen_servings) -> Optional[tuple[str, str]]:
    parsed = parse_recipe_amount(ingredient.get("quantity"), ingredient.get("unit"))
    return _scale_pair(parsed, recipe_servings, chosen_servings)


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
        details = parse_recipe_amount_details(ingredient.get("quantity"), ingredient.get("unit"))
        if key not in totals:
            totals[key] = {
                "name": name,
                "role": ingredient.get("role") or "core",
                "display_quantity": details.get("display_quantity"),
                "required": None,
                "fallback_estimate": None,
                "unparsed": False,
                "is_unspecified": False,
                "has_unconvertible_unit": False,
                "scaled": False,
            }
            order.append(key)
        slot = totals[key]

        raw_est = (
            (details["estimated_amount"], details["estimated_unit"])
            if details.get("estimated_amount") and details.get("estimated_unit")
            else None
        )
        scaled_est = _scale_pair(raw_est, recipe_servings, chosen_servings)
        if scaled_est is not None:
            if slot["fallback_estimate"] is None:
                slot["fallback_estimate"] = scaled_est
            else:
                try:
                    slot["fallback_estimate"] = add_amounts(
                        slot["fallback_estimate"][0],
                        slot["fallback_estimate"][1],
                        scaled_est[0],
                        scaled_est[1],
                    )
                except QuantityError:
                    pass

        required = _line_requirement(ingredient, recipe_servings, chosen_servings)
        if required is None:
            slot["unparsed"] = True
            raw_qty = ingredient.get("quantity")
            raw_unit = ingredient.get("unit")
            if has_incompatible_measured_unit(raw_qty, raw_unit):
                slot["has_unconvertible_unit"] = True
            elif is_unspecified_quantity(raw_qty, raw_unit):
                slot["is_unspecified"] = True
            continue
        if slot["required"] is None:
            slot["required"] = required
        else:
            try:
                slot["required"] = add_amounts(slot["required"][0], slot["required"][1], required[0], required[1])
            except QuantityError:
                slot["unparsed"] = True
                slot["has_unconvertible_unit"] = True
        if chosen_servings is not None and recipe_servings is not None and str(chosen_servings) != str(recipe_servings):
            slot["scaled"] = True

    lines = []
    for key in order:
        slot = totals[key]
        required = None if slot["unparsed"] else slot["required"]
        non_purchasable = is_non_purchasable(slot["name"])
        is_optional = False if non_purchasable else is_optional_ingredient(slot["name"], slot["role"])

        if non_purchasable:
            lines.append(
                {
                    "ingredient": slot["name"],
                    "role": slot["role"],
                    "state": "enough",
                    "detail": "Tap or cooking water — not tracked in pantry.",
                    "required_quantity": None if not required else required[0],
                    "required_unit": None if not required else required[1],
                    "pantry_item_id": None,
                    "available_quantity": None,
                    "available_unit": None,
                    "shortfall_quantity": None,
                    "shortfall_unit": None,
                    "shortfall_amount": None,
                    "spice_estimate": None,
                    "tracking_mode": None,
                    "stock_status": None,
                    "scaled": slot["scaled"] and not slot["unparsed"],
                    "unit_mismatch": False,
                    "unknown_quantity": False,
                    "unspecified_quantity": False,
                    "warnings": [],
                    "current_stock": "Tap / cooking liquid",
                    "projected_quantity": None,
                    "projected_unit": None,
                    "projected_stock": "Not tracked",
                    "non_purchasable": True,
                    "is_optional": False,
                    "default_selected_for_shopping": False,
                    "swap_with": None,
                    "swap_pantry_item_id": None,
                }
            )
            continue

        owned = matching_items(slot["name"], visible)
        swap_item = None
        eval_rows = owned
        if not owned:
            swap_candidates = [
                row
                for row in family_matching_items(slot["name"], visible)
                if (row.get("stock_status") or "").lower() != "out"
                and not (row.get("tracking_mode") == "exact" and str(row.get("quantity")) in {"0", "0.0"})
            ]
            if swap_candidates:
                eval_rows = swap_candidates
                swap_item = swap_candidates[0]

        if slot["unparsed"]:
            assessment = assess_stock(None, eval_rows)
        else:
            assessment = assess_stock(slot["required"], eval_rows)
            if (
                assessment.get("unit_mismatch")
                and slot.get("fallback_estimate") is not None
                and slot["fallback_estimate"] != slot["required"]
            ):
                fallback_assessment = assess_stock(slot["fallback_estimate"], eval_rows)
                if not fallback_assessment.get("unit_mismatch"):
                    required = slot["fallback_estimate"]
                    assessment = fallback_assessment
        batch = assessment.get("batch")
        if not owned and batch is not None:
            swap_item = batch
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

        unit_mismatch = bool(assessment.get("unit_mismatch"))
        unknown_quantity = bool(assessment.get("unknown_quantity"))
        unspecified_quantity = False
        line_state = assessment["state"]
        detail = assessment["detail"]

        if batch and batch_mode == "exact" and slot["unparsed"] and slot["has_unconvertible_unit"]:
            unit_mismatch = True
            line_state = "unit_mismatch"
        elif batch and slot["unparsed"] and not slot["has_unconvertible_unit"] and slot["is_unspecified"]:
            unit_mismatch = False
            unspecified_quantity = True
            unknown_quantity = True
            line_state = "unspecified_quantity"
            detail = "Confirm amount used (recipe amount is to taste or unspecified)."
        elif batch and batch_mode != "exact":
            unknown_quantity = True

        warnings: list[str] = []
        if unit_mismatch:
            warnings.append("unit_mismatch")
        if unspecified_quantity:
            warnings.append("unspecified_quantity")
        if unknown_quantity:
            warnings.append("unknown_quantity")

        projected_q: Optional[str] = None
        projected_u: Optional[str] = None
        if not batch:
            current_stock = f"Swap available: {swap_item.get('name')}" if swap_item else "Not in pantry"
            projected_stock = f"Swap with {swap_item.get('name')}" if swap_item else "Not in pantry"
        elif batch_mode == "exact" and avail_q is not None and avail_u:
            current_stock = f"{avail_q} {avail_u}"
            if unspecified_quantity:
                projected_stock = "Confirm amount used"
            elif not unit_mismatch and required is not None:
                try:
                    projected_q, projected_u = subtract_amounts(avail_q, avail_u, required[0], required[1])
                    projected_stock = (
                        f"0 {projected_u} · Out" if D(projected_q) == 0 else f"{projected_q} {projected_u}"
                    )
                except QuantityError:
                    projected_q = "0"
                    projected_u = avail_u
                    short_info = assessment.get("shortfall")
                    projected_stock = (
                        f"0 {avail_u} · Short by {short_info['quantity']} {short_info['unit']}"
                        if short_info
                        else "Manual confirmation needed"
                    )
            else:
                projected_stock = "Manual confirmation needed"
        else:
            raw_status = (batch.get("stock_status") or "").strip().lower()
            current_stock = (
                raw_status.capitalize()
                if raw_status in {"enough", "low"}
                else ((batch.get("quantity_label") or "").strip() or "Unknown")
            )
            projected_stock = "Confirm amount used" if unspecified_quantity else "Choose status after cooking"

        default_selected = line_state in {"missing", "short"} and not is_optional and not bool(swap_item)
        spice_estimate = (
            estimate_spice_grams(slot["name"], required[0], required[1], avail_u)
            if unit_mismatch and required is not None and avail_u
            else None
        )

        lines.append(
            {
                "ingredient": slot["name"],
                "role": slot["role"],
                "state": line_state,
                "detail": detail,
                "display_quantity": slot.get("display_quantity"),
                "required_quantity": None if not required else required[0],
                "required_unit": None if not required else required[1],
                "pantry_item_id": None if not batch else batch.get("id"),
                "available_quantity": avail_q,
                "available_unit": avail_u,
                "shortfall_quantity": None if not assessment.get("shortfall") else assessment["shortfall"]["quantity"],
                "shortfall_unit": None if not assessment.get("shortfall") else assessment["shortfall"]["unit"],
                "shortfall_amount": (
                    f"{assessment['shortfall']['quantity']} {assessment['shortfall']['unit']}"
                    if assessment.get("shortfall")
                    else None
                ),
                "spice_estimate": spice_estimate,
                "tracking_mode": batch_mode,
                "stock_status": None if not batch else batch.get("stock_status"),
                "scaled": slot["scaled"] and not slot["unparsed"],
                "unit_mismatch": unit_mismatch,
                "unknown_quantity": unknown_quantity,
                "unspecified_quantity": unspecified_quantity,
                "warnings": warnings,
                "current_stock": current_stock,
                "projected_quantity": projected_q,
                "projected_unit": projected_u,
                "projected_stock": projected_stock,
                "non_purchasable": False,
                "is_optional": is_optional,
                "default_selected_for_shopping": default_selected,
                "swap_with": swap_item.get("name") if swap_item else None,
                "swap_pantry_item_id": swap_item.get("id") if swap_item else None,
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


def _find_event(events: list[dict], key: str, event_id: Optional[str] = None) -> Optional[dict]:
    for event in events:
        if event.get("status") != "applied":
            continue
        if event.get("idempotency_key") == key:
            return event
        if event_id and str(event.get("id")) == str(event_id):
            return event
    return None


def _snapshot_row(row: dict) -> dict:
    return {
        "pantry_item_id": row.get("id"),
        "tracking_mode": row.get("tracking_mode") or (
            "exact" if row.get("quantity") not in (None, "") and row.get("unit") else "approximate"
        ),
        "quantity": str(row.get("quantity")) if row.get("quantity") not in (None, "") else None,
        "unit": row.get("unit"),
        "stock_status": row.get("stock_status"),
        "quantity_label": row.get("quantity_label"),
    }


def confirm_cook(items: list[dict], events: list[dict], command: dict, user_id: Optional[str] = None) -> dict:
    """Apply every line or none. Same idempotency key / cook_event_id never deducts twice."""
    cook_event_id = (command.get("cook_event_id") or command.get("event_id") or "").strip()
    key = (command.get("idempotency_key") or cook_event_id or "").strip()
    if not key:
        raise QuantityError("A confirmation needs a cook_event_id or idempotency_key.")
    prior = _find_event(events, key, cook_event_id or None)
    if prior:
        return {
            "status": "already_applied",
            "event_id": prior.get("id"),
            "cook_event_id": prior.get("id"),
            "items": items,
            "conflicts": [],
        }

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
        is_exact_row = row.get("tracking_mode") == "exact" or (
            row.get("tracking_mode") in (None, "") and row.get("quantity") not in (None, "") and row.get("unit")
        )
        expected = line.get("expected_quantity")
        if is_exact_row and expected not in (None, ""):
            if format_decimal(D(row.get("quantity"))) != format_decimal(D(expected)):
                conflicts.append({"pantry_item_id": item_id, "reason": "The amount on hand changed. Review it before updating the pantry."})
                continue
        if not is_exact_row:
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
            approx_override = line.get("approximate_status")
            if approx_override in {"low", "out"}:
                planned.append({"id": item_id, "kind": "exact_status", "status": approx_override})
                continue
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
        return {"status": "conflict", "event_id": None, "cook_event_id": None, "items": items, "conflicts": conflicts}

    deltas = []
    snapshots = []
    for change in planned:
        row = by_id[change["id"]]
        if change["kind"] == "unchanged":
            continue
        snapshots.append(_snapshot_row(row))
        if change["kind"] == "status":
            set_approximate(row, change["status"], user_id)
            deltas.append({"pantry_item_id": change["id"], "kind": "status", "previous_status": change["previous"], "status": change["status"]})
            continue
        if change["kind"] == "exact_status":
            prev_status = row.get("stock_status") or "enough"
            prev_qty = str(row.get("quantity"))
            prev_unit = row.get("unit")
            if change["status"] == "out":
                mark_out(row, user_id)
                deltas.append(
                    {
                        "pantry_item_id": change["id"],
                        "kind": "deduct",
                        "quantity": prev_qty,
                        "unit": prev_unit,
                    }
                )
            else:
                row["stock_status"] = "low"
                _sync_label(row)
                deltas.append(
                    {
                        "pantry_item_id": change["id"],
                        "kind": "exact_status",
                        "previous_status": prev_status,
                        "status": "low",
                    }
                )
            continue
        row["quantity"] = change["remaining_quantity"]
        row["unit"] = change["remaining_unit"]
        row["tracking_mode"] = "exact"
        row["stock_status"] = "out" if D(change["remaining_quantity"]) == 0 else row.get("stock_status") or "enough"
        if row["stock_status"] == "out" and D(change["remaining_quantity"]) > 0:
            row["stock_status"] = "enough"
        _sync_label(row)
        deltas.append(
            {
                "pantry_item_id": change["id"],
                "kind": "deduct",
                "quantity": change["usage_quantity"],
                "unit": change["usage_unit"],
                "post_quantity": change["remaining_quantity"],
                "post_unit": change["remaining_unit"],
            }
        )

    resolved_event_id = cook_event_id or str(uuid4())
    event = {
        "id": resolved_event_id,
        "idempotency_key": key,
        "event_type": "cook_deduct",
        "status": "applied",
        "user_id": user_id,
        "compensates_event_id": None,
        "payload": {"deltas": deltas, "snapshots": snapshots},
    }
    events.append(event)
    return {
        "status": "applied",
        "event_id": event["id"],
        "cook_event_id": event["id"],
        "items": items,
        "conflicts": [],
    }


def undo_cook(items: list[dict], events: list[dict], event_id: str, user_id: Optional[str] = None) -> dict:
    """Restore prior pantry quantities from the cook event snapshot / deltas."""
    source = next(
        (
            event
            for event in events
            if (str(event.get("id")) == str(event_id) or str(event.get("idempotency_key")) == str(event_id))
            and event.get("status") == "applied"
            and event.get("event_type") != "cook_undo"
        ),
        None,
    )
    undo_key = f"undo:{source.get('id') if source else event_id}"
    prior = _find_event(events, undo_key)
    if prior:
        return {"status": "already_applied", "event_id": prior.get("id"), "items": items, "conflicts": []}
    if source is None or not visible_to(source, user_id):
        raise PermissionError("That pantry update cannot be undone.")
    if any(event.get("compensates_event_id") == source.get("id") and event.get("status") == "applied" for event in events):
        return {"status": "already_applied", "event_id": None, "items": items, "conflicts": []}

    by_id = {str(row.get("id")): row for row in items}
    conflicts = []
    payload = source.get("payload") or {}
    deltas = payload.get("deltas") or []
    snapshots_by_id = {str(snap.get("pantry_item_id")): snap for snap in (payload.get("snapshots") or [])}

    for delta in deltas:
        row = by_id.get(str(delta.get("pantry_item_id")))
        if row is None or not visible_to(row, user_id):
            conflicts.append({"pantry_item_id": delta.get("pantry_item_id"), "reason": "The pantry item is gone, so this undo was not applied."})
            continue
        if delta.get("kind") == "status":
            current = (row.get("stock_status") or row.get("quantity_label") or "").lower()
            if current != (delta.get("status") or "").lower():
                conflicts.append({"pantry_item_id": row["id"], "reason": "The status changed after cooking. Undo was not applied."})
        elif delta.get("kind") == "deduct" and row.get("tracking_mode") != "exact":
            conflicts.append({"pantry_item_id": row["id"], "reason": "This item is no longer an exact amount. Undo was not applied."})
    if conflicts:
        return {"status": "conflict", "event_id": None, "items": items, "conflicts": conflicts}

    for delta in deltas:
        item_id = str(delta["pantry_item_id"])
        row = by_id[item_id]
        snap = snapshots_by_id.get(item_id)
        if delta.get("kind") == "status":
            if snap:
                row["tracking_mode"] = snap.get("tracking_mode") or "approximate"
                row["quantity"] = snap.get("quantity")
                row["unit"] = snap.get("unit")
                row["stock_status"] = snap.get("stock_status") or "unknown"
                row["quantity_label"] = snap.get("quantity_label")
            else:
                prev_st = (delta.get("previous_status") or "enough").lower()
                if prev_st in {"enough", "low", "out"}:
                    set_approximate(row, prev_st, user_id)
                else:
                    row["tracking_mode"] = "approximate"
                    row["quantity"] = None
                    row["unit"] = None
                    row["stock_status"] = "unknown"
                    row["quantity_label"] = delta.get("previous_status")
            continue
        if delta.get("kind") == "exact_status":
            if snap:
                row["tracking_mode"] = snap.get("tracking_mode") or "exact"
                row["quantity"] = snap.get("quantity")
                row["unit"] = snap.get("unit")
                row["stock_status"] = snap.get("stock_status") or "enough"
                row["quantity_label"] = snap.get("quantity_label") or f"{row['quantity']} {row['unit']}"
            else:
                row["stock_status"] = delta.get("previous_status") or "enough"
                _sync_label(row)
            continue

        # Exact deduction undo: if untouched since cook and snapshot exists, restore exact snapshot;
        # otherwise add back the deducted delta so later restocks remain intact.
        unchanged_since_cook = (
            snap is not None
            and delta.get("post_quantity") is not None
            and str(row.get("quantity")) == str(delta.get("post_quantity"))
            and row.get("unit") == delta.get("post_unit")
        )
        if unchanged_since_cook and snap and snap.get("quantity") is not None and snap.get("unit"):
            row["tracking_mode"] = "exact"
            row["quantity"] = format_decimal(D(snap["quantity"]))
            row["unit"] = snap["unit"]
            row["stock_status"] = snap.get("stock_status") or ("out" if D(row["quantity"]) == 0 else "enough")
            _sync_label(row)
        else:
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


def _is_exact_row(row: dict) -> bool:
    mode = (row.get("tracking_mode") or "").lower()
    if mode == "exact":
        return True
    return mode in ("", None) and row.get("quantity") not in (None, "") and bool(row.get("unit"))


def restock(
    existing: Optional[dict],
    incoming: dict,
    user_id: Optional[str] = None,
    allow_batch_merge: bool = False,
) -> tuple[str, Optional[dict]]:
    """Add a purchase onto a compatible exact batch. Never overwrite a number with another number."""
    if existing is not None:
        require_owner(existing, user_id)
    incoming_user = incoming.get("user_id", user_id)
    if user_id and incoming_user and str(incoming_user) != str(user_id):
        raise PermissionError("That purchase belongs to someone else.")
    fields = stock_fields_from_input(incoming)
    if existing is None:
        created = {"user_id": user_id, **incoming, **fields}
        return "insert", created
    if not same_batch(existing, incoming):
        same_storage = (existing.get("storage") or "pantry").strip().lower() == (
            incoming.get("storage") or "pantry"
        ).strip().lower()
        if not (allow_batch_merge and same_storage):
            created = {"user_id": user_id, **incoming, **fields}
            return "insert", created
    if _is_exact_row(existing) and fields["tracking_mode"] == "exact":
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
    if not _is_exact_row(existing) and fields["tracking_mode"] == "exact":
        existing["quantity"] = fields["quantity"]
        existing["unit"] = fields["unit"]
        existing["tracking_mode"] = "exact"
        existing["stock_status"] = fields["stock_status"]
        _sync_label(existing)
        return "add", existing
    if not _is_exact_row(existing) and fields["tracking_mode"] != "exact":
        existing["stock_status"] = fields["stock_status"]
        _sync_label(existing)
        return "add", existing
    return "keep", existing
