#!/usr/bin/env python3
"""极鲸云 Agent 登录状态与 Bearer 请求封装。"""

import argparse
import errno
import hashlib
import json
import os
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TOKEN_ENDPOINT = "/api/v1/agent/auth/token"
STATE_VERSION = 2
SUPPORTED_STATE_VERSIONS = {1, STATE_VERSION}
SKILL_VERSION = "1.7.2"
SKILL_VERSION_HEADER = "X-GeekBI-Skill-Version"
AUTH_FILE_NAME = "agent-auth.json"
LOCATOR_FILE_NAME = "auth-store.json"
KEYRING_SERVICE = "geekbi-agent-auth"
DEFAULT_SERVER_KEY = "https://openapi.geekbi.com"
WORKSPACE_STATE_PARTS = (".geekbi", "auth", AUTH_FILE_NAME)
WORKSPACE_ENV_NAMES = (
    "GEEKBI_WORKSPACE",
    "AGENT_WORKSPACE",
    "WORKSPACE",
    "WORKSPACE_DIR",
    "PROJECT_DIR",
)


class ActionRequired(Exception):
    def __init__(
        self,
        message,
        jump_url,
        action="ACTION_REQUIRED",
        expires_in=0,
        pending=False,
    ):
        super().__init__(message)
        self.message = message
        self.jump_url = jump_url
        self.action = action
        self.expires_in = expires_in
        self.pending = pending

    def public_payload(self):
        return {
            "actionRequired": True,
            "actionPending": self.pending,
            "action": self.action,
            "msg": self.message,
            "jumpUrl": self.jump_url,
            "expiresIn": self.expires_in,
        }


class ResolvedStore:
    def __init__(self, path, kind, keyring_allowed=False):
        self.path = _absolute_path(path)
        self.kind = kind
        self.keyring_allowed = keyring_allowed


def _absolute_path(path):
    path = Path(path).expanduser()
    try:
        return path.resolve(strict=False)
    except (OSError, RuntimeError):
        return Path(os.path.abspath(os.fspath(path)))


def _user_home():
    try:
        return _absolute_path(Path.home())
    except (OSError, RuntimeError):
        return _absolute_path(Path(tempfile.gettempdir()))


def _safe_cwd():
    try:
        return _absolute_path(Path.cwd())
    except (OSError, RuntimeError):
        return None


