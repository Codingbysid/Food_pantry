import base64
import json
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

import main
from auth import get_current_user_id


def make_dummy_jwt(sub: str) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"{header}.{payload}."


class AuthParityTests(unittest.TestCase):
    def test_get_current_user_id_resolution(self):
        # 1. Resolves x-user-id
        self.assertEqual(get_current_user_id(x_user_id="user-123", authorization=None), "user-123")
        # 2. Resolves Authorization Bearer JWT
        token = make_dummy_jwt("user-jwt-456")
        self.assertEqual(get_current_user_id(x_user_id=None, authorization=f"Bearer {token}"), "user-jwt-456")
        # 3. Falls back to None if unauthenticated
        self.assertIsNone(get_current_user_id(x_user_id=None, authorization=None))
        self.assertIsNone(get_current_user_id(x_user_id="", authorization="Bearer invalid"))

    def test_multi_user_recipe_isolation(self):
        client = TestClient(main.app)
        database = unittest.mock.MagicMock()

        # In-memory recipe store
        recipes_db = []

        def mock_table(name):
            mock = unittest.mock.MagicMock()
            if name == "recipes":
                def insert(data):
                    row = {**data, "id": f"recipe-{len(recipes_db)+1}", "created_at": "2026-01-01T00:00:00Z"}
                    recipes_db.append(row)
                    res = unittest.mock.MagicMock()
                    res.data = [row]
                    ins_mock = unittest.mock.MagicMock()
                    ins_mock.execute.return_value = res
                    return ins_mock
                def select(*_args, **_kwargs):
                    sel_mock = unittest.mock.MagicMock()
                    sel_mock.order.return_value.execute.return_value.data = list(recipes_db)
                    def eq(col, val):
                        filtered = [r for r in recipes_db if str(r.get(col)) == str(val)]
                        eq_mock = unittest.mock.MagicMock()
                        eq_mock.limit.return_value.execute.return_value.data = filtered
                        eq_mock.execute.return_value.data = filtered
                        return eq_mock
                    sel_mock.eq = eq
                    sel_mock.execute.return_value.data = list(recipes_db)
                    return sel_mock
                mock.insert = insert
                mock.select = select
            return mock

        database.table.side_effect = mock_table

        with patch.object(main, "get_supabase", return_value=database):
            # User A creates a recipe using X-User-Id
            user_a_token = make_dummy_jwt("user-a")
            create_res = client.post(
                "/api/recipes",
                json={"title": "User A Salad", "ingredients": [], "steps": []},
                headers={"Authorization": f"Bearer {user_a_token}"},
            )
            self.assertEqual(create_res.status_code, 200)
            recipe_a_id = create_res.json()["id"]

            # User B (different token) lists recipes -> should see 0 recipes
            user_b_token = make_dummy_jwt("user-b")
            list_b = client.get("/api/recipes", headers={"Authorization": f"Bearer {user_b_token}"})
            self.assertEqual(list_b.status_code, 200)
            self.assertEqual(len(list_b.json()), 0)

            # User A lists recipes -> should see 1 recipe
            list_a = client.get("/api/recipes", headers={"Authorization": f"Bearer {user_a_token}"})
            self.assertEqual(list_a.status_code, 200)
            self.assertEqual(len(list_a.json()), 1)
            self.assertEqual(list_a.json()[0]["title"], "User A Salad")

            # User B attempts to access User A's recipe directly -> 404
            get_b = client.get(f"/api/recipes/{recipe_a_id}", headers={"Authorization": f"Bearer {user_b_token}"})
            self.assertEqual(get_b.status_code, 404)

            # User A accesses own recipe directly -> 200
            get_a = client.get(f"/api/recipes/{recipe_a_id}", headers={"Authorization": f"Bearer {user_a_token}"})
            self.assertEqual(get_a.status_code, 200)
            self.assertEqual(get_a.json()["title"], "User A Salad")
