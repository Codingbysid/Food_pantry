from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient
import jwt

import main
from services.identity import (
    _tables,
    available_swap,
    family_swap,
    identity,
    is_non_purchasable,
    same_identity,
)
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
        self.assertTrue(same_identity("Medium onion", "onions"))
        self.assertTrue(same_identity("2 boneless skinless chicken breasts, diced", "chicken breast"))
        self.assertFalse(is_non_purchasable("coconut water"))
        self.assertTrue(is_non_purchasable("Reserved pasta water"))

    def test_generic_pantry_items_match_specific_variants_as_swaps(self):
        _tables.cache_clear()
        pantry = [
            {"name": "pasta", "quantity_label": "enough"},
            {"name": "tomatoes", "quantity_label": "enough"},
        ]
        self.assertEqual(family_swap("rigatoni", pantry)["name"], "pasta")
        self.assertEqual(available_swap("cherry tomatoes", pantry)["name"], "tomatoes")

        buckets = rank_recipes_for_tonight(
            [
                recipe(
                    "Cherry Tomato Rigatoni",
                    [
                        {"name": "rigatoni", "role": "core"},
                        {"name": "cherry tomatoes", "role": "core"},
                        {"name": "reserved pasta water", "role": "flexible"},
                    ],
                )
            ],
            pantry,
        )
        self.assertEqual(len(buckets["works_with_swap"]), 1)
        self.assertEqual(buckets["works_with_swap"][0]["title"], "Cherry Tomato Rigatoni")

    def test_compound_pasta_phrases_match_generic_500g_pasta_in_pantry(self):
        _tables.cache_clear()
        self.assertEqual(identity("rigatoni pasta"), "rigatoni")
        self.assertEqual(identity("penne pasta"), "penne")
        self.assertEqual(identity("spaghetti pasta"), "spaghetti")

        pantry = [
            {
                "id": "p-pasta",
                "name": "pasta",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "g",
                "stock_status": "enough",
            }
        ]
        self.assertEqual(family_swap("rigatoni pasta", pantry)["name"], "pasta")
        buckets = rank_recipes_for_tonight(
            [
                recipe(
                    "Creamy Rigatoni",
                    [{"name": "rigatoni pasta", "quantity": "250", "unit": "g", "role": "core"}],
                )
            ],
            pantry,
        )
        self.assertEqual(buckets["almost_there"], [])
        self.assertEqual(buckets["needs_adaptation"], [])
        self.assertEqual(len(buckets["works_with_swap"]), 1)
        self.assertEqual(buckets["works_with_swap"][0]["missing_required"], [])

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


TEST_SECRET = "reliability-test-jwt-secret-32-bytes-long!!"


def _mint_jwt(sub: str, exp_seconds: int = 3600) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "aud": "authenticated",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=exp_seconds)).timestamp()),
    }
    supabase_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    if supabase_url:
        payload["iss"] = f"{supabase_url}/auth/v1"
    return jwt.encode(payload, TEST_SECRET, algorithm="HS256")


class _Res:
    def __init__(self, data):
        self.data = data


class _TableQuery:
    def __init__(self, store, name):
        self.store = store
        self.name = name
        self.mode = "select"
        self.payload = None
        self.eq_filters = []
        self.in_filters = []
        self.or_expr = None
        self._limit = None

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

    def delete(self):
        self.mode = "delete"
        return self

    def eq(self, col, val):
        self.eq_filters.append((col, val))
        return self

    def in_(self, col, vals):
        self.in_filters.append((col, {str(v) for v in vals}))
        return self

    def or_(self, expr):
        self.or_expr = expr
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, count):
        self._limit = count
        return self

    def execute(self):
        rows = self.store.tables.setdefault(self.name, [])

        if self.mode == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            created = []
            for item in items:
                self.store.seq += 1
                row = {
                    "id": item.get("id") or f"{self.name}-{self.store.seq}",
                    "created_at": "2026-11-29T00:00:00Z",
                    "updated_at": "2026-11-29T00:00:00Z",
                    **item,
                }
                rows.append(row)
                created.append(dict(row))
            return _Res(created)

        def matches(row):
            for col, val in self.eq_filters:
                if row.get(col) != val:
                    return False
            for col, allowed in self.in_filters:
                if str(row.get(col)) not in allowed:
                    return False
            if self.or_expr:
                clauses = [c.strip() for c in self.or_expr.split(",") if ".eq." in c]
                if clauses and not any(
                    row.get(c.split(".eq.", 1)[0]) == c.split(".eq.", 1)[1] for c in clauses
                ):
                    return False
            return True

        matched = [r for r in list(rows) if matches(r)]
        if self._limit is not None:
            matched = matched[: self._limit]

        if self.mode == "update":
            for r in matched:
                r.update(self.payload)
            return _Res([dict(r) for r in matched])

        if self.mode == "delete":
            ids = {id(r) for r in matched}
            self.store.tables[self.name] = [r for r in rows if id(r) not in ids]
            return _Res([dict(r) for r in matched])

        return _Res([dict(r) for r in matched])


