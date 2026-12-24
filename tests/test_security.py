import os
import time
import unittest
from unittest.mock import patch

from backend.security import (
    SESSION_MAX_AGE_SECONDS,
    create_admin_session_token,
    create_session_token,
    request_has_admin_session,
    request_has_session,
    validate_chat_url,
    validate_admin_session_token,
    validate_session_token,
    verify_password,
)


class SecurityTests(unittest.TestCase):
    def test_signed_sessions_expire_and_password_comparison_requires_config(self) -> None:
        config = {
            "CAFE_AUTH_PASSWORD": "a-secure-test-password",
            "CAFE_SESSION_SECRET": "k" * 48,
        }
        with patch.dict(os.environ, config):
            token = create_session_token(now=1000)
            self.assertTrue(validate_session_token(token, now=1001))
            self.assertFalse(
                validate_session_token(
                    token,
                    now=1001 + SESSION_MAX_AGE_SECONDS + 1,
                )
            )
            self.assertFalse(validate_session_token(token + "bad", now=1001))
            self.assertTrue(verify_password("a-secure-test-password"))
            self.assertFalse(verify_password("wrong"))

    def test_ai_endpoint_is_restricted_to_loopback_http(self) -> None:
        self.assertEqual(
            validate_chat_url("http://127.0.0.1:11434"),
            "http://127.0.0.1:11434",
        )
        for endpoint in (
            "https://api.example.com",
            "http://192.168.1.10:11434",
            "http://127.0.0.1:11434/custom",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(RuntimeError):
                    validate_chat_url(endpoint)

    def test_auth_configuration_rejects_weak_or_partial_credentials(self) -> None:
        with patch.dict(
            os.environ,
            {"CAFE_AUTH_PASSWORD": "short", "CAFE_SESSION_SECRET": "k" * 48},
        ):
            with self.assertRaisesRegex(RuntimeError, "at least 12"):
                create_session_token()
        with patch.dict(
            os.environ,
            {"CAFE_AUTH_PASSWORD": "a-long-password", "CAFE_SESSION_SECRET": "weak"},
        ):
            with self.assertRaisesRegex(RuntimeError, "at least 32"):
                verify_password("a-long-password")

    def test_platform_admin_session_is_role_scoped(self) -> None:
        with patch.dict(
            os.environ,
            {
                "CAFE_PLATFORM_ADMIN_PASSWORD": "a-separate-admin-password",
                "CAFE_SESSION_SECRET": "k" * 48,
                "CAFE_COOKIE_SECURE": "false",
            },
            clear=True,
        ):
            token = create_admin_session_token()
            self.assertTrue(validate_admin_session_token(token))
            self.assertFalse(validate_session_token(token))
            self.assertTrue(
                request_has_admin_session(f"cafe_admin_session={token}")
            )
            self.assertFalse(request_has_session(f"cafe_admin_session={token}"))
            self.assertFalse(
                validate_admin_session_token(
                    token,
                    now=int(time.time()) + SESSION_MAX_AGE_SECONDS + 1,
                )
            )


if __name__ == "__main__":
    unittest.main()
