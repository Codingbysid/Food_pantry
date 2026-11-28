import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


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

    def order(self, *_args, **_kwargs):
        return self

    def execute(self):
        rows = self.store.tables.setdefault(self.name, [])

        def matches(row):
            return all(row.get(column) == value for column, value in self.filters)

        if self.mode == "insert":
            payloads = self.payload if isinstance(self.payload, list) else [self.payload]
            created = []
            for payload in payloads:
                row = {
                    "id": f"{self.name}-{len(rows) + 1}",
                    "created_at": "2026-11-28T00:00:00Z",
                    "updated_at": "2026-11-28T00:00:00Z",
                    **payload,
                }
                rows.append(row)
                created.append(row)
            return Result(created)

        matched = [row for row in list(rows) if matches(row)]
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
        self.tables = {"pantry_items": [], "shopping_list": []}

    def table(self, name):
        return Query(self, name)


class PantryApiTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.client = TestClient(main.app)
        self.supabase = patch.object(main, "get_supabase", return_value=self.store)
        self.supabase.start()

    def tearDown(self):
        self.supabase.stop()

    @patch("services.pantry_parser.get_client", side_effect=RuntimeError("no gemini"))
    def test_text_parse_does_not_save(self, _client):
        response = self.client.post("/api/pantry/parse", data={"text_input": "Need milk, 2 eggs"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["suggested_destination"], "shopping_list")
        self.assertEqual([item["name"] for item in body["items"]], ["milk", "eggs"])
        self.assertEqual(body["items"][1]["quantity_label"], "2")
        self.assertEqual(self.store.tables["pantry_items"], [])
        self.assertEqual(self.store.tables["shopping_list"], [])

    def test_empty_parse_is_rejected(self):
        response = self.client.post("/api/pantry/parse", data={})
        self.assertEqual(response.status_code, 422)

    def test_confirm_pantry_and_filter(self):
        response = self.client.post(
            "/api/pantry/confirm",
            json={
                "destination": "pantry",
                "items": [
                    {"name": " cilantro ", "storage": "fridge", "use_soon": True, "quantity_label": "low"},
                    {"name": "rice", "storage": "pantry"},
                ],
            },
        )
        self.assertEqual(response.status_code, 200)
        fridge = self.client.get("/api/pantry", params={"storage": "fridge"})
        self.assertEqual(fridge.status_code, 200)
        self.assertEqual([row["name"] for row in fridge.json()], ["cilantro"])
        soon = self.client.get("/api/pantry", params={"use_soon": "true"})
        self.assertEqual([row["name"] for row in soon.json()], ["cilantro"])

    def test_inline_update_and_delete(self):
        created = self.client.post(
            "/api/pantry/confirm",
            json={"destination": "pantry", "items": [{"name": "yogurt"}]},
        ).json()["items"][0]
        patched = self.client.patch(f"/api/pantry/{created['id']}", json={"quantity_label": "low", "use_soon": True})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["quantity_label"], "low")
        self.assertTrue(patched.json()["use_soon"])
        deleted = self.client.delete(f"/api/pantry/{created['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/pantry").json(), [])

    def test_staples_sync_upserts_and_removes_unchecked(self):
        self.client.post(
            "/api/pantry/confirm",
            json={"destination": "pantry", "items": [{"name": "Salt", "is_staple": False}]},
        )
        synced = self.client.post("/api/pantry/staples/sync", json={"names": ["Salt", "Rice"]})
        self.assertEqual(synced.status_code, 200)
        names = {row["name"]: row["is_staple"] for row in self.client.get("/api/pantry").json()}
        self.assertEqual(names, {"Salt": True, "Rice": True})

        self.client.post("/api/pantry/staples/sync", json={"names": ["Rice"]})
        remaining = {row["name"]: row["is_staple"] for row in self.client.get("/api/pantry").json()}
        self.assertEqual(remaining, {"Salt": False, "Rice": True})

    def test_shopping_list_move(self):
        self.client.post(
            "/api/pantry/confirm",
            json={
                "destination": "shopping_list",
                "items": [{"name": "onions"}, {"name": "lemons"}],
            },
        )
        rows = self.client.get("/api/shopping-list").json()
        self.client.patch(f"/api/shopping-list/{rows[0]['id']}", json={"checked": True})
        moved = self.client.post(
            "/api/shopping-list/move-to-pantry",
            json={"item_ids": [rows[0]["id"]], "storage": "pantry"},
        )
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["moved_count"], 1)
        self.assertEqual([row["name"] for row in moved.json()["pantry_items"]], ["onions"])
        left = self.client.get("/api/shopping-list").json()
        self.assertEqual([row["name"] for row in left], ["lemons"])
        pantry = self.client.get("/api/pantry").json()
        self.assertEqual(pantry[0]["name"], "onions")
        self.assertEqual(pantry[0]["quantity_label"], "enough")


if __name__ == "__main__":
    unittest.main()
