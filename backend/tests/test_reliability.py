import unittest

from services.identity import available_swap, same_identity
from services.recommender import rank_recipes_for_tonight


def recipe(name, ingredients, steps=None):
    return {
        "id": "r",
        "title": name,
        "ingredients": ingredients,
        "steps": steps
        if steps is not None
        else [{"step_number": 1, "instruction": "Cook it through.", "timing_minutes": None}],
    }


class IdentityTests(unittest.TestCase):
    def test_rice_does_not_match_rice_vinegar(self):
        self.assertFalse(same_identity("rice", "rice vinegar"))
        self.assertTrue(same_identity("whole milk", "milk"))
        self.assertFalse(same_identity("milk", "coconut milk"))

    def test_preparation_and_plural_normalization(self):
        self.assertTrue(same_identity("Onion, finely chopped", "onions"))
        self.assertTrue(same_identity("garlic cloves, finely chopped", "garlic"))
        self.assertTrue(same_identity("garlic cloves", "garlic"))
        self.assertTrue(same_identity("tomatoes", "tomato"))
        self.assertTrue(same_identity("potatoes", "potato"))
        self.assertTrue(same_identity("lemons", "lemon"))

    def test_swap_is_not_an_identity_match(self):
        pantry = [{"name": "Greek yogurt", "quantity_label": "enough"}]
        self.assertIsNone(next((item for item in pantry if same_identity("heavy cream", item["name"])), None))
        self.assertEqual(available_swap("heavy cream", pantry)["name"], "Greek yogurt")
        self.assertIsNone(available_swap("heavy cream", [{"name": "rice vinegar"}]))


class RecommendationHonestyTests(unittest.TestCase):
    def test_missing_flexible_without_a_replacement_is_not_a_swap(self):
        buckets = rank_recipes_for_tonight(
            [recipe("Soup", [{"name": "broth", "role": "core"}, {"name": "heavy cream", "role": "flexible"}])],
            [{"name": "broth", "quantity_label": "enough"}],
        )
        self.assertEqual(buckets["works_with_swap"], [])
        self.assertEqual(buckets["almost_there"][0]["title"], "Soup")
        self.assertIn("heavy cream", buckets["almost_there"][0]["missing_required"][0])

    def test_empty_recipe_is_not_ready(self):
        buckets = rank_recipes_for_tonight([recipe("Blank", [], steps=[])], [])
        self.assertEqual(buckets["ready_to_cook"], [])
        self.assertTrue(buckets["unresolved"])

    def test_known_dairy_conflict_is_not_ready(self):
        buckets = rank_recipes_for_tonight(
            [recipe("Cream pasta", [{"name": "pasta", "role": "core"}, {"name": "heavy cream", "role": "flexible"}])],
            [{"name": "pasta"}, {"name": "Greek yogurt"}],
            profile={"allergies": ["dairy"], "dietary_rules": []},
        )
        self.assertEqual(buckets["ready_to_cook"], [])
        self.assertEqual(buckets["works_with_swap"], [])
        self.assertTrue(buckets["needs_adaptation"][0]["dietary_conflicts"])

    def test_brand_is_not_treated_as_allergy_safe(self):
        buckets = rank_recipes_for_tonight(
            [recipe("Toast", [{"name": "bread", "role": "core"}])],
            [{"name": "bread", "brand_variant": "store brand"}],
            profile={"allergies": ["peanut"], "dietary_rules": []},
        )
        card = buckets["needs_adaptation"][0]
        self.assertIn("bread", card["label_checks"])
        self.assertIn("not proof", card["what_changes"].lower())

    def test_almost_there_counts_a_flexible_item_with_no_swap(self):
        buckets = rank_recipes_for_tonight(
            [recipe("Bowl", [{"name": "rice", "role": "core"}, {"name": "sriracha", "role": "flexible"}])],
            [{"name": "rice"}],
        )
        card = buckets["almost_there"][0]
        self.assertIn("sriracha", card["missing_required"][0])


if __name__ == "__main__":
    unittest.main()
