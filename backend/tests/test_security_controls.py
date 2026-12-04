import os
import threading
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
import main
from auth import get_current_user_id
from services import quotas, sessions
from services.adapter import _reject_safety_claims
from services.downloader_guard import GuardedYoutubeDL
from services.url_safety import UnsafeURL, canonicalize_instagram_url, pinned_address, safe_get
from services.uploads import UploadRejected, validate_image
from tests.test_auth_parity import TEST_JWT_SECRET, make_hs256_jwt, make_unsigned_jwt


class InstagramUrlTests(unittest.TestCase):
    def test_canonicalizes_supported_links(self):
        self.assertEqual(
            canonicalize_instagram_url("https://instagram.com/reels/C9xYz123?utm_source=ig_web_copy_link"),
            "https://www.instagram.com/reel/C9xYz123/",
        )

    def test_rejects_lookalikes_credentials_ports_and_schemes(self):
        rejected = [
            "https://instagram.com.evil.com/reel/C9xYz123/",
            "https://evilinstagram.com/reel/C9xYz123/",
            "https://user:pass@www.instagram.com/reel/C9xYz123/",
            "https://www.instagram.com:8443/reel/C9xYz123/",
            "http://www.instagram.com/reel/C9xYz123/",
            "https://127.0.0.1/reel/C9xYz123/",
            "https://www.instagram.com/accounts/login/",
            "javascript:alert(1)",
            "https://www.instagram.com/reel/ab%2e%2e/",
            "https://www.instagram.com/reel/C9xYz123/\n",
        ]
        for url in rejected:
            with self.subTest(url=url):
                with self.assertRaises(UnsafeURL):
                    canonicalize_instagram_url(url)


class FetchSafetyTests(unittest.TestCase):
    def test_rejects_private_and_rebinding_answers(self):
        def public_then_private(_host):
            public_then_private.calls += 1
            if public_then_private.calls == 1:
                return ["1.1.1.1"]
            return ["127.0.0.1"]

        public_then_private.calls = 0

        def dial(hostname, ip, port, path, headers):
            dial.targets.append((hostname, ip, port))
            if ip == "127.0.0.1":
                raise AssertionError("dialed a loopback address")
            if "authorization" in {key.lower() for key in headers}:
                raise AssertionError("forwarded credentials")
            return 302, {"location": "https://169.254.169.254/latest/meta-data"}, b""

        dial.targets = []
        with self.assertRaises(UnsafeURL):
            safe_get(
                "https://scontent.cdninstagram.com/v/video.mp4",
                resolve=public_then_private,
                exchange=dial,
                max_redirects=1,
            )
        self.assertEqual(dial.targets, [("scontent.cdninstagram.com", "1.1.1.1", 443)])

    def test_rejects_ip_literals_and_unexpected_hosts(self):
        for url in (
            "https://169.254.169.254/latest/meta-data",
            "https://[::1]/video.mp4",
            "http://scontent.cdninstagram.com/v/video.mp4",
            "https://evil.example/video.mp4",
        ):
            with self.subTest(url=url):
                with self.assertRaises(UnsafeURL):
                    safe_get(url, resolve=lambda _host: ["1.1.1.1"], exchange=lambda *args: (200, {}, b"ok"))


class DownloaderGuardTests(unittest.TestCase):
    def test_reel_downloader_rejects_internal_and_offlist_urls(self):
        ydl = GuardedYoutubeDL({"quiet": True, "noprogress": True, "proxy": ""})
        try:
            for url in (
                "http://127.0.0.1/latest/meta-data",
                "https://169.254.169.254/latest/meta-data",
                "https://evil.example/video.mp4",
                "https://www.instagram.com.evil.com/reel/C9xYz123/",
            ):
                with self.subTest(url=url):
                    with self.assertRaises(UnsafeURL):
                        ydl.urlopen(url)
        finally:
            ydl.close()

    def test_allowlisted_host_cannot_dial_a_private_address(self):
        with self.assertRaises(UnsafeURL):
            pinned_address("scontent.cdninstagram.com", 443, resolve=lambda _host: ["127.0.0.1"])
        with self.assertRaises(UnsafeURL):
            pinned_address("scontent.cdninstagram.com", 443, resolve=lambda _host: ["::1"])
        with self.assertRaises(UnsafeURL):
            pinned_address("scontent.cdninstagram.com", 80, resolve=lambda _host: ["1.1.1.1"])


