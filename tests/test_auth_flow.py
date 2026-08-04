import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
SEARCH_SCRIPT = SCRIPTS_DIR / "temu_goods_search.py"
sys.path.insert(0, str(SCRIPTS_DIR))

from geekbi_auth import SKILL_VERSION, SKILL_VERSION_HEADER


class AuthFlowHandler(BaseHTTPRequestHandler):
    approved = False
    requests = []

    def do_GET(self):
        type(self).requests.append(
            (
                "GET",
                self.path,
                self.headers.get("token"),
                self.headers.get(SKILL_VERSION_HEADER),
            )
        )
        if "keyword=force-error" in self.path:
            self._json(400, {"code": 40001, "msg": "查询条件不合法"})
            return
        if "keyword=force-success-action" in self.path:
            self._json(
                200,
                {
                    "code": 40201,
                    "msg": "请开通服务后继续",
                    "data": {
                        "error": "SUBSCRIPTION_REQUIRED",
                        "jumpUrl": f"http://127.0.0.1:{self.server.server_port}/account/subscribe",
                    },
                },
            )
            return
        if "keyword=force-action" in self.path:
            self._json(
                402,
                {
                    "code": 40201,
                    "msg": "余额不足，请充值后继续",
                    "data": {
                        "error": "PAYMENT_REQUIRED",
                        "jumpUrl": f"http://127.0.0.1:{self.server.server_port}/account/recharge",
                    },
                },
            )
            return
        if self.headers.get("token") == "Bearer access-token":
            self._json(
                200,
                {
                    "code": 0,
                    "data": {"total": 0, "list": []},
                    "legacyExtra": "不应输出的旧实例扩展字段",
                },
            )
            return
        self._json(
            401,
            {
                "code": 40101,
                "msg": "需要登录后继续",
                "data": {
                    "error": "AUTH_REQUIRED",
                    "jumpUrl": f"http://127.0.0.1:{self.server.server_port}/agent/auth/login?loginCode=login-code",
                    "deviceCode": "device-code",
                    "requiredScopes": ["temu.goods.read"],
                    "expiresIn": 600,
                    "pollInterval": 3,
                },
            },
        )

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        type(self).requests.append(
            (
                "POST",
                self.path,
                body.decode("utf-8"),
                self.headers.get(SKILL_VERSION_HEADER),
            )
        )
        if not type(self).approved:
            self._json(
                202,
                {
                    "code": 20201,
                    "msg": "等待用户完成网页登录",
                    "data": {"error": "AUTHORIZATION_PENDING", "scope": "temu.goods.read"},
                },
            )
            return
        self._json(
            200,
            {
                "code": 0,
                "msg": "登录成功",
                "data": {
                    "tokenType": "Bearer",
                    "accessToken": "access-token",
                    "expiresIn": 3600,
                    "scope": "temu.goods.read",
                },
            },
        )

    def log_message(self, *_args):
        return

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class AuthFlowTest(unittest.TestCase):
    def setUp(self):
        AuthFlowHandler.approved = False
        AuthFlowHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), AuthFlowHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.temp_dir = tempfile.TemporaryDirectory()
        self.auth_file = Path(self.temp_dir.name) / "agent-auth.json"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def run_search(self):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        return subprocess.run(
            [
                sys.executable,
                str(SEARCH_SCRIPT),
                "--base-url",
                self.base_url,
                "--param",
                "regionId=211",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_login_pending_then_exchange_and_retry_original_request(self):
        first = self.run_search()
        self.assertEqual(2, first.returncode)
        self.assertTrue(json.loads(first.stdout)["actionRequired"])
        self.assertEqual("AUTH_REQUIRED", json.loads(first.stdout)["action"])
        self.assertNotIn("device-code", first.stdout)
        self.assertNotIn("access-token", first.stdout)

        second = self.run_search()
        self.assertEqual(2, second.returncode)
        self.assertTrue(json.loads(second.stdout)["actionPending"])

        AuthFlowHandler.approved = True
        third = self.run_search()
        self.assertEqual(0, third.returncode)
        self.assertEqual(0, json.loads(third.stdout)["code"])
        self.assertNotIn("access-token", third.stdout)
        self.assertNotIn("不应输出的旧实例扩展字段", third.stdout)
        self.assertEqual(0o600, stat.S_IMODE(self.auth_file.stat().st_mode))

        authorized_gets = [
            item for item in AuthFlowHandler.requests
            if item[0] == "GET" and item[2] == "Bearer access-token"
        ]
        self.assertEqual(1, len(authorized_gets))
        self.assertTrue(AuthFlowHandler.requests)
        self.assertTrue(all(item[3] == SKILL_VERSION for item in AuthFlowHandler.requests))

    def test_http_error_should_surface_server_msg(self):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        result = subprocess.run(
            [
                sys.executable,
                str(SEARCH_SCRIPT),
                "--base-url",
                self.base_url,
                "--param",
                "keyword=force-error",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(1, result.returncode)
        self.assertEqual("查询条件不合法", json.loads(result.stderr)["msg"])
        self.assertEqual(SKILL_VERSION, AuthFlowHandler.requests[-1][3])

    def test_generic_jump_action_should_surface_server_msg_and_url(self):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        result = subprocess.run(
            [
                sys.executable,
                str(SEARCH_SCRIPT),
                "--base-url",
                self.base_url,
                "--param",
                "keyword=force-action",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(2, result.returncode)
        self.assertTrue(payload["actionRequired"])
        self.assertEqual("PAYMENT_REQUIRED", payload["action"])
        self.assertEqual("余额不足，请充值后继续", payload["msg"])
        self.assertEqual(f"{self.base_url}/account/recharge", payload["jumpUrl"])

    def test_success_http_status_with_jump_action_should_pause_query(self):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        result = subprocess.run(
            [
                sys.executable,
                str(SEARCH_SCRIPT),
                "--base-url",
                self.base_url,
                "--param",
                "keyword=force-success-action",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(2, result.returncode)
        self.assertEqual("SUBSCRIPTION_REQUIRED", payload["action"])
        self.assertEqual("请开通服务后继续", payload["msg"])
        self.assertEqual(f"{self.base_url}/account/subscribe", payload["jumpUrl"])


if __name__ == "__main__":
    unittest.main()
