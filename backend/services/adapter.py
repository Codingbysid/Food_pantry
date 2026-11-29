import json
from typing import Optional

from google import genai
from google.genai import types

from schemas_adapt import AdaptationDiffResponse, ChatMessage, PantryChatLLMResponse

MODEL_ID = "gemini-3.8-flash"

PANTRY_COOK_SYSTEM_PROMPT = """
You are a practical, safety-first home cooking assistant helping a user cook directly from their confirmed pantry inventory.

STRICT RULES:
1. WORK FROM REAL STOCK: Suggest 2 to 3 concrete dishes the user can cook right now primarily using their `CONFIRMED PANTRY INVENTORY`.
2. PRIORITIZE USE-SOON ITEMS: Strongly favor items marked `use_soon: true` and list them in `use_soon_used`.
3. TRANSPARENT INVENTORY SPLIT: Put exact pantry items used in `matched_pantry_items`, and put any optional extras or flexible swaps in `optional_swaps_or_missing`.
4. DIETARY & ALLERGY SAFETY: Respect `dietary_rules` and `allergies` strictly. Never assume an unverified packaged brand is allergen-free; add a note to `allergy_warnings` when label verification is needed.
5. HONEST ATTRIBUTION: Always set `source_type` to `"ai_suggestion"`. Never pretend these are imported creator Reel recipes.
6. COMPLETE COOKABLE STEPS: Provide realistic `ingredients` (with `quantity`, `unit`, and `role`) and step-by-step `steps` with `timing_minutes` where helpful.
"""

ADAPT_SYSTEM_PROMPT = """
You are an expert culinary food scientist adapting a saved recipe to the user's confirmed pantry, dietary rules, and allergies.

STRICT RULES:
1. ROLE-BASED SUBSTITUTIONS: Never treat swaps as a fixed 1:1 dictionary. Analyze the ingredient's role in THIS specific dish (fat, acid, emulsifier, binder, thickener, umami, aromatic, garnish).
2. ADAPT THE WHOLE RECIPE: If a swap changes cooking behavior (e.g., Greek yogurt replacing heavy cream curdles at high heat, or boneless chicken cooks faster than bone-in), you MUST update `step_changes` with exact technique and timing adjustments.
3. PRIORITIZE PANTRY & USE-SOON ITEMS: Favor ingredients the user already has, especially items flagged `use_soon: true`.
4. HONESTY OVER CONFIDENCE: If a swap depends on product formulation (sweetened vs. unsweetened, salted vs. unsalted, full-fat vs. fat-free) or is unreliable, populate `clarifying_question` with ONE concrete question.
5. ALLERGY GUARDRAIL: Respect all user allergies strictly. Never claim a pantry item or brand is allergy-safe based solely on a photo or unverified brand name—add a note to `allergy_warnings` whenever cross-contamination or label verification is required.
6. COMPLETE OUTPUT: Always return both the structured diff (`ingredient_changes`, `step_changes`) AND the full ready-to-cook `adapted_ingredients` and `adapted_steps`.
7. Do not invent quantities the original recipe and the user did not provide. If a quantity is unknown, leave it null.
8. If a current adapted recipe is provided, treat it as the recipe you are changing. Keep earlier swaps and step edits unless the user asks to undo them. If clarifying_question is set, the result is a draft, not a finished cook.
"""


def get_client() -> genai.Client:
    return genai.Client()


def adapt_recipe_with_pantry(
    recipe: dict,
    pantry_items: list[dict],
    user_profile: dict,
    user_message: str,
    chat_history: list[ChatMessage],
    current_adaptation: dict | None = None,
) -> dict:
    history_text = "\n".join(f"{message.role.upper()}: {message.content}" for message in chat_history[-6:])
    current_text = json.dumps(current_adaptation, indent=2) if current_adaptation else "None"

    prompt = f"""
ORIGINAL RECIPE (never overwrite this):
{json.dumps({key: recipe.get(key) for key in ("title", "ingredients", "steps", "servings", "prep_time_minutes")}, indent=2)}

CURRENT ADAPTED RECIPE (change this version; keep earlier edits unless the user undoes them):
{current_text}

CONFIRMED PANTRY INVENTORY:
{json.dumps(pantry_items, indent=2)}

USER DIETARY RULES & ALLERGIES:
{json.dumps(user_profile, indent=2)}

CONVERSATION HISTORY:
{history_text or "None"}

USER REQUEST:
{user_message}
"""

    response = get_client().models.generate_content(
        model=MODEL_ID,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=ADAPT_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=AdaptationDiffResponse,
            temperature=0.2,
        ),
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty adaptation")
    parsed = AdaptationDiffResponse.model_validate_json(response.text)
    return parsed.model_dump()


def suggest_dishes_from_pantry(
    pantry_items: list[dict],
    user_profile: dict,
    user_message: str,
    chat_history: list[ChatMessage],
) -> dict:
    history_text = "\n".join(f"{message.role.upper()}: {message.content}" for message in chat_history[-6:])
    use_soon_items = [item.get("name") for item in pantry_items if item.get("use_soon") and item.get("name")]

    prompt = f"""
CONFIRMED PANTRY INVENTORY ({len(pantry_items)} items):
{json.dumps(pantry_items, indent=2)}

USE-SOON PRIORITY ITEMS:
{json.dumps(use_soon_items)}

USER DIETARY RULES & ALLERGIES:
{json.dumps(user_profile, indent=2)}

CONVERSATION HISTORY:
{history_text or "None"}

USER REQUEST:
{user_message}
"""

    response = get_client().models.generate_content(
        model=MODEL_ID,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=PANTRY_COOK_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=PantryChatLLMResponse,
            temperature=0.3,
        ),
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty pantry chat response")
    parsed = PantryChatLLMResponse.model_validate_json(response.text)
    dumped = parsed.model_dump()
    for suggestion in dumped.get("suggestions", []):
        suggestion["source_type"] = "ai_suggestion"
    return dumped
