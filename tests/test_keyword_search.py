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
SEARCH_SCRIPT = SCRIPTS_DIR / "temu_keyword_search.py"
sys.path.insert(0, str(SCRIPTS_DIR))

from geekbi_auth import SKILL_VERSION, SKILL_VERSION_HEADER


class KeywordSearchHandler(BaseHTTPRequestHandler):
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
            self._json(400, {"code": 40001, "msg": "关键词查询条件不合法"})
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
                                "keyword": "summer dress",
                                "cnKeyword": "夏季连衣裙",
                                "totalSold": 56000,
                                "monthSoldRate": 0.2,
                                "catIds": [10001, 20002],
                                "catItems": [
                                    {"catId": 10001, "catName": "服饰", "catLevel": 1},
                                    {"catId": 20002, "catName": "女装", "catLevel": 2},
                                ],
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
                    "requiredScopes": ["temu.keywords.read"],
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
                    "data": {"error": "AUTHORIZATION_PENDING", "scope": "temu.keywords.read"},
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
                    "scope": "temu.keywords.read",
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


class KeywordSearchTest(unittest.TestCase):
    def setUp(self):
        KeywordSearchHandler.approved = False
        KeywordSearchHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), KeywordSearchHandler)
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

    def test_login_pending_then_exchange_and_retry_keyword_search(self):
        query = (
            "regionId=211",
            "catIds=10001",
            "catIds=20002",
            "monthSoldRateMin=0.2",
            "weekItemCountMin=-20",
            "sort=totalSold",
            "order=desc",
        )
        first = self.run_search(*query)
        self.assertEqual(2, first.returncode)
        self.assertTrue(json.loads(first.stdout)["actionRequired"])
        self.assertNotIn("device-code", first.stdout)

        second = self.run_search(*query)
        self.assertEqual(2, second.returncode)
        self.assertTrue(json.loads(second.stdout)["actionPending"])

        KeywordSearchHandler.approved = True
        third = self.run_search(*query)
        self.assertEqual(0, third.returncode)
        payload = json.loads(third.stdout)
        keyword = payload["data"]["list"][0]
        self.assertEqual(1, payload["data"]["total"])
        self.assertEqual("summer dress", keyword["keyword"])
        self.assertEqual(2, len(keyword["catItems"]))
        self.assertNotIn("access-token", third.stdout)
        self.assertEqual(0o600, stat.S_IMODE(self.auth_file.stat().st_mode))
        self.assertTrue(
            all(item[3] == SKILL_VERSION for item in KeywordSearchHandler.requests)
        )
        self.assertTrue(
            any(
                item[1].count("catIds=") == 2
                and "monthSoldRateMin=0.2" in item[1]
                and "weekItemCountMin=-20" in item[1]
                for item in KeywordSearchHandler.requests
                if item[0] == "GET"
            )
        )

    def test_http_error_should_surface_server_msg(self):
        result = self.run_search("keyword=force-error")

        self.assertEqual(1, result.returncode)
        self.assertEqual("关键词查询条件不合法", json.loads(result.stderr)["msg"])

    def test_invalid_sort_should_fail_before_request(self):
        result = self.run_search("sort=unknownField")

        self.assertEqual(1, result.returncode)
        self.assertIn("不支持该排序方式", json.loads(result.stderr)["msg"])
        self.assertEqual([], KeywordSearchHandler.requests)

    def test_invalid_market_time_should_fail_before_request(self):
        result = self.run_search("firstOnSaleTimeMin=2026/08/03")

        self.assertEqual(1, result.returncode)
        self.assertEqual(
            "市场时间必须使用 ISO 8601 日期时间",
            json.loads(result.stderr)["msg"],
        )
        self.assertEqual([], KeywordSearchHandler.requests)

    def test_category_id_should_be_positive_integer(self):
        result = self.run_search("catIds=women")

        self.assertEqual(1, result.returncode)
        self.assertEqual("类目 ID必须是整数", json.loads(result.stderr)["msg"])
        self.assertEqual([], KeywordSearchHandler.requests)


if __name__ == "__main__":
    unittest.main()
