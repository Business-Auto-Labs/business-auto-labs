"""Deployment-sensitive settings validation tests."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from settings import Settings


class SettingsSecurityTests(unittest.TestCase):
    def test_https_frontend_enables_secure_session_cookie_by_default(self) -> None:
        with patch.dict(os.environ, {"FRONTEND_ORIGINS": "https://crm.example.test"}, clear=False):
            os.environ.pop("COOKIE_SECURE", None)
            self.assertTrue(Settings.from_environment().secure_session_cookie)

    def test_wildcard_frontend_origin_is_rejected(self) -> None:
        with patch.dict(os.environ, {"FRONTEND_ORIGINS": "*"}, clear=False):
            with self.assertRaisesRegex(ValueError, "exact origins"):
                Settings.from_environment()

    def test_https_cookie_cannot_be_marked_insecure(self) -> None:
        with patch.dict(os.environ, {
            "FRONTEND_ORIGINS": "https://crm.example.test",
            "COOKIE_SECURE": "false",
        }, clear=False):
            with self.assertRaisesRegex(ValueError, "cannot be disabled"):
                Settings.from_environment()


if __name__ == "__main__":
    unittest.main()
