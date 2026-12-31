"""Persistent Playwright browser used by the Douyin tools."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from time import time
from typing import Any
from urllib.parse import parse_qs, urlparse
from playwright.async_api import async_playwright, BrowserContext, Page
from playwright_stealth import Stealth
from .capture_defaults import (
    CAPTURED_ACCEPT_LANGUAGE,
    CAPTURED_SEC_CH_UA as _CAPTURED_SEC_CH_UA,
    CAPTURED_USER_AGENT as _CAPTURED_USER_AGENT,
    CAPTURED_VIEWPORT,
)

HOME = Path(os.getenv("DOUYIN_MCP_HOME", Path.home() / ".douyin-mcp"))
PROFILE = HOME / "browser-profile"
_playwright: Any = None
_context: BrowserContext | None = None
_lock = asyncio.Lock()
_responses: list[dict[str, Any]] = []
_watched_pages: set[int] = set()
_tasks: set[asyncio.Task] = set()
_page: Page | None = None
MAX_CAPTURED_JSON_BYTES = 2_000_000
MAX_CACHE_BYTES = 12_000_000
CAPTURED_USER_AGENT = _CAPTURED_USER_AGENT
CAPTURED_SEC_CH_UA = _CAPTURED_SEC_CH_UA

def _display_available() -> bool:
    """Is there a desktop to draw into?

    Only Posix answers that; Windows and macOS always have a window server, and a
    container on Linux answers no.
    """
    if os.name != "posix":
        return True
    return bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))


def _is_root() -> bool:
    """Running as uid 0, where Chromium's sandbox cannot start."""
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def wants_headless() -> bool:
    """Headless when configured, otherwise whenever there is nothing to show.

    Containers rarely set the variable, and a headed launch there fails outright —
    so an unset ``DOUYIN_HEADLESS`` on a display-less host means headless.
    """
    configured = (os.getenv("DOUYIN_HEADLESS") or "").strip()
    if configured:
        return configured == "1"
    return not _display_available()


def launch_options() -> dict[str, Any]:
    user_agent = os.getenv("DOUYIN_USER_AGENT") or CAPTURED_USER_AGENT
    sec_ch_ua = os.getenv("DOUYIN_SEC_CH_UA") or CAPTURED_SEC_CH_UA
    stealth_enabled = os.getenv("DOUYIN_STEALTH", "1") == "1"
    options: dict[str, Any] = {
        "headless": wants_headless(),
        "channel": "chromium",
        "user_agent": user_agent,
        "viewport": CAPTURED_VIEWPORT.copy(),
        "locale": "zh-CN",
        "extra_http_headers": {"Accept-Language": CAPTURED_ACCEPT_LANGUAGE, "sec-ch-ua": sec_ch_ua,
            "sec-ch-ua-mobile": "?0", "sec-ch-ua-platform": '"Windows"'},
        "args": [],
    }
    if not stealth_enabled:
        options["extra_http_headers"].pop("sec-ch-ua", None)
        options["extra_http_headers"].pop("sec-ch-ua-mobile", None)
        options["extra_http_headers"].pop("sec-ch-ua-platform", None)
    # Root and small /dev/shm both break Chromium in a container, and neither is
    # visible from the page, so take both on the container flag or on uid 0.
    if os.getenv("DOUYIN_CONTAINER", "0") == "1" or (_is_root() and os.name == "posix"):
        options["args"].extend(["--no-sandbox", "--disable-dev-shm-usage"])
    proxy_server = os.getenv("DOUYIN_PROXY")
    if proxy_server:
        options["proxy"] = {"server": proxy_server}
        options["ignore_https_errors"] = True
    return options


def launch_summary() -> dict[str, Any]:
    """What the browser will be launched as, for logs and support.

    Headless, sandbox and profile location are the three things that decide
    whether a container works, and none of them show up in a page.
    """
    options = launch_options()
    return {"headless": options["headless"],
            "container": os.getenv("DOUYIN_CONTAINER", "0") == "1",
            "root": _is_root(),
            "display": os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY") or "",
            "args": list(options["args"]),
            "stealth": os.getenv("DOUYIN_STEALTH", "1") == "1",
            "proxy": os.getenv("DOUYIN_PROXY") or "",
            "user_agent": "env" if os.getenv("DOUYIN_USER_AGENT") else "captured",
            "viewport": dict(options["viewport"]),
            "home": str(HOME),
            "profile": str(PROFILE),
            "profile_exists": PROFILE.is_dir()}

