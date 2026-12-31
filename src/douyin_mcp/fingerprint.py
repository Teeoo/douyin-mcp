"""Local equivalents of the fingerprint tokens the web API expects.

Three query values travel with every signed request: ``fp`` / ``verifyFp`` (both the
``s_v_web_id`` cookie) and ``msToken``. None of them need a browser.

``s_v_web_id``
    Generated in the page by the verify-center SDK
    (``"verify_" + Date.now().toString(36) + "_" + tail``). The tail is 36 characters
    drawn from ``0-9A-Za-z`` and shaped like a UUID v4: ``_`` at indexes 8, 13, 18 and
    23, ``"4"`` at index 14, and index 19 masked to ``(rand & 3) | 8``. The captured
    value ``verify_mxydtz8u_jXw7lU0o_hZI6_4mSr_BLD2_8eRBKxD35ruA`` matches that layout
    exactly -- ``mxydtz8u`` is ``1797924510894`` in base36, ``4mSr`` opens with the
    version nibble and ``BLD2`` with the variant.

``msToken``
    Issued by ``mssdk.bytedance.com`` and rotated on every ``/web/r/token`` or
    ``/web/common`` call; the fresh value arrives in the ``x-ms-token`` response header
    while the body stays a bare 44-byte ``{"maigc":…,"resultCode":…}``. The POST needs
    the mssdk ``strData`` payload, so one captured blob ships next to this module
    (``mssdk_payload.json``) and a live capture can override it. Replaying a captured
    payload mints a new token each time -- six replays, six distinct 184-character
    values -- so rotation works without the browser.

``webid`` and ``uifid`` are the remaining per-browser values; both are captured with
the session and are not derivable here.
"""
from __future__ import annotations

import base64
import json
import os
import random
import tempfile
from dataclasses import replace
from pathlib import Path
from time import time
from typing import Any
from urllib.parse import urlencode

from .browser import HOME

#: Digits then lower-case letters -- what ``Number.prototype.toString(36)`` emits.
BASE36_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
#: Digits, upper case, lower case -- the verify-center tail alphabet (length 62).
TAIL_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
#: The UUID-v4 shape baked into the tail: separators, version and variant nibble.
TAIL_SEPARATORS = (8, 13, 18, 23)
TAIL_VERSION_INDEX = 14
TAIL_VARIANT_INDEX = 19

S_V_WEB_ID_COOKIE = "s_v_web_id"
MSSDK_BASE = "https://mssdk.bytedance.com"
MSSDK_DEFAULT_ROUTE = "/web/r/token"
MSSDK_APP_ID = "6383"
MSSDK_ORIGIN = "https://www.douyin.com"
#: Character set used for ``strData``: the payload the mssdk ships with its report.
DEFAULT_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36")


