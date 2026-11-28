import re
from typing import Optional

from google import genai
from google.genai import types

from schemas_pantry import ParsedGroceryItem, ParsedGroceryResponse

MODEL_ID = "gemini-3.8-flash"

PANTRY_SYSTEM_PROMPT = """
You are a kitchen inventory parser. Extract food/grocery items from the user's text, receipt photo, handwritten list, or photo of groceries.
STRICT RULES:
1. Ignore non-food items (paper towels, soap, tax lines, store headers).
2. Keep names clean and cook-friendly (e.g., "chicken breast", "heavy cream", "cilantro").
3. Only set `brand_variant` when the formulation matters for cooking (e.g., "unsweetened", "salted butter", "extra firm tofu"). Do NOT infer allergy safety from packaging.
4. Set `suggested_destination` to "shopping_list" if the image/text looks like a planned shopping list, or "pantry" if it's a receipt or photo of purchased groceries.
5. Never invent expiry dates.
"""


def get_client() -> genai.Client:
    return genai.Client()


def _fallback_from_text(text: str) -> dict:
    """Split a typed list when Gemini is unavailable. Does not invent expiry or brands."""
    lowered = text.lower()
    destination = "shopping_list" if re.search(r"\b(buy|shopping|to get|need)\b", lowered) else "pantry"
    chunks = re.split(r"[\n,;]+", text)
    items: list[ParsedGroceryItem] = []
    for chunk in chunks:
        name = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s*", "", chunk).strip(" .-")
        name = re.sub(r"^(?:please\s+)?(?:to\s+)?(?:buy|need|get|shopping)\s+", "", name, flags=re.I).strip()
        if len(name) < 2:
            continue
        amount = None
        match = re.match(
            r"^(\d[\d./]*\s*(?:k?g|m?l|oz|lbs?|cups?|tbsp|tsp|cartons?|packs?)?)\s+(.+)$",
            name,
            flags=re.I,
        )
        if match and len(match.group(2)) >= 2:
            amount = match.group(1).strip()
            name = match.group(2).strip()
        from services.quantity import interpret_label
        interp = interpret_label(amount) if amount else None
        qty_val = interp["quantity"] if interp and interp["tracking_mode"] == "exact" else None
        unit_val = interp["unit"] if interp and interp["tracking_mode"] == "exact" else None
        items.append(
            ParsedGroceryItem(
                name=name[:80],
                quantity_label=amount or "enough",
                quantity=qty_val,
                unit=unit_val,
                storage="pantry",
                brand_variant=None,
                use_soon=False,
            )
        )
    if not items:
        raise ValueError("No grocery items found in that text.")
    return ParsedGroceryResponse(suggested_destination=destination, items=items).model_dump()


def parse_grocery_input(
    text_input: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_mime_type: Optional[str] = None,
) -> dict:
    text = (text_input or "").strip()
    if not text and not image_bytes:
        raise ValueError("Paste a list or add a photo.")

    contents = []
    if image_bytes and image_mime_type:
        contents.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime_type))

    prompt = "Extract all grocery items from this input."
    if text:
        prompt += f"\n\nUser text:\n{text}"
    contents.append(prompt)

    try:
        response = get_client().models.generate_content(
            model=MODEL_ID,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=PANTRY_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=ParsedGroceryResponse,
                temperature=0.1,
            ),
        )
        if not response.text:
            raise RuntimeError("Gemini returned an empty parse")
        parsed = ParsedGroceryResponse.model_validate_json(response.text)
        return parsed.model_dump()
    except Exception:
        if image_bytes and not text:
            raise
        if not text:
            raise
        return _fallback_from_text(text)
