"""Persist the minimum session material exported during browser login."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from .browser import HOME

COMMON_QUERY_KEYS = {
    "device_platform", "aid", "channel", "update_version_code", "pc_client_type",
    "pc_libra_divert", "support_h265", "support_dash", "cpu_core_num",
    "version_code", "version_name", "cookie_enabled", "screen_width",
    "screen_height", "browser_language", "browser_platform", "browser_name",
    "browser_version", "browser_online", "engine_name", "engine_version",
    "os_name", "os_version", "device_memory", "platform", "downlink",
    "effective_type", "round_trip_time", "webid", "uifid", "msToken",
    "verifyFp", "fp",
}
REQUIRED_QUERY_KEYS = {"device_platform", "aid", "channel", "webid", "msToken"}
SAVED_HEADER_KEYS = {
    "user-agent", "accept-language", "sec-ch-ua", "sec-ch-ua-mobile",
    "sec-ch-ua-platform", "uifid", "x-secsdk-csrf-token",
}


class ApiSessionError(RuntimeError):
    """Raised when no valid API session has been saved during login."""


@dataclass(frozen=True)
class ApiSession:
    common_params: tuple[tuple[str, str], ...]
    headers: dict[str, str]
    cookies: tuple[dict[str, Any], ...]
    account_user_id: str | None = None
    account_sec_user_id: str | None = None
    saved_at: float | None = None

    @property
    def user_agent(self) -> str:
        return self.headers.get("user-agent", "")


DEFAULT_SESSION_MAX_AGE_SECONDS = 7 * 24 * 3600


def _session_max_age_seconds() -> int:
    raw = os.getenv("DOUYIN_SESSION_MAX_AGE_SECONDS")
    if not raw:
        return DEFAULT_SESSION_MAX_AGE_SECONDS
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_SESSION_MAX_AGE_SECONDS
    except ValueError:
        return DEFAULT_SESSION_MAX_AGE_SECONDS


def session_health() -> dict[str, Any]:
    """Return non-sensitive session status metadata for diagnostics."""
    path = session_file()
    if not path.exists():
        return {
            "exists": False,
            "valid": False,
            "stale": False,
            "path": str(path),
            "message": "未找到 HTTP 登录会话文件，请先完成扫码登录并调用 check_login_status。",
        }
    try:
        session = load_api_session()
    except ApiSessionError as error:
        return {
            "exists": True,
            "valid": False,
            "stale": False,
            "path": str(path),
            "message": str(error),
        }
    common_keys = {key for key, _ in session.common_params}
    age_seconds = max(0.0, time() - session.saved_at) if session.saved_at else None
    max_age = _session_max_age_seconds()
    stale = age_seconds is not None and age_seconds > max_age
    return {
        "exists": True,
        "valid": True,
        "stale": stale,
        "saved_at": session.saved_at,
        "age_seconds": round(age_seconds, 1) if age_seconds is not None else None,
        "max_age_seconds": max_age,
        "account_user_id": session.account_user_id,
        "has_account_sec_user_id": bool(session.account_sec_user_id),
        "cookie_count": len(session.cookies),
        "has_uifid": "uifid" in common_keys,
        "has_verify_fp": "verifyFp" in common_keys,
        "has_csrf_header": "x-secsdk-csrf-token" in session.headers,
        "message": (
            "会话保存时间已超过建议阈值，建议重新调用 check_login_status 刷新。"
            if stale else "HTTP 登录会话可用。"
        ),
    }


def session_file() -> Path:
    configured = os.getenv("DOUYIN_API_SESSION_FILE")
    return Path(configured).expanduser() if configured else HOME / "api-session.json"


async def save_session_from_profile_response(page, response, payload: dict | None = None,
                                            supplemental_headers: dict[str, str] | None = None) -> None:
    """Export captured request parameters and browser cookies after login succeeds."""
    request = response.request
    query = dict(parse_qsl(urlsplit(request.url).query, keep_blank_values=True))
    params = [(key, value) for key, value in parse_qsl(
        urlsplit(request.url).query, keep_blank_values=True
    ) if key in COMMON_QUERY_KEYS]
    if not REQUIRED_QUERY_KEYS.issubset(query):
        raise ApiSessionError("The verified profile request did not include the required captured parameters.")

    raw_headers = await request.all_headers()
    headers = {key.lower(): value for key, value in raw_headers.items()
               if key.lower() in SAVED_HEADER_KEYS}
    for key, value in (supplemental_headers or {}).items():
        if key.lower() in SAVED_HEADER_KEYS and value:
            headers[key.lower()] = value
    if "x-secsdk-csrf-token" not in headers:
        try:
            previous = json.loads(session_file().read_text(encoding="utf-8"))
            previous_headers = previous.get("headers") or {}
            csrf_header = previous_headers.get("x-secsdk-csrf-token")
            if csrf_header:
                headers["x-secsdk-csrf-token"] = str(csrf_header)
        except (OSError, ValueError, TypeError):
            pass
    if not headers.get("user-agent"):
        raise ApiSessionError("The verified profile request did not include a User-Agent.")

    cookies = await page.context.cookies(["https://www.douyin.com"])
    cookies = [cookie for cookie in cookies
               if cookie.get("name") and cookie.get("domain", "").lstrip(".").endswith("douyin.com")]
    if not cookies:
        raise ApiSessionError("No Douyin cookies were available after profile verification.")

    path = session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    if payload is None:
        payload = await response.json()
    user = payload.get("user") or {}
    saved_payload = {"version": 1, "saved_at": time(), "common_params": params,
               "headers": headers, "cookies": cookies,
               "account_user_id": str(user.get("uid", "")),
               "account_sec_user_id": str(user.get("sec_uid", ""))}
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False,
                                         dir=path.parent, prefix="api-session-") as temporary:
            json.dump(saved_payload, temporary, ensure_ascii=False, separators=(",", ":"))
            temporary_path = Path(temporary.name)
        try:
            os.chmod(temporary_path, 0o600)
        except OSError:
            pass
        temporary_path.replace(path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

def update_saved_session_headers(headers: dict[str, str]) -> bool:
    """Persist only captured allow-listed headers into an existing API session."""
    path = session_file()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        saved_headers = {str(key).lower(): str(value)
                         for key, value in payload["headers"].items()}
    except (OSError, ValueError, KeyError, TypeError):
        return False
    updates = {str(key).lower(): str(value) for key, value in headers.items()
               if str(key).lower() in SAVED_HEADER_KEYS and value}
    if not updates or all(saved_headers.get(key) == value for key, value in updates.items()):
        return False
    saved_headers.update(updates)
    payload["headers"] = saved_headers
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False,
                                         dir=path.parent, prefix="api-session-") as temporary:
            json.dump(payload, temporary, ensure_ascii=False, separators=(",", ":"))
            temporary_path = Path(temporary.name)
        try:
            os.chmod(temporary_path, 0o600)
        except OSError:
            pass
        temporary_path.replace(path)
        return True
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def load_api_session() -> ApiSession:
    path = session_file()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        params = tuple((str(key), str(value)) for key, value in payload["common_params"]
                       if key in COMMON_QUERY_KEYS)
        headers = {str(key).lower(): str(value) for key, value in payload["headers"].items()
                   if str(key).lower() in SAVED_HEADER_KEYS}
        cookies = tuple(cookie for cookie in payload["cookies"]
                        if isinstance(cookie, dict) and cookie.get("name") and cookie.get("value"))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ApiSessionError("未找到有效的 HTTP 登录会话，请先调用 check_login_status 完成登录验证。") from error
    keys = {key for key, _ in params}
    if not REQUIRED_QUERY_KEYS.issubset(keys) or not cookies or not headers.get("user-agent"):
        raise ApiSessionError("HTTP 登录会话不完整，请重新调用 check_login_status。")
    saved_at = payload.get("saved_at")
    saved_at_value = float(saved_at) if isinstance(saved_at, (int, float)) else None
    return ApiSession(params, headers, cookies,
                      str(payload.get("account_user_id") or "") or None,
                      str(payload.get("account_sec_user_id") or "") or None,
                      saved_at_value)
