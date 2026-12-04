import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main
from schemas import RecipeCreate
from services.extractor import extract_recipe_from_reel


RECIPE = {
    "title": "Ghee eggs",
    "creator_handle": "cook",
    "prep_time_minutes": 10,
    "servings": 2,
    "ingredients": [
        {"name": "eggs", "quantity": "2", "unit": None, "role": "core"},
        {"name": "ghee", "quantity": None, "unit": None, "role": "flexible"},
    ],
    "steps": [{"step_number": 1, "instruction": "Fry the eggs.", "timing_minutes": None}],
    "tags": ["Quick dinners"],
    "extraction_status": "needs_review",
    "missing_fields": ["quantity for ghee"],
}


class Result:
    def __init__(self, data):
        self.data = data


class Query:
    def __init__(self, db):
        self.db = db
        self.mode = "select"
        self.payload = None
        self.tag = None
        self.eq_id = None

    def insert(self, payload):
        self.mode = "insert"
        self.payload = payload
        return self

    def update(self, payload):
        self.mode = "update"
        self.payload = payload
        return self

    def select(self, *_args, **_kwargs):
        if self.mode != "update":
            self.mode = "select"
        return self

    def order(self, *_args, **_kwargs):
        return self

    def contains(self, _column, value):
        self.tag = value[0]
        return self

    def eq(self, _column, value):
        self.eq_id = value
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def execute(self):
        if self.mode == "insert":
            row = {
                "id": "11111111-1111-1111-1111-111111111111",
                "created_at": "2026-11-28T00:00:00Z",
                "updated_at": "2026-11-28T00:00:00Z",
                **self.payload,
            }
            self.db.rows.append(row)
            return Result([row])
        if self.mode == "update":
            rows = [row for row in self.db.rows if row["id"] == self.eq_id]
            for row in rows:
                row.update(self.payload)
            return Result(rows)
        rows = list(self.db.rows)
        if self.tag:
            rows = [row for row in rows if self.tag in (row.get("tags") or [])]
        if self.eq_id:
            rows = [row for row in rows if row["id"] == self.eq_id]
        return Result(rows)


class DB:
    def __init__(self):
        self.rows = []

    def table(self, _name):
        return Query(self)


class Sprint1ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.db = DB()

    def test_missing_fields_force_review_status(self):
        recipe = RecipeCreate(
            title="Eggs",
            ingredients=[],
            steps=[],
            extraction_status="complete",
            missing_fields=["baking temperature"],
        )
        self.assertEqual(recipe.extraction_status, "needs_review")

        filled = RecipeCreate(title="Eggs", ingredients=[], steps=[], missing_fields=[])
        self.assertEqual(filled.extraction_status, "complete")

    def test_ingest_url_returns_fallback_payload(self):
        database = MagicMock()
        database.table.return_value.select.return_value.or_.return_value.execute.return_value.data = []
        with patch.object(main, "get_supabase", return_value=database), patch.object(main, "extract_recipe_from_reel", return_value={
            "status": "needs_fallback",
            "error": "rate limited",
            "message": "Paste the caption or upload screenshots instead.",
        }):
            response = self.client.post(
                "/api/recipes/ingest-url",
                json={"url": "https://www.instagram.com/reel/abc/"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "needs_fallback")

    def test_reel_failure_cleans_temp_files(self):
        temp_dir = tempfile.mkdtemp()

        def blocked(_url, directory):
            with open(os.path.join(directory, "reel.mp4"), "w", encoding="utf-8") as handle:
                handle.write("video")
            raise RuntimeError("Instagram blocked this IP")

        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False), patch(
            "services.extractor.tempfile.mkdtemp", return_value=temp_dir
        ), patch("services.extractor.download_instagram_reel", side_effect=blocked), patch(
            "services.extractor.extract_instagram_metadata",
            side_effect=RuntimeError("blocked"),
        ), patch(
            "services.extractor.fetch_instagram_og_metadata",
            return_value=("", None),
        ):
            result = extract_recipe_from_reel("https://www.instagram.com/reel/abc/", ["Indian"])

        self.assertEqual(result["status"], "needs_fallback")
        self.assertIn("blocked", result["error"].lower())
        self.assertFalse(os.path.exists(temp_dir))

    def test_fallback_without_input(self):
        response = self.client.post("/api/recipes/ingest-fallback", data={"caption": "   "})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "needs_fallback")
        self.assertIn("caption", body["message"].lower())

    def test_fallback_forwards_screenshot_bytes(self):
        def fake_extract(caption, images, categories):
            self.assertEqual(caption, "2 eggs, salt")
            self.assertTrue(images[0][0].startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(images[0][1], "image/png")
            self.assertIn("Indian", categories)
            return {"status": "ok", "recipe": RECIPE, "raw_caption": caption}

        with patch.object(main, "extract_recipe_from_fallback", side_effect=fake_extract):
            response = self.client.post(
                "/api/recipes/ingest-fallback",
                data={"caption": "2 eggs, salt", "user_categories": "Indian, Quick dinners"},
                files=[("images", ("shot.png", b"\x89PNG\r\n\x1a\n" + b"png-bytes", "image/png"))],
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["recipe"]["title"], "Ghee eggs")

    def test_save_list_and_update_round_trip(self):
        with patch.object(main, "get_supabase", return_value=self.db):
            saved = self.client.post("/api/recipes", json={**RECIPE, "source_url": "https://instagram.com/reel/abc"})
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["extraction_status"], "needs_review")

            listed = self.client.get("/api/recipes", params={"tag": "Quick dinners"})
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(len(listed.json()), 1)

            other = self.client.get("/api/recipes", params={"tag": "Indian"})
            self.assertEqual(other.json(), [])

            recipe_id = saved.json()["id"]
            blank = self.client.patch(f"/api/recipes/{recipe_id}", json={**RECIPE, "title": "  "})
            self.assertEqual(blank.status_code, 422)

            updated = self.client.patch(
                f"/api/recipes/{recipe_id}",
                json={
                    **RECIPE,
                    "missing_fields": [],
                    "ingredients": [
                        {"name": "eggs", "quantity": "2", "unit": None, "role": "core"},
                        {"name": "ghee", "quantity": "1 tbsp", "unit": None, "role": "flexible"},
                    ],
                },
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["extraction_status"], "complete")

            fetched = self.client.get(f"/api/recipes/{recipe_id}")
            self.assertEqual(fetched.json()["title"], "Ghee eggs")

            missing = self.client.get("/api/recipes/does-not-exist")
            self.assertEqual(missing.status_code, 404)

    def test_save_requires_supabase(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.post("/api/recipes", json=RECIPE)
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