async def _apply_captured_api_headers(context: BrowserContext) -> None:
    async def update_api_headers(route) -> None:
        parsed = urlparse(route.request.url)
        host = (parsed.hostname or "").lower()
        is_douyin_api = (host == "douyin.com" or host.endswith(".douyin.com")) and (
            parsed.path.startswith("/aweme/v1/web/") or parsed.path.startswith("/passport/web/")
        )
        if not is_douyin_api:
            await route.continue_()
            return
        headers = await route.request.all_headers()
        headers["accept"] = "application/json, text/javascript"
        await route.continue_(headers=headers)

    await context.route("**/*", update_api_headers)

def recent_responses() -> list[dict[str, Any]]:
    return list(_responses)

def clear_responses() -> int:
    count = len(_responses)
    _responses.clear()
    return count

def _watch_page(page: Page) -> None:
    key = id(page)
    if key in _watched_pages:
        return
    _watched_pages.add(key)
    def observe(response):
        task = asyncio.create_task(_save_response(response))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    page.on("response", observe)
    page.on("close", lambda: _watched_pages.discard(key))

async def _save_response(response: Any) -> None:
    received_at = time()
    try:
        url = response.url
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not (host == "douyin.com" or host.endswith(".douyin.com")):
            return
        if not parsed.path.startswith("/aweme/v1/web/"):
            return
        headers = await response.all_headers()
        mime = headers.get("content-type", "")
        if "json" not in mime.lower():
            return
        data = await response.json()
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        byte_size = len(encoded.encode("utf-8"))
        query = parse_qs(parsed.query)
        safe_names = {"aweme_id", "aweme_ids", "item_id", "sec_user_id", "sec_uid", "user_id",
                      "cursor", "count", "offset", "comment_id", "max_cursor",
                      "min_cursor", "list_type", "module_id"}
        safe_query = {name: values[-1] for name, values in query.items() if name in safe_names and values}
        entry = {"timestamp": received_at, "method": response.request.method,
                 "path": parsed.scheme + "://" + parsed.netloc + parsed.path,
                 "query": safe_query, "status": response.status,
                 "content_type": mime, "data": data if byte_size <= MAX_CAPTURED_JSON_BYTES else None,
                 "size_bytes": min(byte_size, MAX_CAPTURED_JSON_BYTES) if byte_size <= MAX_CAPTURED_JSON_BYTES else 0,
                 "truncated": byte_size > MAX_CAPTURED_JSON_BYTES,
                 "top_level_keys": list(data)[:80] if isinstance(data, dict) else []}
        _responses.append(entry)
        del _responses[:-200]
        while sum(e.get("size_bytes", 0) for e in _responses) > MAX_CACHE_BYTES:
            _responses.pop(0)
    except Exception:
        return

async def context() -> BrowserContext:
    global _playwright, _context
    async with _lock:
        if _context is None:
            HOME.mkdir(parents=True, exist_ok=True)
            PROFILE.mkdir(parents=True, exist_ok=True)
            local_browsers = Path(__file__).resolve().parents[2] / ".local-browsers"
            if local_browsers.is_dir():
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local_browsers))
            if _playwright is None:
                _playwright = await async_playwright().start()
            _context = await _playwright.chromium.launch_persistent_context(
                str(PROFILE), **launch_options(),
            )
            if os.getenv("DOUYIN_STEALTH", "1") == "1":
                await Stealth(navigator_languages_override=("zh-CN", "zh"),
                    navigator_platform_override="Win32",
                    navigator_user_agent_override=os.getenv("DOUYIN_USER_AGENT") or CAPTURED_USER_AGENT,
                    sec_ch_ua_override=os.getenv("DOUYIN_SEC_CH_UA") or CAPTURED_SEC_CH_UA,
                ).apply_stealth_async(_context)
            await _apply_captured_api_headers(_context)
            active_context = _context
            def on_close():
                global _context, _page
                if _context is active_context:
                    _context = None
                    _page = None
                    for task in list(_tasks):
                        task.cancel()
                    _watched_pages.clear()
                    clear_responses()
            _context.on("close", on_close)
            _context.set_default_timeout(15000)
        return _context

async def page_at(url: str) -> Page:
    page = await current_page()
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(1200)
    return page

async def current_page() -> Page:
    global _page
    ctx = await context()
    # A dedicated data tab keeps navigation away from the live login QR.
    async with _lock:
        if _page is None or _page.is_closed():
            _page = await ctx.new_page()
            _watch_page(_page)
        return _page

async def close() -> None:
    global _playwright, _context, _page
    async with _lock:
        for task in list(_tasks):
            task.cancel()
        if _tasks:
            await asyncio.gather(*list(_tasks), return_exceptions=True)
        if _context:
            await _context.close()
            _context = None
        if _playwright:
            await _playwright.stop()
            _playwright = None
        _page = None
        _watched_pages.clear()
        clear_responses()
