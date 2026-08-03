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
SEARCH_SCRIPT = PROJECT_ROOT / "scripts" / "temu_goods_search.py"


class AuthFlowHandler(BaseHTTPRequestHandler):
    approved = False
    requests = []

    def do_GET(self):
        type(self).requests.append(("GET", self.path, self.headers.get("token")))
        if self.headers.get("token") == "Bearer access-token":
            self._json(200, {"code": 0, "data": {"total": 0, "list": []}})
            return
        self._json(
            401,
            {
                "code": 40101,
                "msg": "需要登录后继续",
                "data": {
                    "error": "AUTH_REQUIRED",
                    "loginUrl": f"http://127.0.0.1:{self.server.server_port}/agent/auth/login?loginCode=login-code",
                    "deviceCode": "device-code",
                    "requiredScopes": ["temu.goods.read"],
                    "expiresIn": 600,
                    "pollInterval": 3,
                },
            },
        )

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        type(self).requests.append(("POST", self.path, body.decode("utf-8")))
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
        self.assertTrue(json.loads(first.stdout)["authRequired"])
        self.assertNotIn("device-code", first.stdout)
        self.assertNotIn("access-token", first.stdout)

        second = self.run_search()
        self.assertEqual(2, second.returncode)
        self.assertTrue(json.loads(second.stdout)["authPending"])

        AuthFlowHandler.approved = True
        third = self.run_search()
        self.assertEqual(0, third.returncode)
        self.assertEqual(0, json.loads(third.stdout)["code"])
        self.assertNotIn("access-token", third.stdout)
        self.assertEqual(0o600, stat.S_IMODE(self.auth_file.stat().st_mode))

        authorized_gets = [
            item for item in AuthFlowHandler.requests
            if item[0] == "GET" and item[2] == "Bearer access-token"
        ]
        self.assertEqual(1, len(authorized_gets))


if __name__ == "__main__":
    unittest.main()
