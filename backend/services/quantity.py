"""Decimal quantities for pantry stock.

Exact amounts stay optional. "Enough", "low", and "out" are never turned into numbers.
Mass and volume convert only inside their own family. Cups, spoons, and unnamed packs do not.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

UNITS = ("g", "kg", "ml", "L", "count")
STATUSES = ("enough", "low", "out", "unknown")

_MASS = {"g": Decimal(1), "kg": Decimal(1000)}
_VOLUME = {"ml": Decimal(1), "l": Decimal(1000)}
_COUNT = {"count": Decimal(1)}
_UNIT_ALIASES = {
    "g": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "ml": "ml",
    "millilitre": "ml",
    "milliliter": "ml",
    "millilitres": "ml",
    "milliliters": "ml",
    "l": "L",
    "liter": "L",
    "litre": "L",
    "liters": "L",
    "litres": "L",
    "count": "count",
    "egg": "count",
    "eggs": "count",
    "clove": "count",
    "cloves": "count",
}


class QuantityError(ValueError):
    """The amounts cannot be combined without a person confirming the meaning."""


def D(value) -> Decimal:
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise QuantityError("That amount is not a number.") from exc


def format_decimal(value: Decimal) -> str:
    quantized = value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    text = format(quantized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def canonical_unit(unit: Optional[str]) -> Optional[str]:
    if unit is None:
        return None
    key = unit.strip().lower()
    if not key:
        return None
    return _UNIT_ALIASES.get(key)


def dimension(unit: str) -> str:
    canonical = canonical_unit(unit)
    if canonical in _MASS:
        return "mass"
    if canonical and canonical.lower() in _VOLUME:
        return "volume"
    if canonical == "count":
        return "count"
    raise QuantityError(f"{unit} cannot be converted without a confirmed ingredient conversion.")


def to_base(quantity, unit: str) -> tuple[Decimal, str]:
    amount = D(quantity)
    if amount < 0:
        raise QuantityError("An amount cannot be negative.")
    family = dimension(unit)
    canonical = canonical_unit(unit)
    if family == "mass":
        return amount * _MASS[canonical], "mass"
    if family == "volume":
        return amount * _VOLUME[canonical.lower()], "volume"
    return amount, "count"


def from_base(base_amount: Decimal, family: str) -> tuple[Decimal, str]:
    if base_amount < 0:
        raise QuantityError("That would take the stock below zero.")
    if family == "mass":
        if base_amount >= 1000:
            return base_amount / Decimal(1000), "kg"
        return base_amount, "g"
    if family == "volume":
        if base_amount >= 1000:
            return base_amount / Decimal(1000), "L"
        return base_amount, "ml"
    return base_amount, "count"


def combine(left_qty, left_unit, right_qty, right_unit, subtract: bool = False) -> tuple[str, str]:
    left_base, family = to_base(left_qty, left_unit)
    right_base, other = to_base(right_qty, right_unit)
    if family != other:
        raise QuantityError("Those units are not the same kind of measure. Confirm the amount before saving.")
    result = left_base - right_base if subtract else left_base + right_base
    if result < 0:
        raise QuantityError("That uses more than is on hand. The stock was not changed.")
    amount, unit = from_base(result, family)
    return format_decimal(amount), unit


def add_amounts(left_qty, left_unit, right_qty, right_unit) -> tuple[str, str]:
    return combine(left_qty, left_unit, right_qty, right_unit, subtract=False)


def subtract_amounts(left_qty, left_unit, right_qty, right_unit) -> tuple[str, str]:
    return combine(left_qty, left_unit, right_qty, right_unit, subtract=True)


def scale_amount(quantity, unit: str, recipe_servings, chosen_servings) -> tuple[str, str]:
    if recipe_servings in (None, 0, "0") or chosen_servings in (None, 0, "0"):
        raise QuantityError("Servings are missing, so this amount was not scaled.")
    base, family = to_base(quantity, unit)
    scaled = base * D(chosen_servings) / D(recipe_servings)
    if scaled < 0:
        raise QuantityError("Servings cannot be negative.")
    amount, scaled_unit = from_base(scaled, family)
    return format_decimal(amount), scaled_unit


def _number_token(token: str) -> Optional[Decimal]:
    text = token.strip().replace(",", "")
    if not text or any(mark in text for mark in ("-", "–", "—", "/")):
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if amount < 0:
        return None
    return amount


def interpret_label(label: Optional[str]) -> dict:
    """Read a legacy quantity_label. Ambiguous text is kept and not converted."""
    raw = (label or "").strip()
    lowered = raw.lower()
    if lowered in {"enough", "low", "out"}:
        return {
            "tracking_mode": "approximate",
            "quantity": None,
            "unit": None,
            "stock_status": lowered,
            "quantity_needs_review": False,
            "quantity_label": lowered,
        }
    if not raw:
        return {
            "tracking_mode": "approximate",
            "quantity": None,
            "unit": None,
            "stock_status": "unknown",
            "quantity_needs_review": False,
            "quantity_label": None,
        }

    import re
    parts = raw.replace("×", "x").split()
    amount = None
    unit_token = ""
    if len(parts) == 1:
        match = re.match(r"^(\d+(?:\.\d+)?)\s*([A-Za-z]+)$", parts[0])
        if match:
            amount = _number_token(match.group(1))
            unit_token = match.group(2)
        else:
            amount = _number_token(parts[0])
    elif len(parts) >= 2:
        amount = _number_token(parts[0])
        unit_token = parts[1]
    unit = canonical_unit(unit_token) if unit_token else None
    if amount is not None and unit:
        return {
            "tracking_mode": "exact",
            "quantity": format_decimal(amount),
            "unit": unit,
            "stock_status": "out" if amount == 0 else "enough",
            "quantity_needs_review": False,
            "quantity_label": f"{format_decimal(amount)} {unit}",
        }
    return {
        "tracking_mode": "approximate",
        "quantity": None,
        "unit": None,
        "stock_status": "unknown",
        "quantity_needs_review": True,
        "quantity_label": raw,
    }


def display_stock(row: dict) -> str:
    mode = row.get("tracking_mode") or "approximate"
    if mode == "exact" and row.get("quantity") not in (None, "") and row.get("unit"):
        amount = f"{format_decimal(D(row['quantity']))} {row['unit']}"
        status = (row.get("stock_status") or "").lower()
        if status == "out" or D(row["quantity"]) == 0:
            return f"{amount} · Out"
        if status == "low":
            return f"{amount} left · Low"
        return amount
    status = (row.get("stock_status") or "").lower()
    if status not in STATUSES:
        parsed = interpret_label(row.get("quantity_label"))
        status = parsed["stock_status"]
    if status == "unknown":
        label = (row.get("quantity_label") or "").strip()
        if label and label.lower() not in STATUSES:
            return label
        return "Unknown"
    return status.capitalize()


def parse_recipe_amount(quantity, unit) -> Optional[tuple[str, str]]:
    """A recipe amount we can compare. Anything else stays unknown."""
    unit_text = (unit or "").strip()
    quantity_text = "" if quantity is None else str(quantity).strip()
    if unit_text and quantity_text:
        parsed = interpret_label(f"{quantity_text} {unit_text}")
        if parsed["tracking_mode"] == "exact":
            return parsed["quantity"], parsed["unit"]
        compact = interpret_label(quantity_text)
        if compact["tracking_mode"] == "exact" and canonical_unit(unit_text):
            return compact["quantity"], canonical_unit(unit_text)
        return None
    parsed = interpret_label(quantity_text)
    if parsed["tracking_mode"] == "exact":
        return parsed["quantity"], parsed["unit"]
    return None


def packages_to_remaining(package_count, package_size, package_unit) -> tuple[str, str]:
    count = D(package_count)
    size = D(package_size)
    if count < 0 or size < 0:
        raise QuantityError("A pack size cannot be negative.")
    unit = canonical_unit(package_unit)
    if not unit:
        raise QuantityError("A pack needs a unit such as L or g before it can be saved as a quantity.")
    total, family = to_base(count * size, unit)
    amount, out_unit = from_base(total, family)
    return format_decimal(amount), out_unit


def same_batch(left: dict, right: dict) -> bool:
    """Same formulation and expiry. Different brands or dates stay separate."""
    def brand(row):
        return " ".join((row.get("brand_variant") or "").strip().lower().split())

    def expiry(row):
        return (row.get("expiry_date") or "") or None

    return brand(left) == brand(right) and expiry(left) == expiry(right)


def _exact_base(row: dict) -> Optional[tuple[Decimal, str]]:
    mode = (row.get("tracking_mode") or "").lower()
    if mode != "exact" and not (mode in ("", None) and row.get("quantity") not in (None, "") and row.get("unit")):
        return None
    if row.get("quantity") in (None, "") or not row.get("unit"):
        return None
    if (row.get("stock_status") or "").lower() == "out":
        return Decimal(0), dimension(row["unit"])
    try:
        return to_base(row["quantity"], row["unit"])
    except QuantityError:
        return None


def assess_stock(required: Optional[tuple[str, str]], batches: list[dict]) -> dict:
    """Compare one ingredient with the batches that already share its identity."""
    present = [
        row for row in batches
        if (row.get("stock_status") or "").lower() != "out"
        or (_exact_base(row) is not None and _exact_base(row)[0] > 0)
    ]
    if not present:
        return {"state": "missing", "detail": "No stock.", "batch": None, "available": None, "shortfall": None}

    groups: dict[tuple, list] = {}
    approximate = []
    for row in batches:
        exact = _exact_base(row)
        if exact is None:
            if (row.get("stock_status") or "").lower() != "out":
                approximate.append(row)
            continue
        key = (
            " ".join((row.get("brand_variant") or "").strip().lower().split()),
            (row.get("expiry_date") or None),
            exact[1],
        )
        groups.setdefault(key, []).append(row)

    if required is None:
        if groups or approximate:
            return {
                "state": "check",
                "detail": "Check amount. The recipe or the pantry does not have a comparable quantity.",
                "batch": (groups and groups[next(iter(groups))][0]) or (approximate[0] if approximate else batches[0]),
                "available": None,
                "shortfall": None,
            }
        return {"state": "missing", "detail": "No stock.", "batch": None, "available": None, "shortfall": None}

    required_base, family = to_base(required[0], required[1])
    best = None
    for grouped in groups.values():
        sample = _exact_base(grouped[0])
        if sample is None or sample[1] != family:
            continue
        total = sum((_exact_base(row)[0] for row in grouped), Decimal(0))
        if best is None or total > best[0]:
            best = (total, grouped)
    if best is None:
        return {
            "state": "check",
            "detail": "Check amount. Pantry stock is approximate or uses a unit that was not converted.",
            "batch": approximate[0] if approximate else batches[0],
            "available": None,
            "shortfall": None,
        }
    total, grouped = best
    available_amount, available_unit = from_base(total, family)
    available = {"quantity": format_decimal(available_amount), "unit": available_unit}
    primary = max(grouped, key=lambda row: _exact_base(row)[0])
    if total >= required_base:
        required_amount, required_unit = from_base(required_base, family)
        return {
            "state": "enough",
            "detail": f"{available['quantity']} {available['unit']} available / {format_decimal(required_amount)} {required_unit} required.",
            "batch": primary,
            "available": available,
            "shortfall": None,
        }
    gap_amount, gap_unit = from_base(required_base - total, family)
    return {
        "state": "short",
        "detail": f"{format_decimal(gap_amount)} {gap_unit} more needed.",
        "batch": primary,
        "available": available,
        "shortfall": {"quantity": format_decimal(gap_amount), "unit": gap_unit},
    }


def stock_fields_from_input(data: dict) -> dict:
    """One remaining quantity. Pack fields are only how the amount was entered."""
    mode = data.get("tracking_mode")
    quantity = data.get("quantity")
    unit = canonical_unit(data.get("unit")) if data.get("unit") else None
    status = (data.get("stock_status") or "").lower() or None
    if data.get("package_count") not in (None, "") and data.get("package_size") not in (None, "") and not quantity:
        quantity, unit = packages_to_remaining(data["package_count"], data["package_size"], data.get("package_unit") or data.get("unit"))
        mode = "exact"
    if mode == "exact" or (quantity not in (None, "") and unit):
        amount = D(quantity)
        if amount < 0:
            raise QuantityError("An amount cannot be negative.")
        if not unit:
            raise QuantityError("An exact amount needs a unit.")
        resolved = "out" if amount == 0 else (status if status in {"enough", "low"} else "enough")
        thresh = data.get("low_stock_threshold")
        thresh_unit = canonical_unit(data.get("low_stock_unit")) or unit
        if amount > 0 and thresh not in (None, "") and thresh_unit:
            try:
                base_amt, fam1 = to_base(amount, unit)
                base_thr, fam2 = to_base(thresh, thresh_unit)
                if fam1 == fam2:
                    if base_amt <= base_thr:
                        resolved = "low"
                    elif status not in {"enough", "low"}:
                        resolved = "enough"
            except QuantityError:
                pass
        return {
            "tracking_mode": "exact",
            "quantity": format_decimal(amount),
            "unit": unit,
            "stock_status": resolved,
            "quantity_needs_review": False,
            "quantity_label": f"{format_decimal(amount)} {unit}",
        }
    if status in {"enough", "low", "out"} or (data.get("quantity_label") or "").strip().lower() in {"enough", "low", "out"}:
        label = status or (data.get("quantity_label") or "").strip().lower()
        return interpret_label(label)
    if data.get("quantity_label") is not None:
        return interpret_label(data.get("quantity_label"))
    return interpret_label("enough")
