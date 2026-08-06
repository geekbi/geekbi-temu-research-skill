import importlib.util
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "geekbi_auth.py"
SPEC = importlib.util.spec_from_file_location("geekbi_auth_test", MODULE_PATH)
geekbi_auth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(geekbi_auth)


class JsonResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class GeekBIAccessTokenTest(unittest.TestCase):
    def test_reads_access_token_from_environment(self):
        with mock.patch.dict(
            os.environ,
            {geekbi_auth.ACCESS_TOKEN_ENV_NAME: "access-token-value"},
            clear=True,
        ):
            self.assertEqual("access-token-value", geekbi_auth.get_access_token())

    def test_accepts_bearer_prefixed_environment_value(self):
        with mock.patch.dict(
            os.environ,
            {geekbi_auth.ACCESS_TOKEN_ENV_NAME: "Bearer access-token-value"},
            clear=True,
        ):
            self.assertEqual("access-token-value", geekbi_auth.get_access_token())

    def test_request_uses_environment_access_token(self):
        captured = {}

        def open_request(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return JsonResponse({"code": 0, "data": {}})

        with mock.patch.dict(
            os.environ,
            {geekbi_auth.ACCESS_TOKEN_ENV_NAME: "access-token-value"},
            clear=True,
        ), mock.patch.object(geekbi_auth, "urlopen", side_effect=open_request):
            result = geekbi_auth.authenticated_json_request(
                "https://example.invalid/search",
                "https://example.invalid",
                15,
            )

        self.assertEqual(0, result["code"])
        self.assertEqual(
            "Bearer access-token-value",
            captured["request"].get_header("Token"),
        )
        self.assertEqual(15, captured["timeout"])

    def test_missing_access_token_returns_login_link_and_device_code(self):
        payload = {
            "code": 40101,
            "msg": "需要登录后继续",
            "data": {
                "error": "AUTH_REQUIRED",
                "jumpUrl": "https://example.invalid/login",
                "deviceCode": "short-lived-code",
                "expiresIn": 600,
            },
        }
        error = HTTPError(
            "https://example.invalid/search",
            401,
            "Unauthorized",
            {},
            io.BytesIO(json.dumps(payload).encode("utf-8")),
        )

        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            geekbi_auth,
            "urlopen",
            side_effect=error,
        ):
            with self.assertRaises(geekbi_auth.ActionRequired) as raised:
                geekbi_auth.authenticated_json_request(
                    "https://example.invalid/search",
                    "https://example.invalid",
                    15,
                )

        self.assertEqual("AUTH_REQUIRED", raised.exception.action)
        self.assertEqual("https://example.invalid/login", raised.exception.jump_url)
        self.assertEqual(600, raised.exception.expires_in)
        self.assertEqual("short-lived-code", raised.exception.device_code)
        self.assertEqual(
            "short-lived-code",
            raised.exception.public_payload()["deviceCode"],
        )

    def test_complete_login_returns_access_token_without_writing_state(self):
        with mock.patch.object(
            geekbi_auth,
            "_post_json",
            return_value={
                "code": 0,
                "data": {"accessToken": "issued-key", "expiresIn": 3600},
            },
        ) as post_json:
            result = geekbi_auth.complete_login(
                "https://example.invalid",
                "short-lived-code",
                timeout=15,
            )

        self.assertEqual(
            {"accessToken": "issued-key", "expiresIn": 3600},
            result,
        )
        post_json.assert_called_once_with(
            "https://example.invalid/api/v1/agent/auth/token",
            {"deviceCode": "short-lived-code"},
            15,
        )


if __name__ == "__main__":
    unittest.main()
