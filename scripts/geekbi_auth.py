#!/usr/bin/env python3
"""极鲸云 OpenAPI Agent 登录状态与 Bearer 请求封装。"""

import json
import os
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TOKEN_ENDPOINT = "/api/v1/agent/auth/token"
STATE_VERSION = 1
SKILL_VERSION = "1.0.0"
SKILL_VERSION_HEADER = "X-GeekBI-Skill-Version"


class LoginRequired(Exception):
    def __init__(self, message, login_url, expires_in=0, pending=False):
        super().__init__(message)
        self.message = message
        self.login_url = login_url
        self.expires_in = expires_in
        self.pending = pending

    def public_payload(self):
        return {
            "authRequired": True,
            "authPending": self.pending,
            "message": self.message,
            "loginUrl": self.login_url,
            "expiresIn": self.expires_in,
        }


def _state_path():
    configured = os.environ.get("GEEKBI_AUTH_FILE")
    if configured:
        return Path(configured).expanduser()
    config_root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_root / "geekbi" / "agent-auth.json"


def _empty_state():
    return {"version": STATE_VERSION, "servers": {}}


def _load_state():
    path = _state_path()
    if not path.exists():
        return _empty_state()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_state()
    if payload.get("version") != STATE_VERSION or not isinstance(payload.get("servers"), dict):
        return _empty_state()
    return payload


def _save_state(payload):
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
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
            os.fchmod(handle.fileno(), 0o600)
        os.replace(temp_path, path)
        path.chmod(0o600)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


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
            raise LoginRequired(
                "等待用户完成网页登录。完成后请再次调用原查询。",
                pending.get("loginUrl", ""),
                max(0, pending.get("expiresAt", now) - now),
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
        raise LoginRequired(
            "等待用户完成网页登录。完成后请再次调用原查询。",
            pending.get("loginUrl", ""),
            max(0, pending.get("expiresAt", now) - now),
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
    login_url = data.get("loginUrl")
    if not isinstance(device_code, str) or not device_code:
        raise ValueError("登录响应缺少 deviceCode")
    if not isinstance(login_url, str) or not login_url:
        raise ValueError("登录响应缺少 loginUrl")
    expires_in = int(data.get("expiresIn", 0))
    payload = _load_state()
    server = _server_state(payload, base_url)
    server.pop("accessToken", None)
    server.pop("accessTokenExpiresAt", None)
    server["pending"] = {
        "deviceCode": device_code,
        "loginUrl": login_url,
        "expiresAt": int(time.time()) + expires_in,
    }
    _save_state(payload)
    raise LoginRequired(response_payload.get("msg", "需要登录后继续"), login_url, expires_in)


def authenticated_json_request(url, base_url, timeout):
    complete_pending_login(base_url, timeout)
    headers = _api_headers()
    authorization = _authorization_header(base_url)
    if authorization:
        headers["token"] = authorization
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return _read_json_response(response)
    except HTTPError as error:
        error_payload = _read_http_error(error)
        data = error_payload.get("data", {}) if isinstance(error_payload, dict) else {}
        if error.code == 401 and isinstance(data, dict) and data.get("error") == "AUTH_REQUIRED":
            _save_challenge(base_url, error_payload)
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise
