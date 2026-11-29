import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

NON_PURCHASABLE_NAMES = {
    "water",
    "tap water",
    "warm water",
    "hot water",
    "cold water",
    "boiling water",
    "lukewarm water",
    "ice water",
    "filtered water",
    "drinking water",
    "salted water",
    "room temperature water",
    "pasta water",
    "reserved pasta water",
    "pasta cooking water",
    "starchy pasta water",
    "noodle water",
    "reserved noodle water",
    "noodle cooking water",
    "cooking water",
    "boiling pasta water",
    "steaming water",
    "soaking water",
    "ice",
    "ice cube",
    "ice cubes",
    "crushed ice",
}

_NON_PURCHASABLE_WATER_RE = re.compile(
    r"^(?:reserved\s+)?(?:pasta|noodle|cooking|boiling|tap|warm|hot|cold|ice|salted|starchy)\s+water$",
    flags=re.IGNORECASE,
)

_OPTIONAL_RE = re.compile(
    r"\b(?:optional|for garnish|to garnish|for serving|to serve)\b",
    flags=re.IGNORECASE,
)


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
        r"\b(?:finely|coarsely|thinly|freshly|lightly)?\s*(?:chopped|minced|diced|sliced|grated|crushed|peeled|ground|halved|quartered|shredded|julienned|cubed|seeded|seedless|boneless|skinless|melted|warm|cold|room temperature|divided|to taste|for garnish|to garnish|for serving|to serve)\b",
        r"\b(?:extra[- ]large|medium|large|small|jumbo|fresh|dried|raw|cooked|reserved|optional)\b",
    ]
    for pat in prep_patterns:
        text = re.sub(pat, " ", text, flags=re.IGNORECASE)
    # Strip count/container words when attached: "garlic cloves" -> "garlic", "cloves of garlic" -> "garlic"
    text = re.sub(r"\b(?:cloves?|sprigs?|heads?|stalks?|pinch|pinches)\s+(?:of\s+)?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:cloves?|sprigs?|heads?|stalks?)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"^\d+[\d./]*\s*", "", text)
    return " ".join(text.split())


def _singularize_phrase(phrase: str) -> str:
    parts = phrase.split()
    if not parts:
        return ""
    last = parts[-1]
    if last.endswith("oes") and len(last) > 4:
        last = last[:-2]
    elif last.endswith("ies") and len(last) > 4:
        last = last[:-3] + "y"
    elif last.endswith("s") and not last.endswith(("ss", "us", "is", "ce", "se")) and len(last) > 3:
        last = last[:-1]
    parts[-1] = last
    return " ".join(parts)


def identity(name: str) -> str:
    """Canonical pantry identity. Matching is exact after aliases and normalization, never a substring."""
    text = normalize_name(name)
    if not text:
        return ""
    tables = _tables()
    aliases = tables["aliases"]
    if text in aliases:
        return aliases[text]
    singular = _singularize_phrase(text)
    if singular in aliases:
        return aliases[singular]

    # Resolve compound "<specific_shape> <generic_parent>" (e.g., "rigatoni pasta" -> "rigatoni")
    families = tables.get("families") or {}
    for parent, members in families.items():
        parent_norm = _singularize_phrase(normalize_name(parent))
        member_norms = {_singularize_phrase(normalize_name(m)) for m in members}
        if singular in member_norms:
            return aliases.get(singular, singular)
        if singular.endswith(f" {parent_norm}"):
            prefix = singular[: -len(parent_norm) - 1].strip()
            if prefix in member_norms:
                return aliases.get(prefix, prefix)
        if singular.startswith(f"{parent_norm} "):
            suffix = singular[len(parent_norm) + 1 :].strip()
            if suffix in member_norms:
                return aliases.get(suffix, suffix)

    return singular


def is_non_purchasable(name: str) -> bool:
    """Return True for tap/pasta/cooking water or ice that users never add to grocery lists."""
    raw = (name or "").lower().replace("’", "'")
    raw = re.sub(r"\([^)]*\)", " ", raw)
    if "," in raw:
        raw = raw.split(",", 1)[0]
    raw = re.sub(r"^\d+[\d./]*\s*", "", raw)
    raw = " ".join(raw.split())
    norm = normalize_name(name)
    for candidate in (raw, norm):
        if not candidate:
            continue
        if candidate in NON_PURCHASABLE_NAMES:
            return True
        if _NON_PURCHASABLE_WATER_RE.match(candidate):
            return True
    return False


def is_optional_ingredient(name: str, role: Optional[str] = None) -> bool:
    """Return True if an ingredient is a garnish or explicitly marked optional."""
    if (role or "").strip().lower() in {"garnish", "optional"}:
        return True
    return bool(_OPTIONAL_RE.search(name or ""))


def same_identity(left: str, right: str) -> bool:
    canonical = identity(left)
    return bool(canonical) and canonical == identity(right)


def matching_items(name: str, pantry_items: list[dict]) -> list[dict]:
    return [item for item in pantry_items if same_identity(name, item.get("name") or "")]


def family_matching_items(name: str, pantry_items: list[dict]) -> list[dict]:
    """Return pantry items belonging to the same ingredient family (e.g., 'pasta' for 'rigatoni pasta')."""
    target = identity(name)
    if not target:
        return []
    families = _tables().get("families") or {}
    matched_rows: list[dict] = []
    seen_ids: set[int] = set()
    for parent, members in families.items():
        parent_id = identity(parent)
        member_ids = [identity(m) for m in members]
        all_ids = [parent_id, *member_ids]
        if target not in all_ids:
            continue
        candidates = [c for c in all_ids if c and c != target]
        for candidate in candidates:
            for item in matching_items(candidate, pantry_items):
                if id(item) not in seen_ids:
                    seen_ids.add(id(item))
                    matched_rows.append(item)
    return matched_rows


def family_swap(name: str, pantry_items: list[dict]) -> dict | None:
    """Return a pantry item in the same ingredient family (e.g., generic 'pasta' for 'rigatoni')."""
    matches = family_matching_items(name, pantry_items)
    return matches[0] if matches else None


def available_swap(name: str, pantry_items: list[dict]) -> dict | None:
    """A culinary substitute that is actually in the pantry. Identity match is not a swap."""
    family_match = family_swap(name, pantry_items)
    if family_match:
        return family_match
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
