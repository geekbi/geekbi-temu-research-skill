import errno
import importlib.util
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
    def test_storage_status_probes_exact_workspace(self):
        with tempfile.TemporaryDirectory() as workspace:
            status = geekbi_auth.storage_status(workspace=workspace)

            self.assertEqual("workspace", status["storageType"])
            self.assertTrue(status["persistent"])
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
        with tempfile.TemporaryDirectory() as workspace:
            denied = PermissionError(errno.EACCES, "permission denied")
            with mock.patch.object(
                geekbi_auth.tempfile,
                "NamedTemporaryFile",
                side_effect=denied,
            ):
                status = geekbi_auth.storage_status(workspace=workspace)

            self.assertTrue(status["readable"])
            self.assertFalse(status["writable"])
            self.assertFalse(status["lockable"])
            self.assertFalse(status["atomicReplace"])
            self.assertFalse(status["usable"])
            self.assertEqual("没有登录状态目录的读写权限", status["reason"])

    def test_auto_resolution_skips_unusable_workspace_candidate(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            environment = {
                name: "" for name in geekbi_auth.WORKSPACE_ENV_NAMES
            }
            environment.update(
                {
                    "GEEKBI_WORKSPACE": first,
                    "AGENT_WORKSPACE": second,
                    "GEEKBI_AUTH_FILE": "",
                    "GEEKBI_AUTH_DIR": "",
                }
            )

            def fake_probe(state_path):
                if geekbi_auth._is_within(
                    geekbi_auth._absolute_path(state_path),
                    geekbi_auth._absolute_path(first),
                ):
                    return probe_result(False, "登录状态目录位于只读文件系统")
                return probe_result(True)

            with mock.patch.dict(os.environ, environment, clear=False), mock.patch.object(
                geekbi_auth,
                "_probe_storage_path",
                side_effect=fake_probe,
            ):
                store = geekbi_auth.AuthStoreResolver().resolve()

            self.assertTrue(
                geekbi_auth._is_within(
                    store.path,
                    geekbi_auth._absolute_path(second),
                )
            )
            self.assertEqual("workspace", store.kind)

    def test_initialize_workspace_fails_before_writing_state(self):
        with tempfile.TemporaryDirectory() as workspace, mock.patch.object(
            geekbi_auth,
            "_probe_storage_path",
            return_value=probe_result(False, "登录状态目录位于只读文件系统"),
        ):
            with self.assertRaisesRegex(ValueError, "指定的 Agent 工作区不可用"):
                geekbi_auth.initialize_workspace(workspace)

            self.assertFalse((Path(workspace) / ".geekbi").exists())

    def test_load_state_converts_probe_failure_to_actionable_error(self):
        with tempfile.TemporaryDirectory() as workspace:
            store = geekbi_auth.ResolvedStore(
                geekbi_auth._workspace_state_path(workspace),
                "workspace",
            )
            with mock.patch.object(
                geekbi_auth,
                "_probe_storage_path",
                return_value=probe_result(False, "没有登录状态目录的读写权限"),
            ):
                with self.assertRaisesRegex(ValueError, "无法读取登录状态"):
                    geekbi_auth._load_state(store)

    def test_state_round_trip_uses_probed_store(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "auth" / "agent-auth.json"
            store = geekbi_auth.ResolvedStore(state_path, "explicit-file")
            payload = geekbi_auth._empty_state()
            payload["servers"]["https://example.invalid"] = {"marker": "saved"}

            geekbi_auth._save_state(payload, store)
            loaded = geekbi_auth._load_state(store)

            self.assertEqual(
                "saved",
                loaded["servers"]["https://example.invalid"]["marker"],
            )
            self.assertTrue(state_path.is_file())
            if os.name == "posix":
                self.assertEqual(0o600, state_path.stat().st_mode & 0o777)
                self.assertEqual(0o700, state_path.parent.stat().st_mode & 0o777)

    def test_skill_install_directory_remains_forbidden(self):
        with self.assertRaisesRegex(ValueError, "Skill 安装目录"):
            geekbi_auth.storage_status(workspace=geekbi_auth._skill_root())


if __name__ == "__main__":
    unittest.main()
