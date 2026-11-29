import os
import tempfile
import unittest
from unittest.mock import patch

from schemas import ExtractedRecipe, Ingredient, RecipeStep
from services.extractor import ApifyExtractError, apify_actor_id, extract_recipe_from_reel, normalize_instagram_url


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

        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False), patch(
            "services.extractor.tempfile.mkdtemp", return_value=temp_dir
        ), patch(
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

    def _recipe(self) -> ExtractedRecipe:
        return ExtractedRecipe(
            title="Garlic Noodles",
            creator_handle="reelcook",
            prep_time_minutes=15,
            servings=2,
            ingredients=[Ingredient(name="noodles", quantity="200", unit="g", role="core")],
            steps=[RecipeStep(step_number=1, instruction="Toss the noodles with garlic.", timing_minutes=8)],
            tags=["Quick dinners"],
            extraction_status="complete",
            missing_fields=[],
        )

    def test_apify_actor_id_encodes_slash(self):
        with patch.dict(os.environ, {"APIFY_IG_ACTOR_ID": "apify/instagram-scraper"}, clear=False):
            self.assertEqual(apify_actor_id(), "apify~instagram-scraper")

    def test_ytdlp_success_skips_apify(self):
        def fake_download(_url, directory):
            path = os.path.join(directory, "reel.mp4")
            with open(path, "wb") as handle:
                handle.write(b"video")
            return path, "A long enough caption from the reel download itself.", "reelcook"

        with patch.dict(os.environ, {"APIFY_API_TOKEN": "secret-apify-token"}, clear=False), patch(
            "services.extractor.download_instagram_reel",
            side_effect=fake_download,
        ), patch(
            "services.extractor._extract_from_local_video",
            return_value={"status": "ok", "recipe": self._recipe().model_dump(), "raw_caption": "caption"},
        ), patch("services.extractor.fetch_apify_reel") as apify:
            result = extract_recipe_from_reel("https://www.instagram.com/reel/Ytdlp1/", ["Quick dinners"])

        apify.assert_not_called()
        self.assertEqual(result["status"], "ok")

    def test_apify_caption_runs_after_ytdlp_fails(self):
        caption = "Garlic noodles: toss 200g noodles with garlic for 8 minutes."
        with patch.dict(os.environ, {"APIFY_API_TOKEN": "secret-apify-token"}, clear=False), patch(
            "services.extractor.download_instagram_reel",
            side_effect=RuntimeError("login required"),
        ), patch(
            "services.extractor.extract_instagram_metadata",
            side_effect=RuntimeError("login required"),
        ), patch(
            "services.extractor.fetch_apify_reel",
            return_value={"caption": caption, "video_url": None, "display_url": None, "creator": "reelcook"},
        ), patch(
            "services.extractor._generate_recipe",
            return_value=self._recipe(),
        ), patch("services.extractor.fetch_instagram_og_metadata") as og:
            result = extract_recipe_from_reel("https://www.instagram.com/reel/Apify1/", ["Quick dinners"])

        og.assert_not_called()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recipe"]["title"], "Garlic Noodles")
        self.assertNotIn("secret-apify-token", str(result))

    def test_apify_video_url_runs_after_ytdlp_fails(self):
        with patch.dict(os.environ, {"APIFY_API_TOKEN": "secret-apify-token"}, clear=False), patch(
            "services.extractor.download_instagram_reel",
            side_effect=RuntimeError("login required"),
        ), patch(
            "services.extractor.extract_instagram_metadata",
            side_effect=RuntimeError("login required"),
        ), patch(
            "services.extractor.fetch_apify_reel",
            return_value={
                "caption": "Garlic noodles with 200g noodles.",
                "video_url": "https://cdn.example/reel.mp4",
                "display_url": "https://cdn.example/cover.jpg",
                "creator": "reelcook",
            },
        ), patch("services.extractor._download_remote_video") as download_video, patch(
            "services.extractor._extract_from_local_video",
            return_value={"status": "ok", "recipe": self._recipe().model_dump(), "raw_caption": "caption"},
        ) as extract_video, patch("services.extractor.fetch_instagram_og_metadata") as og:
            result = extract_recipe_from_reel("https://www.instagram.com/reel/ApifyVid/", ["Quick dinners"])

        download_video.assert_called_once()
        extract_video.assert_called_once()
        og.assert_not_called()
        self.assertEqual(result["status"], "ok")

    def test_apify_failure_falls_back_without_leaking_token(self):
        token = "secret-apify-token"
        for status in ("402", "429", "timeout"):
            with self.subTest(status=status):
                with patch.dict(os.environ, {"APIFY_API_TOKEN": token}, clear=False), patch(
                    "services.extractor.fetch_apify_reel",
                    side_effect=ApifyExtractError(status),
                ), patch(
                    "services.extractor.download_instagram_reel",
                    side_effect=RuntimeError("HTTP Error 429: Too Many Requests"),
                ), patch(
                    "services.extractor.extract_instagram_metadata",
                    side_effect=RuntimeError("login required"),
                ), patch(
                    "services.extractor.fetch_instagram_og_metadata",
                    return_value=("", None),
                ), self.assertLogs("services.extractor", level="WARNING") as logs:
                    result = extract_recipe_from_reel("https://www.instagram.com/reel/ApifyFail/", ["Quick dinners"])

                self.assertEqual(result["status"], "needs_fallback")
                self.assertTrue(result["needs_fallback"])
                rendered = "\n".join(logs.output) + str(result)
                self.assertIn(f"status={status}", rendered)
                self.assertNotIn(token, rendered)

    def test_ingest_url_needs_fallback_includes_request_id_and_tightened_timeouts(self):
        from types import SimpleNamespace
        from fastapi.testclient import TestClient
        import main
        from services import extractor

        self.assertEqual(extractor.APIFY_TIMEOUT_SECONDS, 20)
        self.assertEqual(extractor._base_ydl_opts()["socket_timeout"], 10)
        self.assertEqual(extractor._base_ydl_opts()["retries"], 1)

        class _NoopTable:
            def select(self, *_a, **_k):
                return self

            def or_(self, *_a, **_k):
                return self

            def execute(self):
                return SimpleNamespace(data=[])

        class _NoopSupabase:
            def table(self, _name):
                return _NoopTable()

        client = TestClient(main.app)
        with patch.object(
            main,
            "extract_recipe_from_reel",
            return_value={
                "status": "needs_fallback",
                "needs_fallback": True,
                "fallback_reason": "video_unavailable",
                "error": "HTTP 403",
                "message": "Could not auto-extract that Reel video.",
            },
        ), patch.object(main, "get_supabase", return_value=_NoopSupabase()):
            resp = client.post(
                "/api/recipes/ingest-url",
                headers={"X-Request-Id": "req-reel-9988"},
                json={"url": "https://www.instagram.com/reel/BlockedTest1/"},
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Request-Id"), "req-reel-9988")
        body = resp.json()
        self.assertEqual(body["status"], "needs_fallback")
        self.assertEqual(body["request_id"], "req-reel-9988")


if __name__ == "__main__":
    unittest.main()