def _is_within(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _skill_root():
    return _absolute_path(Path(__file__).parent.parent)


def _platform_state_root():
    app_name = "GeekBI" if sys.platform in ("darwin", "win32") else "geekbi"
    try:
        from platformdirs import PlatformDirs

        return _absolute_path(PlatformDirs(app_name, appauthor=False).user_state_path)
    except (ImportError, AttributeError, OSError, RuntimeError, TypeError):
        home = _user_home()
        if sys.platform == "win32":
            state_root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
            root = Path(state_root).expanduser() if state_root else home / "AppData" / "Local"
            return _absolute_path(root / "GeekBI")
        if sys.platform == "darwin":
            return _absolute_path(home / "Library" / "Application Support" / "GeekBI")
        state_root = Path(os.environ.get("XDG_STATE_HOME", home / ".local" / "state"))
        return _absolute_path(state_root / "geekbi")


def _platform_state_path():
    return _platform_state_root() / AUTH_FILE_NAME


def _legacy_config_state_path():
    config_root = Path(os.environ.get("XDG_CONFIG_HOME", _user_home() / ".config"))
    return _absolute_path(config_root / "geekbi" / AUTH_FILE_NAME)


def _legacy_default_state_path():
    home = _user_home()
    if sys.platform == "win32":
        config_root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        root = Path(config_root).expanduser() if config_root else home / "AppData" / "Local"
        return _absolute_path(root / "GeekBI" / AUTH_FILE_NAME)
    if sys.platform == "darwin":
        return _absolute_path(
            home / "Library" / "Application Support" / "GeekBI" / AUTH_FILE_NAME
        )
    return _legacy_config_state_path()


def _runtime_state_path():
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        identity = f"u{getuid()}"
    else:
        home_fingerprint = hashlib.sha256(
            str(_user_home()).encode("utf-8")
        ).hexdigest()[:12]
        identity = f"u{home_fingerprint}"
    return _absolute_path(
        Path(tempfile.gettempdir())
        / f"geekbi-agent-auth-{identity}"
        / AUTH_FILE_NAME
    )


def _workspace_state_path(workspace):
    return _absolute_path(Path(workspace).joinpath(*WORKSPACE_STATE_PARTS))


def _validate_workspace(workspace):
    root = _absolute_path(workspace)
    anchor = _absolute_path(Path(root.anchor)) if root.anchor else None
    if anchor is not None and root == anchor:
        raise ValueError("不能把文件系统根目录作为登录状态工作区")
    skill_root = _skill_root()
    if root == skill_root or _is_within(root, skill_root):
        raise ValueError("登录状态不能保存在 Skill 安装目录中")
    return root


def _workspaces_from_existing_state():
    cwd = _safe_cwd()
    if cwd is None:
        return []
    workspaces = []
    for root in (cwd, *cwd.parents):
        if _workspace_state_path(root).is_file():
            try:
                workspaces.append(_validate_workspace(root))
            except ValueError:
                continue
    return _unique_paths(workspaces)


def _workspaces_from_environment():
    workspaces = []
    for name in WORKSPACE_ENV_NAMES:
        value = os.environ.get(name)
        if not value:
            continue
        try:
            workspaces.append(_validate_workspace(value))
        except ValueError:
            continue
    return _unique_paths(workspaces)


def _decode_mount_path(value):
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _mount_points():
    mountinfo = Path("/proc/self/mountinfo")
    try:
        lines = mountinfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    points = []
    for line in lines:
        fields = line.split()
        if len(fields) < 5:
            continue
        try:
            points.append(_absolute_path(_decode_mount_path(fields[4])))
        except (OSError, RuntimeError, ValueError):
            continue
    return sorted(_unique_paths(points), key=lambda path: len(path.parts), reverse=True)


def _nearest_mount_point(path):
    path = _absolute_path(path)
    for mount_point in _mount_points():
        if path == mount_point or _is_within(path, mount_point):
            return mount_point
    return None


def _has_dedicated_mount(path, home):
    path_mount = _nearest_mount_point(path)
    home_mount = _nearest_mount_point(home)
    if path_mount is not None and home_mount is not None:
        if path_mount != home_mount:
            return True
    try:
        return path.stat().st_dev != home.stat().st_dev
    except OSError:
        return False


def _device_mount_root(path):
    path = _absolute_path(path)
    try:
        device = path.stat().st_dev
    except OSError:
        return None
    mount_root = path
    for parent in path.parents:
        try:
            if parent.stat().st_dev != device:
                break
        except OSError:
            break
        mount_root = parent
    return mount_root


def _stable_workspace_root():
    skill_root = _skill_root()
    home = _user_home()
    skill_mount = _nearest_mount_point(skill_root) or _device_mount_root(skill_root)
    home_mount = _nearest_mount_point(home) or _device_mount_root(home)
    if skill_mount is None or skill_mount == home_mount:
        return None
    try:
        return _validate_workspace(skill_mount)
    except ValueError:
        return None


def _project_or_current_root(cwd):
    for root in (cwd, *cwd.parents):
        if root == _user_home() or root == Path(root.anchor):
            break
        if (root / ".git").exists():
            return root
    return cwd


def _workspace_from_runtime():
    cwd = _safe_cwd()
    if cwd is None or _is_within(cwd, _skill_root()):
        return None
    home = _user_home()
    candidate = _project_or_current_root(cwd)
    if candidate == home:
        return None
    dedicated_mount = _has_dedicated_mount(candidate, home)
    temporary_root = _absolute_path(Path(tempfile.gettempdir()))
    if _is_within(candidate, temporary_root) and not dedicated_mount:
        return None
    if dedicated_mount or sys.platform.startswith("linux"):
        try:
            return _validate_workspace(candidate)
        except ValueError:
            return None
    return None


def _locator_paths():
    paths = []
    stable_root = _stable_workspace_root()
    if stable_root is not None:
        paths.append(stable_root / ".geekbi" / LOCATOR_FILE_NAME)
    paths.append(_platform_state_root() / LOCATOR_FILE_NAME)
    return _unique_paths(paths)


def _locator_path():
    return _locator_paths()[0]


def _read_locators():
    candidates = []
    for path in _locator_paths():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw_path = payload.get("path") if isinstance(payload, dict) else None
        if not isinstance(raw_path, str) or not raw_path:
            continue
        candidate = _absolute_path(raw_path)
        if candidate.name == AUTH_FILE_NAME and candidate.is_file():
            candidates.append(candidate)
    return _unique_paths(candidates)


def _keyring_enabled():
    return os.environ.get("GEEKBI_AUTH_KEYRING", "1").strip().casefold() not in {
        "0",
        "false",
        "no",
        "off",
    }


class AuthStoreResolver:
    def resolve(self, workspace=None):
        if workspace is not None:
            return ResolvedStore(
                _workspace_state_path(_validate_workspace(workspace)),
                "workspace",
            )

        configured_file = os.environ.get("GEEKBI_AUTH_FILE")
        if configured_file:
            return ResolvedStore(configured_file, "explicit-file")

        configured_dir = os.environ.get("GEEKBI_AUTH_DIR")
        if configured_dir:
            return ResolvedStore(
                Path(configured_dir).expanduser() / AUTH_FILE_NAME,
                "explicit-directory",
            )

        for environment_workspace in _workspaces_from_environment():
            store = ResolvedStore(
                _workspace_state_path(environment_workspace),
                "workspace",
            )
            if _probe_storage_path(store.path)["usable"]:
                return store

        for located in _read_locators():
            store = ResolvedStore(located, "workspace")
            if _probe_storage_path(store.path)["usable"]:
                return store

        stable_workspace = _stable_workspace_root()
        if stable_workspace is not None:
            store = ResolvedStore(
                _workspace_state_path(stable_workspace),
                "workspace",
            )
            if _probe_storage_path(store.path)["usable"]:
                return store

        for existing_workspace in _workspaces_from_existing_state():
            store = ResolvedStore(
                _workspace_state_path(existing_workspace),
                "workspace",
            )
            if _probe_storage_path(store.path)["usable"]:
                return store

        runtime_workspace = _workspace_from_runtime()
        if runtime_workspace is not None:
            store = ResolvedStore(
                _workspace_state_path(runtime_workspace),
                "workspace",
            )
            if _probe_storage_path(store.path)["usable"]:
                return store

        return ResolvedStore(
            _platform_state_path(),
            "platform",
            keyring_allowed=_keyring_enabled(),
        )


def _resolve_store(workspace=None):
    return AuthStoreResolver().resolve(workspace)


def _state_candidates():
    store = _resolve_store()
    candidates = [store.path, *_migration_paths(store)]
    return _unique_paths(candidates)


def _state_path():
    return _resolve_store().path


def _unique_paths(paths):
    unique = []
    seen = set()
    for path in paths:
        normalized = os.path.normcase(os.fspath(_absolute_path(path)))
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append(_absolute_path(path))
    return unique


def _legacy_state_paths(primary):
    return [
        path
        for path in _unique_paths(
            (
                _platform_state_path(),
                _legacy_default_state_path(),
                _legacy_config_state_path(),
                _runtime_state_path(),
            )
        )
        if path != primary
    ]


def _migration_paths(store):
    if store.kind in {"explicit-file", "explicit-directory"}:
        return []
    return _legacy_state_paths(store.path)


def _empty_state():
    return {
        "version": STATE_VERSION,
        "storeId": uuid.uuid4().hex,
        "servers": {},
    }


def _normalize_state(payload):
    if not isinstance(payload, dict):
        raise ValueError("登录状态文件内容无效")
    if payload.get("version") not in SUPPORTED_STATE_VERSIONS:
        raise ValueError("登录状态文件版本不受支持")
    servers = payload.get("servers")
    if not isinstance(servers, dict):
        raise ValueError("登录状态文件缺少服务状态")
    normalized_servers = {
        key: value
        for key, value in servers.items()
        if isinstance(key, str) and isinstance(value, dict)
    }
    store_id = payload.get("storeId")
    if not isinstance(store_id, str) or not store_id:
        store_id = uuid.uuid4().hex
    return {
        "version": STATE_VERSION,
        "storeId": store_id,
        "servers": normalized_servers,
    }


def _restrict_permissions(path, mode):
    if os.name != "posix":
        return
    chmod = getattr(os, "chmod", None)
    if not callable(chmod):
        return
    try:
        chmod(os.fspath(path), mode)
    except (OSError, AttributeError, NotImplementedError):
        pass


def _restrict_open_file(handle, mode):
    if os.name != "posix":
        return
    fchmod = getattr(os, "fchmod", None)
    if not callable(fchmod):
        return
    try:
        fchmod(handle.fileno(), mode)
    except (OSError, AttributeError, NotImplementedError):
        pass


def _storage_probe_reason(error):
    error_number = getattr(error, "errno", None)
    if isinstance(error, PermissionError) or error_number in (errno.EACCES, errno.EPERM):
        return "没有登录状态目录的读写权限"
    if error_number == errno.EROFS:
        return "登录状态目录位于只读文件系统"
    if error_number == errno.ENOSPC:
        return "登录状态目录所在磁盘空间不足"
    quota_error = getattr(errno, "EDQUOT", None)
    if quota_error is not None and error_number == quota_error:
        return "登录状态目录所在文件系统配额已用尽"
    message = str(error).strip()
    return f"登录状态目录不可用：{message}" if message else "登录状态目录不可用"


def _probe_file_lock(handle):
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        return
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _probe_storage_path(path):
    """Verify the exact state directory using reversible file operations."""
    path = _absolute_path(path)
    result = {
        "readable": False,
        "writable": False,
        "lockable": False,
        "atomicReplace": False,
        "usable": False,
        "reason": None,
    }
    source_path = None
    target_path = None

    try:
        if path.exists():
            if not path.is_file():
                raise OSError(errno.EISDIR, "登录状态路径不是文件")
            with path.open("rb") as existing:
                existing.read(1)
        result["readable"] = True

        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w+b",
            dir=path.parent,
            prefix=".agent-auth-probe-",
            delete=False,
        ) as source:
            source_path = Path(source.name)
            _restrict_open_file(source, 0o600)
            source.write(b"\0")
            source.flush()
            fsync = getattr(os, "fsync", None)
            if callable(fsync):
                try:
                    fsync(source.fileno())
                except (OSError, AttributeError, NotImplementedError):
                    pass
            result["writable"] = True
            _probe_file_lock(source)
            result["lockable"] = True

        with tempfile.NamedTemporaryFile(
            mode="w+b",
            dir=path.parent,
            prefix=".agent-auth-probe-target-",
            delete=False,
        ) as target:
            target_path = Path(target.name)
            _restrict_open_file(target, 0o600)

        os.replace(source_path, target_path)
        source_path = None
        result["atomicReplace"] = True
        result["usable"] = True
    except (OSError, ImportError, AttributeError, NotImplementedError) as error:
        result["reason"] = _storage_probe_reason(error)
    finally:
        for temporary_path in (source_path, target_path):
            if temporary_path is None:
                continue
            try:
                temporary_path.unlink()
            except OSError:
                pass

    return result


