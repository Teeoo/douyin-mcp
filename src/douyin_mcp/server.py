"""抖音 MCP 工具入口，管理 HTTP 请求、浏览器登录与响应缓存。"""
from __future__ import annotations

import json
import os
import asyncio
import re
import httpx
from functools import wraps
from contextlib import asynccontextmanager
from time import time
from typing import Literal
from urllib.parse import quote, urlencode, urljoin, urlsplit
from fastmcp import FastMCP
from .api_session import load_api_session, session_health
from .douyin_sign.sign import get_a_bogus
from .browser import clear_responses, close, current_page, page_at, recent_responses
from .im import (ImError, TRANSPORTS as IM_TRANSPORTS, cached_user, handle_for_user,
                 list_messages, resolve_conversation, resolve_user_by_unique_id,
                 send_message)
from .im_ui import UiSendError, ui_send
from .capture_defaults import (
    CAPTURED_HOMEPAGE_FEED_COMMON_ORDER,
    CAPTURED_HOMEPAGE_FEED_MODULE_ID,
    CAPTURED_HOMEPAGE_FEED_RAW_DATA,
    CAPTURED_HOMEPAGE_FEED_REFERER,
    CAPTURED_VIDEO_DETAIL_COMMON_PARAM_ORDER,
    CAPTURED_VIDEO_DETAIL_ORIGIN_TYPE,
    CAPTURED_VIDEO_DETAIL_REFERER,
    CAPTURED_VIDEO_DETAIL_REQUEST_SOURCE,
)
from .login import close_login, get_qrcode, login_status, wait_for_login as wait_login

_navigation_lock = asyncio.Lock()

def _serialized(function):
    @wraps(function)
    async def wrapped(*args, **kwargs):
        async with _navigation_lock:
            return await function(*args, **kwargs)
    return wrapped

@asynccontextmanager
async def browser_lifespan(server):
    """Start the browser on demand and clean it up when the server stops."""
    try:
        yield
    finally:
        try:
            await close_login()
        finally:
            await close()

mcp = FastMCP("douyin-mcp", lifespan=browser_lifespan, instructions=(
    "抖音 MCP 服务。扫码登录使用 Playwright 浏览器；视频详情、搜索、首页推荐、用户主页、观看历史、"
    "稍后再看、关注列表、评论及回复均直接通过 HTTP 接口读取。作品/收藏/喜欢列表因 Douyin "
    "ArgusSecurityPlugin 强制校验 x-secsdk-web-signature，仍通过浏览器捕获响应。"
    "登录状态保存在本机 ~/.douyin-mcp/api-session.json 与 browser-profile。"
    "写操作目前只有私信发送 send_im_message：默认走 imapi HTTP（回执带服务端消息 id，可确认落地），"
    "transport='ws' 走 frontier WebSocket（免签名，但只回受理状态）。"
    "点赞、评论、关注和发布尚未实现。"
))

async def _page_text(page, limit: int = 12000) -> dict:
    title = await page.title()
    text = await page.locator("body").inner_text(timeout=10000)
    blocked = any(marker in title + text for marker in ("验证码", "安全验证", "访问验证"))
    return {"url": page.url, "title": title, "text": text[:limit],
            "verification_required": blocked}

def _latest_response(path: str, query: dict | None = None, after: float = 0) -> dict | None:
    needle = path.lower()
    matches = [e for e in recent_responses()
               if urlsplit(e["path"]).path.lower() == needle and e["timestamp"] >= after
               and all(str(e.get("query", {}).get(k, "")) == str(v) for k, v in (query or {}).items())]
    return matches[-1] if matches else None

async def _open_for_response(url: str, path: str, query: dict | None = None):
    started = time()
    page = await page_at(url)
    entry = await _wait_response(path, query, started)
    return page, entry

async def _wait_response(path: str, query: dict | None, started: float, timeout: float = 8):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        entry = _latest_response(path, query, started)
        if entry or asyncio.get_running_loop().time() >= deadline:
            return entry
        await asyncio.sleep(0.2)

from .responses import (
    _ROOT_FIELDS, _ITEM_FIELDS, _compact_data, _response_result, _response_meta,
)