class FingerprintError(RuntimeError):
    """Raised when a locally generated token or a minted ``msToken`` comes back unusable."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


def base36(value: int, alphabet: str = BASE36_ALPHABET) -> str:
    """Encode ``value`` the way ``Number.prototype.toString(36)`` does."""
    if value == 0:
        return alphabet[0]
    negative = value < 0
    digits = []
    current = abs(value)
    while current:
        digits.append(alphabet[current % len(alphabet)])
        current //= len(alphabet)
    return ("-" if negative else "") + "".join(reversed(digits))


def s_v_web_id(now_ms: int | None = None) -> str:
    """A fresh ``s_v_web_id``: ``verify_<base36 time>_<uuid-shaped tail>``."""
    stamp = base36(int(now_ms if now_ms is not None else time() * 1000))
    tail: list[str] = []
    for index in range(36):
        if index in TAIL_SEPARATORS:
            tail.append("_")
        elif index == TAIL_VERSION_INDEX:
            tail.append("4")
        else:
            drawn = int(random.random() * len(TAIL_ALPHABET))
            if index == TAIL_VARIANT_INDEX:
                drawn = (drawn & 3) | 8
            tail.append(TAIL_ALPHABET[drawn])
    return "verify_%s_%s" % (stamp, "".join(tail))


def payload_file() -> Path:
    """Where a captured mssdk payload is kept; overrides the bundled one."""
    configured = os.getenv("DOUYIN_MSSDK_PAYLOAD_FILE")
    return Path(configured).expanduser() if configured else HOME / "mssdk-payload.json"


def bundled_payload_file() -> Path:
    return Path(__file__).with_name("mssdk_payload.json")


def _read_payload(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    body = payload.get("body_b64")
    if not body:
        return None
    return payload


def load_mssdk_payload(*, route: str | None = None) -> tuple[str, bytes] | None:
    """The mssdk ``(route, body)`` pair, preferring a local capture over the bundle."""
    for path in (payload_file(), bundled_payload_file()):
        payload = _read_payload(path)
        if not payload:
            continue
        chosen = route or str(payload.get("route") or MSSDK_DEFAULT_ROUTE)
        try:
            body = base64.b64decode(str(payload["body_b64"]))
        except (ValueError, TypeError):
            continue
        if body:
            return chosen, body
    return None


def save_mssdk_payload(body: bytes, *, route: str = MSSDK_DEFAULT_ROUTE,
                       ms_token: str = "", path: Path | None = None) -> Path:
    """Store a captured mssdk payload so later runs can mint tokens from it."""
    target = path or payload_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "route": route, "captured_at": time(), "ms_appid": MSSDK_APP_ID,
               "ms_token": ms_token, "body_b64": base64.b64encode(body).decode("ascii")}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False,
                                         dir=target.parent, prefix="mssdk-") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            temporary = Path(handle.name)
        temporary.replace(target)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return target


def mint_url(route: str = MSSDK_DEFAULT_ROUTE, *, current: str = "",
             app_id: str = MSSDK_APP_ID) -> str:
    """The mssdk endpoint URL; ``msToken`` carries the token being rotated."""
    query = {"ms_appid": app_id}
    if current:
        query["msToken"] = current
    return "%s%s?%s" % (MSSDK_BASE, route, urlencode(query))


def mint_headers(user_agent: str = DEFAULT_USER_AGENT) -> dict[str, str]:
    return {"content-type": "text/plain;charset=UTF-8", "accept": "*/*",
            "origin": MSSDK_ORIGIN, "referer": "%s/" % MSSDK_ORIGIN,
            "user-agent": user_agent, "sec-fetch-site": "cross-site",
            "sec-fetch-mode": "cors"}


async def mint_ms_token(*, payload: bytes | None = None, route: str | None = None,
                        current: str = "", user_agent: str = DEFAULT_USER_AGENT,
                        client: Any = None) -> str:
    """Trade one mssdk call for a fresh ``msToken``.

    The response body is a bare acknowledgement; the token itself rides in the
    ``x-ms-token`` header. An empty or stale ``strData`` payload comes back as
    ``resultCode`` ``-2`` (nothing to decode) or ``-7`` (undecodable) with no header.
    """
    import httpx

    chosen = load_mssdk_payload(route=route)
    if chosen is None:
        raise FingerprintError("没有可用的 mssdk payload",
                               hint="调用 save_mssdk_payload 存一份捕获的 strData，"
                                    "或用 DOUYIN_MSSDK_PAYLOAD_FILE 指过去。")
    default_route, bundled_body = chosen
    body = payload if payload is not None else bundled_body
    own = client is None
    client = client or httpx.AsyncClient(timeout=20, follow_redirects=False)
    try:
        response = await client.post(mint_url(default_route, current=current),
                                     headers=mint_headers(user_agent), content=body)
    finally:
        if own:
            await client.aclose()
    token = (response.headers.get("x-ms-token") or "").strip()
    if len(token) < 100:
        code = ""
        try:
            code = json.loads(response.content).get("resultCode")
        except (ValueError, TypeError):
            code = None
        raise FingerprintError(
            "mssdk 没有给出新的 msToken（HTTP %s、%d 字节、resultCode=%s）"
            % (response.status_code, len(response.content), code),
            hint="payload 可能过期了：重新在页面上抓一条 mssdk.bytedance.com 的请求，"
                 "用 save_mssdk_payload 存下来。")
    return token


def replace_params(session: Any, values: dict[str, str]) -> Any:
    """Return a copy of ``session`` with ``values`` swapped into its common params.

    The ``s_v_web_id`` cookie is kept in step with the ``fp``/``verifyFp`` params, the
    way the page sends one value under three names.
    """
    params = tuple((key, str(values.get(key, value))) for key, value in session.common_params)
    cookies = tuple(
        dict(cookie, value=str(values[cookie["name"]]))
        if str(cookie.get("name")) in values else cookie
        for cookie in session.cookies)
    return replace(session, common_params=params, cookies=cookies)


async def refresh_session(session: Any, *, mint_ms: bool = True, fresh_fp: bool = True,
                          payload: bytes | None = None, route: str | None = None,
                          client: Any = None) -> Any:
    """Regenerate ``s_v_web_id`` and rotate ``msToken`` on a copy of ``session``.

    ``fp`` follows ``s_v_web_id`` because the page sends the same cookie value under
    both names. Pass ``client`` to reuse an HTTP client across several refreshes.
    """
    values: dict[str, str] = {}
    params = dict(session.common_params)
    if fresh_fp:
        fresh = s_v_web_id()
        values["s_v_web_id"] = fresh
        values["verifyFp"] = fresh
        values["fp"] = fresh
    if mint_ms:
        current = str(params.get("msToken") or "")
        values["msToken"] = await mint_ms_token(payload=payload, route=route,
                                                current=current,
                                                user_agent=session.user_agent
                                                or DEFAULT_USER_AGENT,
                                                client=client)
    return replace_params(session, values) if values else session


def status() -> dict[str, Any]:
    """Where the mssdk payload came from, for diagnostics."""
    chosen = load_mssdk_payload()
    route, body = chosen if chosen else ("", b"")
    origin = "file" if payload_file().exists() else ("bundled" if chosen else "none")
    return {"payload_file": str(payload_file()), "payload_present": payload_file().exists(),
            "bundled_present": bundled_payload_file().exists(), "source": origin,
            "route": route, "payload_bytes": len(body),
            "s_v_web_id_sample": s_v_web_id(int(1797924510894))}