def _write_json_file(path, payload, prefix):
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict_permissions(path.parent, 0o700)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=prefix,
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
            fsync = getattr(os, "fsync", None)
            if callable(fsync):
                try:
                    fsync(handle.fileno())
                except (OSError, AttributeError, NotImplementedError):
                    pass
            _restrict_open_file(handle, 0o600)
        os.replace(temp_path, path)
        _restrict_permissions(path, 0o600)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def _keyring_module():
    if not _keyring_enabled():
        return None
    try:
        import keyring

        return keyring
    except (ImportError, RuntimeError):
        return None


def _keyring_username(server_key):
    digest = hashlib.sha256(server_key.encode("utf-8")).hexdigest()
    return f"server:{digest}"


def _keyring_get(server_key):
    keyring = _keyring_module()
    if keyring is None:
        return None
    try:
        return keyring.get_password(KEYRING_SERVICE, _keyring_username(server_key))
    except Exception:
        return None


def _keyring_set(server_key, token):
    keyring = _keyring_module()
    if keyring is None:
        return False
    try:
        keyring.set_password(KEYRING_SERVICE, _keyring_username(server_key), token)
        return True
    except Exception:
        return False


def _keyring_delete(server_key):
    keyring = _keyring_module()
    if keyring is None:
        return
    try:
        keyring.delete_password(KEYRING_SERVICE, _keyring_username(server_key))
    except Exception:
        pass