class _FakeSupabase:
    def __init__(self, tables=None):
        self.tables = tables or {}
        self.seq = 100

    def table(self, name):
        return _TableQuery(self, name)

    def rpc(self, *_a, **_k):
        raise RuntimeError("Fallback to Python service")


class ProductionReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, raise_server_exceptions=False)

    def test_account_isolation_across_recipes_pantry_shopping_and_profile(self):
        db = _FakeSupabase(
            {
                "recipes": [
                    {
                        "id": "r-user-b",
                        "user_id": "user-b",
                        "title": "Secret Paneer Curry",
                        "ingredients": [{"name": "paneer", "quantity": "200", "unit": "g", "role": "core"}],
                        "steps": [{"step_number": 1, "instruction": "Simmer.", "timing_minutes": 10}],
                        "tags": ["Indian"],
                    }
                ],
                "pantry_items": [
                    {
                        "id": "p-user-b",
                        "user_id": "user-b",
                        "name": "paneer",
                        "storage": "fridge",
                        "tracking_mode": "exact",
                        "quantity": "500",
                        "unit": "g",
                        "stock_status": "enough",
                        "quantity_label": "500 g",
                    }
                ],
                "shopping_list": [
                    {
                        "id": "s-user-b",
                        "user_id": "user-b",
                        "name": "milk",
                        "storage": "fridge",
                        "checked": False,
                    }
                ],
                "user_profile": [
                    {
                        "id": "prof-b",
                        "user_id": "user-b",
                        "dietary_rules": ["Keto"],
                        "allergies": ["Shellfish"],
                        "custom_categories": ["Indian"],
                    }
                ],
                "inventory_events": [],
            }
        )
        token_a = _mint_jwt("user-a")
        headers_a = {"Authorization": f"Bearer {token_a}"}

        with (
            patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_SECRET}),
            patch.object(main, "get_supabase", return_value=db),
        ):
            # Recipes: cannot list, read, update, or delete User B's recipe
            self.assertEqual(self.client.get("/api/recipes", headers=headers_a).json(), [])
            self.assertEqual(self.client.get("/api/recipes/r-user-b", headers=headers_a).status_code, 404)
            self.assertEqual(
                self.client.patch(
                    "/api/recipes/r-user-b",
                    headers=headers_a,
                    json={"title": "Hacked", "ingredients": [], "steps": []},
                ).status_code,
                404,
            )
            self.assertEqual(self.client.delete("/api/recipes/r-user-b", headers=headers_a).status_code, 404)

            # Pantry: cannot list, update, deduct, or delete User B's stock
            self.assertEqual(self.client.get("/api/pantry", headers=headers_a).json(), [])
            self.assertEqual(
                self.client.patch("/api/pantry/p-user-b", headers=headers_a, json={"use_soon": True}).status_code,
                404,
            )
            self.assertEqual(self.client.delete("/api/pantry/p-user-b", headers=headers_a).status_code, 404)
            deduct_resp = self.client.post(
                "/api/pantry/cook/confirm",
                headers=headers_a,
                json={
                    "cook_event_id": "11111111-2222-3333-4444-555555555555",
                    "lines": [{"pantry_item_id": "p-user-b", "usage_quantity": "200", "usage_unit": "g"}],
                },
            )
            self.assertEqual(deduct_resp.status_code, 409)
            self.assertEqual(db.tables["pantry_items"][0]["quantity"], "500")

            # Shopping list: cannot list, update, or delete User B's item
            self.assertEqual(self.client.get("/api/shopping-list", headers=headers_a).json(), [])
            self.assertEqual(
                self.client.patch("/api/shopping-list/s-user-b", headers=headers_a, json={"checked": True}).status_code,
                404,
            )
            self.assertEqual(self.client.delete("/api/shopping-list/s-user-b", headers=headers_a).status_code, 404)

            # Profile: User A gets an isolated profile and cannot overwrite User B's profile
            prof_a = self.client.get("/api/profile", headers=headers_a)
            self.assertEqual(prof_a.status_code, 200)
            self.assertEqual(prof_a.json()["allergies"], [])
            self.client.put(
                "/api/profile",
                headers=headers_a,
                json={"dietary_rules": ["Vegan"], "allergies": ["Peanuts"], "custom_categories": ["Meal prep"]},
            )
            prof_b_row = next(r for r in db.tables["user_profile"] if r.get("user_id") == "user-b")
            self.assertEqual(prof_b_row["allergies"], ["Shellfish"])

    def test_expired_and_invalid_sessions_return_401_in_production(self):
        expired_token = _mint_jwt("user-a", exp_seconds=-120)
        forged_token = jwt.encode(
            {"sub": "user-a", "aud": "authenticated", "exp": 9999999999},
            "wrong-secret-key-at-least-32-bytes!!",
            algorithm="HS256",
        )

        with patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_SECRET}):
            for headers in (
                {},
                {"X-User-Id": "user-a"},
                {"Authorization": f"Bearer {expired_token}"},
                {"Authorization": f"Bearer {forged_token}"},
            ):
                for method, path, body in (
                    ("GET", "/api/pantry", None),
                    ("GET", "/api/recipes", None),
                    ("GET", "/api/shopping-list", None),
                    ("GET", "/api/profile", None),
                    ("POST", "/api/chat", {"message": "What can I cook?"}),
                ):
                    resp = self.client.request(method, path, headers=headers, json=body)
                    self.assertEqual(resp.status_code, 401, f"{method} {path} with {headers}")
                    self.assertTrue(resp.headers.get("X-Request-Id"))
                    self.assertEqual(resp.json().get("request_id"), resp.headers.get("X-Request-Id"))

    def test_duplicate_reel_imports_return_existing_recipe_for_same_user(self):
        db = _FakeSupabase({"recipes": []})
        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=db),
            patch.object(main, "extract_recipe_from_reel") as mock_extract,
        ):
            saved = self.client.post(
                "/api/recipes",
                headers={"X-User-Id": "user-a"},
                json={
                    "title": "Crispy Chili Oil Noodles",
                    "source_url": "https://www.instagram.com/reel/C8dupTEST/?igsh=tracking123",
                    "ingredients": [{"name": "noodles", "quantity": "200", "unit": "g", "role": "core"}],
                    "steps": [{"step_number": 1, "instruction": "Boil noodles.", "timing_minutes": 5}],
                    "tags": ["Indo-Chinese"],
                },
            )
            self.assertEqual(saved.status_code, 200)
            saved_id = saved.json()["id"]

            # Re-importing via alternate /reels/ path without query params returns duplicate cleanly
            dup = self.client.post(
                "/api/recipes/ingest-url",
                headers={"X-User-Id": "user-a"},
                json={"url": "https://instagram.com/reels/C8dupTEST"},
            )
            self.assertEqual(dup.status_code, 200)
            self.assertEqual(dup.json()["status"], "duplicate")
            self.assertEqual(dup.json()["recipe_id"], saved_id)
            mock_extract.assert_not_called()

    def test_failed_gemini_requests_and_unhandled_500_return_structured_request_id(self):
        db = _FakeSupabase(
            {
                "recipes": [
                    {
                        "id": "r-1",
                        "user_id": "user-a",
                        "title": "Tomato Pasta",
                        "ingredients": [{"name": "pasta", "quantity": "200", "unit": "g", "role": "core"}],
                        "steps": [{"step_number": 1, "instruction": "Boil.", "timing_minutes": 8}],
                    }
                ],
                "pantry_items": [{"id": "p-1", "user_id": "user-a", "name": "pasta", "quantity": "500", "unit": "g"}],
                "user_profile": [],
            }
        )

        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=db),
            patch.object(main, "suggest_dishes_from_pantry", side_effect=TimeoutError("Gemini deadline exceeded")),
            self.assertLogs("pantry.api", level="ERROR") as captured_logs,
        ):
            chat_resp = self.client.post(
                "/api/chat",
                headers={"X-User-Id": "user-a"},
                json={"message": "Quick dinner tonight"},
            )

        self.assertEqual(chat_resp.status_code, 502)
        req_id = chat_resp.headers.get("X-Request-Id")
        self.assertIsNotNone(req_id)
        UUID(req_id)
        payload = chat_resp.json()
        self.assertEqual(payload["request_id"], req_id)
        self.assertNotIn("Traceback", chat_resp.text)
        self.assertNotIn("Gemini deadline exceeded", payload["detail"])
        self.assertTrue(any(f"request_id={req_id}" in entry for entry in captured_logs.output))

        # Unhandled 500 exception also returns safe detail + request_id
        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", side_effect=RuntimeError("unhandled pool crash")),
            self.assertLogs("pantry.api", level="ERROR") as crash_logs,
        ):
            err_resp = self.client.get("/api/pantry", headers={"X-User-Id": "user-a"})

        self.assertEqual(err_resp.status_code, 500)
        crash_req_id = err_resp.headers.get("X-Request-Id")
        UUID(crash_req_id)
        err_body = err_resp.json()
        self.assertEqual(err_body["request_id"], crash_req_id)
        self.assertNotIn("unhandled pool crash", err_body["detail"])
        self.assertTrue(any(f"request_id={crash_req_id}" in entry for entry in crash_logs.output))

    def test_repeated_purchase_transfer_and_cooking_commit_are_idempotent(self):
        db = _FakeSupabase(
            {
                "pantry_items": [
                    {
                        "id": "p-milk",
                        "user_id": "user-a",
                        "name": "milk",
                        "storage": "fridge",
                        "tracking_mode": "exact",
                        "quantity": "500",
                        "unit": "ml",
                        "stock_status": "enough",
                        "quantity_label": "500 ml",
                    }
                ],
                "shopping_list": [
                    {
                        "id": "s-milk",
                        "user_id": "user-a",
                        "name": "milk",
                        "storage": "fridge",
                        "tracking_mode": "exact",
                        "quantity": "1",
                        "unit": "L",
                        "purchase_quantity": "1",
                        "purchase_unit": "L",
                        "checked": True,
                    }
                ],
                "inventory_events": [],
            }
        )

        with (
            patch.dict(os.environ, {"ENV": "test"}),
            patch.object(main, "get_supabase", return_value=db),
        ):
            transfer_body = {
                "idempotency_key": "transfer-idem-key-1",
                "lines": [
                    {
                        "shopping_item_id": "s-milk",
                        "name": "milk",
                        "tracking_mode": "exact",
                        "quantity": "1",
                        "unit": "L",
                        "storage": "fridge",
                    }
                ],
            }
            t1 = self.client.post("/api/shopping-list/transfer", headers={"X-User-Id": "user-a"}, json=transfer_body)
            t2 = self.client.post("/api/shopping-list/transfer", headers={"X-User-Id": "user-a"}, json=transfer_body)
            self.assertEqual(t1.status_code, 200)
            self.assertEqual(t2.status_code, 200)
            self.assertEqual(t2.json()["status"], "already_applied")
            self.assertEqual(db.tables["pantry_items"][0]["quantity"], "1.5")
            self.assertEqual(db.tables["pantry_items"][0]["unit"], "L")

            cook_body = {
                "cook_event_id": "cook-idem-uuid-1",
                "lines": [
                    {
                        "pantry_item_id": "p-milk",
                        "usage_quantity": "250",
                        "usage_unit": "ml",
                        "expected_quantity": "1.5",
                    }
                ],
            }
            c1 = self.client.post("/api/pantry/cook/confirm", headers={"X-User-Id": "user-a"}, json=cook_body)
            c2 = self.client.post("/api/pantry/cook/confirm", headers={"X-User-Id": "user-a"}, json=cook_body)
            self.assertEqual(c1.status_code, 200)
            self.assertEqual(c2.status_code, 200)
            self.assertEqual(c2.json()["status"], "already_applied")
            self.assertEqual(db.tables["pantry_items"][0]["quantity"], "1.25")
            self.assertEqual(db.tables["pantry_items"][0]["unit"], "L")


if __name__ == "__main__":
    unittest.main()
