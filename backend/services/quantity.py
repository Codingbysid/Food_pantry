"""Decimal quantities for pantry stock.

Exact amounts stay optional. "Enough", "low", and "out" are never turned into numbers.
Mass (g, kg) and volume (ml, L, tsp, tbsp, fl oz, cup) convert strictly inside their own family.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Optional

UNITS = ("g", "kg", "ml", "L", "count")
_CULINARY_VOLUME_UNITS = {"tsp", "tbsp", "fl oz", "cup"}
STATUSES = ("enough", "low", "out", "unknown")

_MASS = {"g": Decimal(1), "kg": Decimal(1000)}
_VOLUME = {
    "ml": Decimal("1"),
    "l": Decimal("1000"),
    "tsp": Decimal("5"),
    "tbsp": Decimal("15"),
    "fl oz": Decimal("29.57"),
    "cup": Decimal("240"),
}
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
    "tsp": "tsp",
    "teaspoon": "tsp",
    "teaspoons": "tsp",
    "tbsp": "tbsp",
    "tbs": "tbsp",
    "tablespoon": "tbsp",
    "tablespoons": "tbsp",
    "fl oz": "fl oz",
    "fl. oz.": "fl oz",
    "floz": "fl oz",
    "fluid ounce": "fl oz",
    "fluid ounces": "fl oz",
    "cup": "cup",
    "cups": "cup",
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
    if not text or any(mark in text for mark in ("-", "–", "—")):
        return None
    if "/" in text:
        parts = text.split("/", 1)
        if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
            return None
        num = Decimal(parts[0].strip())
        den = Decimal(parts[1].strip())
        if den <= 0 or num < 0:
            return None
        return num / den
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if amount < 0:
        return None
    return amount


def normalize_storage_amount(quantity, unit: str) -> tuple[str, str]:
    """Convert culinary volume units (tsp, tbsp, fl oz, cup) to canonical storage units (ml/L)."""
    canon = canonical_unit(unit)
    if canon in _CULINARY_VOLUME_UNITS:
        base, family = to_base(quantity, canon)
        amt, storage_unit = from_base(base, family)
        return format_decimal(amt), storage_unit
    return format_decimal(D(quantity)), canon or unit


def _parse_amount_and_unit(raw: str) -> Optional[tuple[Decimal, str]]:
    import re

    parts = raw.replace("×", "x").split()
    if not parts:
        return None
    # Mixed number: "1 1/2 cups"
    if len(parts) >= 3 and parts[0].isdigit() and "/" in parts[1]:
        whole = _number_token(parts[0])
        frac = _number_token(parts[1])
        if whole is not None and frac is not None:
            two_word = canonical_unit(" ".join(parts[2:4])) if len(parts) >= 4 else None
            unit = two_word or canonical_unit(parts[2])
            if unit:
                return whole + frac, unit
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
        if amount is not None and len(parts) >= 3:
            two_word_unit = canonical_unit(f"{parts[1]} {parts[2]}")
            if two_word_unit:
                return amount, two_word_unit
        unit_token = parts[1]
    unit = canonical_unit(unit_token) if unit_token else None
    if amount is not None and unit:
        return amount, unit
    return None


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

    parsed = _parse_amount_and_unit(raw)
    if parsed is not None:
        amount, unit = parsed
        norm_qty, norm_unit = normalize_storage_amount(amount, unit)
        return {
            "tracking_mode": "exact",
            "quantity": norm_qty,
            "unit": norm_unit,
            "stock_status": "out" if amount == 0 else "enough",
            "quantity_needs_review": False,
            "quantity_label": f"{norm_qty} {norm_unit}",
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


_PARENTHETICAL_RE = re.compile(r"\([^)]*\)")
_PARENTHETICAL_ESTIMATE_RE = re.compile(
    r"\(\s*(?:approx\.?|about|around|roughly|ca\.?|~)?\s*(\d+(?:\.\d+)?|\d+\s*/\s*\d+)\s*([A-Za-z.]+(?:\s+[A-Za-z.]+)?)\s*\)",
    re.IGNORECASE,
)


def extract_parenthetical_estimate(text: Optional[str]) -> Optional[tuple[str, str]]:
    """Extract a parenthetical metric/volume/weight estimate like '(approx 100g)' or '(~10 g)'."""
    raw = (text or "").strip()
    if not raw:
        return None
    for match in _PARENTHETICAL_ESTIMATE_RE.finditer(raw):
        amount = _number_token(match.group(1))
        unit_raw = " ".join(match.group(2).strip().rstrip(".").split())
        canon = canonical_unit(unit_raw)
        if not canon and "." in match.group(2):
            canon = canonical_unit(match.group(2).strip())
        if amount is not None and canon:
            return format_decimal(amount), canon
    return None


def _parse_primary_recipe_pair(quantity_text: str, unit_text: str) -> Optional[tuple[str, str]]:
    if unit_text and quantity_text:
        parsed = _parse_amount_and_unit(f"{quantity_text} {unit_text}")
        if parsed is not None:
            return format_decimal(parsed[0]), parsed[1]
        compact = _parse_amount_and_unit(quantity_text)
        if compact is not None and canonical_unit(unit_text):
            return format_decimal(compact[0]), canonical_unit(unit_text)
        return None
    parsed = _parse_amount_and_unit(quantity_text)
    if parsed is not None:
        return format_decimal(parsed[0]), parsed[1]
    return None


def parse_recipe_amount_details(quantity, unit=None) -> dict:
    """Return display text plus both primary parsed (amount, unit) and parenthetical estimate."""
    unit_text = (unit or "").strip()
    quantity_text = "" if quantity is None else str(quantity).strip()

    if quantity_text and unit_text and unit_text.lower() not in quantity_text.lower():
        display_quantity = f"{quantity_text} {unit_text}".strip()
    else:
        display_quantity = quantity_text or unit_text

    clean_qty = " ".join(_PARENTHETICAL_RE.sub(" ", quantity_text).split())
    clean_unit = " ".join(_PARENTHETICAL_RE.sub(" ", unit_text).split())
    primary = _parse_primary_recipe_pair(clean_qty, clean_unit)

    est = extract_parenthetical_estimate(quantity_text) or extract_parenthetical_estimate(unit_text)
    if est is None and display_quantity:
        est = extract_parenthetical_estimate(display_quantity)

    return {
        "display_quantity": display_quantity or None,
        "primary": primary,
        "estimated_amount": est[0] if est else None,
        "estimated_unit": est[1] if est else None,
    }


SPICE_GRAMS_PER_TSP: dict[str, Decimal] = {
    "turmeric": Decimal("3.0"),
    "ground turmeric": Decimal("3.0"),
    "turmeric powder": Decimal("3.0"),
    "cumin": Decimal("2.5"),
    "ground cumin": Decimal("2.5"),
    "cumin powder": Decimal("2.5"),
    "chili powder": Decimal("2.5"),
    "chilli powder": Decimal("2.5"),
    "red chili powder": Decimal("2.5"),
    "red chilli powder": Decimal("2.5"),
    "kashmiri chili powder": Decimal("2.5"),
    "kashmiri red chili powder": Decimal("2.5"),
    "garam masala": Decimal("2.5"),
    "salt": Decimal("5.5"),
    "kosher salt": Decimal("4.5"),
    "sea salt": Decimal("5.5"),
    "black pepper": Decimal("2.3"),
    "ground black pepper": Decimal("2.3"),
    "pepper": Decimal("2.3"),
    "paprika": Decimal("2.3"),
    "smoked paprika": Decimal("2.3"),
    "coriander powder": Decimal("2.0"),
    "ground coriander": Decimal("2.0"),
    "cinnamon": Decimal("2.6"),
    "ground cinnamon": Decimal("2.6"),
    "garlic powder": Decimal("3.0"),
    "ginger powder": Decimal("2.0"),
    "ground ginger": Decimal("2.0"),
    "curry powder": Decimal("2.5"),
    "cayenne": Decimal("2.0"),
    "cayenne pepper": Decimal("2.0"),
    "chaat masala": Decimal("2.5"),
    "kitchen king masala": Decimal("2.5"),
    "cardamom powder": Decimal("2.0"),
    "ground cardamom": Decimal("2.0"),
}


def estimate_spice_grams(
    ingredient_name: str,
    required_quantity,
    required_unit: Optional[str],
    available_unit: Optional[str],
) -> Optional[dict]:
    """Return an opt-in gram estimate for common dry spices when recipe uses tsp/tbsp and pantry tracks g/kg.

    Strict mass-vs-volume guardrails remain unchanged; callers must only surface this as a user-confirmed hint.
    """
    if required_quantity in (None, "") or not required_unit or not available_unit:
        return None
    canon_avail = canonical_unit(available_unit)
    canon_req = canonical_unit(required_unit)
    if canon_avail not in {"g", "kg"} or canon_req not in {"tsp", "tbsp"}:
        return None
    try:
        req_amt = D(required_quantity)
    except QuantityError:
        return None
    if req_amt <= 0:
        return None

    cleaned_name = " ".join(re.sub(r"[^a-z0-9\s]+", " ", (ingredient_name or "").lower()).split())
    if not cleaned_name:
        return None
    grams_per_tsp = SPICE_GRAMS_PER_TSP.get(cleaned_name)
    if grams_per_tsp is None:
        # Match longest known spice phrase contained in the ingredient name (e.g. "kashmiri chili powder").
        for key in sorted(SPICE_GRAMS_PER_TSP, key=len, reverse=True):
            if re.search(rf"\b{re.escape(key)}\b", cleaned_name):
                grams_per_tsp = SPICE_GRAMS_PER_TSP[key]
                break
    if grams_per_tsp is None:
        return None

    tsp_factor = Decimal("3") if canon_req == "tbsp" else Decimal("1")
    estimated_g = (req_amt * tsp_factor * grams_per_tsp).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    grams_str = format_decimal(estimated_g)
    req_str = format_decimal(req_amt)
    return {
        "grams": grams_str,
        "unit": "g",
        "label": f"Use ~{grams_str} g est. ({req_str} {canon_req})",
    }


def parse_recipe_amount(quantity, unit) -> Optional[tuple[str, str]]:
    """A recipe amount we can compare. Keeps recipe units (e.g. tbsp, cup) intact for display/conversion."""
    details = parse_recipe_amount_details(quantity, unit)
    if details["primary"] is not None:
        return details["primary"]
    if details["estimated_amount"] is not None and details["estimated_unit"] is not None:
        return details["estimated_amount"], details["estimated_unit"]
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
        return {
            "state": "missing",
            "detail": "No stock.",
            "batch": None,
            "available": None,
            "shortfall": None,
            "unit_mismatch": False,
            "unknown_quantity": False,
        }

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

    def _largest_exact_summary() -> tuple[dict, dict]:
        top_group = max(groups.values(), key=lambda g: sum((_exact_base(r)[0] for r in g), Decimal(0)))
        top_total = sum((_exact_base(r)[0] for r in top_group), Decimal(0))
        top_family = _exact_base(top_group[0])[1]
        amt, u = from_base(top_total, top_family)
        top_row = max(top_group, key=lambda r: _exact_base(r)[0])
        return top_row, {"quantity": format_decimal(amt), "unit": u}

    if required is None:
        if groups:
            top_row, avail_summary = _largest_exact_summary()
            return {
                "state": "check",
                "detail": "Check amount. The recipe or the pantry does not have a comparable quantity.",
                "batch": top_row,
                "available": avail_summary,
                "shortfall": None,
                "unit_mismatch": False,
                "unknown_quantity": False,
            }
        if approximate:
            return {
                "state": "check",
                "detail": "Check amount. Pantry quantity is not tracked as an exact number.",
                "batch": approximate[0],
                "available": None,
                "shortfall": None,
                "unit_mismatch": False,
                "unknown_quantity": True,
            }
        return {
            "state": "missing",
            "detail": "No stock.",
            "batch": None,
            "available": None,
            "shortfall": None,
            "unit_mismatch": False,
            "unknown_quantity": False,
        }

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
        if groups:
            top_row, avail_summary = _largest_exact_summary()
            return {
                "state": "unit_mismatch",
                "detail": (
                    f"Unit mismatch: pantry has {avail_summary['quantity']} {avail_summary['unit']}, "
                    f"but recipe asks for {required[0]} {required[1]}. Confirm manually."
                ),
                "batch": top_row,
                "available": avail_summary,
                "shortfall": None,
                "unit_mismatch": True,
                "unknown_quantity": False,
            }
        target_approx = approximate[0] if approximate else batches[0]
        raw_status = (target_approx.get("stock_status") or "").strip().lower()
        raw_label = (target_approx.get("quantity_label") or "").strip().lower()
        has_known_approx_band = raw_status in {"enough", "low"} or raw_label in {"enough", "low"}
        return {
            "state": "check" if has_known_approx_band else "unknown_quantity",
            "detail": (
                "Check amount. Pantry stock is approximate or uses a unit that was not converted."
                if has_known_approx_band
                else "Unknown pantry quantity. Confirm whether this item is running low, used up, or unchanged."
            ),
            "batch": target_approx,
            "available": None,
            "shortfall": None,
            "unit_mismatch": False,
            "unknown_quantity": True,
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
            "unit_mismatch": False,
            "unknown_quantity": False,
        }
    gap_amount, gap_unit = from_base(required_base - total, family)
    return {
        "state": "short",
        "detail": f"{format_decimal(gap_amount)} {gap_unit} more needed.",
        "batch": primary,
        "available": available,
        "shortfall": {"quantity": format_decimal(gap_amount), "unit": gap_unit},
        "unit_mismatch": False,
        "unknown_quantity": False,
    }


_COUNT_WORDS = {"count", "pc", "pcs", "piece", "pieces", "egg", "eggs", "clove", "cloves"}
_UNCONVERTED_UNIT_WORDS = {
    "oz",
    "lb",
    "lbs",
    "carton",
    "cartons",
    "pack",
    "packs",
    "packet",
    "packets",
    "can",
    "cans",
    "bottle",
    "bottles",
    "bunch",
    "bunches",
}

UNSPECIFIED_WORDS = {
    "to taste",
    "taste",
    "a pinch",
    "pinch",
    "pinches",
    "as needed",
    "if needed",
    "a splash",
    "splash",
    "splashes",
    "a dash",
    "dash",
    "dashes",
    "a handful",
    "handful",
    "handfuls",
    "a drizzle",
    "drizzle",
    "some",
    "optional",
    "for garnish",
    "to garnish",
    "for serving",
    "to serve",
    "for frying",
    "for dusting",
    "for greasing",
}

_UNSPECIFIED_UNIT_TOKENS = {
    "pinch",
    "pinches",
    "dash",
    "dashes",
    "splash",
    "splashes",
    "handful",
    "handfuls",
    "drizzle",
    "taste",
}


def is_unspecified_quantity(quantity, unit: Optional[str] = None) -> bool:
    """Return True when a recipe amount is qualitative ('to taste', 'pinch', etc.) or empty."""
    if parse_recipe_amount(quantity, unit) is not None:
        return False
    qty_text = "" if quantity is None else str(quantity).strip()
    unit_text = (unit or "").strip()
    if not qty_text and not unit_text:
        return True
    combined = " ".join(f"{qty_text} {unit_text}".lower().split())
    if combined in UNSPECIFIED_WORDS:
        return True
    if any(tok in _UNSPECIFIED_UNIT_TOKENS for tok in combined.split()):
        return True
    if not any(ch.isdigit() for ch in combined):
        return True
    return False


def has_incompatible_measured_unit(quantity, unit: Optional[str] = None) -> bool:
    """Return True only when an explicit numeric amount has an unconvertible measured unit."""
    if parse_recipe_amount(quantity, unit) is not None:
        return False
    if is_unspecified_quantity(quantity, unit):
        return False
    qty_text = "" if quantity is None else str(quantity).strip()
    unit_text = (unit or "").strip()
    combined = " ".join(f"{qty_text} {unit_text}".lower().split())
    tokens = set(combined.split())
    if tokens.intersection(_UNCONVERTED_UNIT_WORDS):
        return True
    return bool(unit_text) and canonical_unit(unit_text) is None


def parse_item_input(
    raw_name: str,
    quantity=None,
    unit: Optional[str] = None,
    quantity_label: Optional[str] = None,
    tracking_mode: Optional[str] = None,
    stock_status: Optional[str] = None,
) -> dict:
    """Parse an item entry consistently across pantry, shopping, deficits, and transfers.

    Extracts inline amounts from `raw_name` (e.g., 'milk 1 L', '1.5 L milk', '6 eggs')
    whenever explicit numeric `quantity` was not separately supplied.
    """
    import re

    cleaned_name = " ".join((raw_name or "").strip().split())
    if not cleaned_name:
        raise QuantityError("An item needs a name.")

    qty_str = "" if quantity is None else str(quantity).strip()
    unit_str = (unit or "").strip()
    label_str = (quantity_label or "").strip()

    has_explicit_qty = bool(qty_str)
    has_meaningful_label = bool(label_str) and label_str.lower() not in {"enough"}

    # Extract embedded quantity/unit from name when no explicit amount was passed.
    if not has_explicit_qty and not has_meaningful_label and tracking_mode != "exact":
        # 1. Suffix: "milk 1 L", "pasta 500g", "milk 2 cartons", "lemons 3"
        suffix = re.match(
            r"^(?P<name>[A-Za-z][A-Za-z0-9\s,'()/-]*?)\s+(?P<amt>\d+(?:\.\d+)?)\s*(?P<u_tok>[A-Za-z]+)?$",
            cleaned_name,
        )
        if suffix and len(suffix.group("name").strip()) >= 2:
            cand_name = " ".join(suffix.group("name").strip().split())
            amt_tok = suffix.group("amt")
            u_tok = suffix.group("u_tok") or ""
            canon = canonical_unit(u_tok) if u_tok else None
            if canon or (u_tok.lower() in _COUNT_WORDS):
                cleaned_name = cand_name
                fields = stock_fields_from_input(
                    {
                        "tracking_mode": "exact",
                        "quantity": amt_tok,
                        "unit": canon or "count",
                        "stock_status": stock_status,
                    }
                )
                return {"name": cleaned_name, **fields}
            if not u_tok:
                cleaned_name = cand_name
                fields = stock_fields_from_input(
                    {
                        "tracking_mode": "exact",
                        "quantity": amt_tok,
                        "unit": "count",
                        "stock_status": stock_status,
                    }
                )
                return {"name": cleaned_name, **fields}
            if u_tok.lower() in _UNCONVERTED_UNIT_WORDS:
                cleaned_name = cand_name
                fields = interpret_label(f"{amt_tok} {u_tok}")
                return {"name": cleaned_name, **fields}

        # 2. Prefix: "1 L milk", "500g rice", "6 eggs", "2 cartons milk"
        prefix = re.match(
            r"^(?P<amt>\d+(?:\.\d+)?)\s*(?P<u_tok>[A-Za-z]+)?\s+(?P<name>[A-Za-z].*)$",
            cleaned_name,
        )
        if prefix:
            amt_tok = prefix.group("amt")
            u_tok = prefix.group("u_tok") or ""
            rest_name = " ".join(prefix.group("name").strip().split())
            canon = canonical_unit(u_tok) if u_tok else None
            if u_tok and (canon or u_tok.lower() in _COUNT_WORDS) and len(rest_name) >= 2:
                # Special case: "6 eggs" where regex put "eggs" in u_tok only if rest_name existed;
                # here rest_name exists (e.g. "1 L milk" -> u_tok="L", rest_name="milk").
                cleaned_name = rest_name
                fields = stock_fields_from_input(
                    {
                        "tracking_mode": "exact",
                        "quantity": amt_tok,
                        "unit": canon or "count",
                        "stock_status": stock_status,
                    }
                )
                return {"name": cleaned_name, **fields}
            if u_tok and u_tok.lower() in _UNCONVERTED_UNIT_WORDS and len(rest_name) >= 2:
                cleaned_name = rest_name
                fields = interpret_label(f"{amt_tok} {u_tok}")
                return {"name": cleaned_name, **fields}
            if not u_tok and len(rest_name) >= 2:
                # e.g. "6 eggs" -> u_tok is None, rest_name is "eggs"
                cleaned_name = rest_name
                fields = stock_fields_from_input(
                    {
                        "tracking_mode": "exact",
                        "quantity": amt_tok,
                        "unit": "count",
                        "stock_status": stock_status,
                    }
                )
                return {"name": cleaned_name, **fields}
            # Also handle "6 organic eggs" when u_tok="organic" (not a unit) -> count!
            if u_tok and not canon and u_tok.lower() not in _UNCONVERTED_UNIT_WORDS:
                combined_noun = f"{u_tok} {rest_name}".strip()
                if len(combined_noun) >= 2:
                    cleaned_name = combined_noun
                    fields = stock_fields_from_input(
                        {
                            "tracking_mode": "exact",
                            "quantity": amt_tok,
                            "unit": "count",
                            "stock_status": stock_status,
                        }
                    )
                    return {"name": cleaned_name, **fields}

    # Explicit quantity provided without separate unit, e.g. quantity="1 L" or quantity="3"
    if has_explicit_qty and not unit_str:
        interp = interpret_label(qty_str)
        if interp["tracking_mode"] == "exact":
            return {"name": cleaned_name, **interp}
        if tracking_mode != "exact" and _number_token(qty_str) is not None:
            fields = stock_fields_from_input(
                {
                    "tracking_mode": "exact",
                    "quantity": qty_str,
                    "unit": "count",
                    "stock_status": stock_status,
                }
            )
            return {"name": cleaned_name, **fields}

    fields = stock_fields_from_input(
        {
            "tracking_mode": tracking_mode,
            "quantity": qty_str or None,
            "unit": unit_str or None,
            "quantity_label": label_str or None,
            "stock_status": stock_status,
        }
    )
    return {"name": cleaned_name, **fields}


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
        norm_qty, norm_unit = normalize_storage_amount(amount, unit)
        return {
            "tracking_mode": "exact",
            "quantity": norm_qty,
            "unit": norm_unit,
            "stock_status": resolved,
            "quantity_needs_review": False,
            "quantity_label": f"{norm_qty} {norm_unit}",
        }
    if status in {"enough", "low", "out"} or (data.get("quantity_label") or "").strip().lower() in {"enough", "low", "out"}:
        label = status or (data.get("quantity_label") or "").strip().lower()
        return interpret_label(label)
    if data.get("quantity_label") is not None:
        return interpret_label(data.get("quantity_label"))
    return interpret_label("enough")