class QuotaTests(unittest.TestCase):
    def tearDown(self):
        quotas.reset_for_tests()

    def test_concurrent_reservations_cannot_pass_the_limit(self):
        quotas.reset_for_tests()
        barrier = threading.Barrier(8)
        results = []

        def worker():
            barrier.wait()
            try:
                quotas.reserve("quota-user", quotas.IMPORT_BUCKET)
                results.append("ok")
            except quotas.QuotaExceeded:
                results.append("limited")

        with patch.dict(os.environ, {"ENV": "test", "QUOTA_IMPORTS_PER_DAY": "3"}, clear=False):
            threads = [threading.Thread(target=worker) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(results.count("ok"), 3)
        self.assertEqual(results.count("limited"), 5)

    def test_two_callers_share_one_counter_and_roll_back_the_global_cap(self):
        store = quotas.SharedUsageStore()
        quotas.reserve_in_store(store, "user-a", quotas.IMPORT_BUCKET, 10, 2)
        quotas.reserve_in_store(store, "user-b", quotas.IMPORT_BUCKET, 10, 2)
        with self.assertRaises(quotas.QuotaExceeded):
            quotas.reserve_in_store(store, "user-c", quotas.IMPORT_BUCKET, 10, 2)
        self.assertEqual(store.used("user-a", quotas.IMPORT_BUCKET), 1)
        self.assertEqual(store.used("user-b", quotas.IMPORT_BUCKET), 1)
        self.assertEqual(store.used("user-c", quotas.IMPORT_BUCKET), 0)
        self.assertEqual(store.used(quotas.GLOBAL_USER, quotas.GLOBAL_BUCKET), 2)

    def test_production_reservation_is_one_shared_call(self):
        captured = {}

        class _Exec:
            def execute(self):
                return type("Result", (), {"data": 1})()

        class _Client:
            def rpc(self, name, params):
                captured["name"] = name
                captured["params"] = params
                return _Exec()

        with patch.dict(os.environ, {"ENV": "production"}, clear=True), patch("main.get_supabase", return_value=_Client()):
            quotas.reserve("11111111-1111-1111-1111-111111111111", quotas.IMPORT_BUCKET)
        self.assertEqual(captured["name"], "reserve_api_usage")
        self.assertEqual(captured["params"]["p_limit"], 20)
        self.assertEqual(captured["params"]["p_global_limit"], 500)
        self.assertNotIn("anonymous", captured["params"].values())

    def test_production_store_failure_does_not_run_the_import(self):
        quotas.reset_for_tests()
        client = TestClient(main.app)
        token = make_hs256_jwt("11111111-1111-1111-1111-111111111111")
        with patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET}, clear=True), patch.object(
            main, "extract_recipe_from_reel", side_effect=AssertionError("provider called")
        ), patch.object(main, "get_supabase", side_effect=RuntimeError("quota store down")):
            response = client.post(
                "/api/recipes/ingest-url",
                json={"url": "https://www.instagram.com/reel/C9xYz123/"},
                headers={"Authorization": f"Bearer {token}"},
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("quota store", response.text.lower())


class AuthHardeningTests(unittest.TestCase):
    def tearDown(self):
        sessions.reset_for_tests()

    def test_missing_audience_wrong_issuer_and_service_role_fail(self):
        missing_aud = make_hs256_jwt("user-a", aud=None)
        wrong_issuer = make_hs256_jwt("user-a", iss="https://other.example/auth/v1")
        service_role = make_hs256_jwt("user-a", role="service_role")
        with patch.dict(
            os.environ,
            {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET, "SUPABASE_URL": "https://example.supabase.co"},
            clear=True,
        ):
            for token in (missing_aud, wrong_issuer, service_role):
                with self.assertRaises(HTTPException) as ctx:
                    get_current_user_id(x_user_id=None, authorization=f"Bearer {token}")
                self.assertEqual(ctx.exception.status_code, 401)

    def test_logout_all_rejects_the_current_access_token(self):
        client = TestClient(main.app)
        token = make_hs256_jwt("user-logout")
        with patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET}, clear=True), patch.object(
            main, "get_supabase"
        ) as supabase:
            supabase.return_value.table.return_value.select.return_value.order.return_value.execute.return_value.data = []
            issued = client.get("/api/recipes", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(issued.status_code, 200)
            revoked = client.post("/api/account/sessions/revoke", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(revoked.status_code, 200)
            after = client.get("/api/recipes", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(after.status_code, 401)

    def test_direct_backend_fallback_requires_auth_in_production(self):
        client = TestClient(main.app)
        with patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET}, clear=True), patch.object(
            main, "extract_recipe_from_fallback", side_effect=AssertionError("provider called")
        ):
            response = client.post("/api/recipes/ingest-fallback", data={"caption": "2 eggs"})
        self.assertEqual(response.status_code, 401)


class OutputSafetyTests(unittest.TestCase):
    def test_allergy_safe_claim_is_not_left_unqualified(self):
        payload = {"impact_summary": "This swap is allergy-safe.", "allergy_warnings": []}
        _reject_safety_claims(payload, {"allergies": ["peanuts"]})
        self.assertTrue(any("not certified" in warning for warning in payload["allergy_warnings"]))

    def test_svg_and_oversize_uploads_are_rejected(self):
        with self.assertRaises(UploadRejected):
            validate_image(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml")
        with self.assertRaises(UploadRejected):
            validate_image(b"\xff\xd8\xff" + b"x" * 5_000_001, "image/jpeg")
        self.assertEqual(validate_image(b"\xff\xd8\xff\x00", "application/octet-stream"), "image/jpeg")


class CorsTests(unittest.TestCase):
    def test_production_allowlist_has_no_vercel_wildcard(self):
        with patch.dict(os.environ, {"ENV": "production", "ALLOWED_ORIGINS": ""}, clear=True):
            origins = main._cors_origins()
        self.assertEqual(origins, ["https://food-pantry-chi.vercel.app"])
        self.assertFalse(any(origin.endswith(".vercel.app") and origin != "https://food-pantry-chi.vercel.app" for origin in origins))
        self.assertNotIn("*", origins)

    def test_configured_origins_replace_the_default(self):
        with patch.dict(
            os.environ,
            {"ENV": "production", "ALLOWED_ORIGINS": "https://food.example"},
            clear=True,
        ):
            self.assertEqual(main._cors_origins(), ["https://food.example"])


class TokenShapeTests(unittest.TestCase):
    def test_alg_none_is_not_a_session(self):
        with patch.dict(os.environ, {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET}, clear=True):
            with self.assertRaises(HTTPException):
                get_current_user_id(x_user_id=None, authorization=f"Bearer {make_unsigned_jwt('user-a')}")
