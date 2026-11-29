import os
import tempfile
import unittest
from unittest.mock import patch

from schemas import ExtractedRecipe, Ingredient, RecipeStep
from services.extractor import extract_recipe_from_reel, normalize_instagram_url


class ExtractorTests(unittest.TestCase):
    def test_normalize_instagram_url_variants(self):
        cases = [
            (
                "https://www.instagram.com/reel/C9xYz123/?igsh=MzRlODBiNWFlZA==",
                "https://www.instagram.com/reel/C9xYz123/",
            ),
            (
                "https://instagram.com/reels/C9xYz123?utm_source=ig_web_copy_link",
                "https://www.instagram.com/reel/C9xYz123/",
            ),
            (
                "https://m.instagram.com/p/AbCdEf99/?igsh=abc&utm_medium=copy_link",
                "https://www.instagram.com/p/AbCdEf99/",
            ),
            (
                "https://www.instagram.com/share/reel/C9xYz123/?igsh=xyz",
                "https://www.instagram.com/reel/C9xYz123/",
            ),
            (
                "https://www.instagram.com/chefhandle/reel/C9xYz123/",
                "https://www.instagram.com/reel/C9xYz123/",
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_instagram_url(raw), expected)

    def test_metadata_caption_fallback_succeeds_when_video_download_blocked(self):
        fake_recipe = ExtractedRecipe(
            title="Spiced Dal",
            creator_handle="homecook",
            prep_time_minutes=25,
            servings=2,
            ingredients=[
                Ingredient(name="red lentils", quantity="200", unit="g", role="core"),
                Ingredient(name="turmeric", quantity="5", unit="g", role="flexible"),
            ],
            steps=[RecipeStep(step_number=1, instruction="Simmer lentils with turmeric until tender.", timing_minutes=20)],
            tags=["Indian"],
            extraction_status="complete",
            missing_fields=[],
        )

        with patch(
            "services.extractor.download_instagram_reel",
            side_effect=RuntimeError("Sign in to confirm you're not a bot / login required"),
        ), patch(
            "services.extractor.extract_instagram_metadata",
            return_value=("Spiced Dal: simmer 200g red lentils with 5g turmeric for 20 minutes.", "homecook"),
        ), patch(
            "services.extractor._generate_recipe",
            return_value=fake_recipe,
        ):
            result = extract_recipe_from_reel(
                "https://www.instagram.com/reels/Dal123/?igsh=track",
                ["Indian", "Quick dinners"],
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recipe"]["title"], "Spiced Dal")
        self.assertEqual(result["recipe"]["creator_handle"], "homecook")

    def test_graceful_fallback_when_all_layers_fail_and_cleans_temp_dir(self):
        temp_dir = tempfile.mkdtemp()

        def fail_video(_url, directory):
            with open(os.path.join(directory, "partial.mp4"), "w", encoding="utf-8") as fh:
                fh.write("partial")
            raise RuntimeError("HTTP Error 429: Too Many Requests")

        with patch("services.extractor.tempfile.mkdtemp", return_value=temp_dir), patch(
            "services.extractor.download_instagram_reel", side_effect=fail_video
        ), patch(
            "services.extractor.extract_instagram_metadata",
            side_effect=RuntimeError("login required"),
        ), patch(
            "services.extractor.fetch_instagram_og_metadata",
            return_value=("", None),
        ):
            result = extract_recipe_from_reel("https://www.instagram.com/reel/Blocked99/?igsh=1", ["Quick dinners"])

        self.assertEqual(result["status"], "needs_fallback")
        self.assertTrue(result["needs_fallback"])
        self.assertEqual(result["fallback_reason"], "instagram_rate_limited")
        self.assertFalse(os.path.exists(temp_dir))


if __name__ == "__main__":
    unittest.main()
