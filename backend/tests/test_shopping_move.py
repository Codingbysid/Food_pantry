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

    def test_shopping_round_trip_milk_1l_merges_into_fridge_and_persists(self):
        # Start with 500 ml of Milk already in the fridge.
        self.store.tables["shopping_list"] = []
        self.store.tables["pantry_items"] = [
            {
                "id": "pantry-milk-1",
                "name": "Milk",
                "tracking_mode": "exact",
                "quantity": "500",
                "unit": "ml",
                "stock_status": "low",
                "quantity_label": "500 ml",
                "storage": "fridge",
                "brand_variant": None,
                "expiry_date": None,
                "use_soon": True,
            }
        ]

        # 1. Create shopping item "milk 1 L" with storage="fridge"
        created_res = self.client.post(
            "/api/shopping-list",
            json={"name": "milk 1 L", "storage": "fridge"},
        )
        self.assertEqual(created_res.status_code, 200)
        created = created_res.json()
        self.assertEqual(created["name"], "milk")
        self.assertEqual(created["quantity"], "1")
        self.assertEqual(created["unit"], "L")
        self.assertEqual(created["purchase_quantity"], "1")
        self.assertEqual(created["purchase_unit"], "L")
        self.assertEqual(created["storage"], "fridge")
        self.assertEqual(created["tracking_mode"], "exact")

        # 2. Confirm purchase transfer to pantry (and verify idempotent replay)
        transfer_payload = {
            "idempotency_key": "purchase-roundtrip-milk-1",
            "lines": [
                {
                    "shopping_item_id": created["id"],
                    "name": created["name"],
                    "tracking_mode": "exact",
                    "quantity": created["quantity"],
                    "unit": created["unit"],
                    "storage": created["storage"],
                    "brand_variant": None,
                }
            ],
        }
        transfer_res = self.client.post("/api/shopping-list/transfer", json=transfer_payload)
        self.assertEqual(transfer_res.status_code, 200)
        transfer_body = transfer_res.json()
        self.assertEqual(transfer_body["status"], "applied")
        self.assertEqual(transfer_body["updated_count"], 1)
        self.assertEqual(transfer_body["inserted_count"], 0)

        # Replay with same idempotency_key must not add stock a second time.
        replay_res = self.client.post("/api/shopping-list/transfer", json=transfer_payload)
        self.assertEqual(replay_res.status_code, 200)
        self.assertEqual(replay_res.json()["status"], "already_applied")

        # 3. Re-fetch pantry (simulating page reload) and assert merged 1.5 L in fridge.
        pantry_res = self.client.get("/api/pantry", params={"storage": "fridge"})
        self.assertEqual(pantry_res.status_code, 200)
        fridge_items = pantry_res.json()
        self.assertEqual(len(fridge_items), 1)
        self.assertEqual(fridge_items[0]["name"], "Milk")
        self.assertEqual(fridge_items[0]["quantity"], "1.5")
        self.assertEqual(fridge_items[0]["unit"], "L")
        self.assertEqual(fridge_items[0]["storage"], "fridge")
        self.assertEqual(self.client.get("/api/shopping-list").json(), [])

    def test_from_deficits_excludes_water_and_skips_unchecked_optional_items(self):
        self.store.tables["shopping_list"] = []
        resp = self.client.post(
            "/api/shopping-list/from-deficits",
            json={
                "recipe_id": "recipe-rigatoni",
                "servings": 2,
                "lines": [
                    {"name": "Reserved pasta water", "role": "flexible"},
                    {"name": "boiling water", "role": "core"},
                    {"name": "Ricotta (optional)", "role": "garnish"},
                    {"name": "cherry tomatoes", "role": "core", "required_quantity": "250", "required_unit": "g"},
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        added_names = [row["name"] for row in self.store.tables["shopping_list"]]
        self.assertEqual(added_names, ["cherry tomatoes"])

        # Explicit opt-in selected=True allows optional ricotta to be added
        resp_opt = self.client.post(
            "/api/shopping-list/from-deficits",
            json={
                "recipe_id": "recipe-rigatoni",
                "servings": 2,
                "lines": [
                    {"name": "Reserved pasta water", "role": "flexible", "selected": True},
                    {"name": "Ricotta", "role": "garnish", "selected": True},
                ],
            },
        )
        self.assertEqual(resp_opt.status_code, 200)
        added_after_opt = [row["name"] for row in self.store.tables["shopping_list"]]
        self.assertEqual(added_after_opt, ["cherry tomatoes", "Ricotta"])

    def test_transfer_milk_1l_merges_into_existing_1_25l_fridge_row(self):
        self.store.tables["pantry_items"] = [
            {
                "id": "pantry-milk-existing",
                "name": "Milk",
                "tracking_mode": "exact",
                "quantity": "1.25",
                "unit": "L",
                "stock_status": "enough",
                "quantity_label": "1.25 L",
                "storage": "fridge",
                "brand_variant": "Whole",
                "expiry_date": None,
                "use_soon": True,
            }
        ]
        self.store.tables["shopping_list"] = [
            {
                "id": "shop-milk-2",
                "name": "milk",
                "tracking_mode": "exact",
                "quantity": "1",
                "unit": "L",
                "purchase_quantity": "1",
                "purchase_unit": "L",
                "quantity_label": "1 L",
                "storage": "fridge",
                "checked": True,
            },
            {
                "id": "shop-milk-freezer",
                "name": "milk",
                "tracking_mode": "exact",
                "quantity": "1",
                "unit": "L",
                "purchase_quantity": "1",
                "purchase_unit": "L",
                "quantity_label": "1 L",
                "storage": "freezer",
                "checked": True,
            },
        ]

        # 1. Transferring milk 1 L to fridge merges into existing 1.25 L fridge row -> 1 row with 2.25 L
        res_fridge = self.client.post(
            "/api/shopping-list/transfer",
            json={
                "idempotency_key": "merge-milk-fridge-1",
                "lines": [
                    {
                        "shopping_item_id": "shop-milk-2",
                        "name": "milk",
                        "tracking_mode": "exact",
                        "quantity": "1",
                        "unit": "L",
                        "storage": "fridge",
                    }
                ],
            },
        )
        self.assertEqual(res_fridge.status_code, 200, res_fridge.text)
        fridge_rows = [r for r in self.store.tables["pantry_items"] if r.get("storage") == "fridge"]
        self.assertEqual(len(fridge_rows), 1)
        self.assertEqual(fridge_rows[0]["quantity"], "2.25")
        self.assertEqual(fridge_rows[0]["unit"], "L")
        self.assertEqual(fridge_rows[0]["quantity_label"], "2.25 L")

        # 2. Transferring milk 1 L to freezer stays separate (different storage location)
        res_freezer = self.client.post(
            "/api/shopping-list/transfer",
            json={
                "idempotency_key": "merge-milk-freezer-1",
                "lines": [
                    {
                        "shopping_item_id": "shop-milk-freezer",
                        "name": "milk",
                        "tracking_mode": "exact",
                        "quantity": "1",
                        "unit": "L",
                        "storage": "freezer",
                    }
                ],
            },
        )
        self.assertEqual(res_freezer.status_code, 200, res_freezer.text)
        self.assertEqual(len(self.store.tables["pantry_items"]), 2)


if __name__ == "__main__":
    unittest.main()
