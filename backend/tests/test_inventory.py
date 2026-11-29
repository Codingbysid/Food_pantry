import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from services.inventory import (
    add_stock,
    compute_shortfall,
    confirm_cook,
    mark_out,
    plan_meal,
    restock,
    scale_recipe,
    set_approximate,
    set_remaining,
    undo_cook,
)
from services.quantity import QuantityError


class InventoryServiceTests(unittest.TestCase):
    def test_plan_meal_scaling_and_deficits(self):
        pantry = [
            {
                "id": "p-rice",
                "name": "rice",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
            },
            {
                "id": "p-onion",
                "name": "onion",
                "tracking_mode": "exact",
                "quantity": "1",
                "unit": "count",
                "stock_status": "enough",
            },
        ]
        ingredients = [
            {"name": "rice", "quantity": "200", "unit": "g", "role": "core"},
            {"name": "onion", "quantity": "1", "unit": "count", "role": "core"},
        ]

        # 1. Base recipe (2 servings): both rice and onion are enough
        plan = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=2)
        self.assertTrue(plan["ready"])
        self.assertEqual(plan["state"], "ready")
        self.assertIn("step timing", plan["unscaled"])
        self.assertIn("oven temperature", plan["unscaled"])

        # 2. Scaled recipe (double to 4 servings):
        # Rice needed = 400 g (available 500 g -> enough)
        # Onion needed = 2 count (available 1 count -> short, shortfall = 1 count)
        plan_scaled = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=4)
        self.assertFalse(plan_scaled["ready"])
        self.assertEqual(plan_scaled["state"], "check_quantities")
        onion_line = next(l for l in plan_scaled["lines"] if l["ingredient"] == "onion")
        self.assertEqual(onion_line["state"], "short")
        self.assertEqual(onion_line["required_quantity"], "2")
        self.assertEqual(onion_line["shortfall_quantity"], "1")

    def test_scale_recipe_steps_untouched(self):
        recipe = {
            "id": "r1",
            "title": "Stir Fry",
            "servings": 2,
            "ingredients": [{"name": "tofu", "quantity": "200", "unit": "g"}],
            "steps": [{"step_number": 1, "instruction": "Bake at 200C for 25 mins", "timing_minutes": 25}],
        }
        scaled = scale_recipe(recipe, chosen_servings=4)
        self.assertEqual(scaled["ingredients"][0]["quantity"], "400")
        self.assertEqual(scaled["ingredients"][0]["unit"], "g")
        # Step timing and instruction are not multiplied
        self.assertEqual(scaled["steps"][0]["timing_minutes"], 25)
        self.assertEqual(scaled["steps"][0]["instruction"], "Bake at 200C for 25 mins")

    def test_cook_confirm_and_idempotency(self):
        items = [
            {
                "id": "p1",
                "name": "rice",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
            }
        ]
        events = []
        cmd = {
            "idempotency_key": "cook-key-1",
            "lines": [
                {
                    "pantry_item_id": "p1",
                    "usage_quantity": "300",
                    "usage_unit": "g",
                    "expected_quantity": "500",
                }
            ],
        }

        # First confirm
        res1 = confirm_cook(items, events, cmd)
        self.assertEqual(res1["status"], "applied")
        self.assertEqual(items[0]["quantity"], "200")
        self.assertEqual(items[0]["unit"], "g")
        self.assertEqual(items[0]["stock_status"], "enough")

        # Second confirm with same idempotency key must not deduct again
        res2 = confirm_cook(items, events, cmd)
        self.assertEqual(res2["status"], "already_applied")
        self.assertEqual(items[0]["quantity"], "200")

    def test_cook_deduct_to_zero_marks_out_never_deleted(self):
        items = [
            {
                "id": "p1",
                "name": "milk",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "ml",
                "stock_status": "enough",
            }
        ]
        events = []
        cmd = {
            "idempotency_key": "cook-key-zero",
            "lines": [
                {
                    "pantry_item_id": "p1",
                    "usage_quantity": "500",
                    "usage_unit": "ml",
                    "expected_quantity": "500",
                }
            ],
        }
        res = confirm_cook(items, events, cmd)
        self.assertEqual(res["status"], "applied")
        # Item stays in items, quantity is 0, marked out
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["quantity"], "0")
        self.assertEqual(items[0]["stock_status"], "out")

    def test_cook_undo(self):
        items = [
            {
                "id": "p1",
                "name": "pasta",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
            }
        ]
        events = []
        cmd = {
            "idempotency_key": "cook-pasta-1",
            "lines": [
                {
                    "pantry_item_id": "p1",
                    "usage_quantity": "200",
                    "usage_unit": "g",
                    "expected_quantity": "500",
                }
            ],
        }
        res_cook = confirm_cook(items, events, cmd)
        event_id = res_cook["event_id"]
        self.assertEqual(items[0]["quantity"], "300")

        # Undo the cook: should add back 200g
        res_undo = undo_cook(items, events, event_id)
        self.assertEqual(res_undo["status"], "applied")
        self.assertEqual(items[0]["quantity"], "500")

        # Second undo call returns already_applied
        res_undo2 = undo_cook(items, events, event_id)
        self.assertEqual(res_undo2["status"], "already_applied")
        self.assertEqual(items[0]["quantity"], "500")

    def test_restock_addition_and_batches(self):
        # 1. Compatible exact batches combine amounts
        existing = {
            "id": "p1",
            "name": "rice",
            "brand_variant": "Jasmine",
            "tracking_mode": "exact",
            "quantity": "500",
            "unit": "g",
            "stock_status": "enough",
        }
        incoming = {
            "name": "rice",
            "brand_variant": "Jasmine",
            "tracking_mode": "exact",
            "quantity": "1",
            "unit": "kg",
        }
        action, res = restock(existing, incoming)
        self.assertEqual(action, "add")
        self.assertEqual(res["quantity"], "1.5")
        self.assertEqual(res["unit"], "kg")

        # 2. Incompatible batch (different brand) results in a new insert
        incoming_diff_brand = {
            "name": "rice",
            "brand_variant": "Basmati",
            "tracking_mode": "exact",
            "quantity": "500",
            "unit": "g",
        }
        action_diff, res_diff = restock(existing, incoming_diff_brand)
        self.assertEqual(action_diff, "insert")

    def test_user_scoping_isolation(self):
        item_user_a = {
            "id": "p1",
            "user_id": "user-a",
            "name": "coffee",
            "tracking_mode": "exact",
            "quantity": "250",
            "unit": "g",
            "stock_status": "enough",
        }

        # User B cannot add stock to User A's item
        with self.assertRaises(PermissionError):
            add_stock(item_user_a, 100, "g", user_id="user-b")

        # User B cannot set remaining
        with self.assertRaises(PermissionError):
            set_remaining(item_user_a, 500, "g", user_id="user-b")

        # User B cannot mark out
        with self.assertRaises(PermissionError):
            mark_out(item_user_a, user_id="user-b")

        # User A can add stock
        updated = add_stock(item_user_a, 250, "g", user_id="user-a")
        self.assertEqual(updated["quantity"], "500")

    def test_preview_flags_unit_mismatch_and_unknown_quantity(self):
        pantry = [
            {
                "id": "p-yogurt",
                "user_id": "u-cook-1",
                "name": "Greek yogurt",
                "tracking_mode": "exact",
                "quantity": "400",
                "unit": "g",
                "stock_status": "enough",
            },
            {
                "id": "p-spinach",
                "user_id": "u-cook-1",
                "name": "spinach",
                "tracking_mode": "approximate",
                "quantity": None,
                "unit": None,
                "stock_status": "unknown",
            },
        ]
        ingredients = [
            {"name": "Greek yogurt", "quantity": "200", "unit": "ml", "role": "core"},
            {"name": "spinach", "quantity": "150", "unit": "g", "role": "core"},
        ]
        plan = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=2, user_id="u-cook-1")
        self.assertFalse(plan["ready"])

        yogurt_line = next(l for l in plan["lines"] if l["ingredient"] == "Greek yogurt")
        self.assertEqual(yogurt_line["state"], "unit_mismatch")
        self.assertTrue(yogurt_line["unit_mismatch"])
        self.assertIn("unit_mismatch", yogurt_line["warnings"])
        self.assertEqual(yogurt_line["current_stock"], "400 g")

        spinach_line = next(l for l in plan["lines"] if l["ingredient"] == "spinach")
        self.assertEqual(spinach_line["state"], "unknown_quantity")
        self.assertTrue(spinach_line["unknown_quantity"])
        self.assertIn("unknown_quantity", spinach_line["warnings"])

    def test_cook_event_id_idempotency_and_snapshot_undo_route(self):
        class _Res:
            def __init__(self, data):
                self.data = data

        class _Query:
            def __init__(self, tables, name):
                self.tables = tables
                self.name = name
                self.mode = "select"
                self.payload = None
                self.filters = []

            def select(self, *_a, **_k):
                return self

            def insert(self, payload):
                self.mode = "insert"
                self.payload = payload
                return self

            def update(self, payload):
                self.mode = "update"
                self.payload = payload
                return self

            def eq(self, col, val):
                self.filters.append((col, val))
                return self

            def execute(self):
                rows = self.tables.setdefault(self.name, [])
                if self.mode == "insert":
                    items = self.payload if isinstance(self.payload, list) else [self.payload]
                    for item in items:
                        rows.append(dict(item))
                    return _Res(items)
                matched = [r for r in rows if all(str(r.get(c)) == str(v) for c, v in self.filters)]
                if self.mode == "update":
                    for r in matched:
                        r.update(self.payload)
                return _Res(matched)

        class _FakeDB:
            def __init__(self):
                self.tables = {
                    "pantry_items": [
                        {
                            "id": "p-chicken",
                            "user_id": "u-cook-1",
                            "name": "chicken breast",
                            "tracking_mode": "exact",
                            "quantity": "500",
                            "unit": "g",
                            "stock_status": "enough",
                            "quantity_label": "500 g",
                        },
                        {
                            "id": "p-herbs",
                            "user_id": "u-cook-1",
                            "name": "cilantro",
                            "tracking_mode": "approximate",
                            "quantity": None,
                            "unit": None,
                            "stock_status": "unknown",
                            "quantity_label": None,
                        },
                    ],
                    "inventory_events": [],
                }

            def table(self, name):
                return _Query(self.tables, name)

            def rpc(self, *_a, **_k):
                raise RuntimeError("Force Python inventory service")

        fake_db = _FakeDB()
        client = TestClient(main.app)
        cook_event_id = "9b2a10c4-4f6a-4f3b-8a21-111122223333"
        payload = {
            "cook_event_id": cook_event_id,
            "lines": [
                {
                    "pantry_item_id": "p-chicken",
                    "usage_quantity": "300",
                    "usage_unit": "g",
                    "expected_quantity": "500",
                },
                {
                    "pantry_item_id": "p-herbs",
                    "approximate_status": "low",
                },
            ],
        }

        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=fake_db),
        ):
            # 1. First commit deducts 300 g -> 200 g and sets cilantro -> low
            r1 = client.post("/api/pantry/cook/confirm", headers={"X-User-Id": "u-cook-1"}, json=payload)
            self.assertEqual(r1.status_code, 200, r1.text)
            self.assertEqual(r1.json()["status"], "applied")
            self.assertEqual(fake_db.tables["pantry_items"][0]["quantity"], "200")
            self.assertEqual(fake_db.tables["pantry_items"][1]["stock_status"], "low")

            # 2. Duplicate cook_event_id commits at most once (stays 200 g)
            r2 = client.post("/api/pantry/cook/confirm", headers={"X-User-Id": "u-cook-1"}, json=payload)
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertEqual(r2.json()["status"], "already_applied")
            self.assertEqual(fake_db.tables["pantry_items"][0]["quantity"], "200")

            # 3. Undo via /api/inventory/cook-events/{cook_event_id}/undo restores exact prior snapshot
            r_undo = client.post(
                f"/api/inventory/cook-events/{cook_event_id}/undo",
                headers={"X-User-Id": "u-cook-1"},
            )
            self.assertEqual(r_undo.status_code, 200, r_undo.text)
            self.assertEqual(r_undo.json()["status"], "applied")
            self.assertEqual(fake_db.tables["pantry_items"][0]["quantity"], "500")
            self.assertEqual(fake_db.tables["pantry_items"][0]["unit"], "g")
            self.assertEqual(fake_db.tables["pantry_items"][1]["stock_status"], "unknown")

    def test_olive_oil_tbsp_recipe_matches_ml_check_and_deducts_cleanly(self):
        pantry = [
            {
                "id": "p-olive",
                "user_id": "u-cook-1",
                "name": "olive oil",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "ml",
                "stock_status": "enough",
                "quantity_label": "500 ml",
            },
            {
                "id": "p-yogurt",
                "user_id": "u-cook-1",
                "name": "Greek yogurt",
                "tracking_mode": "exact",
                "quantity": "400",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "400 g",
            },
        ]
        ingredients = [
            {"name": "olive oil", "quantity": "2", "unit": "tbsp", "role": "core"},
            {"name": "Greek yogurt", "quantity": "1", "unit": "cup", "role": "flexible"},
        ]
        plan = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=2, user_id="u-cook-1")
        oil_line = next(l for l in plan["lines"] if l["ingredient"] == "olive oil")
        self.assertEqual(oil_line["state"], "enough")
        self.assertFalse(oil_line["unit_mismatch"])
        self.assertEqual(oil_line["projected_quantity"], "470")
        self.assertEqual(oil_line["projected_unit"], "ml")

        # Strict guardrail: cup (volume) vs g (mass) MUST still flag unit_mismatch
        yogurt_line = next(l for l in plan["lines"] if l["ingredient"] == "Greek yogurt")
        self.assertEqual(yogurt_line["state"], "unit_mismatch")
        self.assertTrue(yogurt_line["unit_mismatch"])

        events = []
        res = confirm_cook(
            pantry,
            events,
            {
                "cook_event_id": "oil-tbsp-event-1",
                "lines": [
                    {"pantry_item_id": "p-olive", "usage_quantity": "2", "usage_unit": "tbsp"},
                ],
            },
            user_id="u-cook-1",
        )
        self.assertEqual(res["status"], "applied")
        self.assertEqual(pantry[0]["quantity"], "470")
        self.assertEqual(pantry[0]["unit"], "ml")

    def test_salt_to_taste_returns_unspecified_quantity_not_unit_mismatch_while_g_vs_ml_mismatches(self):
        pantry = [
            {
                "id": "p-salt",
                "user_id": "u-cook-1",
                "name": "salt",
                "tracking_mode": "exact",
                "quantity": "50",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "50 g",
            },
            {
                "id": "p-butter",
                "user_id": "u-cook-1",
                "name": "butter",
                "tracking_mode": "exact",
                "quantity": "50",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "50 g",
            },
        ]
        ingredients = [
            {"name": "salt", "quantity": "to taste", "unit": None, "role": "flexible"},
            {"name": "pepper", "quantity": "a pinch", "unit": None, "role": "flexible"},
            {"name": "butter", "quantity": "50", "unit": "ml", "role": "core"},
        ]
        plan = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=2, user_id="u-cook-1")

        salt_line = next(l for l in plan["lines"] if l["ingredient"] == "salt")
        self.assertEqual(salt_line["state"], "unspecified_quantity")
        self.assertTrue(salt_line["unspecified_quantity"])
        self.assertTrue(salt_line["unknown_quantity"])
        self.assertFalse(salt_line["unit_mismatch"])
        self.assertIn("unspecified_quantity", salt_line["warnings"])

        butter_line = next(l for l in plan["lines"] if l["ingredient"] == "butter")
        self.assertEqual(butter_line["state"], "unit_mismatch")
        self.assertTrue(butter_line["unit_mismatch"])
        self.assertFalse(butter_line["unspecified_quantity"])

    def test_plan_meal_matches_rigatoni_pasta_with_500g_generic_pasta(self):
        pantry = [
            {
                "id": "p-pasta",
                "user_id": "u-cook-1",
                "name": "pasta",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "500 g",
            }
        ]
        plan = plan_meal(
            [{"name": "rigatoni pasta", "quantity": "200", "unit": "g", "role": "core"}],
            pantry,
            recipe_servings=2,
            chosen_servings=2,
            user_id="u-cook-1",
        )
        line = plan["lines"][0]
        self.assertEqual(line["state"], "enough")
        self.assertEqual(line["swap_with"], "pasta")
        self.assertEqual(line["pantry_item_id"], "p-pasta")
        self.assertEqual(line["projected_quantity"], "300")
        self.assertFalse(line["default_selected_for_shopping"])

    def test_plan_meal_parenthetical_estimate_onion_and_shortfall_and_spice_estimate(self):
        pantry = [
            {
                "id": "p-onion",
                "user_id": "u-cook-1",
                "name": "onions",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "500 g",
            },
            {
                "id": "p-garlic",
                "user_id": "u-cook-1",
                "name": "garlic",
                "tracking_mode": "exact",
                "quantity": "100",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "100 g",
            },
            {
                "id": "p-rice",
                "user_id": "u-cook-1",
                "name": "rice",
                "tracking_mode": "exact",
                "quantity": "1250",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "1250 g",
            },
            {
                "id": "p-turmeric",
                "user_id": "u-cook-1",
                "name": "turmeric",
                "tracking_mode": "exact",
                "quantity": "50",
                "unit": "g",
                "stock_status": "enough",
                "quantity_label": "50 g",
            },
        ]
        ingredients = [
            {"name": "onion", "quantity": "1 medium (approx 100g)", "unit": None, "role": "core"},
            {"name": "garlic", "quantity": "2 cloves (~10 g)", "unit": None, "role": "core"},
            {"name": "rice", "quantity": "2000", "unit": "g", "role": "core"},
            {"name": "turmeric", "quantity": "1", "unit": "tsp", "role": "flexible"},
        ]
        plan = plan_meal(ingredients, pantry, recipe_servings=2, chosen_servings=2, user_id="u-cook-1")

        onion_line = next(l for l in plan["lines"] if l["ingredient"] == "onion")
        self.assertEqual(onion_line["state"], "enough")
        self.assertFalse(onion_line["unit_mismatch"])
        self.assertEqual(onion_line["display_quantity"], "1 medium (approx 100g)")
        self.assertEqual(onion_line["required_quantity"], "100")
        self.assertEqual(onion_line["required_unit"], "g")
        self.assertEqual(onion_line["projected_quantity"], "400")
        self.assertEqual(onion_line["projected_unit"], "g")

        garlic_line = next(l for l in plan["lines"] if l["ingredient"] == "garlic")
        self.assertFalse(garlic_line["unit_mismatch"])
        self.assertEqual(garlic_line["required_quantity"], "10")
        self.assertEqual(garlic_line["required_unit"], "g")
        self.assertEqual(garlic_line["projected_quantity"], "90")

        rice_line = next(l for l in plan["lines"] if l["ingredient"] == "rice")
        self.assertEqual(rice_line["state"], "short")
        self.assertEqual(rice_line["shortfall_quantity"], "750")
        self.assertEqual(rice_line["shortfall_unit"], "g")
        self.assertEqual(rice_line["shortfall_amount"], "750 g")
        self.assertEqual(rice_line["projected_quantity"], "0")
        self.assertEqual(compute_shortfall("1250", "g", "2000", "g"), {"quantity": "750", "unit": "g", "display": "750 g"})

        turmeric_line = next(l for l in plan["lines"] if l["ingredient"] == "turmeric")
        self.assertTrue(turmeric_line["unit_mismatch"])
        self.assertEqual(turmeric_line["spice_estimate"], {"grams": "3", "unit": "g", "label": "Use ~3 g est. (1 tsp)"})


if __name__ == "__main__":
    unittest.main()
