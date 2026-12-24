"""QR login through Douyin's own browser login component."""
from __future__ import annotations

import asyncio
from time import time, monotonic
from typing import Any
from urllib.parse import urlsplit

from fastmcp.utilities.types import Image
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from .browser import context
from .api_session import save_session_from_profile_response, update_saved_session_headers

QR_SELECTOR = "#douyin_login_comp_scan_code_qrcode > img"
_lock = asyncio.Lock()
_page: Page | None = None
_created_at: float | None = None
_poll_status: str | int | None = None
_user: dict[str, Any] | None = None
_tasks: set[asyncio.Task] = set()
_captured_api_headers: dict[str, str] = {}
_verified_at: float = 0


def _observe(response, source_page=None) -> None:
    task = asyncio.create_task(_read_login_response(response, source_page))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _read_login_response(response, source_page=None) -> None:
    global _poll_status, _user, _verified_at
    try:
        parsed = urlsplit(response.url)
        if parsed.hostname != "www.douyin.com":
            return
        if parsed.path.startswith("/aweme/v1/web/"):
            try:
                request_headers = await response.request.all_headers()
            except Exception:
                request_headers = {}
            csrf_header = request_headers.get("x-secsdk-csrf-token")
            if csrf_header:
                _captured_api_headers["x-secsdk-csrf-token"] = csrf_header
                update_saved_session_headers(_captured_api_headers)

        if parsed.path not in {"/passport/web/check_qrconnect/", "/aweme/v1/web/user/profile/self/"}:
            return
        payload = await response.json()
        if source_page is not None and (source_page is not _page or source_page.is_closed()):
            return
        if parsed.path == "/passport/web/check_qrconnect/":
            data = payload.get("data") or {}
            status = data.get("status")
            if data.get("error_code") == 0 and isinstance(status, (str, int)):
                _poll_status = status
        else:
            user = payload.get("user") or {}
            if payload.get("status_code") == 0 and user.get("uid"):
                _user = {k: user[k] for k in ("uid", "sec_uid", "nickname") if k in user}
                _verified_at = monotonic()
                if source_page is not None:
                    try:
                        await save_session_from_profile_response(
                            source_page, response, payload, _captured_api_headers
                        )
                    except Exception:
                        # Login state remains valid even when exporting an HTTP session fails.
                        pass
            else:
                _user = None
                _verified_at = 0
    except Exception:
        # Login can navigate away while a response is being consumed.
        return


async def get_qrcode(refresh: bool = False) -> list:
    """Keep the login page alive and return the site's QR as MCP image content."""
    global _page, _created_at, _poll_status, _user
    async with _lock:
        if refresh and _page and not _page.is_closed():
            await _page.close()
            _page = None
        if _page is None or _page.is_closed():
            _created_at = None
            _poll_status = None
            _user = None
            _captured_api_headers.clear()
            _page = await (await context()).new_page()
            source_page = _page
            _page.on("response", lambda response: _observe(response, source_page))
            await _page.goto("https://www.douyin.com/jingxuan", wait_until="domcontentloaded", timeout=45000)
        page = _page
        if _user:
            status = await login_status()
            if status["logged_in"] is True:
                return [status]
            if status["logged_in"] is None:
                return [status]
        qr = page.locator(QR_SELECTOR)
        try:
            # The login component can also open automatically after hydration.
            try:
                await qr.wait_for(state="visible", timeout=7000)
            except PlaywrightTimeoutError:
                for candidate in await page.get_by_text("登录", exact=True).all():
                    if await candidate.is_visible():
                        try:
                            await candidate.click(timeout=2000)
                            break
                        except PlaywrightTimeoutError:
                            if await qr.is_visible():
                                break
                await qr.wait_for(state="visible", timeout=20000)
            await page.wait_for_function(
                "selector => { const img = document.querySelector(selector); return img && img.complete && img.naturalWidth > 0; }",
                arg=QR_SELECTOR, timeout=10000,
            )
            # Screenshot the rendered site image. No reimplementation of passport signing.
            png = await qr.screenshot(type="png", timeout=10000)
            _created_at = time()
            return [{"status": "waiting_for_scan", "generated_at": _created_at,
                     "expires_in": None,
                     "instructions": "使用手机抖音扫描二维码并确认登录，再调用 check_login_status 或 wait_for_login。过期时调用 get_login_qrcode(refresh=true)。"},
                    Image(data=png, format="png")]
        except PlaywrightTimeoutError:
            if _user:
                return [{"status": "logged_in", "user": _user}]
            title = await page.title()
            return [{"status": "qr_unavailable", "url": page.url,
                     "page_title": title, "image_kind": "page_diagnostic",
                     "message": "未找到可用的登录二维码。可能仍在加载、已登录或需要站点验证。",
                     "verification_required": any(marker in title for marker in ("验证码", "安全验证", "访问验证"))},
                    Image(data=await page.screenshot(type="png", timeout=10000), format="png")]


