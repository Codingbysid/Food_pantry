import base64
from datetime import datetime, timedelta, timezone
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from fastapi.testclient import TestClient
import jwt

import auth
from auth import get_current_user_id
import main

TEST_JWT_SECRET = "test-supabase-jwt-secret-key-32bytes-minimum!"


def make_hs256_jwt(
    sub: str,
    secret: str = TEST_JWT_SECRET,
    exp_offset: int = 3600,
    aud: str | None = "authenticated",
    email: str | None = None,
    iss: str | None = None,
    role: str | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict = {
        "sub": sub,
        "exp": int((now + timedelta(seconds=exp_offset)).timestamp()),
        "iat": int(now.timestamp()),
    }
    if aud is not None:
        payload["aud"] = aud
    if email is not None:
        payload["email"] = email
    if iss is not None:
        payload["iss"] = iss
    if role is not None:
        payload["role"] = role
    return jwt.encode(payload, secret, algorithm="HS256")


def make_unsigned_jwt(sub: str) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    payload = (
        base64.urlsafe_b64encode(
            json.dumps({"sub": sub, "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())}).encode()
        )
        .decode()
        .rstrip("=")
    )
    return f"{header}.{payload}."


class AuthParityTests(unittest.TestCase):
    def test_dev_and_test_env_x_user_id_and_anonymous(self):
        with patch.dict(os.environ, {"ENV": "test"}, clear=True):
            self.assertEqual(get_current_user_id(x_user_id="user-123", authorization=None), "user-123")
            self.assertIsNone(get_current_user_id(x_user_id=None, authorization=None))

        with patch.dict(os.environ, {"ENV": "development"}, clear=True):
            self.assertEqual(get_current_user_id(x_user_id="user-dev", authorization=None), "user-dev")

        # When ENV is unset, X-User-Id is ignored rather than trusted.
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(get_current_user_id(x_user_id="user-123", authorization=None))

    def test_hs256_jwt_verification(self):
        valid_token = make_hs256_jwt("user-jwt-456")
        expired_token = make_hs256_jwt("user-jwt-456", exp_offset=-60)
        wrong_secret_token = make_hs256_jwt("user-jwt-456", secret="wrong-secret-key-at-least-32-bytes!!")
        wrong_aud_token = make_hs256_jwt("user-jwt-456", aud="anon")
        unsigned_token = make_unsigned_jwt("user-jwt-456")

        for env in ("test", "production"):
            with patch.dict(os.environ, {"ENV": env, "SUPABASE_JWT_SECRET": TEST_JWT_SECRET}, clear=True):
                self.assertEqual(
                    get_current_user_id(x_user_id=None, authorization=f"Bearer {valid_token}"),
                    "user-jwt-456",
                )
                for bad_header in (
                    f"Bearer {expired_token}",
                    f"Bearer {wrong_secret_token}",
                    f"Bearer {wrong_aud_token}",
                    f"Bearer {unsigned_token}",
                    "Bearer invalid",
                    "Basic abc123",
                ):
                    with self.assertRaises(HTTPException) as ctx:
                        get_current_user_id(x_user_id=None, authorization=bad_header)
                    self.assertEqual(ctx.exception.status_code, 401)

    def test_es256_jwt_verification_via_jwks(self):
        private_key = ec.generate_private_key(ec.SECP256R1())
        public_key = private_key.public_key()
        other_private_key = ec.generate_private_key(ec.SECP256R1())

        now = datetime.now(timezone.utc)
        valid_token = jwt.encode(
            {
                "sub": "user-es256-789",
                "aud": "authenticated",
                "iss": "https://example.supabase.co/auth/v1",
                "exp": int((now + timedelta(hours=1)).timestamp()),
            },
            private_key,
            algorithm="ES256",
        )
        expired_token = jwt.encode(
            {
                "sub": "user-es256-789",
                "aud": "authenticated",
                "iss": "https://example.supabase.co/auth/v1",
                "exp": int((now - timedelta(minutes=5)).timestamp()),
            },
            private_key,
            algorithm="ES256",
        )
        wrong_key_token = jwt.encode(
            {
                "sub": "user-es256-789",
                "aud": "authenticated",
                "iss": "https://example.supabase.co/auth/v1",
                "exp": int((now + timedelta(hours=1)).timestamp()),
            },
            other_private_key,
            algorithm="ES256",
        )

        fake_signing_key = MagicMock()
        fake_signing_key.key = public_key
        fake_jwk_client = MagicMock()
        fake_jwk_client.get_signing_key_from_jwt.return_value = fake_signing_key

        with patch.dict(
            os.environ,
            {"ENV": "production", "SUPABASE_URL": "https://example.supabase.co"},
            clear=True,
        ), patch.object(auth, "_jwk_client", return_value=fake_jwk_client):
            self.assertEqual(
                get_current_user_id(x_user_id=None, authorization=f"Bearer {valid_token}"),
                "user-es256-789",
            )
            fake_jwk_client.get_signing_key_from_jwt.assert_called_with(valid_token)

            for bad_token in (expired_token, wrong_key_token):
                with self.assertRaises(HTTPException) as ctx:
                    get_current_user_id(x_user_id=None, authorization=f"Bearer {bad_token}")
                self.assertEqual(ctx.exception.status_code, 401)

    def test_supabase_get_user_fallback(self):
        token = make_hs256_jwt("user-api-999")
        fake_supabase = MagicMock()
        fake_user = MagicMock()
        fake_user.id = "user-api-999"
        fake_supabase.auth.get_user.return_value = MagicMock(user=fake_user)

        with patch.dict(os.environ, {"ENV": "production"}, clear=True), patch.object(
            main, "get_supabase", return_value=fake_supabase
        ):
            self.assertEqual(
                get_current_user_id(x_user_id=None, authorization=f"Bearer {token}"),
                "user-api-999",
            )
            fake_supabase.auth.get_user.assert_called_once_with(token)

            fake_supabase.auth.get_user.return_value = MagicMock(user=None)
            with self.assertRaises(HTTPException) as ctx:
                get_current_user_id(x_user_id=None, authorization=f"Bearer {token}")
            self.assertEqual(ctx.exception.status_code, 401)

            fake_supabase.auth.get_user.side_effect = RuntimeError("invalid token")
            with self.assertRaises(HTTPException) as ctx:
                get_current_user_id(x_user_id=None, authorization=f"Bearer {token}")
            self.assertEqual(ctx.exception.status_code, 401)

    def test_production_rejects_x_user_id_and_missing_auth_with_401(self):
        client = TestClient(main.app)
        unsigned_token = make_unsigned_jwt("attacker")
        expired_token = make_hs256_jwt("attacker", exp_offset=-60)

        with patch.dict(
            os.environ,
            {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET},
            clear=True,
        ):
            for path in ("/api/recipes", "/api/pantry", "/api/shopping-list", "/api/profile"):
                res_spoof = client.get(path, headers={"X-User-Id": "attacker"})
                self.assertEqual(res_spoof.status_code, 401, f"Expected 401 for {path} with X-User-Id")

                res_anon = client.get(path)
                self.assertEqual(res_anon.status_code, 401, f"Expected 401 for {path} without auth")

            res_unsigned = client.get("/api/recipes", headers={"Authorization": f"Bearer {unsigned_token}"})
            self.assertEqual(res_unsigned.status_code, 401)

            res_expired = client.get("/api/recipes", headers={"Authorization": f"Bearer {expired_token}"})
            self.assertEqual(res_expired.status_code, 401)

            # Health check stays public in production.
            res_health = client.get("/health")
            self.assertEqual(res_health.status_code, 200)

    def test_multi_user_recipe_isolation(self):
        client = TestClient(main.app)
        database = MagicMock()
        recipes_db = []

        def mock_table(name):
            mock = MagicMock()
            if name == "recipes":
                def insert(data):
                    row = {**data, "id": f"recipe-{len(recipes_db) + 1}", "created_at": "2026-01-01T00:00:00Z"}
                    recipes_db.append(row)
                    res = MagicMock()
                    res.data = [row]
                    ins_mock = MagicMock()
                    ins_mock.execute.return_value = res
                    return ins_mock

                def select(*_args, **_kwargs):
                    sel_mock = MagicMock()
                    sel_mock.order.return_value.execute.return_value.data = list(recipes_db)

                    def eq(col, val):
                        filtered = [r for r in recipes_db if str(r.get(col)) == str(val)]
                        eq_mock = MagicMock()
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

        with patch.dict(
            os.environ,
            {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET},
            clear=True,
        ), patch.object(main, "get_supabase", return_value=database):
            user_a_token = make_hs256_jwt("user-a")
            create_res = client.post(
                "/api/recipes",
                json={"title": "User A Salad", "ingredients": [], "steps": []},
                headers={"Authorization": f"Bearer {user_a_token}"},
            )
            self.assertEqual(create_res.status_code, 200)
            recipe_a_id = create_res.json()["id"]

            # Forged X-User-Id on User B's side must still be ignored/rejected.
            user_b_token = make_hs256_jwt("user-b")
            list_b = client.get(
                "/api/recipes",
                headers={"Authorization": f"Bearer {user_b_token}", "X-User-Id": "user-a"},
            )
            self.assertEqual(list_b.status_code, 200)
            self.assertEqual(len(list_b.json()), 0)

            list_a = client.get("/api/recipes", headers={"Authorization": f"Bearer {user_a_token}"})
            self.assertEqual(list_a.status_code, 200)
            self.assertEqual(len(list_a.json()), 1)
            self.assertEqual(list_a.json()[0]["title"], "User A Salad")

            get_b = client.get(f"/api/recipes/{recipe_a_id}", headers={"Authorization": f"Bearer {user_b_token}"})
            self.assertEqual(get_b.status_code, 404)

            get_a = client.get(f"/api/recipes/{recipe_a_id}", headers={"Authorization": f"Bearer {user_a_token}"})
            self.assertEqual(get_a.status_code, 200)
            self.assertEqual(get_a.json()["title"], "User A Salad")

    def test_delete_account_requires_auth_and_calls_supabase_admin(self):
        client = TestClient(main.app)
        fake_supabase = MagicMock()

        with patch.dict(
            os.environ,
            {"ENV": "production", "SUPABASE_JWT_SECRET": TEST_JWT_SECRET},
            clear=True,
        ), patch.object(main, "get_supabase", return_value=fake_supabase):
            # Missing auth or spoofed X-User-Id must fail with 401 in production.
            self.assertEqual(client.delete("/api/account").status_code, 401)
            self.assertEqual(client.delete("/api/account", headers={"X-User-Id": "attacker"}).status_code, 401)
            fake_supabase.auth.admin.delete_user.assert_not_called()

            # Valid Bearer token deletes that user only after the password is confirmed.
            token = make_hs256_jwt("user-to-delete", email="cook@example.com")
            fake_supabase.auth.sign_in_with_password.return_value = MagicMock()
            res = client.request(
                "DELETE",
                "/api/account",
                json={"confirmation": "DELETE", "password": "correct-horse-battery"},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json(), {"deleted": "user-to-delete"})
            fake_supabase.auth.admin.delete_user.assert_called_once_with("user-to-delete")
            self.assertEqual(
                fake_supabase.auth.sign_in_with_password.call_args.args[0]["email"],
                "cook@example.com",
            )

        # Even in test env, deleting an account without a resolved user must return 401.
        with patch.dict(os.environ, {"ENV": "test"}, clear=True):
            self.assertEqual(client.delete("/api/account").status_code, 401)
