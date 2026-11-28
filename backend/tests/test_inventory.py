import unittest
from decimal import Decimal

from services.inventory import (
    add_stock,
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


if __name__ == "__main__":
    unittest.main()
