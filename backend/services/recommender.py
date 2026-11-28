from typing import Literal, Optional

from pydantic import BaseModel

BucketType = Literal["ready_to_cook", "works_with_swap", "almost_there", "use_these_first"]


class RecipeRecommendation(BaseModel):
    recipe_id: str
    title: str
    creator_handle: Optional[str] = None
    prep_time_minutes: Optional[int] = None
    servings: Optional[int] = None
    tags: list[str] = []
    bucket: BucketType
    is_use_soon_priority: bool = False
    use_soon_matches: list[str] = []
    matched_items: list[str] = []
    missing_core: list[str] = []
    missing_flexible: list[str] = []
    missing_garnish: list[str] = []
    low_stock_warnings: list[str] = []
    why_it_works: str
    what_changes: str
    result_difference: str


def _normalize(text: str) -> str:
    return " ".join(text.lower().strip().split())


def _is_available(ingredient_name: str, pantry_names: set[str]) -> bool:
    ingredient = _normalize(ingredient_name)
    if not ingredient:
        return False
    if ingredient in pantry_names:
        return True
    for pantry_name in pantry_names:
        if pantry_name and (pantry_name in ingredient or ingredient in pantry_name):
            return True
    return False


def rank_recipes_for_tonight(
    recipes: list[dict],
    pantry_items: list[dict],
    tag_filter: Optional[str] = None,
) -> dict[str, list[dict]]:
    """Group saved recipes by culinary role, not by a raw match percentage."""
    pantry_names: set[str] = set()
    use_soon_names: set[str] = set()
    low_stock_names: set[str] = set()

    for item in pantry_items:
        name = _normalize(item.get("name", ""))
        if not name:
            continue
        pantry_names.add(name)
        if item.get("use_soon"):
            use_soon_names.add(name)
        if _normalize(item.get("quantity_label") or "") == "low":
            low_stock_names.add(name)

    buckets: dict[str, list[dict]] = {
        "ready_to_cook": [],
        "works_with_swap": [],
        "almost_there": [],
        "use_these_first": [],
    }

    for recipe in recipes:
        tags = recipe.get("tags") or []
        if tag_filter and tag_filter != "All":
            if tag_filter.lower() not in [tag.lower() for tag in tags]:
                continue

        ingredients = recipe.get("ingredients") or []
        matched: list[str] = []
        missing_core: list[str] = []
        missing_flexible: list[str] = []
        missing_garnish: list[str] = []
        low_warnings: list[str] = []
        soon_matches: list[str] = []

        for ingredient in ingredients:
            name = (ingredient.get("name") or "").strip()
            if not name:
                continue
            role = ingredient.get("role", "core")
            quantity = ingredient.get("quantity")
            label = f"{quantity} {name}".strip() if quantity else name

            if _is_available(name, pantry_names):
                matched.append(label)
                if _is_available(name, use_soon_names):
                    soon_matches.append(name)
                if _is_available(name, low_stock_names):
                    low_warnings.append(name)
            elif role == "garnish":
                missing_garnish.append(label)
            elif role == "flexible":
                missing_flexible.append(label)
            else:
                missing_core.append(label)

        if len(missing_core) == 0 and len(missing_flexible) == 0:
            primary_bucket: BucketType = "ready_to_cook"
            why_it_works = f"Every essential and flexible ingredient is in your pantry ({len(matched)} matched)."
            if missing_garnish:
                what_changes = f"Skipping optional garnish only: {', '.join(missing_garnish)}."
                result_difference = "Flavor and structure stay intact; only a light finish is skipped."
            else:
                what_changes = "No substitutions or omissions needed."
                result_difference = "Matches the recipe as written."
        elif len(missing_core) == 0 and 1 <= len(missing_flexible) <= 2:
            primary_bucket = "works_with_swap"
            why_it_works = (
                f"All core ingredients are covered; only flexible item(s) need a swap: {', '.join(missing_flexible)}."
            )
            what_changes = f"Swap or adapt {', '.join(missing_flexible)} using what you already have."
            result_difference = "The dish stays itself; texture or richness may shift slightly."
        elif 1 <= len(missing_core) <= 2:
            primary_bucket = "almost_there"
            why_it_works = (
                f"You already have {len(matched)} matching items and are only {len(missing_core)} core ingredient(s) short."
            )
            what_changes = f"Pick up {', '.join(missing_core)}, or ask the recipe to adapt around them."
            result_difference = "A core building block is missing, so skipping it would change the dish."
        else:
            continue

        if low_warnings:
            what_changes += f" Note: {', '.join(low_warnings)} marked low in the pantry."

        is_soon = len(soon_matches) > 0
        if is_soon:
            why_it_works = f"Uses soon-to-expire item(s): {', '.join(soon_matches)}. " + why_it_works

        recommendation = RecipeRecommendation(
            recipe_id=str(recipe["id"]),
            title=recipe["title"],
            creator_handle=recipe.get("creator_handle"),
            prep_time_minutes=recipe.get("prep_time_minutes"),
            servings=recipe.get("servings"),
            tags=tags,
            bucket=primary_bucket,
            is_use_soon_priority=is_soon,
            use_soon_matches=soon_matches,
            matched_items=matched,
            missing_core=missing_core,
            missing_flexible=missing_flexible,
            missing_garnish=missing_garnish,
            low_stock_warnings=low_warnings,
            why_it_works=why_it_works,
            what_changes=what_changes,
            result_difference=result_difference,
        ).model_dump()

        buckets[primary_bucket].append(recommendation)
        if is_soon:
            buckets["use_these_first"].append(recommendation)

    return buckets
