from typing import Literal, Optional

from pydantic import BaseModel

from services.identity import (
    available_swap,
    family_swap,
    identity,
    is_non_purchasable,
    known_conflicts,
    label_is_unverified,
    matching_items,
)
from services.quantity import assess_stock, parse_recipe_amount
from services.recipe_time import reconcile_recipe_times

BucketType = Literal[
    "ready_to_cook",
    "works_with_swap",
    "almost_there",
    "needs_adaptation",
    "check_quantities",
    "unresolved",
    "use_these_first",
]


class RecipeRecommendation(BaseModel):
    recipe_id: str
    title: str
    creator_handle: Optional[str] = None
    prep_time_minutes: Optional[int] = None
    cook_time_minutes: Optional[int] = None
    total_time_minutes: Optional[int] = None
    servings: Optional[int] = None
    tags: list[str] = []
    bucket: BucketType
    is_use_soon_priority: bool = False
    use_soon_matches: list[str] = []
    matched_items: list[str] = []
    missing_core: list[str] = []
    missing_flexible: list[str] = []
    missing_garnish: list[str] = []
    missing_required: list[str] = []
    swap_plan: list[str] = []
    dietary_conflicts: list[str] = []
    label_checks: list[str] = []
    unresolved_reasons: list[str] = []
    low_stock_warnings: list[str] = []
    quantity_checks: list[str] = []
    quantity_shorts: list[str] = []
    why_it_works: str
    what_changes: str
    result_difference: str


def _label(ingredient: dict) -> str:
    name = (ingredient.get("name") or "").strip()
    quantity = ingredient.get("quantity")
    return f"{quantity} {name}".strip() if quantity else name


