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
SEARCH_SCRIPT = SCRIPTS_DIR / "temu_review_search.py"
sys.path.insert(0, str(SCRIPTS_DIR))

from geekbi_auth import SKILL_VERSION, SKILL_VERSION_HEADER


class ReviewSearchHandler(BaseHTTPRequestHandler):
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
        if "goodsId=force-error" in self.path:
            self._json(400, {"code": 40001, "msg": "评论查询条件不合法"})
            return
        if self.headers.get("token") == "Bearer access-token":
            if "goodsId=missing-goods" in self.path:
                self._json(200, {"code": 0, "data": {"total": 0, "list": []}})
                return
            self._json(
                200,
                {
                    "code": 0,
                    "data": {
                        "total": 37,
                        "list": [
                            {
                                "id": "document-id",
                                "regionId": 211,
                                "reviewId": "review-id",
                                "comment": "The material is better than expected.",
                                "score": 3,
                                "goodsId": "601099512345678",
                                "skuId": "sku-id",
                                "specs": '{"Color":"Blue","Size":"M"}',
                                "pictures": ["https://img.example/review.jpg"],
                                "video": "https://video.example/review.mp4",
                                "helpful": 18,
                                "commentTime": "2026-07-01T12:00:00.000+00:00",
                                "createTime": "2026-07-02T12:00:00.000+00:00",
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
                    "requiredScopes": ["temu.reviews.read"],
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
                    "data": {"error": "AUTHORIZATION_PENDING", "scope": "temu.reviews.read"},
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
                    "scope": "temu.reviews.read",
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


class ReviewSearchTest(unittest.TestCase):
    def setUp(self):
        ReviewSearchHandler.approved = False
        ReviewSearchHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ReviewSearchHandler)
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

    def test_login_pending_then_exchange_and_retry_review_search(self):
        query = (
            "goodsId=601099512345678",
            "regionId=211",
            "scoreMax=3",
            "helpfulMin=1",
            "commentTimeMin=2026-01-01T00:00:00+08:00",
            "sort=helpful",
            "order=desc",
            "size=100",
        )
        first = self.run_search(*query)
        self.assertEqual(2, first.returncode)
        self.assertTrue(json.loads(first.stdout)["actionRequired"])
        self.assertNotIn("device-code", first.stdout)

        second = self.run_search(*query)
        self.assertEqual(2, second.returncode)
        self.assertTrue(json.loads(second.stdout)["actionPending"])

        ReviewSearchHandler.approved = True
        third = self.run_search(*query)
        self.assertEqual(0, third.returncode)
        payload = json.loads(third.stdout)
        review = payload["data"]["list"][0]
        self.assertEqual(37, payload["data"]["total"])
        self.assertEqual(
            {
                "id",
                "regionId",
                "reviewId",
                "comment",
                "score",
                "goodsId",
                "skuId",
                "specs",
                "pictures",
                "video",
                "helpful",
                "commentTime",
                "createTime",
            },
            set(review),
        )
        self.assertEqual(18, review["helpful"])
        self.assertNotIn("access-token", third.stdout)
        self.assertEqual(0o600, stat.S_IMODE(self.auth_file.stat().st_mode))
        self.assertTrue(all(item[3] == SKILL_VERSION for item in ReviewSearchHandler.requests))
        self.assertTrue(
            any(
                "scoreMax=3" in item[1]
                and "helpfulMin=1" in item[1]
                and "sort=helpful" in item[1]
                for item in ReviewSearchHandler.requests
                if item[0] == "GET"
            )
        )

    def test_empty_result_should_remain_successful(self):
        ReviewSearchHandler.approved = True
        first = self.run_search("goodsId=missing-goods")
        self.assertEqual(2, first.returncode)
        second = self.run_search("goodsId=missing-goods")

        self.assertEqual(0, second.returncode)
        self.assertEqual({"total": 0, "list": []}, json.loads(second.stdout)["data"])

    def test_http_error_should_surface_server_msg(self):
        result = self.run_search("goodsId=force-error")

        self.assertEqual(1, result.returncode)
        self.assertEqual("评论查询条件不合法", json.loads(result.stderr)["msg"])

    def test_goods_id_is_required(self):
        result = self.run_search("sort=helpful")

        self.assertEqual(1, result.returncode)
        self.assertEqual("商品 ID不能为空", json.loads(result.stderr)["msg"])
        self.assertEqual([], ReviewSearchHandler.requests)

    def test_invalid_score_range_should_fail_before_request(self):
        result = self.run_search(
            "goodsId=601099512345678",
            "scoreMin=5",
            "scoreMax=2",
        )

        self.assertEqual(1, result.returncode)
        self.assertEqual("最低评分不能大于最高评分", json.loads(result.stderr)["msg"])
        self.assertEqual([], ReviewSearchHandler.requests)

    def test_invalid_sort_should_fail_before_request(self):
        result = self.run_search("goodsId=601099512345678", "sort=monthSold")

        self.assertEqual(1, result.returncode)
        self.assertIn("不支持该排序方式", json.loads(result.stderr)["msg"])
        self.assertEqual([], ReviewSearchHandler.requests)

    def test_result_window_should_fail_before_request(self):
        result = self.run_search(
            "goodsId=601099512345678",
            "page=51",
            "size=200",
        )

        self.assertEqual(1, result.returncode)
        self.assertEqual(
            "评论查询最多翻到前 10000 条，请缩小筛选范围",
            json.loads(result.stderr)["msg"],
        )
        self.assertEqual([], ReviewSearchHandler.requests)


if __name__ == "__main__":
    unittest.main()
