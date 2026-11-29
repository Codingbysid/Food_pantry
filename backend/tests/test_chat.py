import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


class _Result:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, store, table_name):
        self.store = store
        self.table_name = table_name
        self.filters = []
        self._limit = None

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, count):
        self._limit = count
        return self

    def execute(self):
        rows = list(self.store.tables.get(self.table_name, []))
        matched = [row for row in rows if all(row.get(col) == val for col, val in self.filters)]
        if self._limit is not None:
            matched = matched[: self._limit]
        return _Result(matched)


class _FakeSupabase:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return _Query(self, name)


class DualModeChatTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_chat_succeeds_with_zero_saved_recipes_and_pantry_items(self):
        fake_db = _FakeSupabase(
            {
                "recipes": [],
                "pantry_items": [
                    {
                        "id": "p-1",
                        "user_id": "u-chat-1",
                        "name": "spinach",
                        "storage": "fridge",
                        "quantity": 200,
                        "unit": "g",
                        "tracking_mode": "exact",
                        "stock_status": "enough",
                        "use_soon": True,
                    },
                    {
                        "id": "p-2",
                        "user_id": "u-chat-1",
                        "name": "paneer",
                        "storage": "fridge",
                        "quantity": 200,
                        "unit": "g",
                        "tracking_mode": "exact",
                        "stock_status": "enough",
                        "use_soon": False,
                    },
                ],
                "user_profile": [
                    {
                        "user_id": "u-chat-1",
                        "dietary_rules": ["Vegetarian"],
                        "allergies": ["Peanuts"],
                        "custom_categories": [],
                    }
                ],
            }
        )

        mock_llm_output = {
            "assistant_reply": "You can make quick Palak Paneer tonight using your use-soon spinach!",
            "clarifying_question": None,
            "suggestions": [
                {
                    "title": "Weeknight Garlic Palak Paneer",
                    "prep_time_minutes": 20,
                    "servings": 2,
                    "summary": "Uses your fresh spinach before it wilts and sears the paneer.",
                    "matched_pantry_items": ["spinach", "paneer"],
                    "use_soon_used": ["spinach"],
                    "optional_swaps_or_missing": ["garam masala", "cream (optional)"],
                    "ingredients": [
                        {"name": "spinach", "quantity": "200", "unit": "g", "role": "core"},
                        {"name": "paneer", "quantity": "200", "unit": "g", "role": "core"},
                    ],
                    "steps": [
                        {"step_number": 1, "instruction": "Blanch and blend the spinach.", "timing_minutes": 6},
                        {"step_number": 2, "instruction": "Simmer paneer cubes in spiced spinach.", "timing_minutes": 10},
                    ],
                    "tags": ["Indian", "Quick dinners"],
                    "allergy_warnings": [],
                    "source_type": "ai_suggestion",
                }
            ],
        }

        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=fake_db),
            patch.object(main, "suggest_dishes_from_pantry", return_value=mock_llm_output) as mock_suggest,
        ):
            resp = self.client.post(
                "/api/chat",
                headers={"X-User-Id": "u-chat-1"},
                json={"message": "What can I cook tonight?"},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["mode"], "pantry_cook")
        self.assertEqual(body["source_type"], "ai_suggestion")
        self.assertEqual(body["pantry_count"], 2)
        self.assertEqual(len(body["suggestions"]), 1)
        self.assertEqual(body["suggestions"][0]["source_type"], "ai_suggestion")
        self.assertEqual(body["suggestions"][0]["title"], "Weeknight Garlic Palak Paneer")
        mock_suggest.assert_called_once()

    def test_chat_adapt_saved_mode_returns_saved_recipe_source_type(self):
        fake_db = _FakeSupabase(
            {
                "recipes": [
                    {
                        "id": "r-1",
                        "user_id": "u-chat-1",
                        "title": "Rigatoni in Creamy Tomato Sauce",
                        "servings": 4,
                        "prep_time_minutes": 25,
                        "ingredients": [{"name": "heavy cream", "quantity": "150", "unit": "ml", "role": "flexible"}],
                        "steps": [{"step_number": 1, "instruction": "Stir in heavy cream.", "timing_minutes": 5}],
                        "tags": ["Italian"],
                    }
                ],
                "pantry_items": [
                    {
                        "id": "p-3",
                        "user_id": "u-chat-1",
                        "name": "Greek yogurt",
                        "storage": "fridge",
                        "quantity": 400,
                        "unit": "g",
                        "tracking_mode": "exact",
                        "stock_status": "enough",
                    }
                ],
                "user_profile": [],
            }
        )

        mock_adapt = {
            "adapted_title": "Tangy Greek Yogurt Tomato Rigatoni",
            "servings": 2,
            "prep_time_minutes": 25,
            "ingredient_changes": [
                {
                    "original": "150 ml heavy cream",
                    "replacement": "Greek yogurt",
                    "quantity": "120 g",
                    "action": "swap",
                    "role_reasoning": "Provides creamy body; temper off heat so proteins do not split.",
                }
            ],
            "step_changes": [
                {
                    "step_number": 1,
                    "original_instruction": "Stir in heavy cream.",
                    "updated_instruction": "Take pan off heat for 60s, temper Greek yogurt with pasta water, then fold in.",
                    "timing_delta": "+1 min off heat",
                    "reason": "Prevents Greek yogurt from curdling.",
                }
            ],
            "adapted_ingredients": [{"name": "Greek yogurt", "quantity": "120", "unit": "g", "role": "flexible"}],
            "adapted_steps": [
                {
                    "step_number": 1,
                    "instruction": "Take pan off heat for 60s, temper Greek yogurt with pasta water, then fold in.",
                    "timing_minutes": 6,
                }
            ],
            "impact_summary": "Slightly tangier and higher protein than heavy cream.",
            "missing_for_shopping_list": [],
            "clarifying_question": None,
            "allergy_warnings": [],
        }

        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=fake_db),
            patch.object(main, "adapt_recipe_with_pantry", return_value=mock_adapt),
        ):
            resp = self.client.post(
                "/api/chat",
                headers={"X-User-Id": "u-chat-1"},
                json={
                    "mode": "adapt_saved",
                    "recipe_id": "r-1",
                    "message": "Use Greek yogurt instead of cream for 2 servings",
                },
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["mode"], "adapt_saved")
        self.assertEqual(body["source_type"], "saved_recipe")
        self.assertEqual(body["suggestions"][0]["source_type"], "saved_recipe")
        self.assertEqual(body["adaptation"]["source_type"], "saved_recipe")

    def test_get_client_reuses_open_instance_and_clean_json_text_strips_fences(self):
        from services import adapter

        adapter._cached_client = None
        adapter._cached_api_key = None
        fake_client = object()
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key-1"}, clear=False), patch(
            "services.adapter.genai.Client", return_value=fake_client
        ) as ctor:
            c1 = adapter.get_client()
            c2 = adapter.get_client()
            self.assertIs(c1, fake_client)
            self.assertIs(c2, fake_client)
            ctor.assert_called_once()

        fenced = '```json\n{"assistant_reply": "Try pasta!", "suggestions": []}\n```'
        parsed = adapter.parse_structured_output(
            fenced,
            adapter.PantryChatLLMResponse,
            "test_fence",
            "gemini-3.8-flash",
        )
        self.assertEqual(parsed.assistant_reply, "Try pasta!")

    def test_recipe_time_breakdown_and_total_never_undercount_step_durations(self):
        from schemas import ExtractedRecipe, Ingredient, RecipeStep
        from schemas_adapt import PantryDishSuggestion
        from services.recipe_time import reconcile_recipe_times

        # Chicken & rice dish where AI underestimated cook_time_minutes=5 despite 25m+8m steps
        suggestion = PantryDishSuggestion(
            title="Garlic Butter Chicken & Rice",
            prep_time_minutes=10,
            cook_time_minutes=5,
            servings=2,
            summary="One-pot chicken and rice",
            ingredients=[Ingredient(name="chicken", quantity="300", unit="g", role="core")],
            steps=[
                RecipeStep(step_number=1, instruction="Sear the chicken for 8 minutes.", timing_minutes=8),
                RecipeStep(step_number=2, instruction="Add rice and broth, cover and simmer for 25 minutes.", timing_minutes=None),
            ],
        )
        self.assertEqual(suggestion.prep_time_minutes, 10)
        self.assertGreaterEqual(suggestion.cook_time_minutes, 23)
        self.assertEqual(
            suggestion.total_time_minutes,
            suggestion.prep_time_minutes + suggestion.cook_time_minutes,
        )
        self.assertGreaterEqual(suggestion.total_time_minutes, 33)

        extracted = ExtractedRecipe(
            title="Baked Ziti",
            prep_time_minutes=15,
            cook_time_minutes=20,
            servings=4,
            ingredients=[],
            steps=[RecipeStep(step_number=1, instruction="Bake for 20 minutes.", timing_minutes=20)],
            extraction_status="complete",
            missing_fields=[],
        )
        self.assertEqual(extracted.total_time_minutes, 35)
        self.assertEqual(
            reconcile_recipe_times(10, None, [{"instruction": "Simmer for 20-25 minutes.", "timing_minutes": None}]),
            (10, 25, 35),
        )

    def test_saving_37_minute_ai_suggestion_preserves_times_and_source_type(self):
        class _RecipeQuery:
            def __init__(self, store, table_name, reject_extra_columns=False):
                self.store = store
                self.table_name = table_name
                self.reject_extra_columns = reject_extra_columns
                self.mode = "select"
                self.payload = None
                self.filters = []
                self._limit = None

            def select(self, *_args, **_kwargs):
                return self

            def insert(self, payload):
                self.mode = "insert"
                self.payload = payload
                return self

            def eq(self, col, val):
                self.filters.append((col, val))
                return self

            def limit(self, count):
                self._limit = count
                return self

            def execute(self):
                rows = self.store.tables.setdefault(self.table_name, [])
                if self.mode == "insert":
                    row = dict(self.payload)
                    if self.reject_extra_columns and any(
                        k in row for k in ("cook_time_minutes", "total_time_minutes", "source_type")
                    ):
                        raise Exception(
                            "PGRST204: Could not find the 'cook_time_minutes' column of 'recipes' in the schema cache"
                        )
                    row.setdefault("id", f"r-{len(rows) + 1}")
                    rows.append(row)
                    return _Result([dict(row)])
                matched = [dict(r) for r in rows if all(r.get(c) == v for c, v in self.filters)]
                if self._limit is not None:
                    matched = matched[: self._limit]
                return _Result(matched)

        class _RecipeDB:
            def __init__(self, reject_extra_columns=False):
                self.tables = {"recipes": []}
                self.reject_extra_columns = reject_extra_columns

            def table(self, name):
                return _RecipeQuery(self, name, reject_extra_columns=self.reject_extra_columns)

        payload = {
            "title": "Spiced Egg Bhurji Rice",
            "creator_handle": None,
            "prep_time_minutes": 10,
            "cook_time_minutes": 27,
            "total_time_minutes": 37,
            "servings": 2,
            "ingredients": [{"name": "onion", "quantity": "100", "unit": "g", "note": "1 medium", "role": "core"}],
            "steps": [
                {"step_number": 1, "instruction": "Cook onions and spices for 10 minutes.", "timing_minutes": 10},
                {"step_number": 2, "instruction": "Scramble eggs with rice for 15 minutes.", "timing_minutes": 15},
            ],
            "tags": ["Breakfast"],
            "extraction_status": "complete",
            "missing_fields": [],
            "source_url": None,
            "raw_caption": "Savory spiced scrambled eggs tossed with cooked rice.",
            "source_type": "ai_suggestion",
        }

        for reject_cols in (False, True):
            fake_db = _RecipeDB(reject_extra_columns=reject_cols)
            with patch.dict(os.environ, {"ENV": "test"}), patch.object(main, "get_supabase", return_value=fake_db):
                create_resp = self.client.post("/api/recipes", headers={"X-User-Id": "u-save-1"}, json=payload)
                self.assertEqual(create_resp.status_code, 200, create_resp.text)
                created = create_resp.json()
                self.assertEqual(created["prep_time_minutes"], 10)
                self.assertEqual(created["cook_time_minutes"], 27)
                self.assertEqual(created["total_time_minutes"], 37)
                self.assertEqual(created["source_type"], "ai_suggestion")
                self.assertEqual(created["raw_caption"], "Savory spiced scrambled eggs tossed with cooked rice.")

                get_resp = self.client.get(f"/api/recipes/{created['id']}", headers={"X-User-Id": "u-save-1"})
                self.assertEqual(get_resp.status_code, 200, get_resp.text)
                fetched = get_resp.json()
                self.assertEqual(fetched["prep_time_minutes"], 10)
                self.assertEqual(fetched["cook_time_minutes"], 27)
                self.assertEqual(fetched["total_time_minutes"], 37)
                self.assertEqual(fetched["source_type"], "ai_suggestion")
                self.assertEqual(fetched["raw_caption"], "Savory spiced scrambled eggs tossed with cooked rice.")


if __name__ == "__main__":
    unittest.main()
