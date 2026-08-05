import errno
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "geekbi_auth.py"
SPEC = importlib.util.spec_from_file_location("geekbi_auth_storage_test", MODULE_PATH)
geekbi_auth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(geekbi_auth)


def probe_result(usable, reason=None):
    return {
        "readable": usable,
        "writable": usable,
        "lockable": usable,
        "atomicReplace": usable,
        "usable": usable,
        "reason": reason,
    }


class GeekBIAuthStorageTest(unittest.TestCase):
    def test_resolver_only_uses_skill_directory(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ), mock.patch.dict(
            os.environ,
            {
                "GEEKBI_AUTH_FILE": "/ignored/auth.json",
                "GEEKBI_AUTH_DIR": "/ignored/auth",
                "GEEKBI_WORKSPACE": "/ignored/workspace",
            },
            clear=False,
        ):
            store = geekbi_auth._resolve_store()

        self.assertEqual("skill-directory", store.kind)
        self.assertEqual(
            geekbi_auth._absolute_path(skill_directory)
            / ".geekbi"
            / "auth"
            / "agent-auth.json",
            store.path,
        )

    def test_storage_status_probes_exact_skill_directory(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ):
            status = geekbi_auth.storage_status()

            self.assertEqual("skill-directory", status["storageType"])
            self.assertTrue(status["readable"])
            self.assertTrue(status["writable"])
            self.assertTrue(status["lockable"])
            self.assertTrue(status["atomicReplace"])
            self.assertTrue(status["usable"])
            self.assertIsNone(status["reason"])
            self.assertFalse(Path(status["path"]).exists())
            self.assertEqual(
                [],
                list(Path(status["path"]).parent.glob(".agent-auth-probe-*")),
            )

    def test_storage_status_reports_permission_probe_failure(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ):
            denied = PermissionError(errno.EACCES, "permission denied")
            with mock.patch.object(
                geekbi_auth.tempfile,
                "NamedTemporaryFile",
                side_effect=denied,
            ):
                status = geekbi_auth.storage_status()

        self.assertTrue(status["readable"])
        self.assertFalse(status["writable"])
        self.assertFalse(status["lockable"])
        self.assertFalse(status["atomicReplace"])
        self.assertFalse(status["usable"])
        self.assertEqual("没有登录状态目录的读写权限", status["reason"])

    def test_unusable_skill_directory_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ), mock.patch.object(
            geekbi_auth,
            "_probe_storage_path",
            return_value=probe_result(False, "登录状态目录位于只读文件系统"),
        ):
            with self.assertRaisesRegex(ValueError, "Skill 安装目录可写"):
                geekbi_auth._load_state()

    def test_state_round_trip_stays_inside_skill_directory(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ):
            payload = geekbi_auth._empty_state()
            payload["servers"]["https://example.invalid"] = {"marker": "saved"}

            geekbi_auth._save_state(payload)
            loaded = geekbi_auth._load_state()
            state_path = (
                Path(skill_directory)
                / ".geekbi"
                / "auth"
                / "agent-auth.json"
            )

            self.assertEqual(
                "saved",
                loaded["servers"]["https://example.invalid"]["marker"],
            )
            self.assertTrue(state_path.is_file())
            self.assertEqual("*\n", (state_path.parent.parent / ".gitignore").read_text())
            if os.name == "posix":
                self.assertEqual(0o600, state_path.stat().st_mode & 0o777)
                self.assertEqual(0o700, state_path.parent.stat().st_mode & 0o777)

    def test_clear_removes_only_skill_state_file(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ):
            payload = geekbi_auth._empty_state()
            geekbi_auth._save_state(payload)
            state_path = geekbi_auth._skill_state_path()

            geekbi_auth.clear_auth_state()

            self.assertFalse(state_path.exists())

    def test_login_challenge_and_token_are_stored_in_skill_file(self):
        with tempfile.TemporaryDirectory() as skill_directory, mock.patch.object(
            geekbi_auth,
            "_skill_root",
            return_value=Path(skill_directory),
        ), mock.patch.object(geekbi_auth.time, "time", return_value=1_000):
            challenge = {
                "msg": "login",
                "data": {
                    "deviceCode": "device-code",
                    "jumpUrl": "https://example.invalid/login",
                    "expiresIn": 300,
                },
            }
            with self.assertRaises(geekbi_auth.ActionRequired):
                geekbi_auth._save_challenge("https://example.invalid", challenge)

            with mock.patch.object(
                geekbi_auth,
                "_post_json",
                return_value={
                    "code": 0,
                    "data": {"accessToken": "test-token", "expiresIn": 3_600},
                },
            ):
                self.assertTrue(
                    geekbi_auth.complete_pending_login(
                        "https://example.invalid",
                        timeout=1,
                    )
                )

            state_path = geekbi_auth._skill_state_path()
            state = json.loads(state_path.read_text(encoding="utf-8"))
            server = state["servers"]["https://example.invalid"]
            self.assertEqual("test-token", server["accessToken"])
            self.assertNotIn("accessTokenStorage", server)


if __name__ == "__main__":
    unittest.main()
