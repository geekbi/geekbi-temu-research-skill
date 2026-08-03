import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
SITE_SCRIPT = SCRIPTS_DIR / "temu_site_list.py"
sys.path.insert(0, str(SCRIPTS_DIR))

from geekbi_auth import SKILL_VERSION, SKILL_VERSION_HEADER


class SiteListHandler(BaseHTTPRequestHandler):
    requests = []

    def do_GET(self):
        type(self).requests.append(
            (
                self.path,
                self.headers.get(SKILL_VERSION_HEADER),
            )
        )
        self._json(
            200,
            {
                "code": 0,
                "data": [
                    {
                        "regionId": 211,
                        "name": "All",
                        "cnName": "全部站点",
                        "currency": "USD",
                    },
                    {
                        "regionId": 211,
                        "name": "United States",
                        "cnName": "美国",
                        "currency": "USD",
                    },
                    {
                        "regionId": 76,
                        "name": "Germany",
                        "cnName": "德国",
                        "currency": "EUR",
                    },
                    {
                        "regionId": 301,
                        "name": "Congo A",
                        "cnName": "刚果",
                        "currency": "AAA",
                    },
                    {
                        "regionId": 302,
                        "name": "Congo B",
                        "cnName": "刚果",
                        "currency": "BBB",
                    },
                ],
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


class SiteListTest(unittest.TestCase):
    def setUp(self):
        SiteListHandler.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), SiteListHandler)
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

    def run_site_list(self, country):
        env = os.environ.copy()
        env["GEEKBI_AUTH_FILE"] = str(self.auth_file)
        return subprocess.run(
            [
                sys.executable,
                str(SITE_SCRIPT),
                "--base-url",
                self.base_url,
                "--country",
                country,
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_should_resolve_non_us_site_by_chinese_name(self):
        result = self.run_site_list("德国站")

        self.assertEqual(0, result.returncode)
        payload = json.loads(result.stdout)
        self.assertEqual(
            [
                {
                    "regionId": 76,
                    "name": "Germany",
                    "cnName": "德国",
                    "currency": "EUR",
                }
            ],
            payload["data"]["matches"],
        )
        self.assertNotIn("United States", result.stdout)
        self.assertEqual(
            [("/api/v1/temu/site/ai-list", SKILL_VERSION)],
            SiteListHandler.requests,
        )

    def test_should_match_english_name_case_insensitively(self):
        result = self.run_site_list("gErMaNy")

        self.assertEqual(0, result.returncode)
        self.assertEqual(76, json.loads(result.stdout)["data"]["matches"][0]["regionId"])

    def test_should_keep_ambiguous_exact_matches_for_user_clarification(self):
        result = self.run_site_list("刚果")

        self.assertEqual(0, result.returncode)
        self.assertEqual(2, len(json.loads(result.stdout)["data"]["matches"]))

    def test_unknown_site_should_fail_with_chinese_message(self):
        result = self.run_site_list("不存在的国家")

        self.assertEqual(1, result.returncode)
        self.assertEqual(
            "未找到该 Temu 站点，请确认国家或地区名称",
            json.loads(result.stderr)["msg"],
        )

    def test_should_not_treat_all_placeholder_as_a_real_site(self):
        result = self.run_site_list("全部站点")

        self.assertEqual(1, result.returncode)
        self.assertEqual(
            "未找到该 Temu 站点，请确认国家或地区名称",
            json.loads(result.stderr)["msg"],
        )


if __name__ == "__main__":
    unittest.main()