async def login_status() -> dict:
    """Do not navigate the QR page while the user is scanning it."""
    if _user and monotonic() - _verified_at < 15:
        return {"logged_in": True, "status": "logged_in", "user": _user}
    if not _user and _page and not _page.is_closed() and _poll_status == "scanned":
        return {"logged_in": False, "status": "waiting_for_confirmation",
                "site_poll_status": _poll_status}
    # Confirmation starts the site redirect. Verify the resulting session even
    # when the login component still briefly displays the previous QR image.
    if not _user and _page and not _page.is_closed() and _poll_status != "confirmed":
        text = await _page.locator("body").inner_text(timeout=5000)
        if any(s in text for s in ("二维码已失效", "二维码已过期", "二维码失效", "二维码过期")):
            status = "expired"
        elif any(s in text for s in ("扫码成功", "确认登录", "已扫码")):
            status = "waiting_for_confirmation"
        elif await _page.locator(QR_SELECTOR).is_visible():
            status = "waiting_for_scan"
        else:
            status = "unknown"
        if status != "unknown":
            return {"logged_in": False, "status": status, "site_poll_status": _poll_status}
    # Verify the saved session with a real self-profile response in a temporary tab.
    ctx = await context()
    probe = await ctx.new_page()
    try:
        async with probe.expect_response(
            lambda r: urlsplit(r.url).hostname == "www.douyin.com"
            and urlsplit(r.url).path == "/aweme/v1/web/user/profile/self/", timeout=15000,
        ) as pending:
            await probe.goto("https://www.douyin.com/user/self", wait_until="domcontentloaded", timeout=30000)
        response = await pending.value
        await _read_login_response(response)
        if _user:
            try:
                await save_session_from_profile_response(
                    probe, response, supplemental_headers=_captured_api_headers
                )
            except Exception:
                pass
            return {"logged_in": True, "status": "logged_in", "user": _user}
        return {"logged_in": False, "status": "not_logged_in"}
    except PlaywrightTimeoutError:
        return {"logged_in": None, "status": "unknown",
                "message": "未取得账号接口响应，无法确认登录状态。"}
    finally:
        await probe.close()

async def close_login() -> None:
    global _page, _user, _poll_status, _created_at, _verified_at
    async with _lock:
        if _page and not _page.is_closed():
            await _page.close()
        for task in list(_tasks):
            task.cancel()
        if _tasks:
            await asyncio.gather(*list(_tasks), return_exceptions=True)
        _page = None
        _user = None
        _poll_status = None
        _created_at = None
        _verified_at = 0


async def wait_for_login(timeout_seconds: int = 60) -> dict:
    if not 1 <= timeout_seconds <= 120:
        raise ValueError("timeout_seconds 需在 1 到 120 之间")
    deadline = monotonic() + timeout_seconds
    while True:
        try:
            status = await asyncio.wait_for(login_status(), timeout=max(0.01, deadline - monotonic()))
        except asyncio.TimeoutError:
            return {"logged_in": None, "status": "unknown", "timed_out": True}
        if status["status"] in {"logged_in", "expired"}:
            return status
        remaining = deadline - monotonic()
        if remaining <= 0:
            return {**status, "timed_out": True}
        await asyncio.sleep(min(2, remaining))
