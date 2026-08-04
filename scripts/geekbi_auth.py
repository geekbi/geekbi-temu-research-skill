#!/usr/bin/env python3
"""极鲸云 Agent 登录状态与 Bearer 请求封装。"""

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TOKEN_ENDPOINT = "/api/v1/agent/auth/token"
STATE_VERSION = 1
SKILL_VERSION = "1.6.3"
SKILL_VERSION_HEADER = "X-GeekBI-Skill-Version"
AUTH_FILE_NAME = "agent-auth.json"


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


def _user_home():
    try:
        return Path.home()
    except (OSError, RuntimeError):
        return Path(tempfile.gettempdir())


def _runtime_state_path():
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        identity = f"u{getuid()}"
    else:
        home_fingerprint = hashlib.sha256(
            str(_user_home()).encode("utf-8")
        ).hexdigest()[:12]
        identity = f"u{home_fingerprint}"
    return Path(tempfile.gettempdir()) / f"geekbi-agent-auth-{identity}" / AUTH_FILE_NAME


def _default_state_path():
    home = _user_home()
    if sys.platform == "win32":
        config_root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        root = Path(config_root).expanduser() if config_root else home / "AppData" / "Local"
        return root / "GeekBI" / AUTH_FILE_NAME
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "GeekBI" / AUTH_FILE_NAME
    config_root = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")).expanduser()
    return config_root / "geekbi" / AUTH_FILE_NAME


def _legacy_state_path():
    config_root = Path(
        os.environ.get("XDG_CONFIG_HOME", _user_home() / ".config")
    ).expanduser()
    return config_root / "geekbi" / AUTH_FILE_NAME


def _state_candidates():
    configured = os.environ.get("GEEKBI_AUTH_FILE")
    if configured:
        return [Path(configured).expanduser()]

    configured_dir = os.environ.get("GEEKBI_AUTH_DIR")
    if configured_dir:
        return [Path(configured_dir).expanduser() / AUTH_FILE_NAME]

    candidates = [_default_state_path(), _legacy_state_path(), _runtime_state_path()]
    unique_candidates = []
    seen = set()
    for candidate in candidates:
        key = os.path.normcase(os.path.abspath(os.fspath(candidate)))
        if key in seen:
            continue
        seen.add(key)
        unique_candidates.append(candidate)
    return unique_candidates


def _existing_state_paths():
    existing = []
    for path in _state_candidates():
        try:
            if path.is_file():
                existing.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    return [path for _, path in sorted(existing, key=lambda item: item[0], reverse=True)]


def _state_path():
    existing = _existing_state_paths()
    return existing[0] if existing else _state_candidates()[0]


def _empty_state():
    return {"version": STATE_VERSION, "servers": {}}


def _load_state():
    for path in _existing_state_paths():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(payload, dict)
            and payload.get("version") == STATE_VERSION
            and isinstance(payload.get("servers"), dict)
        ):
            return payload
    return _empty_state()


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


def _write_state(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict_permissions(path.parent, 0o700)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".agent-auth-",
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


def _save_state(payload):
    preferred = _state_path()
    candidates = [preferred] + [path for path in _state_candidates() if path != preferred]
    last_error = None
    for path in candidates:
        try:
            _write_state(path, payload)
            return
        except OSError as error:
            last_error = error
    raise ValueError(
        "无法保存登录状态，请确认用户配置目录可写，"
        "或通过 GEEKBI_AUTH_FILE 指定可写的持久化文件"
    ) from last_error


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


def _clear_expired(server, now):
    changed = False
    token_expires_at = server.get("accessTokenExpiresAt", 0)
    if server.get("accessToken") and token_expires_at <= now:
        server.pop("accessToken", None)
        server.pop("accessTokenExpiresAt", None)
        changed = True
    pending = server.get("pending")
    if isinstance(pending, dict) and pending.get("expiresAt", 0) <= now:
        server.pop("pending", None)
        changed = True
    return changed


def complete_pending_login(base_url, timeout):
    payload = _load_state()
    server = payload["servers"].get(_server_key(base_url))
    if not isinstance(server, dict):
        return False
    now = int(time.time())
    changed = _clear_expired(server, now)
    pending = server.get("pending")
    if not isinstance(pending, dict):
        if changed:
            _save_state(payload)
        return False

    endpoint = f"{base_url.rstrip('/')}{TOKEN_ENDPOINT}"
    try:
        response = _post_json(endpoint, {"deviceCode": pending["deviceCode"]}, timeout)
    except HTTPError as error:
        error_payload = _read_http_error(error)
        data = error_payload.get("data", {}) if isinstance(error_payload, dict) else {}
        error_code = data.get("error") if isinstance(data, dict) else None
        if error.code == 202 or error_code == "AUTHORIZATION_PENDING":
            _save_state(payload)
            raise ActionRequired(
                "等待用户完成网页登录。完成后请再次调用原查询。",
                pending.get("jumpUrl", ""),
                action="AUTH_REQUIRED",
                expires_in=max(0, pending.get("expiresAt", now) - now),
                pending=True,
            ) from error
        if error.code in (400, 410) or error_code in ("INVALID_DEVICE_CODE", "AUTHORIZATION_EXPIRED"):
            server.pop("pending", None)
            _save_state(payload)
            return False
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise

    response_data = response.get("data", {}) if isinstance(response, dict) else {}
    if isinstance(response_data, dict) and response_data.get("error") == "AUTHORIZATION_PENDING":
        _save_state(payload)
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
    server["accessToken"] = access_token
    server["accessTokenExpiresAt"] = now + max(0, expires_in - 30)
    server.pop("pending", None)
    _save_state(payload)
    return True


def _authorization_header(base_url):
    payload = _load_state()
    server = payload["servers"].get(_server_key(base_url))
    if not isinstance(server, dict):
        return None
    if _clear_expired(server, int(time.time())):
        _save_state(payload)
    token = server.get("accessToken")
    return f"Bearer {token}" if token else None


def _save_challenge(base_url, response_payload):
    data = response_payload.get("data", {})
    device_code = data.get("deviceCode")
    jump_url = data.get("jumpUrl")
    if not isinstance(device_code, str) or not device_code:
        raise ValueError("登录响应缺少 deviceCode")
    if not isinstance(jump_url, str) or not jump_url:
        raise ValueError("登录响应缺少 jumpUrl")
    expires_in = int(data.get("expiresIn", 0))
    payload = _load_state()
    server = _server_state(payload, base_url)
    server.pop("accessToken", None)
    server.pop("accessTokenExpiresAt", None)
    server["pending"] = {
        "deviceCode": device_code,
        "jumpUrl": jump_url,
        "expiresAt": int(time.time()) + expires_in,
    }
    _save_state(payload)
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
        if error.code == 401 and isinstance(data, dict) and data.get("error") == "AUTH_REQUIRED":
            _save_challenge(base_url, error_payload)
        try:
            _raise_action_if_needed(error_payload)
        except ActionRequired as action:
            raise action from error
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise
