from __future__ import annotations

import unittest
from unittest import mock
from urllib.error import URLError

from boker.db import database_extensions_available


@unittest.skipUnless(
    database_extensions_available(),
    "Database dependencies are not installed.",
)
class SignupProtectionTests(unittest.TestCase):
    def make_app(self, **overrides):
        from app import create_app

        config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "WTF_CSRF_ENABLED": False,
            "RATELIMIT_ENABLED": False,
        }
        config.update(overrides)
        return create_app(config)

    def setUp(self):
        from boker.db import db

        self.db = db
        self.app = self.make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        self.db.session.remove()
        self.db.drop_all()
        self.db.engine.dispose()
        self.ctx.pop()

    def enable_turnstile(self):
        self.app.config["TURNSTILE_SITE_KEY"] = "site-key"
        self.app.config["TURNSTILE_SECRET_KEY"] = "secret-key"

    def register(self, **extra):
        data = {
            "email": "new@example.com",
            "password": "password123",
            "confirm_password": "password123",
        }
        data.update(extra)
        return self.client.post("/account/register", data=data)

    def user_count(self) -> int:
        from boker.db_models import User

        return User.query.count()

    def test_registration_without_turnstile_keys_still_works(self):
        response = self.register()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.user_count(), 1)

    def test_honeypot_blocks_registration(self):
        response = self.register(hp_ref="http://spam.example")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.user_count(), 0)

    def test_register_page_renders_widget_only_when_configured(self):
        self.assertNotIn(b"cf-turnstile", self.client.get("/account/register").data)
        self.enable_turnstile()
        page = self.client.get("/account/register").data
        self.assertIn(b"cf-turnstile", page)
        self.assertIn(b'data-sitekey="site-key"', page)

    def test_missing_turnstile_token_blocks_registration(self):
        self.enable_turnstile()
        with mock.patch("boker.captcha._turnstile_siteverify") as verify:
            response = self.register()
        verify.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.user_count(), 0)

    def test_failed_turnstile_verification_blocks_registration(self):
        self.enable_turnstile()
        with mock.patch("boker.captcha._turnstile_siteverify", return_value={"success": False}):
            response = self.register(**{"cf-turnstile-response": "bad-token"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.user_count(), 0)

    def test_turnstile_network_error_fails_closed(self):
        self.enable_turnstile()
        with mock.patch("boker.captcha._turnstile_siteverify", side_effect=URLError("down")):
            response = self.register(**{"cf-turnstile-response": "token"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.user_count(), 0)

    def test_successful_turnstile_verification_allows_registration(self):
        self.enable_turnstile()
        with mock.patch("boker.captcha._turnstile_siteverify", return_value={"success": True}) as verify:
            response = self.register(**{"cf-turnstile-response": "good-token"})
        verify.assert_called_once_with("good-token")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.user_count(), 1)


if __name__ == "__main__":
    unittest.main()