def _keyring_available():
    keyring = _keyring_module()
    if keyring is None:
        return False
    try:
        backend = keyring.get_keyring()
        return float(getattr(backend, "priority", 0)) > 0
    except Exception:
        return False


def _restore_keyring_tokens(payload, store):
    if not store.keyring_allowed:
        return payload
    for server_key, server in payload["servers"].items():
        if server.get("accessTokenStorage") != "keyring":
            continue
        token = _keyring_get(server_key)
        if isinstance(token, str) and token:
            server["accessToken"] = token
    return payload


def _payload_for_disk(payload, store):
    disk_payload = json.loads(json.dumps(payload, ensure_ascii=False))
    disk_payload["version"] = STATE_VERSION
    for server_key, server in disk_payload["servers"].items():
        token = server.get("accessToken")
        if isinstance(token, str) and token:
            if store.keyring_allowed and _keyring_set(server_key, token):
                server.pop("accessToken", None)
                server["accessTokenStorage"] = "keyring"
            else:
                server["accessTokenStorage"] = "file"
        elif server.get("accessTokenStorage") == "file":
            server.pop("accessTokenStorage", None)
    return disk_payload


def _read_state_file(path, store):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError("无法读取登录状态文件") from error
    except ValueError as error:
        raise ValueError("登录状态文件不是有效的 JSON") from error
    return _restore_keyring_tokens(_normalize_state(payload), store)


