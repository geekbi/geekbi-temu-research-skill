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


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
SEARCH_SCRIPT = SCRIPTS_DIR / "temu_shop_search.py"
sys.path.insert(0, str(SCRIPTS_DIR))

from geekbi_auth import SKILL_VERSION, SKILL_VERSION_HEADER


class ShopSearchHandler(BaseHTTPRequestHandler):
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
            self._json(400, {"code": 40001, "msg": "店铺查询条件不合法"})
            return
        if self.headers.get("token") == "Bearer access-token":
            self._json(
                200,
                {
                    "code": 0,
                    "data": {
                        "total": 1,
                        "list": [
                            {
                                "regionId": 211,
                                "mallId": "6344184692959",
                                "mallName": "测试店铺",
                                "monthSold": 850,
                                "monthSoldRate": 0.2,
                                "daySellthroughRate": 0.45,
                            }
                        ],
                    },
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
                    "requiredScopes": ["temu.shops.read"],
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
                    "data": {"error": "AUTHORIZATION_PENDING", "scope": "temu.shops.read"},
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
                    "scope": "temu.shops.read",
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


class ShopSearchTest(unittest.TestCase):
    def setUp(self):
        ShopSearchHandler.approved = False
        ShopSearchHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ShopSearchHandler)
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

    def run_search(self, *params):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        command = [
            sys.executable,
            str(SEARCH_SCRIPT),
            "--base-url",
            self.base_url,
        ]
        for param in params:
            command.extend(("--param", param))
        return subprocess.run(
            command,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_login_pending_then_exchange_and_retry_shop_search(self):
        query = (
            "regionId=211",
            "monthSoldMin=100",
            "monthSoldRateMin=0.2",
            "daySellthroughRateMin=20",
            "sort=monthSold",
            "order=desc",
        )
        first = self.run_search(*query)
        self.assertEqual(2, first.returncode)
        self.assertTrue(json.loads(first.stdout)["actionRequired"])
        self.assertNotIn("device-code", first.stdout)

        second = self.run_search(*query)
        self.assertEqual(2, second.returncode)
        self.assertTrue(json.loads(second.stdout)["actionPending"])

        ShopSearchHandler.approved = True
        third = self.run_search(*query)
        self.assertEqual(0, third.returncode)
        payload = json.loads(third.stdout)
        self.assertEqual(1, payload["data"]["total"])
        self.assertEqual("测试店铺", payload["data"]["list"][0]["mallName"])
        self.assertEqual(850, payload["data"]["list"][0]["monthSold"])
        self.assertEqual(0.45, payload["data"]["list"][0]["daySellthroughRate"])
        self.assertNotIn("access-token", third.stdout)
        self.assertEqual(0o600, stat.S_IMODE(self.auth_file.stat().st_mode))
        self.assertTrue(ShopSearchHandler.requests)
        self.assertTrue(
            all(item[3] == SKILL_VERSION for item in ShopSearchHandler.requests)
        )
        self.assertTrue(
            any(
                "monthSoldMin=100" in item[1]
                and "monthSoldRateMin=0.2" in item[1]
                and "daySellthroughRateMin=20" in item[1]
                for item in ShopSearchHandler.requests
                if item[0] == "GET"
            )
        )

    def test_http_error_should_surface_server_msg(self):
        result = self.run_search("keyword=force-error")

        self.assertEqual(1, result.returncode)
        self.assertEqual("店铺查询条件不合法", json.loads(result.stderr)["msg"])

    def test_invalid_sort_should_fail_before_request(self):
        result = self.run_search("sort=unknownField")

        self.assertEqual(1, result.returncode)
        self.assertIn("不支持排序字段", json.loads(result.stderr)["msg"])
        self.assertEqual([], ShopSearchHandler.requests)

    def test_sellthrough_rate_should_use_zero_to_one_hundred_input(self):
        result = self.run_search("daySellthroughRateMin=101")

        self.assertEqual(1, result.returncode)
        self.assertEqual("动销率必须在 0 到 100 之间", json.loads(result.stderr)["msg"])
        self.assertEqual([], ShopSearchHandler.requests)


if __name__ == "__main__":
    unittest.main()
