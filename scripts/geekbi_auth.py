#!/usr/bin/env python3
"""极鲸云登录与访问令牌请求封装。"""

import argparse
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TOKEN_ENDPOINT = "/api/v1/agent/auth/token"
SKILL_VERSION = "1.8.0"
SKILL_VERSION_HEADER = "X-GeekBI-Skill-Version"
ACCESS_TOKEN_ENV_NAME = "GEEKBI_AGENT_ACCESS_TOKEN"


class ActionRequired(Exception):
    def __init__(
        self,
        message,
        jump_url,
        action="ACTION_REQUIRED",
        expires_in=0,
        device_code=None,
    ):
        super().__init__(message)
        self.message = message
        self.jump_url = jump_url
        self.action = action
        self.expires_in = expires_in
        self.device_code = device_code

    def public_payload(self):
        payload = {
            "actionRequired": True,
            "action": self.action,
            "msg": self.message,
            "jumpUrl": self.jump_url,
            "expiresIn": self.expires_in,
        }
        if self.device_code:
            payload["deviceCode"] = self.device_code
        return payload


def get_access_token():
    value = os.environ.get(ACCESS_TOKEN_ENV_NAME, "").strip()
    if value.casefold().startswith("bearer "):
        value = value[7:].strip()
    return value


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
        device_code=data.get("deviceCode"),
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


def complete_login(base_url, device_code, timeout=30):
    """Exchange the current conversation's short-lived device code for an access token."""
    device_code = (device_code or "").strip()
    if not device_code:
        raise ValueError("缺少设备授权码，请重新发起登录")

    endpoint = f"{base_url.rstrip('/')}{TOKEN_ENDPOINT}"
    try:
        payload = _post_json(endpoint, {"deviceCode": device_code}, timeout)
    except HTTPError as error:
        error_payload = _read_http_error(error)
        data = error_payload.get("data", {}) if isinstance(error_payload, dict) else {}
        error_code = data.get("error") if isinstance(data, dict) else None
        if error.code == 202 or error_code == "AUTHORIZATION_PENDING":
            raise ValueError("网页登录尚未完成，请完成登录后再继续") from error
        if error.code in (400, 410) or error_code in (
            "INVALID_DEVICE_CODE",
            "AUTHORIZATION_EXPIRED",
        ):
            raise ValueError("登录链接已失效，请重新发起登录") from error
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise

    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        raise ValueError(response_message(payload, "登录结果异常"))
    token_data = payload["data"]
    access_token = token_data.get("accessToken")
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("登录结果缺少访问令牌")
    return {
        "accessToken": access_token,
        "expiresIn": int(token_data.get("expiresIn", 0)),
    }


def authenticated_json_request(
    url,
    _base_url,
    timeout,
    *,
    method="GET",
    body=None,
    headers=None,
):
    request_headers = _api_headers()
    if headers:
        request_headers.update(headers)
    access_token = get_access_token()
    if access_token:
        request_headers["token"] = f"Bearer {access_token}"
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
        try:
            _raise_action_if_needed(error_payload)
        except ActionRequired as action:
            raise action from error
        message = response_message(error_payload, None)
        if message:
            raise ValueError(message) from error
        raise


def main():
    parser = argparse.ArgumentParser(description="完成极鲸云登录并获取访问令牌")
    parser.add_argument("command", choices=("complete-login",))
    parser.add_argument("--device-code", required=True, help=argparse.SUPPRESS)
    parser.add_argument(
        "--base-url",
        default="https://openapi.geekbi.com",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--timeout", type=int, default=30, help=argparse.SUPPRESS)
    args = parser.parse_args()

    try:
        result = complete_login(args.base_url, args.device_code, args.timeout)
    except ValueError as error:
        print(json.dumps({"error": True, "msg": str(error)}, ensure_ascii=False))
        return 1

    print(json.dumps({"code": 0, "data": result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
