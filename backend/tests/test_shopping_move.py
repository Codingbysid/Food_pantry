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
                row = {"id": f"{self.name}-{len(rows) + 1}", **payload}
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


class ShoppingMoveTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.client = TestClient(main.app)
        self.supabase = patch.object(main, "get_supabase", return_value=self.store)
        self.supabase.start()
        self.store.tables["shopping_list"] = [
            {"id": "shop-1", "name": "milk", "quantity_label": "1L", "checked": True},
            {"id": "shop-2", "name": "yogurt", "quantity_label": None, "checked": True},
        ]
        self.store.tables["pantry_items"] = [
            {"id": "pantry-1", "name": "Milk", "quantity_label": "low", "storage": "fridge", "use_soon": False},
        ]

    def tearDown(self):
        self.supabase.stop()

    def test_move_updates_fridge_and_inserts_new_row(self):
        response = self.client.post(
            "/api/shopping-list/move-to-pantry",
            json={"item_ids": ["shop-1", "shop-2"], "storage": "fridge"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["storage"], "fridge")
        self.assertEqual(body["moved_count"], 2)
        self.assertEqual(body["updated_count"], 1)
        self.assertEqual(body["inserted_count"], 1)
        self.assertEqual([row["name"] for row in body["pantry_items"]], ["yogurt"])
        self.assertTrue(body["pantry_items"][0]["use_soon"])
        self.assertEqual(self.store.tables["shopping_list"], [])
        milk = next(row for row in self.store.tables["pantry_items"] if row["name"] == "Milk")
        self.assertIn(milk["quantity_label"], ("1 L", "1L"))
        self.assertTrue(milk["use_soon"])

    def test_duplicate_names_do_not_crash_and_keep_variants(self):
        self.store.tables["pantry_items"] = []
        self.store.tables["shopping_list"] = [
            {"id": "shop-1", "name": "milk", "quantity_label": "1L", "brand_variant": None},
            {"id": "shop-2", "name": "milk", "quantity_label": "2L", "brand_variant": None},
            {"id": "shop-3", "name": "milk", "quantity_label": "1L", "brand_variant": "oat"},
        ]
        response = self.client.post(
            "/api/shopping-list/move-to-pantry",
            json={"item_ids": ["shop-1", "shop-2", "shop-3"], "storage": "fridge"},
        )
        self.assertEqual(response.status_code, 200)
        names = [(row["name"], row.get("brand_variant")) for row in self.store.tables["pantry_items"]]
        self.assertEqual(len(names), 2)
        self.assertIn(("milk", "oat"), names)
        self.assertEqual(self.store.tables["shopping_list"], [])

    def test_invalid_storage_is_rejected(self):
        response = self.client.post(
            "/api/shopping-list/move-to-pantry",
            json={"item_ids": ["shop-1"], "storage": "counter"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(len(self.store.tables["shopping_list"]), 2)

    def test_create_and_delete_shopping_item(self):
        create_res = self.client.post(
            "/api/shopping-list",
            json={"name": "apples", "quantity": "1", "unit": "kg"},
        )
        self.assertEqual(create_res.status_code, 200)
        created = create_res.json()
        self.assertEqual(created["name"], "apples")
        self.assertEqual(created["quantity"], "1")
        self.assertEqual(created["unit"], "kg")
        self.assertEqual(created["tracking_mode"], "exact")

        item_id = created["id"]
        del_res = self.client.delete(f"/api/shopping-list/{item_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.json(), {"deleted": item_id})

        not_found_res = self.client.delete(f"/api/shopping-list/{item_id}")
        self.assertEqual(not_found_res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