def _page_items(entry: dict | None) -> list[dict]:
    if not entry or entry.get("truncated"):
        return []
    data = entry.get("data") or {}
    items = data.get("comments") if isinstance(data, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

def _merge_comment_entries(entries: list[dict], item_limit: int, route: str = "video comments") -> dict:
    """Merge captured cursor pages while preserving API ordering and pagination metadata."""
    merged: list[dict] = []
    seen: set[str] = set()
    last = entries[-1] if entries else None
    for entry in entries:
        for item in _page_items(entry):
            key = str(item.get("cid") or item.get("comment_id") or "")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            merged.append(item)
    if not last:
        return {"found": False, "route": route,
                "hint": "视频可能未加载评论。请确认评论面板已打开。"}
    data = dict(last.get("data") or {})
    data["comments"] = merged[:item_limit]
    result = {"found": True, "status": last["status"], "path": last["path"],
              "query": last.get("query", {}), "captured_at": last["timestamp"],
              "route": route, "item_limit": item_limit, "pagination_performed": len(entries) > 1,
              "pages_fetched": len(entries), "items_returned": min(len(merged), item_limit),
              "data": _compact_data(data, max(1, min(item_limit, 1000)))}
    return result

async def _direct_comment_page(page, route: str, query: dict[str, str | int]) -> dict | None:
    """Call a same-origin read-only comment endpoint with the browser's saved cookies."""
    script = """async ({route, query}) => {
      const url = new URL(route, location.origin);
      for (const [key, value] of Object.entries(query)) url.searchParams.set(key, String(value));
      const response = await fetch(url, {credentials: 'include',
        headers: {accept: 'application/json, text/javascript'}});
      let data = null;
      try { data = await response.json(); } catch (_) {}
      return {status: response.status, data};
    }"""
    result = None
    for attempt in range(3):
        try:
            result = await page.evaluate(script, {"route": route, "query": query})
            break
        except Exception:
            if attempt == 2:
                return None
            await asyncio.sleep(0.25)
    if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
        return None
    return {"timestamp": time(), "method": "GET",
            "path": "https://www.douyin.com" + route, "query": query,
            "status": result.get("status", 0), "truncated": False,
            "data": result["data"]}

async def _collect_comment_pages(page, route: str, base_query: dict[str, str], limit: int) -> list[dict]:
    pages: list[dict] = []
    seen_cursors: set[str] = set()
    cursor = "0"
    while len(pages) < 100:
        if cursor in seen_cursors:
            break
        seen_cursors.add(cursor)
        entry = await _direct_comment_page(page, route, {**base_query, "cursor": cursor, "count": 10})
        if not entry:
            break
        pages.append(entry)
        data = entry["data"]
        item_ids = {str(x.get("cid") or "") for e in pages for x in _page_items(e) if x.get("cid")}
        if not data.get("has_more") or len(item_ids) >= limit:
            break
        next_cursor = str(data.get("cursor", ""))
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    return pages

async def _collect_http_comment_pages(route: str, base_params: dict[str, str], limit: int,
                                      referer: str, page_size: int) -> list[dict]:
    """Collect comment cursor pages using the captured page size and query fields."""
    pages: list[dict] = []
    seen_cursors: set[str] = set()
    cursor = "0"
    while len(pages) < 100 and cursor not in seen_cursors:
        seen_cursors.add(cursor)
        params = dict(base_params)
        params["cursor"] = cursor
        params["count"] = str(page_size)
        entry = await _direct_api_get(route, params, referer, sign=True)
        pages.append(entry)
        data = entry.get("data") or {}
        item_ids = {str(item.get("cid") or "") for page_entry in pages
                    for item in _page_items(page_entry) if item.get("cid")}
        if not data.get("has_more") or len(item_ids) >= limit:
            break
        next_cursor = str(data.get("cursor", ""))
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    return pages

_LEAD_COMMON_KEYS = ("device_platform", "aid", "channel")

def _session_cookies(session) -> httpx.Cookies:
    cookies = httpx.Cookies()
    for cookie in session.cookies:
        cookies.set(str(cookie["name"]), str(cookie["value"]),
                    domain=str(cookie.get("domain", ".douyin.com")),
                    path=str(cookie.get("path", "/")))
    return cookies

def _ordered_common_params(common_params, exclude: set[str],
                           common_param_order: tuple[str, ...] | None = None) -> list[tuple[str, str]]:
    common = [(key, value) for key, value in common_params
              if key not in exclude and key != "a_bogus"]
    if common_param_order:
        order = {name: index for index, name in enumerate(common_param_order)}
        common = [item for _, item in sorted(
            enumerate(common), key=lambda pair: (order.get(pair[1][0], len(order)), pair[0])
        )]
    return common

def _assemble_get_params(route_params: dict[str, str], common: list[tuple[str, str]],
                         route_first: bool = False) -> list[tuple[str, str]]:
    route_items = [(key, str(value)) for key, value in route_params.items()]
    if route_first:
        return route_items + common
    lead = [item for item in common if item[0] in _LEAD_COMMON_KEYS]
    tail = [item for item in common if item[0] not in _LEAD_COMMON_KEYS]
    return lead + route_items + tail

def _insert_signature(params: list[tuple[str, str]], signature: str) -> list[tuple[str, str]]:
    signature_position = next((index for index, (key, _) in enumerate(params)
                               if key in {"verifyFp", "fp"}), len(params))
    return params[:signature_position] + [("a_bogus", signature)] + params[signature_position:]

class DouyinApiError(RuntimeError):
    """Structured error for Douyin HTTP API failures."""

    def __init__(self, kind: str, message: str, *, route: str = "",
                 http_status: int | None = None, hint: str = ""):
        super().__init__(message)
        self.kind = kind
        self.route = route
        self.http_status = http_status
        self.hint = hint


_RETRYABLE_STATUS_CODES = {502, 503, 504}


async def _send_with_retry(client: httpx.AsyncClient, method: str, url: str,
                           route: str, *, headers: dict[str, str],
                           content: str | None = None,
                           max_retries: int = 1) -> httpx.Response:
    """Retry only transient transport errors and 502/503/504 responses."""
    for attempt in range(max_retries + 1):
        try:
            if method == "GET":
                response = await client.get(url, headers=headers)
            else:
                response = await client.post(url, headers=headers, content=content or "")
        except (httpx.TimeoutException, httpx.TransportError) as error:
            if attempt >= max_retries:
                raise DouyinApiError(
                    "network_error",
                    f"Douyin API request failed ({route}): {type(error).__name__}: {error}",
                    route=route,
                    hint="请检查网络连接或代理配置后重试。",
                ) from error
            await asyncio.sleep(0.4 * (attempt + 1))
            continue
        if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries:
            await asyncio.sleep(0.4 * (attempt + 1))
            continue
        return response
    raise DouyinApiError("network_error", f"Douyin API request failed ({route})", route=route)


def _parse_api_response(route: str, response: httpx.Response) -> dict:
    if response.status_code == 401:
        raise DouyinApiError(
            "auth_expired",
            f"Douyin API returned HTTP 401 ({route})",
            route=route, http_status=401,
            hint="登录态已失效，请调用 get_login_qrcode 重新扫码并确认登录。",
        )
    if response.status_code == 403:
        body_preview = response.text[:160]
        if "ArgusSecurityPlugin" in body_preview:
            hint = "该接口受 ArgusSecurityPlugin 保护，需要浏览器生成 x-secsdk-web-signature。"
        else:
            hint = "访问被拒绝，可能触发风控或登录态失效，请检查会话状态。"
        raise DouyinApiError(
            "http_forbidden",
            f"Douyin API returned HTTP 403 ({route}): {body_preview}",
            route=route, http_status=403, hint=hint,
        )
    if response.status_code < 200 or response.status_code >= 300:
        raise DouyinApiError(
            "http_error",
            f"Douyin API returned HTTP {response.status_code} ({route})",
            route=route, http_status=response.status_code,
            hint="请稍后重试或检查接口状态。",
        )
    if not response.content:
        content_type = response.headers.get("content-type", "unknown")
        raise DouyinApiError(
            "empty_response",
            f"Douyin API returned empty body (http_status={response.status_code}, "
            f"content-type={content_type}, route={route})",
            route=route, http_status=response.status_code,
            hint="响应体为空，可能是登录态失效、触发风控校验或参数/签名不匹配。",
        )
    try:
        payload = response.json()
    except ValueError as error:
        content_type = response.headers.get("content-type", "unknown")
        content_encoding = response.headers.get("content-encoding", "identity")
        content_length = response.headers.get("content-length", "unknown")
        raise DouyinApiError(
            "invalid_json",
            f"Douyin API returned invalid JSON (http_status={response.status_code}, "
            f"content-type={content_type}, content-encoding={content_encoding}, "
            f"content-length={content_length}, body_length={len(response.content)})",
            route=route, http_status=response.status_code,
            hint="返回内容不是有效 JSON，可能被重定向到验证页或会话失效。",
        ) from error
    if not isinstance(payload, dict):
        raise DouyinApiError(
            "invalid_json",
            "Douyin API JSON root must be an object",
            route=route, http_status=response.status_code,
        )
    return payload


async def _direct_api_get(route: str, route_params: dict[str, str], referer: str,
                          _transport: httpx.AsyncBaseTransport | None = None,
                          sign: bool = True,
                          route_first: bool = False,
                          common_param_order: tuple[str, ...] | None = None,
                          extra_headers: dict[str, str] | None = None) -> dict:
    """Send a read-only HTTP request with only captured route and session fields."""
    if not (route.startswith("/aweme/v1/web/") or route.startswith("/aweme/v2/web/")) or "?" in route or "#" in route:
        raise ValueError("route must be a captured Douyin web API path")
    session = load_api_session()
    common = _ordered_common_params(session.common_params, set(route_params), common_param_order)
    unsigned = _assemble_get_params(route_params, common, route_first=route_first)
    if sign:
        signature = get_a_bogus(urlencode(unsigned), user_agent=session.user_agent)
        if not signature:
            raise RuntimeError("Local a_bogus signing did not produce a signature")
        final_params = _insert_signature(unsigned, signature)
    else:
        final_params = unsigned
    url = "https://www.douyin.com" + route + "?" + urlencode(final_params)
    headers = dict(session.headers)
    headers.update({
        "accept": "application/json, text/javascript",
        "referer": referer,
        "sec-fetch-site": "same-origin",
        "sec-fetch-mode": "cors",
        "sec-fetch-dest": "empty",
        "pragma": "no-cache",
        "cache-control": "no-cache",
    })
    if extra_headers:
        headers.update(extra_headers)
    async with httpx.AsyncClient(transport=_transport, cookies=_session_cookies(session),
                                 timeout=20, follow_redirects=False) as client:
        response = await _send_with_retry(client, "GET", url, route, headers=headers)
    payload = _parse_api_response(route, response)
    return {"timestamp": time(), "method": "GET", "path": "https://www.douyin.com" + route,
            "query": {key: str(value) for key, value in route_params.items()},
            "status": response.status_code, "truncated": False, "data": payload}

async def _direct_api_post_form(route: str, form_params: dict[str, str], referer: str,
                                _transport: httpx.AsyncBaseTransport | None = None,
                                common_param_order: tuple[str, ...] | None = None,
                                query_params: list[tuple[str, str]] | None = None,
                                sign: bool = True,
                                extra_headers: dict[str, str] | None = None) -> dict:
    """Send a captured read-only form endpoint through direct HTTP."""
    if not (route.startswith("/aweme/v1/web/") or route.startswith("/aweme/v2/web/")) or "?" in route or "#" in route:
        raise ValueError("route must be a captured Douyin web API path")
    session = load_api_session()
    if query_params is not None:
        unsigned = [(key, str(value)) for key, value in query_params if key != "a_bogus"]
    else:
        unsigned = _ordered_common_params(session.common_params, set(), common_param_order)
    post_data = urlencode(form_params) if form_params else ""
    if sign:
        signature = get_a_bogus(urlencode(unsigned), post_data, session.user_agent)
        if not signature:
            raise RuntimeError("Local a_bogus signing did not produce a signature")
        signed_query = _insert_signature(unsigned, signature)
    else:
        signed_query = unsigned
    url = "https://www.douyin.com" + route + "?" + urlencode(signed_query)
    headers = dict(session.headers)
    headers.update({"accept": "application/json, text/javascript", "referer": referer,
                    "origin": "https://www.douyin.com",
                    "sec-fetch-site": "same-origin", "sec-fetch-mode": "cors",
                    "sec-fetch-dest": "empty",
                    "pragma": "no-cache", "cache-control": "no-cache",
                    "content-type": "application/x-www-form-urlencoded; charset=UTF-8"})
    if extra_headers:
        headers.update(extra_headers)
    async with httpx.AsyncClient(transport=_transport, cookies=_session_cookies(session),
                                 timeout=20, follow_redirects=False) as client:
        response = await _send_with_retry(client, "POST", url, route, headers=headers, content=post_data)
    payload = _parse_api_response(route, response)
    return {"timestamp": time(), "method": "POST", "path": "https://www.douyin.com" + route,
            "query": {}, "status": response.status_code, "truncated": False, "data": payload}

async def _video_id_from_url(url: str, _transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Resolve a Douyin video URL or numeric aweme ID without opening a browser."""
    from urllib.parse import urlparse

    candidate = url.strip()
    if candidate.isdigit():
        return candidate

    def validated_url(value: str) -> str:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not (host == "douyin.com" or host.endswith(".douyin.com")):
            raise ValueError("只允许抖音域名的 http(s) URL")
        return value

    current_url = validated_url(candidate)
    match = re.search(r"/(?:video|note)/(\d+)", urlsplit(current_url).path)
    if match:
        return match.group(1)

    session = load_api_session()
    headers = {"user-agent": session.user_agent}
    async with httpx.AsyncClient(transport=_transport, timeout=15, follow_redirects=False) as client:
        for _ in range(6):
            response = await client.get(current_url, headers=headers)
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    break
                current_url = validated_url(urljoin(current_url, location))
                match = re.search(r"/(?:video|note)/(\d+)", urlsplit(current_url).path)
                if match:
                    return match.group(1)
                continue
            if response.status_code < 200 or response.status_code >= 300:
                raise RuntimeError(f"视频分享链接解析返回 HTTP {response.status_code}")
            match = re.search(r"/(?:video|note)/(\d+)", urlsplit(str(response.url)).path)
            if match:
                return match.group(1)
            break
    raise ValueError("无法从抖音分享链接解析视频 ID，请提供 /video/<id> 链接")

@mcp.tool
async def check_login_status() -> dict:
    """检查扫码进度或已保存的账号登录状态，不刷新二维码页面。"""
    return await login_status()

@mcp.tool(output_schema=None)
async def get_login_qrcode(refresh: bool = False) -> list:
    """返回抖音登录二维码图片，支持 Docker 无头浏览器。二维码过期可设置 refresh=true。"""
    return await get_qrcode(refresh)

@mcp.tool
async def wait_for_login(timeout_seconds: int = 60) -> dict:
    """等待用户扫码并确认登录，最多等待 120 秒。返回已登录、二维码过期或超时状态。"""
    return await wait_login(timeout_seconds)

@mcp.tool(output_schema=None)
async def prepare_login() -> list:
    """兼容原登录入口，现在直接返回 MCP 二维码图片。"""
    return await get_qrcode()

@mcp.tool
async def search_videos(keyword: str, offset: int = 0, count: int = 10) -> dict:
    """通过 HTTP 接口搜索抖音视频，返回结构化结果和分页游标。"""
    cleaned = keyword.strip()
    if not cleaned:
        raise ValueError("keyword 不能为空")
    if offset < 0:
        raise ValueError("offset 不能小于 0")
    if count < 1 or count > 20:
        raise ValueError("count 需在 1 到 20 之间")
    route = "/aweme/v1/web/general/search/single/"
    referer = "https://www.douyin.com/search/" + quote(cleaned)
    entry = await _direct_api_get(route, {
        "search_channel": "aweme_general",
        "enable_history": "1",
        "keyword": cleaned,
        "search_source": "normal_search",
        "query_correct_type": "1",
        "is_filter_search": "0",
        "from_group_id": "",
        "offset": str(offset),
        "count": str(count),
        "need_filter_settings": "1" if offset == 0 else "0",
        "list_type": "single",
    }, referer)
    payload = entry.get("data") or {}
    nil_info = payload.get("search_nil_info") if isinstance(payload, dict) else None
    verification_required = isinstance(nil_info, dict) and nil_info.get("search_nil_type") == "verify_check"
    result = {
        "api": _response_result(entry, "search videos",
                                "搜索接口未返回数据，可能触发验证或登录态失效。", count),
        "source": "http_api",
        "url": referer,
        "verification_required": verification_required,
    }
    if verification_required:
        result["hint"] = "搜索接口当前返回 verify_check，请稍后重试或在浏览器完成站点验证。"
    return result

@mcp.tool
async def get_video_detail(url: str) -> dict:
    """根据抖音视频分享链接或视频 ID 读取视频详情。"""
    aweme_id = await _video_id_from_url(url)
    route = "/aweme/v1/web/multi/aweme/detail/"
    referer = CAPTURED_VIDEO_DETAIL_REFERER
    entry = await _direct_api_post_form(route, {
        "aweme_ids": json.dumps([int(aweme_id)], separators=(",", ":")),
        "origin_type": CAPTURED_VIDEO_DETAIL_ORIGIN_TYPE,
        "request_source": CAPTURED_VIDEO_DETAIL_REQUEST_SOURCE,
    }, referer, common_param_order=CAPTURED_VIDEO_DETAIL_COMMON_PARAM_ORDER)
    payload = entry.get("data") or {}
    details = payload.get("aweme_details") or [payload.get("aweme_detail")]
    detail = next((item for item in details
                   if isinstance(item, dict) and str(item.get("aweme_id")) == aweme_id), None)
    if detail is not None:
        entry = {**entry, "data": {"status_code": payload.get("status_code"),
                                      "aweme_detail": detail}}
    return {"api": _response_result(entry, "video detail",
            "详情接口未返回匹配该 ID 的作品数据。"),
            "url": f"https://www.douyin.com/video/{aweme_id}",
            "source": "http_api"}

@mcp.tool
async def get_user_profile(sec_user_id: str) -> dict:
    """通过 HTTP 接口读取抖音用户主页，sec_user_id 从用户主页 URL 获取。"""
    if not sec_user_id or any(c in sec_user_id for c in "/?#"):
        raise ValueError("sec_user_id 格式无效")
    route = "/aweme/v1/web/user/profile/other/"
    referer = "https://www.douyin.com/user/" + quote(sec_user_id, safe="") + "?from_tab_name=main"
    entry = await _direct_api_get(route, {"source": "channel_pc_web", "sec_user_id": sec_user_id,
                                          "personal_center_strategy": "1",
                                          "profile_other_record_enable": "1", "land_to": "1"},
                                  referer)
    return {"profile_api": _response_result(entry, "other profile",
            "账号可能不可见、登录状态失效或接口要求额外签名。"),
            "source": "http_api", "url": referer}

@mcp.tool
async def get_my_profile() -> dict:
    """通过 HTTP 接口读取当前登录账号主页。"""
    route = "/aweme/v1/web/user/profile/self/"
    referer = "https://www.douyin.com/user/self"
    entry = await _direct_api_get(route, {}, referer)
    return {"profile_api": _response_result(entry, "self profile",
            "请先调用登录工具完成账号验证。"), "source": "http_api", "url": referer}

@mcp.tool
@_serialized
async def list_my_works(count: int = 20) -> dict:
    """通过浏览器读取当前账号发布的作品列表。"""
    if count < 1 or count > 100:
        raise ValueError("count 需在 1 到 100 之间")
    page, entry = await _open_for_response(
        "https://www.douyin.com/user/self?showTab=post&showSubTab=video",
        "/aweme/v1/web/aweme/post/")
    return {"page": await _page_text(page, min(30000, count * 1200)),
            "api": _response_result(entry, "own works", "请确认已登录且个人作品页加载完成。", count),
            "source": "browser",
            "browser_reason": "ArgusSecurityPlugin requires x-secsdk-web-signature on /aweme/v1/web/aweme/post/"}

@mcp.tool
@_serialized
async def list_my_favorites() -> dict:
    """通过浏览器读取当前账号收藏的作品列表。"""
    page, entry = await _open_for_response("https://www.douyin.com/user/self?showTab=collection",
                                          "/aweme/v1/web/aweme/listcollection/")
    return {"page": await _page_text(page),
            "api": _response_result(entry, "collections", "请确认已登录且收藏页面加载完成，站点页签可能发生变化。" ),
            "source": "browser",
            "browser_reason": "ArgusSecurityPlugin requires x-secsdk-web-signature on /aweme/v1/web/aweme/listcollection/"}

@mcp.tool
@_serialized
async def list_my_likes() -> dict:
    """通过浏览器读取当前账号喜欢的作品列表。"""
    page, entry = await _open_for_response("https://www.douyin.com/user/self?showTab=like",
                                          "/aweme/v1/web/aweme/favorite/")
    return {"page": await _page_text(page),
            "api": _response_result(entry, "likes", "请确认已登录且喜欢页面加载完成。"),
            "source": "browser",
            "browser_reason": "ArgusSecurityPlugin requires x-secsdk-web-signature on /aweme/v1/web/aweme/favorite/"}

@mcp.tool
async def list_watch_history(max_cursor: str = "0", count: int = 20) -> dict:
    """通过 HTTP 接口读取当前账号观看历史。"""
    if count < 1 or count > 100:
        raise ValueError("count 需在 1 到 100 之间")
    if not str(max_cursor).isdigit():
        raise ValueError("max_cursor 应为非负数字")
    route = "/aweme/v1/web/history/read/"
    entry = await _direct_api_get(route, {"max_cursor": str(max_cursor), "count": str(count)},
                                  "https://www.douyin.com/user/self?showTab=record",
                                  route_first=True)
    return {"api": _response_result(entry, "watch history", "请先登录。", count),
            "source": "http_api"}

@mcp.tool
async def list_watch_later() -> dict:
    """通过 HTTP 接口读取当前账号稍后再看列表。"""
    route = "/aweme/v1/web/watchlater/list/"
    entry = await _direct_api_get(route,
        {"offset": "0", "list_type": "0", "operate_type": "0"},
        "https://www.douyin.com/user/self?showTab=watch_later")
    return {"api": _response_result(entry, "watch later",
            "请先登录。", 100), "source": "http_api"}

@mcp.tool
async def list_following(count: int = 20, offset: int = 0) -> dict:
    """通过 HTTP 接口读取当前账号关注列表。"""
    if count < 1 or count > 100:
        raise ValueError("count 需在 1 到 100 之间")
    if offset < 0:
        raise ValueError("offset 不能小于 0")
    session = load_api_session()
    if not session.account_user_id or not session.account_sec_user_id:
        raise RuntimeError("登录校验未保存账号 ID，请重新调用 check_login_status。")
    route = "/aweme/v1/web/user/following/list/"
    entry = await _direct_api_get(route, {
        "user_id": session.account_user_id,
        "sec_user_id": session.account_sec_user_id,
        "offset": str(offset), "min_time": "0", "max_time": "0", "count": str(count),
        "source_type": "4", "gps_access": "0", "address_book_access": "0", "is_top": "1",
    }, "https://www.douyin.com/follow")
    return {"api": _response_result(entry, "following", "请先登录。", count),
            "source": "http_api"}

@mcp.tool
@_serialized
async def list_user_videos(sec_user_id: str, count: int = 20) -> dict:
    """通过浏览器读取指定用户的作品列表。"""
    if not sec_user_id or any(c in sec_user_id for c in "/?#"):
        raise ValueError("sec_user_id 格式无效")
    if count < 1 or count > 100:
        raise ValueError("count 需在 1 到 100 之间")
    url = "https://www.douyin.com/user/" + quote(sec_user_id, safe="") + "?showTab=post&showSubTab=video"
    page, entry = await _open_for_response(url, "/aweme/v1/web/aweme/post/",
                                          {"sec_user_id": sec_user_id})
    return {"page": await _page_text(page, min(30000, count * 1200)),
            "api": _response_result(entry, "user works", "用户主页可能不可见或作品列表尚未加载。", count),
            "source": "browser",
            "browser_reason": "ArgusSecurityPlugin requires x-secsdk-web-signature on /aweme/v1/web/aweme/post/"}

@mcp.tool
async def get_video_comments(aweme_id: str, count: int = 20) -> dict:
    """通过 HTTP 接口读取视频评论并自动读取游标分页。"""
    if not aweme_id.isdigit():
        raise ValueError("aweme_id 应为数字视频 ID")
    if count < 1 or count > 1000:
        raise ValueError("count 需在 1 到 1000 之间")
    referer = "https://www.douyin.com/note/" + aweme_id
    base_params = {"aweme_id": aweme_id, "pc_img_format": "webp", "cursor": "0", "count": "10",
                   "item_type": "0", "insert_ids": "", "whale_cut_token": "",
                   "cut_version": "1", "rcFT": ""}
    pages = await _collect_http_comment_pages("/aweme/v1/web/comment/list/", base_params,
                                               count, referer, 10)
    return {"api": _merge_comment_entries(pages, count), "source": "http_api"}

@mcp.tool
async def get_comment_replies(aweme_id: str, comment_id: str) -> dict:
    """通过 HTTP 接口读取指定评论的回复分页。"""
    if not aweme_id.isdigit() or not comment_id.isdigit():
        raise ValueError("aweme_id 和 comment_id 应为数字 ID")
    path = "/aweme/v1/web/comment/list/reply/"
    referer = "https://www.douyin.com/note/" + aweme_id
    base_params = {"item_id": aweme_id, "comment_id": comment_id, "cut_version": "1",
                   "cursor": "0", "count": "3", "item_type": "0"}
    ordered = await _collect_http_comment_pages(path, base_params, 1000, referer, 3)
    if not ordered:
        return _response_result(None, "comment replies", "回复接口暂未返回数据，请确认评论 ID 有效且登录状态有效。")
    result = _merge_comment_entries(ordered, 1000, route="comment replies")
    result["source"] = "http_api"
    return result

@mcp.tool
async def get_homepage(count: int = 10, refresh_index: int = 1) -> dict:
    """通过 HTTP 接口读取抖音精选/首页推荐视频流。"""
    if count < 1 or count > 20:
        raise ValueError("count 需在 1 到 20 之间")
    if refresh_index < 1:
        raise ValueError("refresh_index 需大于等于 1")
    session = load_api_session()
    common_map = dict(session.common_params)
    route = "/aweme/v2/web/module/feed/"
    lead = [(key, common_map[key]) for key in _LEAD_COMMON_KEYS if key in common_map]
    route_query = [
        ("module_id", CAPTURED_HOMEPAGE_FEED_MODULE_ID),
        ("count", str(count)),
        ("filterGids", ""),
        ("presented_ids", ""),
        ("refresh_index", str(refresh_index)),
        ("refer_id", ""),
        ("refer_type", "10"),
        ("pull_type", "2"),
        ("awemePcRecRawData", CAPTURED_HOMEPAGE_FEED_RAW_DATA),
        ("Seo-Flag", "0"),
        ("tag_id", ""),
        ("active_id", ""),
        ("is_active_tab", "false"),
        ("use_lite_type", "0"),
        ("xigua_user", "0"),
    ]
    tail = [(key, common_map[key]) for key in CAPTURED_HOMEPAGE_FEED_COMMON_ORDER if key in common_map]
    entry = await _direct_api_post_form(
        route, {}, CAPTURED_HOMEPAGE_FEED_REFERER,
        query_params=lead + route_query + tail,
        extra_headers={"accept": "application/json, text/plain, */*"},
    )
    return {"api": _response_result(entry, "homepage feed",
            "首页推荐接口未返回数据，请检查登录状态。", count),
            "source": "http_api", "url": CAPTURED_HOMEPAGE_FEED_REFERER}

@mcp.tool
@_serialized
async def read_current_page(max_chars: int = 12000) -> dict:
    """读取可见浏览器当前页面，不导航、不点击。"""
    page = await current_page()
    return await _page_text(page, max(1000, min(max_chars, 30000)))

@mcp.tool
def list_recent_api_calls(path_contains: str = "", limit: int = 50) -> dict:
    """列出当前可见浏览器最近捕获的抖音 JSON 接口请求，不返回签名参数或响应数据。"""
    entries = recent_responses()
    needle = path_contains.lower().strip()
    selected = [e for e in entries if needle in e["path"].lower()] if needle else entries
    selected = selected[-max(1, min(limit, 200)): ]
    return {"count": len(selected), "items": [
        {"timestamp": e["timestamp"], "method": e["method"], "path": e["path"],
         "query": e.get("query", {}),
         "status": e["status"], "top_level_keys": e["top_level_keys"],
         "truncated": e["truncated"]} for e in selected
    ]}

@mcp.tool
def get_latest_api_response(path_contains: str) -> dict:
    """读取最近一次匹配路径的 JSON 接口响应。path_contains 可用 /aweme/v1/web/comment/list/ 等路径片段。"""
    needle = path_contains.strip().lower()
    if not needle:
        raise ValueError("path_contains 不能为空")
    matches = [e for e in recent_responses() if needle in e["path"].lower()]
    if not matches:
        return {"found": False, "path_contains": path_contains,
                "hint": "先在可见浏览器中打开相应页面，再调用本工具。"}
    entry = matches[-1]
    if entry["truncated"]:
        return {"found": True, "path": entry["path"], "status": entry["status"],
                "truncated": True, "top_level_keys": entry["top_level_keys"]}
    return {"found": True, "path": entry["path"], "status": entry["status"],
            "data": _compact_data(entry["data"], 20)}

@mcp.tool
def get_session_health() -> dict:
    """检查本地 HTTP 会话文件状态与新鲜度，不返回任何 Cookie 或令牌明文。"""
    return session_health()

@mcp.tool
async def get_hot_search(limit: int = 50) -> dict:
    """通过 HTTP 接口读取抖音实时热搜榜单。"""
    if limit < 1 or limit > 51:
        raise ValueError("limit 需在 1 到 51 之间")
    route = "/aweme/v1/web/hot/search/list/"
    referer = "https://www.douyin.com/"
    entry = await _direct_api_get(route, {
        "detail_list": "1",
        "source": "6",
        "main_billboard_count": "5",
    }, referer)
    raw = entry.get("data") or {}
    board = raw.get("data") if isinstance(raw, dict) else None
    word_list = board.get("word_list") if isinstance(board, dict) else None
    items = []
    if isinstance(word_list, list):
        for item in word_list[:limit]:
            if isinstance(item, dict):
                items.append({
                    key: item[key] for key in ("position", "word", "hot_value", "label", "sentence_id", "view_count")
                    if key in item
                })
    return {
        "found": bool(items),
        "status": entry["status"],
        "status_code": raw.get("status_code") if isinstance(raw, dict) else None,
        "path": entry["path"],
        "source": "http_api",
        "items_returned": len(items),
        "items": items,
    }

@mcp.tool
async def get_im_conversation(peer_user_id: str = "", peer_unique_id: str = "") -> dict:
    """查抖音私信会话，发送前用来确认目标。peer_user_id 与 peer_unique_id 给一个即可。

    ``peer_user_id`` 是对方数字 user_id；``peer_unique_id`` 是抖音号，会先走网页端
    搜索换成 user_id。会话短 id 由 ``0:1:<对方>:<自己>`` 拼出，conversation_id 与会话
    token 再向 imapi 的 get_info_list 换取。
    """
    if peer_user_id and not peer_user_id.isdigit():
        raise ValueError("peer_user_id 应为数字 user_id")
    if not peer_user_id and not peer_unique_id:
        raise ValueError("需要 peer_user_id（数字），或 peer_unique_id（抖音号）")
    session = load_api_session()
    try:
        target = await resolve_conversation(session, peer_uid=peer_user_id,
                                           unique_id=peer_unique_id)
    except ImError as error:
        raise DouyinApiError(error.kind, str(error), hint=error.hint) from error
    return {"found": target.resolved, "source": "imapi",
            "conversation_short_id": target.short_id,
            "conversation_id": str(target.conversation_id),
            "peer_user_id": target.peer_uid or peer_user_id,
            "peer_unique_id": peer_unique_id,
            "has_conversation_token": bool(target.conversation_token),
            "hint": ("" if target.resolved else
                     "会话只解析出短 id，缺少 conversation_id/token，请确认对方 uid。")}

@mcp.tool
async def list_im_messages(peer_user_id: str = "", peer_unique_id: str = "",
                           conversation_id: int = 0,
                           conversation_token: str = "", limit: int = 20) -> dict:
    """读取抖音私信会话的最近消息，用来确认 send_im_message 是否真的落地。

    ``peer_user_id`` 是数字 user_id，``peer_unique_id`` 是抖音号。回执里没带回
    ``message_id`` 的发送（WebSocket 通道，或被服务端排入风控的 HTTP 发送）只有在
    这里出现才算真的存下来了。每条带 ``outgoing``：``true`` 是自己发的、
    ``false`` 是对方回的，所以确认落地要看 ``outgoing=true`` 的那条，别把对方的回复
    当成发送成功的证据。返回按时间正序，末尾是最新的。
    """
    if peer_user_id and not peer_user_id.isdigit():
        raise ValueError("peer_user_id 应为数字 user_id")
    if not peer_user_id and not peer_unique_id and not conversation_id:
        raise ValueError("需要 peer_user_id、peer_unique_id，或 conversation_id")
    if not 1 <= limit <= 50:
        raise ValueError("limit 需在 1 到 50 之间")
    session = load_api_session()
    try:
        messages = await list_messages(session, peer_uid=peer_user_id,
                                       unique_id=peer_unique_id,
                                       conversation_id=conversation_id,
                                       conversation_token=conversation_token, limit=limit)
    except ImError as error:
        raise DouyinApiError(error.kind, str(error), hint=error.hint) from error
    return {"found": bool(messages), "source": "imapi_http",
            "route": "/v1/message/get_by_conversation",
            "peer_user_id": peer_user_id, "peer_unique_id": peer_unique_id,
            "count": len(messages),
            "messages": [row.as_dict() for row in messages],
            "hint": "" if messages else "会话里没读到消息（可能都在游标之外）。"}

@mcp.tool
async def send_im_message(text: str, peer_user_id: str = "", peer_unique_id: str = "",
                          conversation_id: int = 0, conversation_token: str = "",
                          transport: Literal["http", "ws", "ui"] = "ui",
                          wait_seconds: float = 15.0) -> dict:
    """给指定抖音用户发一条文本私信（写操作）。

    ``transport`` 默认 ``ui``，也是目前唯一稳定落地的通道：驱动浏览器走
    「全局搜索按 ``sec_uid`` 认领那个人 → 守卫 → 个人页可见的「私信」→ 输入框回车」，
    落地由会话里的 own 气泡确认（``landed``）。不签 ``a_bogus``，代价是单条约 40–60 秒，
    且要知道那个人的抖音号（``peer_unique_id``，或缓存里能反查到 ``peer_user_id``
    的抖音号）；两者都给不出时自动退回 ``http``，实际用的通道读返回值里的 ``transport``。

    目标给一个就够：``peer_unique_id`` 是抖音号，``peer_user_id`` 是对方数字 user_id；
    ``conversation_id`` + ``conversation_token`` 只在 http/ws 分支有用。抖音号当成
    user_id 填进 ``peer_user_id`` 会解出一个服务端认的短 id，但消息不会落地。

    ``transport="http"``：POST imapi ``/v1/message/send``，query 带本地签的 ``a_bogus``，
    回执同步带回服务端消息 id。三个字段一起读：``ok`` 只是顶层回执写了 OK，
    ``delivered`` 才是真落地（= 带回消息 id）；``ok=true`` 且 ``delivered=false`` 时
    ``refused=true``，说明被风控拒收（``check.status_code`` 常见 ``8610``，2026-12-30
    实测约 30 发全中）—— 那时消息没存下来，换 ui 重发或用 ``list_im_messages`` 看
    ``outgoing=true`` 的那条确认。
    ``transport="ws"`` 走 frontier WebSocket，整条链路免签名，但回执只有受理状态
    （``state=3``、``check.status_code=8611``、无消息 id），``delivered`` 为 ``null``。

    ``wait_seconds`` 在 http 分支不只是超时：被拒收时会拿这条的
    ``client_message_id`` 去读回轮询这么久，结果进 ``confirmed_by_readback``；
    ui 分支不用它。
    """
    if not text or not text.strip():
        raise ValueError("text 不能为空")
    if len(text) > 2000:
        raise ValueError("text 最多 2000 字")
    if peer_user_id and not peer_user_id.isdigit():
        raise ValueError("peer_user_id 应为数字 user_id；抖音号请填 peer_unique_id")
    modes = tuple(IM_TRANSPORTS) + ("ui",)
    mode = (transport or "ui").strip().lower()
    if mode not in modes:
        raise ValueError("transport 只能是 %s" % " 或 ".join(modes))
    if not peer_user_id and not peer_unique_id and not conversation_id:
        raise ValueError("需要 peer_user_id、peer_unique_id，或 conversation_id + "
                         "conversation_token")
    unique_id = peer_unique_id or (handle_for_user(peer_user_id) if peer_user_id else "")
    note = ""
    if mode == "ui" and not unique_id:
        # Nothing names the person, so the browser has no way to find them.
        mode, note = "http", "ui 退回 http：没有抖音号，缓存里也反查不到"
    if not 1 <= wait_seconds <= 120:
        raise ValueError("wait_seconds 需在 1 到 120 之间")
    session = load_api_session()
    if mode == "ui":
        try:
            sent = await ui_send(text=text, unique_id=unique_id,
                                 peer_user_id=peer_user_id or None)
        except ImError as error:
            raise DouyinApiError(error.kind, str(error), hint=error.hint) from error
        row = sent.as_dict()
        row.update({"source": "browser_ui", "route": "www.douyin.com/search + /user",
                    "text_length": len(text), "transport": mode, "note": note})
        return row
    try:
        result = await send_message(session, text=text, peer_uid=peer_user_id,
                                    unique_id=peer_unique_id,
                                    conversation_id=conversation_id,
                                    conversation_token=conversation_token,
                                    transport=mode, wait_seconds=wait_seconds)
    except ImError as error:
        raise DouyinApiError(error.kind, str(error), hint=error.hint) from error
    row = result.as_dict()
    row.update({
        "source": "imapi_http" if mode == "http" else "frontier_ws",
        "route": "/v1/message/send" if mode == "http" else "wss://frontier-im.douyin.com/ws/v2",
        "text_length": len(text),
        "transport": mode,
        "note": note,
    })
    return row

@mcp.tool
async def send_im_batch(handles: list[str], text: str, gap: float = 6.0, rounds: int = 2,
                        settle: int = 7000) -> dict:
    """给一批抖音号发同一条文本私信（写操作，浏览器通道）。

    每个目标走与 ``send_im_message(transport="ui")`` 同一条链路，互不影响：一个卡住
    不会拖死整批。``rounds`` 是重试轮数，只重跑还没落地的；``gap`` 是两条之间的间隔
    秒数（搜索页连续跳会渲染不全，建议 ≥ 6）。返回每个目标的逐步证据与 ``landed``。

    抖音号先查本地缓存（``~/.douyin-mcp/im-users.json``），没缓存的现解一次。
    """
    if not text or not text.strip():
        raise ValueError("text 不能为空")
    if len(text) > 2000:
        raise ValueError("text 最多 2000 字")
    targets = [str(handle).strip() for handle in (handles or []) if str(handle).strip()]
    if not targets:
        raise ValueError("handles 不能为空")
    if len(targets) > 60:
        raise ValueError("handles 最多 60 个")
    if not 0 <= gap <= 60:
        raise ValueError("gap 需在 0 到 60 秒之间")
    if not 1 <= rounds <= 4:
        raise ValueError("rounds 需在 1 到 4 之间")

    rows: dict[str, dict] = {}
    session = load_api_session()
    for attempt in range(1, rounds + 1):
        pending = [handle for handle in targets
                   if not (rows.get(handle) or {}).get("landed")]
        if not pending:
            break
        for handle in pending:
            user = cached_user(handle)
            if user is None:
                try:
                    user = await resolve_user_by_unique_id(session, handle, attempts=3,
                                                          delay=2.0)
                except Exception:
                    user = None
            try:
                sent = await ui_send(text=text, unique_id=handle,
                                     peer_user_id=(user.user_id if user else ""),
                                     settle=settle)
                rows[handle] = dict(sent.as_dict(), attempts=attempt)
            except UiSendError as error:
                rows[handle] = {"handle": handle, "sec_uid": user.sec_uid if user else "",
                                "peer_user_id": user.user_id if user else "",
                                "sent": False, "landed": False, "attempts": attempt,
                                "note": "%s: %s" % (error.step, error.hint)[:80]}
            except Exception as error:
                rows[handle] = {"handle": handle, "sec_uid": user.sec_uid if user else "",
                                "peer_user_id": user.user_id if user else "",
                                "sent": False, "landed": False, "attempts": attempt,
                                "note": ("%s: %s" % (type(error).__name__,
                                                      str(error)[:60]))[:80]}
            if gap:
                await asyncio.sleep(gap)

    ordered = [rows[handle] for handle in targets if handle in rows]
    landed = [row for row in ordered if row.get("landed")]
    return {"count": len(ordered), "landed": len(landed), "rounds": attempt,
            "text_length": len(text), "transport": "ui", "source": "browser_ui",
            "results": ordered,
            "hint": ("" if len(landed) == len(targets) else
                     "%d/%d 未落地，未落地的已重试 %d 轮" % (
                         len(targets) - len(landed), len(targets), rounds))}

@mcp.tool
def clear_api_cache() -> dict:
    """清空 MCP 内存中的接口响应缓存，保留浏览器登录状态。"""
    return {"cleared": clear_responses()}

def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "streamable-http")
    if transport in {"streamable-http", "sse", "http"}:
        mcp.run(transport="streamable-http" if transport == "http" else transport,
                host=os.getenv("MCP_HOST", "0.0.0.0"),
                port=int(os.getenv("MCP_PORT", "8000")), show_banner=False)
    else:
        mcp.run(show_banner=False)

if __name__ == "__main__":
    main()
