import json
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _tables() -> dict:
    raw = (Path(__file__).resolve().parents[2] / "shared" / "ingredient_identity.json").read_text()
    return json.loads(raw)


def normalize_name(value: str) -> str:
    text = (value or "").lower().replace("’", "'")
    text = re.sub(r"\([^)]*\)", " ", text)
    # Strip trailing prep clauses after commas (e.g. "onion, finely chopped" -> "onion")
    if "," in text:
        text = text.split(",", 1)[0]
    prep_patterns = [
        r"\b(?:finely|coarsely|thinly|freshly)?\s*(?:chopped|minced|diced|sliced|grated|crushed|peeled|ground|to taste|warm|cold|melted)\b",
        r"\b(?:fresh|dried|raw|cooked)\b",
    ]
    for pat in prep_patterns:
        text = re.sub(pat, " ", text, flags=re.IGNORECASE)
    # Strip count/container words when attached: "garlic cloves" -> "garlic", "cloves of garlic" -> "garlic"
    text = re.sub(r"\b(?:cloves?|sprigs?|heads?|stalks?)\s+(?:of\s+)?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:cloves?|sprigs?|heads?|stalks?)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"^\d+[\d./]*\s*", "", text)
    return " ".join(text.split())


def identity(name: str) -> str:
    """Canonical pantry identity. Matching is exact after aliases and normalization, never a substring."""
    text = normalize_name(name)
    if not text:
        return ""
    tables = _tables()
    aliases = tables["aliases"]
    if text in aliases:
        return aliases[text]
    singular = text
    if singular.endswith("oes") and len(singular) > 4:
        singular = singular[:-2]
    elif singular.endswith("ies") and len(singular) > 4:
        singular = singular[:-3] + "i"
    elif singular.endswith("s") and not singular.endswith(("ss", "us", "is", "ce", "se")) and len(singular) > 3:
        singular = singular[:-1]
    if singular in aliases:
        return aliases[singular]
    return singular


def same_identity(left: str, right: str) -> bool:
    canonical = identity(left)
    return bool(canonical) and canonical == identity(right)


def matching_items(name: str, pantry_items: list[dict]) -> list[dict]:
    return [item for item in pantry_items if same_identity(name, item.get("name") or "")]


def available_swap(name: str, pantry_items: list[dict]) -> dict | None:
    """A culinary substitute that is actually in the pantry. Identity match is not a swap."""
    options = _tables()["swaps"].get(identity(name), [])
    for option in options:
        found = matching_items(option, pantry_items)
        if found:
            return found[0]
    return None


def known_conflicts(name: str, allergies: list[str], dietary_rules: list[str]) -> list[str]:
    """Known ingredient conflicts. A brand name is never treated as proof of safety."""
    canonical = identity(name)
    if not canonical:
        return []
    tables = _tables()
    conflicts: list[str] = []
    for allergy in allergies:
        blocked = {identity(item) for item in tables["allergen_identities"].get(allergy.strip().lower(), [])}
        if canonical in blocked or canonical == identity(allergy):
            conflicts.append(allergy.strip())
    for rule in dietary_rules:
        blocked = {identity(item) for item in tables["diet_blocked_identities"].get(rule.strip().lower(), [])}
        if canonical in blocked:
            conflicts.append(rule.strip())
    return conflicts


def label_is_unverified(item: dict, allergies: list[str]) -> bool:
    """A brand or variant is present, and an allergy means the label still has to be read."""
    if not allergies:
        return False
    return bool((item.get("brand_variant") or "").strip())
