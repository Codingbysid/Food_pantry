import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from services.recommender import rank_recipes_for_tonight


DIFF = {
    "adapted_title": "Yogurt pasta",
    "servings": 2,
    "prep_time_minutes": 20,
    "ingredient_changes": [
        {
            "original": "1 cup heavy cream",
            "replacement": "Greek yogurt",
            "quantity": "3/4 cup",
            "action": "swap",
            "role_reasoning": "Yogurt supplies fat and tang, but it will curdle if boiled.",
        }
    ],
    "step_changes": [
        {
            "step_number": 2,
            "original_instruction": "Boil the cream.",
            "updated_instruction": "Take the pan off the heat, then stir in the yogurt.",
            "timing_delta": None,
            "reason": "Yogurt curdles at a hard boil.",
        }
    ],
    "adapted_ingredients": [
        {"name": "Greek yogurt", "quantity": "3/4 cup", "unit": None, "role": "flexible"},
        {"name": "pasta", "quantity": "200g", "unit": None, "role": "core"},
    ],
    "adapted_steps": [{"step_number": 2, "instruction": "Take the pan off the heat, then stir in the yogurt.", "timing_minutes": None}],
    "impact_summary": "Lighter and tangier than the cream sauce.",
    "missing_for_shopping_list": [],
    "clarifying_question": "Is the yogurt plain or sweetened?",
    "allergy_warnings": ["Check the yogurt label if you avoid dairy."],
    "prompt_context": "No cream",
}


class Result:
    def __init__(self, data):
        self.data = data


class Query:
    def __init__(self, store, name):
        self.store = store
        self.name = name
        self.mode = "select"
        self.payload = None
        self.filters = []
        self.sort = None
        self.row_limit = None

    def select(self, *_args, **_kwargs):
        return self

    def insert(self, payload):
        self.mode = "insert"
        self.payload = payload
        return self

    def update(self, payload):
        self.mode = "update"
        self.payload = payload
        return self

    def delete(self):
        self.mode = "delete"
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, column, desc=False, **_kwargs):
        self.sort = (column, desc)
        return self

    def limit(self, count):
        self.row_limit = count
        return self

    def execute(self):
        rows = self.store.tables.setdefault(self.name, [])

        def matches(row):
            return all(row.get(column) == value for column, value in self.filters)

        if self.mode == "insert":
            row = {
                "id": f"{self.name}-{len(rows) + 1}",
                "created_at": f"2026-11-28T00:00:0{len(rows)}Z",
                **self.payload,
            }
            rows.append(row)
            return Result([row])

        matched = [row for row in list(rows) if matches(row)]
        if self.sort:
            column, desc = self.sort
            matched.sort(key=lambda row: row.get(column) or "", reverse=bool(desc))
        if self.row_limit is not None:
            matched = matched[: self.row_limit]
        if self.mode == "update":
            for row in matched:
                row.update(self.payload)
            return Result(matched)
        if self.mode == "delete":
            remove = {id(row) for row in matched}
            self.store.tables[self.name] = [row for row in rows if id(row) not in remove]
            return Result(matched)
        return Result(matched)


class Store:
    def __init__(self):
        self.tables = {
            "recipes": [
                {
                    "id": "recipe-1",
                    "title": "Cream pasta",
                    "creator_handle": "cook",
                    "prep_time_minutes": 20,
                    "servings": 2,
                    "tags": ["Quick dinners"],
                    "ingredients": [
                        {"name": "pasta", "quantity": "200g", "unit": None, "role": "core"},
                        {"name": "heavy cream", "quantity": "1 cup", "unit": None, "role": "flexible"},
                        {"name": "parsley", "quantity": None, "unit": None, "role": "garnish"},
                    ],
                    "steps": [{"step_number": 1, "instruction": "Boil the pasta, then stir in the cream.", "timing_minutes": None}],
                    "created_at": "2026-11-28T00:00:00Z",
                }
            ],
            "pantry_items": [
                {"id": "pantry-1", "name": "pasta", "quantity_label": "enough", "use_soon": False},
                {"id": "pantry-2", "name": "Greek yogurt", "quantity_label": "enough", "use_soon": True},
            ],
            "user_profile": [{"id": "profile-1", "dietary_rules": [], "allergies": ["dairy"]}],
            "recipe_adaptations": [],
        }

    def table(self, name):
        return Query(self, name)


class AdaptationApiTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.client = TestClient(main.app)
        self.supabase = patch.object(main, "get_supabase", return_value=self.store)
        self.supabase.start()

    def tearDown(self):
        self.supabase.stop()

    @patch("main.adapt_recipe_with_pantry", return_value=DIFF)
    def test_adapt_uses_saved_recipe_and_does_not_write(self, mocked):
        response = self.client.post("/api/recipes/recipe-1/adapt", json={"user_message": "No cream", "chat_history": []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["adapted_title"], "Yogurt pasta")
        recipe, pantry, profile, message, history, current = mocked.call_args.args
        self.assertIsNone(current)
        self.assertEqual(recipe["title"], "Cream pasta")
        self.assertEqual(pantry[1]["name"], "Greek yogurt")
        self.assertEqual(profile["allergies"], ["dairy"])
        self.assertEqual(message, "No cream")
        self.assertEqual(history, [])
        self.assertEqual(self.store.tables["recipe_adaptations"], [])
        self.assertEqual(self.store.tables["recipes"][0]["title"], "Cream pasta")

    def test_save_and_list_adaptations_leave_original(self):
        saved = self.client.post("/api/recipes/recipe-1/adaptations", json=DIFF)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["parent_recipe_id"], "recipe-1")
        listed = self.client.get("/api/recipes/recipe-1/adaptations")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["adapted_title"], "Yogurt pasta")
        self.assertEqual(self.store.tables["recipes"][0]["ingredients"][1]["name"], "heavy cream")

    def test_profile_updates_and_creates_a_row_when_missing(self):
        updated = self.client.put(
            "/api/profile",
            json={"dietary_rules": [" Vegetarian ", "vegetarian"], "allergies": ["Dairy"], "custom_categories": ["Meal prep"]},
        )
        self.assertEqual(updated.status_code, 200)
        body = updated.json()
        self.assertEqual(body["dietary_rules"], ["Vegetarian"])
        self.assertEqual(body["allergies"], ["Dairy"])
        self.assertEqual(body["custom_categories"], ["Meal prep"])
        self.assertEqual(body["id"], "profile-1")

        self.store.tables["user_profile"] = []
        created = self.client.get("/api/profile")
        self.assertEqual(created.status_code, 200)
        from routes_profile import DEFAULT_CATEGORIES
        self.assertEqual(created.json()["custom_categories"], DEFAULT_CATEGORIES)
        self.assertEqual(len(self.store.tables["user_profile"]), 1)

    def test_post_cook_lowers_or_removes(self):
        response = self.client.post(
            "/api/pantry/post-cook-update",
            json={
                "updates": [
                    {"pantry_item_id": "pantry-1", "new_status": "low"},
                    {"pantry_item_id": "pantry-2", "new_status": "out"},
                ]
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["updated"][0]["quantity_label"], "low")
        self.assertEqual(body["removed"], ["pantry-2"])
        names = [row["name"] for row in self.store.tables["pantry_items"]]
        self.assertEqual(names, ["pasta"])

    def test_tonight_groups_by_role(self):
        response = self.client.get("/api/recommendations/tonight")
        self.assertEqual(response.status_code, 200)
        buckets = response.json()["buckets"]
        self.assertEqual(buckets["works_with_swap"], [])
        self.assertEqual(buckets["ready_to_cook"], [])
        self.assertEqual([item["title"] for item in buckets["needs_adaptation"]], ["Cream pasta"])
        self.assertTrue(any("Dairy" in conflict or "dairy" in conflict for conflict in buckets["needs_adaptation"][0]["dietary_conflicts"]))


class RecommenderTests(unittest.TestCase):
    def test_garnish_gap_stays_ready_and_use_soon_is_highlighted(self):
        recipes = [
            {
                "id": "r1",
                "title": "Eggs",
                "tags": ["Quick dinners"],
                "ingredients": [
                    {"name": "eggs", "quantity": "2", "role": "core"},
                    {"name": "chives", "quantity": None, "role": "garnish"},
                ],
                "steps": [{"step_number": 1, "instruction": "Fry the eggs and finish with chives.", "timing_minutes": None}],
            }
        ]
        pantry = [{"name": "eggs", "quantity_label": "low", "use_soon": True}]
        buckets = rank_recipes_for_tonight(recipes, pantry)
        self.assertEqual(len(buckets["ready_to_cook"]), 1)
        card = buckets["ready_to_cook"][0]
        self.assertIn("chives", card["what_changes"])
        self.assertEqual(card["low_stock_warnings"], ["eggs"])
        self.assertEqual(buckets["use_these_first"][0]["recipe_id"], "r1")

    def test_too_many_missing_core_items_are_left_out(self):
        recipes = [
            {
                "id": "r2",
                "title": "Stew",
                "tags": [],
                "ingredients": [
                    {"name": "beef", "role": "core"},
                    {"name": "potato", "role": "core"},
                    {"name": "carrot", "role": "core"},
                ],
            }
        ]
        buckets = rank_recipes_for_tonight(recipes, [])
        self.assertEqual(buckets["almost_there"], [])
        self.assertEqual(buckets["ready_to_cook"], [])


if __name__ == "__main__":
    unittest.main()
