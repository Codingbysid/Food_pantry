# PRD: Pantry-Aware Recipe Adaptation PWA (MVP)

## 1. Core Value Proposition
Close the gap between saving a recipe on Instagram and actually cooking it:
**Save recipes you want to try → adapt them to what you actually have.**

## 2. Core User Loop
Share/paste recipe link → confirm editable recipe card → check pantry → choose role-based adaptation (clean diff) → cook → one-tap confirm pantry changes.

## 3. Target & Scope
- **Target:** Personal / beta PWA (mobile-first web app) built to ship fast and validate with real cooking.
- **Stack:** Next.js (App Router, Tailwind CSS) + FastAPI (Python, `yt-dlp`, `FFmpeg`) + Supabase (Postgres + Storage) + Google GenAI SDK (`gemini-3.8-flash`).

## 4. Non-Negotiable Product Guardrails
1. **Never Silently Hallucinate:** Saving a link must always succeed, even if extraction is partial. Never invent ingredients or steps the creator did not show. Copy stated amounts exactly. If servings, total time, or a quantity is missing or only vague, fill a practical estimate and list it in `missing_fields` with an `Estimated:` note. Leave a field null only when a guess would change the dish, such as an unstated oven temperature.
2. **Role-Based Ingredients:** Every extracted ingredient must be tagged with its culinary role (`core`, `flexible`, or `garnish`)—never rely on naive ingredient-match percentages.
3. **Preserve Originals:** Adapted recipes are saved in `recipe_adaptations` and never overwrite the original `recipes` row.
4. **Allergy Safety:** Never mark a product or substitution as allergy-safe based solely on a photo or unverified brand match.

## 5. Sprint 1 Scope: Ingestion & Editable Recipe Cards
- **Link Ingestion:** User pastes an Instagram Reel URL. Backend downloads video/audio + caption via `yt-dlp` and extracts structured JSON via Gemini multimodal API.
- **Fallback Flow:** If `yt-dlp` fails (rate limit/private post) or extraction is incomplete, user can paste the caption or upload screenshots to parse/complete the card.
- **Editable Recipe Card:** Displays title, creator handle, source link, prep time, servings, AI-assigned category tags, ingredients (with role badges), and steps. Highlights `missing_fields` for quick inline editing before saving to Supabase.
- **Recipe Library:** Filterable grid/list of saved recipes by user categories ("High protein", "Quick dinners", "Indian", "Want to try").