def _write_state_file(store, payload):
    if store.kind == "workspace":
        _write_workspace_gitignore(store.path)
    _write_json_file(
        store.path,
        _payload_for_disk(_normalize_state(payload), store),
        ".agent-auth-",
    )
    if store.kind == "workspace":
        _write_locator(store.path)


@contextmanager
def _state_lock(store):
    probe = _probe_storage_path(store.path)
    if not probe["usable"]:
        raise OSError(probe["reason"] or "登录状态目录不可用")
    lock_path = store.path.with_name(f".{store.path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    _restrict_permissions(lock_path.parent, 0o700)
    with open(lock_path, "a+b") as handle:
        _restrict_open_file(handle, 0o600)
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _remove_legacy_state(path):
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _load_or_migrate_unlocked(store):
    if store.path.is_file():
        return _read_state_file(store.path, store)

    for legacy_path in _migration_paths(store):
        if not legacy_path.is_file():
            continue
        legacy_store = ResolvedStore(
            legacy_path,
            "legacy",
            keyring_allowed=(
                legacy_path == _platform_state_path() and _keyring_enabled()
            ),
        )
        try:
            payload = _read_state_file(legacy_path, legacy_store)
        except ValueError:
            continue
        _write_state_file(store, payload)
        if legacy_store.keyring_allowed:
            _delete_keyring_references(payload)
        _remove_legacy_state(legacy_path)
        return payload
    return _empty_state()


def _load_state(store=None):
    store = store or _resolve_store()
    try:
        with _state_lock(store):
            return _load_or_migrate_unlocked(store)
    except OSError as error:
        raise ValueError(
            f"无法读取登录状态：{error}。"
            "请为当前 Agent 配置可写的持久化工作区，"
            "或通过 GEEKBI_AUTH_FILE 指定持久化文件"
        ) from error


def _save_state(payload, store=None):
    store = store or _resolve_store()
    try:
        with _state_lock(store):
            _write_state_file(store, payload)
    except OSError as error:
        raise ValueError(
            f"无法保存登录状态：{error}。"
            "请为当前 Agent 配置可写的持久化工作区，"
            "或通过 GEEKBI_AUTH_FILE 指定持久化文件"
        ) from error


def _update_state(callback, store=None):
    store = store or _resolve_store()
    try:
        with _state_lock(store):
            payload = _load_or_migrate_unlocked(store)
            changed, result = callback(payload, store)
            if changed:
                _write_state_file(store, payload)
            return result
    except OSError as error:
        raise ValueError(
            f"无法更新登录状态：{error}。"
            "请为当前 Agent 配置可写的持久化工作区，"
            "或通过 GEEKBI_AUTH_FILE 指定持久化文件"
        ) from error


def _write_locator(state_path):
    for locator_path in _locator_paths():
        try:
            _write_json_file(
                locator_path,
                {"version": 1, "path": os.fspath(_absolute_path(state_path))},
                ".auth-store-",
            )
        except OSError:
            continue


def _write_workspace_gitignore(state_path):
    workspace_meta = state_path.parent.parent
    ignore_path = workspace_meta / ".gitignore"
    if ignore_path.exists():
        return
    try:
        ignore_path.parent.mkdir(parents=True, exist_ok=True)
        ignore_path.write_text("*\n", encoding="utf-8")
        _restrict_permissions(ignore_path, 0o600)
    except OSError:
        pass


def _delete_keyring_references(payload):
    for server_key, server in payload.get("servers", {}).items():
        if (
            isinstance(server_key, str)
            and isinstance(server, dict)
            and server.get("accessTokenStorage") == "keyring"
        ):
            _keyring_delete(server_key)


def initialize_workspace(workspace):
    previous_store = _resolve_store()
    store = _resolve_store(workspace=workspace)
    probe = _probe_storage_path(store.path)
    if not probe["usable"]:
        raise ValueError(
            f"指定的 Agent 工作区不可用：{probe['reason'] or '无法读写登录状态'}"
        )
    _write_workspace_gitignore(store.path)
    migrate_payload = None
    if (
        previous_store.path != store.path
        and previous_store.kind not in {"explicit-file", "explicit-directory"}
        and previous_store.path.is_file()
    ):
        with _state_lock(previous_store):
            migrate_payload = _load_or_migrate_unlocked(previous_store)
    migration_completed = False
    try:
        with _state_lock(store):
            if store.path.is_file():
                _read_state_file(store.path, store)
            else:
                _write_state_file(store, migrate_payload or _empty_state())
                migration_completed = migrate_payload is not None
    except OSError as error:
        raise ValueError("指定的 Agent 工作区不可写") from error
    if migration_completed:
        _delete_keyring_references(migrate_payload)
        _remove_legacy_state(previous_store.path)
    _write_locator(store.path)
    return store


def storage_status(workspace=None):
    store = _resolve_store(workspace=workspace)
    probe = _probe_storage_path(store.path)
    return {
        "storageType": store.kind,
        "path": os.fspath(store.path),
        "initialized": store.path.is_file(),
        "persistent": store.kind != "temporary",
        "keyringEnabled": store.keyring_allowed and _keyring_available(),
        **probe,
    }


def clear_auth_state():
    primary = _resolve_store()
    paths = _unique_paths((primary.path, *_migration_paths(primary)))
    for path in paths:
        if not path.is_file():
            continue
        try:
            raw_payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw_payload = None
        servers = raw_payload.get("servers", {}) if isinstance(raw_payload, dict) else {}
        if isinstance(servers, dict):
            _delete_keyring_references({"servers": servers})
        try:
            path.unlink()
        except OSError:
            pass

    _keyring_delete(DEFAULT_SERVER_KEY)

    for locator in _locator_paths():
        try:
            locator.unlink()
        except OSError:
            pass


def _server_key(base_url):
    return base_url.rstrip("/")


def _server_state(payload, base_url):
    return payload["servers"].setdefault(_server_key(base_url), {})


def _read_json_response(response):
    return json.loads(response.read().decode("utf-8"))


def _read_http_error(error):
    try:
        return json.loads(error.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def response_message(payload, fallback):
    if isinstance(payload, dict):
        message = payload.get("msg")
        if isinstance(message, str) and message.strip():
            return message.strip()
    return fallback


def _raise_action_if_needed(payload):
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    jump_url = data.get("jumpUrl") if isinstance(data, dict) else None
    if not isinstance(jump_url, str) or not jump_url:
        return
    raise ActionRequired(
        response_message(payload, "请完成页面操作后继续"),
        jump_url,
        action=data.get("error") or "ACTION_REQUIRED",
        expires_in=int(data.get("expiresIn", 0)),
    )


def _api_headers(content_type=None):
    headers = {
        "Accept": "application/json",
        SKILL_VERSION_HEADER: SKILL_VERSION,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _post_json(url, body, timeout):
    request = Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=_api_headers("application/json"),
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        return _read_json_response(response)


def _remove_access_token(server_key, server, store):
    if server.get("accessTokenStorage") == "keyring" or store.keyring_allowed:
        _keyring_delete(server_key)
    server.pop("accessToken", None)
    server.pop("accessTokenExpiresAt", None)
    server.pop("accessTokenStorage", None)


def _clear_expired(server, now, server_key=None, store=None):
    changed = False
    token_expires_at = server.get("accessTokenExpiresAt", 0)
    if (
        server.get("accessToken") or server.get("accessTokenStorage")
    ) and token_expires_at <= now:
        _remove_access_token(server_key or "", server, store or _resolve_store())
        changed = True
    pending = server.get("pending")
    if isinstance(pending, dict) and pending.get("expiresAt", 0) <= now:
        server.pop("pending", None)
        changed = True
    return changed


def _persist_expiry_cleanup(server_key, now, store):
    def save_expiry(payload, current_store):
        server = payload["servers"].get(server_key)
        if not isinstance(server, dict):
            return False, None
        return _clear_expired(server, now, server_key, current_store), None

    _update_state(save_expiry, store)


def complete_pending_login(base_url, timeout):
    store = _resolve_store()
    payload = _load_state(store)
    server_key = _server_key(base_url)
    server = payload["servers"].get(server_key)
    if not isinstance(server, dict):
        return False
    now = int(time.time())
    changed = _clear_expired(server, now, server_key, store)
    pending = server.get("pending")
    if not isinstance(pending, dict):
        if changed:
            _persist_expiry_cleanup(server_key, now, store)
        return False

    endpoint = f"{base_url.rstrip('/')}{TOKEN_ENDPOINT}"
    try:
        response = _post_json(endpoint, {"deviceCode": pending["deviceCode"]}, timeout)
    except HTTPError as error:
        error_payload = _read_http_error(error)
        data = error_payload.get("data", {}) if isinstance(error_payload, dict) else {}
        error_code = data.get("error") if isinstance(data, dict) else None
        if error.code == 202 or error_code == "AUTHORIZATION_PENDING":
            if changed:
                _persist_expiry_cleanup(server_key, now, store)
            raise ActionRequired(
                "等待用户完成网页登录。完成后请再次调用原查询。",
                pending.get("jumpUrl", ""),
                action="AUTH_REQUIRED",
                expires_in=max(0, pending.get("expiresAt", now) - now),
                pending=True,
            ) from error
        if error.code in (400, 410) or error_code in (
            "INVALID_DEVICE_CODE",
            "AUTHORIZATION_EXPIRED",
        ):
            def remove_pending(latest, _latest_store):
                latest_server = latest["servers"].get(server_key)
                if not isinstance(latest_server, dict):
                    return False, None
                latest_pending = latest_server.get("pending")
                if not isinstance(latest_pending, dict):
                    return False, None
                if latest_pending.get("deviceCode") != pending.get("deviceCode"):
                    return False, None
                latest_server.pop("pending", None)
                return True, None

            _update_state(remove_pending, store)
            return False
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise

    response_data = response.get("data", {}) if isinstance(response, dict) else {}
    if isinstance(response_data, dict) and response_data.get("error") == "AUTHORIZATION_PENDING":
        if changed:
            _persist_expiry_cleanup(server_key, now, store)
        raise ActionRequired(
            "等待用户完成网页登录。完成后请再次调用原查询。",
            pending.get("jumpUrl", ""),
            action="AUTH_REQUIRED",
            expires_in=max(0, pending.get("expiresAt", now) - now),
            pending=True,
        )
    if response.get("code") != 0 or not isinstance(response.get("data"), dict):
        raise ValueError(response_message(response, "登录令牌响应异常"))
    token_data = response["data"]
    access_token = token_data.get("accessToken")
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("登录令牌响应缺少 accessToken")
    expires_in = int(token_data.get("expiresIn", 0))

    def save_token(latest, latest_store):
        latest_server = latest["servers"].get(server_key)
        if not isinstance(latest_server, dict):
            return False, False
        latest_pending = latest_server.get("pending")
        if not isinstance(latest_pending, dict):
            return False, False
        if latest_pending.get("deviceCode") != pending.get("deviceCode"):
            return False, False
        _remove_access_token(server_key, latest_server, latest_store)
        latest_server["accessToken"] = access_token
        latest_server["accessTokenExpiresAt"] = now + max(0, expires_in - 30)
        latest_server.pop("pending", None)
        return True, True

    return _update_state(save_token, store)


def _authorization_header(base_url):
    store = _resolve_store()
    server_key = _server_key(base_url)

    def read_token(payload, current_store):
        server = payload["servers"].get(server_key)
        if not isinstance(server, dict):
            return False, None
        changed = _clear_expired(
            server,
            int(time.time()),
            server_key,
            current_store,
        )
        token = server.get("accessToken")
        return changed, f"Bearer {token}" if token else None

    return _update_state(read_token, store)


def _save_challenge(base_url, response_payload):
    data = response_payload.get("data", {})
    device_code = data.get("deviceCode")
    jump_url = data.get("jumpUrl")
    if not isinstance(device_code, str) or not device_code:
        raise ValueError("登录响应缺少 deviceCode")
    if not isinstance(jump_url, str) or not jump_url:
        raise ValueError("登录响应缺少 jumpUrl")
    expires_in = int(data.get("expiresIn", 0))
    store = _resolve_store()
    server_key = _server_key(base_url)

    def save_challenge(payload, current_store):
        server = _server_state(payload, base_url)
        _remove_access_token(server_key, server, current_store)
        server["pending"] = {
            "deviceCode": device_code,
            "jumpUrl": jump_url,
            "expiresAt": int(time.time()) + expires_in,
        }
        return True, None

    _update_state(save_challenge, store)
    raise ActionRequired(
        response_payload.get("msg", "需要登录后继续"),
        jump_url,
        action="AUTH_REQUIRED",
        expires_in=expires_in,
    )


def authenticated_json_request(
    url,
    base_url,
    timeout,
    *,
    method="GET",
    body=None,
    headers=None,
):
    complete_pending_login(base_url, timeout)
    request_headers = _api_headers()
    if headers:
        request_headers.update(headers)
    authorization = _authorization_header(base_url)
    if authorization:
        request_headers["token"] = authorization
    request = Request(
        url,
        data=body,
        headers=request_headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            response_payload = _read_json_response(response)
            _raise_action_if_needed(response_payload)
            return response_payload
    except HTTPError as error:
        error_payload = _read_http_error(error)
        data = error_payload.get("data", {}) if isinstance(error_payload, dict) else {}
        if (
            error.code == 401
            and isinstance(data, dict)
            and data.get("error") == "AUTH_REQUIRED"
        ):
            _save_challenge(base_url, error_payload)
        try:
            _raise_action_if_needed(error_payload)
        except ActionRequired as action:
            raise action from error
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise


def main():
    parser = argparse.ArgumentParser(description="管理极鲸云 Agent 登录状态存储")
    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser("storage-status", help="检查当前登录状态存储")
    status_parser.add_argument("--workspace", help="预览指定 Agent 工作区的存储位置")

    init_parser = subparsers.add_parser("storage-init", help="初始化 Agent 持久化工作区")
    init_parser.add_argument("--workspace", required=True, help="Agent 的持久化工作目录")

    subparsers.add_parser("clear", help="清除本机或当前 Agent 的登录状态")
    args = parser.parse_args()

    try:
        if args.command == "storage-init":
            store = initialize_workspace(args.workspace)
            result = storage_status(workspace=store.path.parent.parent.parent)
        elif args.command == "clear":
            clear_auth_state()
            result = {"cleared": True}
        else:
            result = storage_status(workspace=args.workspace)
    except ValueError as error:
        print(json.dumps({"error": True, "msg": str(error)}, ensure_ascii=False))
        return 1

    print(json.dumps({"code": 0, "data": result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