def rank_recipes_for_tonight(
    recipes: list[dict],
    pantry_items: list[dict],
    tag_filter: Optional[str] = None,
    profile: Optional[dict] = None,
) -> dict[str, list[dict]]:
    """Group saved recipes by what is actually in the pantry."""
    profile = profile or {}
    allergies = [item for item in (profile.get("allergies") or []) if str(item).strip()]
    dietary_rules = [item for item in (profile.get("dietary_rules") or []) if str(item).strip()]
    use_soon = {identity(item.get("name") or "") for item in pantry_items if item.get("use_soon")}
    low_stock = {
        identity(item.get("name") or "")
        for item in pantry_items
        if str(item.get("quantity_label") or "").strip().lower() == "low"
        or str(item.get("stock_status") or "").strip().lower() == "low"
    }

    buckets: dict[str, list[dict]] = {
        "ready_to_cook": [],
        "works_with_swap": [],
        "almost_there": [],
        "needs_adaptation": [],
        "check_quantities": [],
        "unresolved": [],
        "use_these_first": [],
    }

    for recipe in recipes:
        tags = recipe.get("tags") or []
        if tag_filter and tag_filter != "All":
            if tag_filter.lower() not in [tag.lower() for tag in tags]:
                continue

        ingredients = [item for item in (recipe.get("ingredients") or []) if (item.get("name") or "").strip()]
        steps = [step for step in (recipe.get("steps") or []) if (step.get("instruction") or "").strip()]
        unresolved: list[str] = []
        if not ingredients:
            unresolved.append("This card has no ingredients yet.")
        if not steps:
            unresolved.append("This card has no cooking steps yet.")

        matched: list[str] = []
        missing_core: list[str] = []
        missing_flexible: list[str] = []
        missing_garnish: list[str] = []
        missing_required: list[str] = []
        swap_plan: list[str] = []
        conflicts: list[str] = []
        label_checks: list[str] = []
        low_warnings: list[str] = []
        soon_matches: list[str] = []
        quantity_checks: list[str] = []
        quantity_shorts: list[str] = []

        def _on_hand(rows: list[dict]) -> list[dict]:
            kept = []
            for row in rows:
                if str(row.get("stock_status") or "").lower() == "out":
                    continue
                if row.get("tracking_mode") == "exact" and str(row.get("quantity")) in {"0", "0.0"}:
                    continue
                kept.append(row)
            return kept

        for ingredient in ingredients:
            name = ingredient.get("name") or ""
            role = ingredient.get("role") or "core"
            label = _label(ingredient)
            if is_non_purchasable(name):
                matched.append(label)
                continue
            conflicts.extend(f"{name}: {reason}" for reason in known_conflicts(name, allergies, dietary_rules))
            owned = _on_hand(matching_items(name, pantry_items))
            if owned:
                required = parse_recipe_amount(ingredient.get("quantity"), ingredient.get("unit"))
                assessment = assess_stock(required, owned)
                canonical = identity(name)
                if canonical in use_soon:
                    soon_matches.append(name.strip())
                if canonical in low_stock:
                    low_warnings.append(name.strip())
                if any(label_is_unverified(item, allergies) for item in owned):
                    label_checks.append(name.strip())
                if assessment["state"] == "enough":
                    matched.append(label)
                    continue
                if assessment["state"] == "short":
                    quantity_shorts.append(f"{name.strip()}: {assessment['detail']}")
                    continue
                has_approx = any(
                    str(r.get("stock_status") or r.get("quantity_label") or "").lower() in {"enough", "low"}
                    for r in owned
                    if r.get("tracking_mode") != "exact"
                )
                if has_approx:
                    matched.append(label)
                    continue
                if role != "garnish":
                    quantity_checks.append(f"{name.strip()}: {assessment['detail']}")
                else:
                    missing_garnish.append(label)
                continue
            if role == "garnish":
                missing_garnish.append(label)
                continue
            on_hand_items = _on_hand(pantry_items)
            replacement = family_swap(name, on_hand_items) or (
                available_swap(name, on_hand_items) if role == "flexible" else None
            )
            if replacement:
                required = parse_recipe_amount(ingredient.get("quantity"), ingredient.get("unit"))
                swap_amount = assess_stock(required, [replacement])
                replacement_approx = (
                    replacement.get("tracking_mode") != "exact"
                    and str(replacement.get("stock_status") or replacement.get("quantity_label") or "").lower()
                    in {"enough", "low"}
                )
                if swap_amount["state"] == "enough" or replacement_approx or required is None:
                    swap_plan.append(f"Use {replacement.get('name')} instead of {name.strip()}.")
                else:
                    quantity_checks.append(
                        f"Check {replacement.get('name')} before using it instead of {name.strip()}."
                    )
                missing_flexible.append(label)
                continue
            missing_required.append(label)
            if role == "flexible":
                missing_flexible.append(label)
            else:
                missing_core.append(label)

        conflicts = list(dict.fromkeys(conflicts))
        if unresolved:
            bucket: BucketType = "unresolved"
            why = "This card is not ready to cook."
            changes = " ".join(unresolved)
            difference = "Finish the card before treating it as a recipe."
        elif conflicts or label_checks:
            bucket = "needs_adaptation"
            why = "This recipe conflicts with a kitchen rule, or a label still needs checking."
            parts = []
            if conflicts:
                parts.append("Known conflict: " + "; ".join(conflicts) + ".")
            if label_checks:
                parts.append("Read the label before using " + ", ".join(label_checks) + ". A brand name is not proof it is safe.")
            changes = " ".join(parts)
            difference = "Do not treat this as ready until the conflict or label is resolved."
        elif not missing_required and (quantity_checks or quantity_shorts):
            bucket = "check_quantities"
            why = "The names match, but a required amount still needs checking."
            notes = quantity_shorts + quantity_checks
            changes = " ".join(notes) if notes else "Check the amounts before calling this ready."
            difference = "This is not marked ready until the amounts are confirmed."
        elif not missing_required and not swap_plan:
            bucket = "ready_to_cook"
            why = "The ingredients this dish needs are in the pantry."
            if missing_garnish:
                changes = "Optional finish not in the pantry: " + ", ".join(missing_garnish) + "."
                difference = "The dish still holds together without that finish."
            else:
                changes = "Nothing needs to change."
                difference = "Cook it as the card is written."
        elif not missing_required and swap_plan:
            bucket = "works_with_swap"
            why = "A pantry item can stand in for what the card is missing."
            changes = " ".join(swap_plan)
            difference = "The dish stays recognizable. Texture or richness may change."
        elif 1 <= len(missing_required) <= 2:
            bucket = "almost_there"
            why = f"{len(missing_required)} required item(s) are still missing."
            changes = "Still need " + ", ".join(missing_required) + "."
            difference = "Buying or adapting those items is what makes the dish possible."
        else:
            bucket = "needs_adaptation"
            why = "Too many required ingredients are missing for a straight cook."
            changes = "Still need " + ", ".join(missing_required) + "." if missing_required else "Ask for an adaptation."
            difference = "This needs a real adaptation, not a claim that it is ready."

        if low_warnings and bucket == "ready_to_cook":
            changes += " Running low: " + ", ".join(low_warnings) + "."

        prep_t, cook_t, total_t = reconcile_recipe_times(
            recipe.get("prep_time_minutes"),
            recipe.get("cook_time_minutes"),
            steps,
        )
        recommendation = RecipeRecommendation(
            recipe_id=str(recipe["id"]),
            title=recipe.get("title") or "Untitled recipe",
            creator_handle=recipe.get("creator_handle"),
            prep_time_minutes=prep_t,
            cook_time_minutes=cook_t,
            total_time_minutes=total_t,
            servings=recipe.get("servings"),
            tags=tags,
            bucket=bucket,
            is_use_soon_priority=bool(soon_matches) and bucket in {"ready_to_cook", "works_with_swap", "almost_there", "check_quantities"},
            use_soon_matches=soon_matches,
            matched_items=matched,
            missing_core=missing_core,
            missing_flexible=missing_flexible,
            missing_garnish=missing_garnish,
            missing_required=missing_required,
            swap_plan=swap_plan,
            dietary_conflicts=conflicts,
            label_checks=label_checks,
            unresolved_reasons=unresolved,
            low_stock_warnings=low_warnings,
            quantity_checks=quantity_checks,
            quantity_shorts=quantity_shorts,
            why_it_works=why,
            what_changes=changes,
            result_difference=difference,
        ).model_dump()

        buckets[bucket].append(recommendation)
        if recommendation["is_use_soon_priority"]:
            buckets["use_these_first"].append(recommendation)

    return buckets
