"""抖音 IM 消息：im_proto 编解码、会话解析，以及 HTTP / WebSocket 两条发送通道。

两条通道共用同一个 ``im_proto.Request`` protobuf 正文（Reqable 抓包实测），差别只在
运输层和回执：

``http``（默认）
    ``POST https://imapi.douyin.com/v1/message/send``，``content-type:
    application/x-protobuf``，query 上带 ``verifyFp``/``fp``/``msToken``/``a_bogus``
    （前三个取自登录会话的公共参数，``a_bogus`` 本地签）。回执**同步**带回服务端分配
    的消息 id（``f6.f100.f1``），浏览器那套 ``bd-ticket-guard-*``、
    ``x-tt-session-dtrait`` 头都不是必需的。

``ws``
    ``wss://frontier-im.douyin.com/ws/v2``，``Sec-WebSocket-Protocol: pbbp2``，cookie
    认证，``access_key = md5(fpid + appKey + device_id + salt)``。整条链路不用签名，
    但实测回执只有失败状态（``f3=3``/``f5=2`` + ``status_code: 8611``，没有消息 id；
    ``state=3`` 就是失败，站内 SDK 的 ``onSendFailed`` 也挂在它上面），
    同一条消息走 HTTP 则拿到了消息 id 并真的落进会话。所以 ws 适合"发出去就行"，
    需要确认时用 http。

字段号、取值和字段顺序都来自 ``imapi.douyin.com/v1/message/send`` 的抓包
（1419 B 请求 / 129 B 回执）：见 ``tests/test_im.py`` 里逐字节复现的那条用例。
"""
from __future__ import annotations

import asyncio
import os
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Any, Mapping, Sequence
from urllib.parse import urlencode

import httpx

from .douyin_sign.sign import get_a_bogus, signer_status
from .api_session import ApiSession
from .browser import HOME

__all__ = [
    "AID", "BUILD_NUMBER", "CMD_GET_BY_CONVERSATION", "CMD_GET_CONVERSATION_INFO",
    "CMD_GET_MESSAGE_BY_INIT", "CMD_SEND_MESSAGE",
    "FRONTIER_APP_KEY", "FRONTIER_FPID", "FRONTIER_METHOD", "FRONTIER_SALT",
    "FRONTIER_SERVICE", "FRONTIER_SUBPROTOCOL", "FRONTIER_URL", "IM_API_BASE",
    "IM_PAGE", "SDK_VERSION", "TRANSPORTS", "Frame", "ImConversation",
    "ImError", "ImSendResult", "ImTarget", "build_conversation_info_body",
    "build_envelope", "build_send_body", "conversation_short_id",
    "encode_frame", "field_bytes", "field_str", "field_varint", "first_of",
    "frontier_access_key", "http_query", "meta_from_session", "next_sequence_id",
    "ImMessage", "ImUser", "ROUTE_SEARCH_USER", "ROUTE_SEARCH_STREAM", "WEB_BASE",
    "ROUTE_SEARCH_SUG", "ROUTE_IM_USER_INFO", "matches_handle", "sug_users",
    "sug_sec_uids", "im_user_info_users",
    "build_message_query_body", "cached_user", "miss_age_ms", "miss_user",
    "remember_user", "stream_frames", "stream_users", "users_file", "find_unique_id",
    "list_messages", "parse",
    "parse_conversations", "parse_frame", "parse_messages", "parse_send_receipt",
    "resolve_conversation", "resolve_user_by_unique_id", "send_message", "send_via_ws",
    "tag", "text_content_json", "values_of", "varint", "web_query",
]

# ----------------------------------------------------------------- protobuf out
WIRE_VARINT = 0
WIRE_BYTES = 2


def varint(value: int) -> bytes:
    """Encode a non-negative integer as an LEB128 varint."""
    if value < 0:
        raise ValueError("varint needs a non-negative value, got %r" % (value,))
    out = bytearray()
    while True:
        piece = value & 0x7F
        value >>= 7
        if value:
            out.append(piece | 0x80)
        else:
            out.append(piece)
            return bytes(out)


def tag(number: int, wire: int = WIRE_BYTES) -> bytes:
    """Field key: ``(number << 3) | wire``."""
    return varint((number << 3) | wire)


def field_varint(number: int, value: int) -> bytes:
    return tag(number, WIRE_VARINT) + varint(value)


def field_bytes(number: int, value: bytes) -> bytes:
    return tag(number, WIRE_BYTES) + varint(len(value)) + value


def field_str(number: int, value: str) -> bytes:
    return field_bytes(number, value.encode("utf-8"))


def parse(data: bytes) -> list[tuple[int, int, Any]]:
    """Split a protobuf message into ``(field, wire, value)`` triples.

    ``value`` is an ``int`` for varints, ``bytes`` for length-delimited/fixed
    fields and ``None`` for the group wire types Douyin's IM barely uses.
    """
    out: list[tuple[int, int, Any]] = []
    index = 0
    size = len(data)

    def read_varint() -> int:
        nonlocal index
        value = 0
        shift = 0
        while True:
            if index >= size:
                raise ValueError("truncated varint at byte %d" % index)
            piece = data[index]
            index += 1
            value |= (piece & 0x7F) << shift
            if not piece & 0x80:
                return value
            shift += 7

    while index < size:
        key = read_varint()
        number, wire = key >> 3, key & 7
        if wire == WIRE_VARINT:
            out.append((number, wire, read_varint()))
        elif wire == WIRE_BYTES:
            length = read_varint()
            out.append((number, wire, data[index:index + length]))
            index += length
        elif wire == 1:
            out.append((number, wire, data[index:index + 8]))
            index += 8
        elif wire == 5:
            out.append((number, wire, data[index:index + 4]))
            index += 4
        else:
            out.append((number, wire, None))
    return out


def values_of(fields: Sequence[tuple[int, int, Any]], number: int) -> list[Any]:
    return [value for field_number, _wire, value in fields if field_number == number]


def first_of(fields: Sequence[tuple[int, int, Any]], number: int, default: Any = None) -> Any:
    for field_number, _wire, value in fields:
        if field_number == number:
            return value
    return default


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, int):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


# -------------------------------------------------------------------- frontier
FRONTIER_URL = "wss://frontier-im.douyin.com/ws/v2"
FRONTIER_APP_KEY = "e1bd35ec9db7b8d846de66ed140b1ad9"
FRONTIER_SALT = "f8a69f1719916z"
FRONTIER_FPID = "9"
FRONTIER_SERVICE = 5            # IM service
FRONTIER_METHOD = 1             # payload is an im_proto.Request
FRONTIER_SUBPROTOCOL = "pbbp2"
FRONTIER_HEARTBEAT = "hi"       # text frame, sent by the web client every ~15 s
FRONTIER_HEARTBEAT_SECONDS = 15.0

IM_API_BASE = "https://imapi.douyin.com"
IM_PAGE = "https://www.douyin.com/jingxuan"
WEB_BASE = "https://www.douyin.com"
ROUTE_SEARCH_USER = "/aweme/v1/web/general/search/single/"
# The page's own search box asks this one instead; it streams the whole result
# set (hundreds of kB) as ``<hex length>\n\n{json}`` frames and names the 抖音号
# in ``user_list[].user_info.short_id``.
ROUTE_SEARCH_STREAM = "/aweme/v1/web/general/search/stream/"
# The typeahead, though, is a fourth route -- and the only one that is not tied
# to the general-search quota. Captured 2026-12-30 14:57: as the handle is typed,
# the page fires ``search/sug`` (no ``a_bogus``, 3–20 kB) and *then* hydrates the
# result through ``im/user/info`` with the ``sec_user_ids`` it hands back. The sug
# node already carries ``rich_sug_user_id``, so the hop is rarely needed.
ROUTE_SEARCH_SUG = "/aweme/v1/web/search/sug/"
ROUTE_IM_USER_INFO = "/aweme/v1/web/im/user/info/"
AID = "6383"
SDK_VERSION = "0.1.8"
BUILD_NUMBER = "0d50935:feat/pc-im-group"

CMD_SEND_MESSAGE = 100
CMD_GET_BY_CONVERSATION = 301
CMD_GET_CONVERSATION_INFO = 610
CMD_GET_MESSAGE_BY_INIT = 2043

#: Accepted ``transport`` values for :func:`send_message`.
TRANSPORTS = ("http", "ws")


@dataclass
class Frame:
    """``im_proto.Frame`` -- the WebSocket envelope around an ``im_proto.Request``."""

    seqid: int = 0
    logid: int = 0
    service: int = FRONTIER_SERVICE
    method: int = FRONTIER_METHOD
    headers: list[tuple[str, str]] = field(default_factory=list)
    payload_encoding: str = ""
    payload_type: str = "pb"
    payload: bytes = b""


def encode_frame(*, seqid: int, service: int = FRONTIER_SERVICE,
                 method: int = FRONTIER_METHOD, payload: bytes,
                 payload_type: str = "pb",
                 headers: Sequence[tuple[str, str]] = (),
                 logid: int | None = None) -> bytes:
    """Serialise a frame. ``logid`` defaults to the current millisecond clock."""
    stamp = int(time() * 1000) if logid is None else logid
    out = (field_varint(1, seqid) + field_varint(2, stamp)
           + field_varint(3, service) + field_varint(4, method))
    for key, value in headers:
        out += field_bytes(5, field_str(1, key) + field_str(2, value))
    out += field_str(6, "")          # payload_encoding
    out += field_str(7, payload_type)
    out += field_bytes(8, payload)
    return out


def parse_frame(data: bytes) -> Frame:
    row = Frame()
    for number, wire, value in parse(data):
        if wire != WIRE_BYTES and number in (1, 2, 3, 4):
            setattr(row, {1: "seqid", 2: "logid", 3: "service", 4: "method"}[number], value)
        elif number == 5:
            key = _text(first_of(parse(value), 1))
            row.headers.append((key, _text(first_of(parse(value), 2))))
        elif number == 6:
            row.payload_encoding = _text(value)
        elif number == 7:
            row.payload_type = _text(value)
        elif number == 8:
            row.payload = value or b""
    return row


def frontier_access_key(app_key: str, device_id: str, *, fpid: str = FRONTIER_FPID,
                        salt: str = FRONTIER_SALT) -> str:
    """``md5(fpid + appKey + deviceId + salt)`` -- verified against two captures."""
    return hashlib.md5(("%s%s%s%s" % (fpid, app_key, device_id, salt)).encode()).hexdigest()


# ------------------------------------------------------------------ conversations
@dataclass
class ImTarget:
    """Who a message goes to: the conversation short id plus its server-side id."""

    short_id: str
    self_uid: str
    peer_uid: str = ""
    conversation_id: int = 0
    conversation_token: str = ""

    @property
    def resolved(self) -> bool:
        return bool(self.conversation_id and self.conversation_token)


@dataclass
class ImConversation:
    short_id: str
    conversation_id: int
    token: str
    peer_uid: str = ""
    peer_sec_uid: str = ""
    participants: list[dict[str, str]] = field(default_factory=list)


def conversation_short_id(peer_uid: str, self_uid: str, *, kind: str = "0",
                          channel: str = "1") -> str:
    """The 1:1 conversation key the web client uses: ``0:1:<peer>:<self>``.

    Both halves are numeric ``user_id``s. A 抖音号 (handle) dropped in here
    still produces a key the server accepts -- it answers, even materialises a
    throwaway conversation carrying the "one message until they reply" tip --
    but messages sent to it never land. Resolve the handle first.
    """
    return "%s:%s:%s:%s" % (kind, channel, peer_uid, self_uid)


@dataclass
class ImUser:
    """An account, as the web search reports it."""

    user_id: str
    sec_uid: str = ""
    unique_id: str = ""
    nickname: str = ""


def _walk_nodes(node: Any, hits: list) -> None:
    """Collect every object carrying a user id, wherever the payload nests it."""
    if isinstance(node, dict):
        if node.get("user_id") or node.get("uid") or node.get("sec_uid"):
            hits.append(node)
        for value in node.values():
            _walk_nodes(value, hits)
    elif isinstance(node, list):
        for item in node:
            _walk_nodes(item, hits)


def matches_handle(node: Mapping[str, Any], unique_id: str) -> bool:
    """Does this node's 抖音号 match, whichever field carries it?

    Both fields are needed: ``341453184`` comes back with ``short_id=341453184``
    and an **empty** ``unique_id``, while ``TT0629`` comes back with
    ``short_id=190955866`` and ``unique_id=TT0629``. Matching on either field
    alone misses half the accounts, which is why ``find_unique_id`` used to lose
    handles the site's own search box had no trouble with.
    """
    wanted = str(unique_id)
    for key in ("short_id", "unique_id", "id_str"):
        if str(node.get(key) or "") == wanted:
            return True
    return False


def sug_users(payload: Any, unique_id: str) -> list[ImUser]:
    """Users the ``search/sug`` typeahead resolved for this 抖音号.

    Shape: ``sug_list[].extra_info`` carries ``rich_sug_user_id``,
    ``rich_sug_sec_uid``, ``rich_sug_short_id`` and ``rich_sug_nickname``.
    ``rich_sug_short_id`` echoes the handle as searched (``TT0629`` stays
    ``TT0629``; the legacy number only shows up later, in ``im/user/info``), and
    ``content`` is the same query lower-cased. Matching either, case-insensitive,
    keeps it exact rather than trusting position.
    """
    wanted = str(unique_id).lower()
    out: list[ImUser] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            extra = node.get("extra_info")
            if isinstance(extra, dict) and extra.get("rich_sug_user_id"):
                echoed = str(extra.get("rich_sug_short_id") or "")
                content = str(node.get("content") or "")
                if wanted and wanted in (echoed.lower(), content.lower()):
                    out.append(ImUser(
                        user_id=str(extra["rich_sug_user_id"]),
                        sec_uid=str(extra.get("rich_sug_sec_uid") or ""),
                        unique_id=echoed or str(unique_id),
                        nickname=str(extra.get("rich_sug_nickname") or "")))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return out


def sug_sec_uids(payload: Any, unique_id: str) -> list[str]:
    """The sec_uids a sug response offers, for the ``im/user/info`` hop."""
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            extra = node.get("extra_info")
            if isinstance(extra, dict) and extra.get("rich_sug_sec_uid"):
                if (matches_handle({"short_id": extra.get("rich_sug_short_id")}, unique_id)
                        or str(unique_id).lower() == str(node.get("content") or "").lower()):
                    out.append(str(extra["rich_sug_sec_uid"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return out


def find_unique_id(payload: Any, unique_id: str) -> ImUser | None:
    """Pick the searched account whose 抖音号 matches exactly."""
    hits: list = []
    _walk_nodes(payload, hits)
    for node in hits:
        if not matches_handle(node, unique_id):
            continue
        user_id = str(node.get("user_id") or node.get("uid") or "")
        if user_id:
            return ImUser(user_id=user_id,
                          sec_uid=str(node.get("sec_uid") or ""),
                          unique_id=str(node.get("unique_id")
                                        or node.get("short_id") or ""),
                          nickname=str(node.get("nickname") or ""))
    return None


def web_query(session: ApiSession, route_params: Mapping[str, str]) -> str:
    """A signed ``www.douyin.com`` query string (session common params + route)."""
    params: dict[str, str] = {str(key): str(value)
                              for key, value in dict(session.common_params).items()}
    params.update({str(key): str(value) for key, value in route_params.items()})
    signature = get_a_bogus(urlencode(params), user_agent=session.user_agent)
    if not signature:
        raise ImError("sign", "本地 a_bogus 没有产出签名",
                      hint="看 signer_status()，或把 DOUYIN_SIGN_BACKEND 设成 port。")
    params["a_bogus"] = signature
    return urlencode(params)


IDENTITY_TOKEN_FILE = "identity-token.json"
IDENTITY_TOKEN_TTL_MS = 20 * 60 * 1000          # the site caches its token for 1200 s
IDENTITY_TOKEN_ROUTE = "/passport/safe/get_identity_security_token/"
PASSPORT_JSSDK_VERSION = "4.2.3"
ID_TOKEN_VERSION = "1.2.10"


@dataclass(frozen=True)
class ImIdentity:
    """One identity-security token, with the device id the site sends beside it."""

    token: str
    device_id: str
    fetched_ms: int


def identity_file() -> Path:
    """Where the last identity token is kept between runs."""
    return HOME / IDENTITY_TOKEN_FILE


def cached_identity(*, max_age_ms: int = IDENTITY_TOKEN_TTL_MS) -> ImIdentity | None:
    """The last token, if it is still young enough to reuse."""
    try:
        raw = json.loads(identity_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = raw if isinstance(raw, dict) else {}
    fetched = int(entry.get("fetched_ms") or 0)
    if not entry.get("token") or int(time() * 1000) - fetched >= max_age_ms:
        return None
    return ImIdentity(token=str(entry["token"]), device_id=str(entry.get("device_id") or ""),
                      fetched_ms=fetched)


def remember_identity(token: str, device_id: str = "") -> ImIdentity:
    """Store a token so the next send reuses it instead of asking passport again."""
    identity = ImIdentity(token=str(token), device_id=str(device_id),
                          fetched_ms=int(time() * 1000))
    path = identity_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"token": identity.token,
                                    "device_id": identity.device_id,
                                    "fetched_ms": identity.fetched_ms},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    return identity


def identity_query(session: ApiSession, *, scene: str = "web_im",
                   trace: str = "") -> tuple[str, str]:
    """The signed query for passport's token endpoint, in the capture's order.

    The shape is what unlocks it. Signed with the plain session query the endpoint
    answers ``error_code=4031`` ("网站存在安全风险"); unsigned it answers ``22``
    ("非法应用"). The capture carries ``id_token_version`` and the
    ``passport_jssdk_*`` params, and those are what the risk engine wants -- the
    ``bd-ticket-guard-*`` and passport headers turned out to be optional.

    Returns ``(query, biz_trace_id)``; the caller echoes the trace in
    ``x-tt-passport-trace-id`` the way the site does.
    """
    common = dict(session.common_params)
    params: list[tuple[str, str]] = [
        ("passport_jssdk_version", PASSPORT_JSSDK_VERSION),
        ("passport_jssdk_type", "lite"),
        ("is_from_ttaccountsdk", "1"),
        ("aid", str(common.get("aid") or AID)),
        ("language", "zh"),
        ("scene", scene),
        ("auto_retry_req", "0"),
        ("skip_verify", "false"),
        ("identity_token_force_get_tag", "0"),
        ("biz_trace_id", trace or uuid.uuid4().hex[:8]),
        ("id_token_version", ID_TOKEN_VERSION),
        ("msToken", str(common.get("msToken") or "")),
    ]
    trace = params[9][1]
    unsigned = urlencode(params)
    signature = get_a_bogus(unsigned, user_agent=session.user_agent)
    if not signature:
        raise ImError("sign", "本地 a_bogus 没有为 identity token 产出签名",
                      hint="看 signer_status()，或把 DOUYIN_SIGN_BACKEND 设成 port。")
    return urlencode(params + [("a_bogus", signature)]), trace


async def fetch_identity(session: ApiSession, *, scene: str = "web_im",
                         client: httpx.AsyncClient | None = None) -> ImIdentity:
    """Ask passport for a fresh token, and cache it."""
    query, trace = identity_query(session, scene=scene)
    headers = _http_headers(session, content_type="application/json")
    headers["accept"] = "application/json, text/javascript"
    headers["referer"] = IM_PAGE
    headers["priority"] = "u=1, i"
    headers["x-tt-passport-trace-id"] = trace
    csrf = next((str(cookie["value"]) for cookie in session.cookies
                 if cookie.get("name") == "passport_csrf_token"), "")
    if csrf:
        headers["x-tt-passport-csrf-token"] = csrf
    owned = client is None
    client = client or httpx.AsyncClient(cookies=_session_cookies(session), timeout=20,
                                        follow_redirects=False)
    try:
        got = await client.get(WEB_BASE + IDENTITY_TOKEN_ROUTE + "?" + query,
                               headers=headers)
    finally:
        if owned:
            await client.aclose()
    try:
        body = got.json()
    except ValueError:
        raise ImError("identity_body", "identity token 接口没返回 JSON",
                      hint="HTTP %s，%d B。" % (got.status_code, len(got.content)))
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    token = str(data.get("identity_security_token") or "")
    if not token:
        raise ImError("identity_denied",
                      "passport 没给 identity token（error_code=%s %s）"
                      % (data.get("error_code"), data.get("description") or ""),
                      hint="4031 是风控拦；重登刷新会话，或用 identity_token_force_get_tag。")
    return remember_identity(token, str(data.get("device_id") or ""))


async def identity_security_token(session: ApiSession, *, scene: str = "web_im",
                                  force: bool = False,
                                  client: httpx.AsyncClient | None = None) -> ImIdentity:
    """A token to send with: the cached one, or a fresh fetch."""
    if not force:
        cached = cached_identity()
        if cached is not None:
            return cached
    return await fetch_identity(session, scene=scene, client=client)


async def identity_for_send(session: ApiSession,
                            client: httpx.AsyncClient | None = None) -> tuple[ImIdentity | None, str]:
    """The token for a send, plus a short note on where it came from.

    The field is optional -- sends without it still answer ``OK`` -- so a refused
    fetch is reported in the receipt rather than raised.
    """
    fresh = cached_identity() is None
    try:
        identity = await identity_security_token(session, client=client)
    except ImError as exc:
        return None, "error:%s" % exc.kind
    return identity, "fresh" if fresh else "cached"


def send_meta(session: ApiSession, *, identity: ImIdentity | None = None) -> dict[str, str]:
    """The ``f15`` map for a send. The capture puts the identity trio first."""
    meta = meta_from_session(session)
    if identity is None or not identity.token:
        return meta
    head = {"identity_security_token":
            json.dumps({"token": identity.token}, separators=(",", ":"), ensure_ascii=True),
            "identity_security_device_id":
            identity.device_id or meta.get("identity_security_device_id", ""),
            "identity_security_aid": ""}
    return {**head, **{key: value for key, value in meta.items() if key not in head}}


IM_USERS_FILE = "im-users.json"


def users_file() -> Path:
    """Where resolved 抖音号 mappings are kept between runs."""
    return HOME / IM_USERS_FILE


def cached_user(unique_id: str, *, max_age_ms: int = 30 * 24 * 3600 * 1000) -> ImUser | None:
    """A previously resolved 抖音号, if it is still young enough to trust."""
    path = users_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = (raw.get(str(unique_id)) or {}) if isinstance(raw, dict) else {}
    age = int(time() * 1000) - int(entry.get("resolved_ms") or 0)
    if not entry.get("user_id") or age >= max_age_ms:
        # ``>=`` so that ``max_age_ms=0`` means "already stale", and a fresh write
        # on the same millisecond does not read as younger than the limit.
        return None
    return ImUser(user_id=str(entry["user_id"]), sec_uid=str(entry.get("sec_uid") or ""),
                  unique_id=str(entry.get("unique_id") or unique_id),
                  nickname=str(entry.get("nickname") or ""))


def handle_for_user(user_id: str) -> str:
    """The 抖音号 a cached mapping says belongs to ``user_id``, if any.

    The reverse of ``cached_user``, and deliberately age-blind: a handle that
    mapped to this user id last month still names the same person, and the browser
    route needs the handle to run its search at all.
    """
    path = users_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    want = str(user_id or "")
    if not want:
        return ""
    for handle, entry in (raw.items() if isinstance(raw, dict) else []):
        if str((entry or {}).get("user_id") or "") == want:
            return str(handle)
    return ""


def remember_user(unique_id: str, user: ImUser) -> None:
    """Record the mapping so the next run does not need the search at all."""
    path = users_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        known = {}
    known[str(unique_id)] = {"user_id": user.user_id, "sec_uid": user.sec_uid,
                            "unique_id": user.unique_id, "nickname": user.nickname,
                            "resolved_ms": int(time() * 1000)}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def miss_user(unique_id: str, reason: str, *, ttl_ms: int = 20 * 60 * 1000) -> None:
    """Remember that a 抖音号 came back empty, so the next run waits it out.

    Both search endpoints answer ``status_code=0`` with no user node while the
    rolling quota is spent, and a handle that resolves now comes back empty a
    minute later -- so an empty answer is not proof the account is missing.
    Recording the miss lets the caller back off per handle instead of burning the
    full backoff on every run.
    """
    path = users_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        known = {}
    known[str(unique_id)] = {"miss_ms": int(time() * 1000), "miss_reason": reason,
                             "miss_ttl_ms": ttl_ms}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def miss_age_ms(unique_id: str) -> int:
    """How long ago this 抖音号 last came back empty (``-1`` when never)."""
    path = users_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return -1
    entry = (raw.get(str(unique_id)) or {}) if isinstance(raw, dict) else {}
    missed = int(entry.get("miss_ms") or 0)
    if not missed:
        return -1
    return int(time() * 1000) - missed


def stream_frames(raw: str):
    """Decode the search ``stream/`` body: ``<hex length>\\n\\n{json}``, repeated."""
    decoder = json.JSONDecoder()
    index, size = 0, len(raw)
    while index < size:
        start = raw.find("{", index)
        if start < 0:
            return
        try:
            value, end = decoder.raw_decode(raw, start)
        except ValueError:
            return
        yield value
        index = end


def stream_users(payload: Any, unique_id: str) -> list[ImUser]:
    """Every ``user_list`` entry whose 抖音号 is the one asked for.

    The stream frames carry ``user_info.short_id`` (the 抖音号) next to ``uid``,
    which is what ``single/`` reports as ``unique_id``.
    """
    out: list[ImUser] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            info = node.get("user_info")
            if isinstance(info, dict) and matches_handle(info, unique_id):
                uid = str(info.get("uid") or info.get("user_id") or "")
                if uid:
                    out.append(ImUser(
                        user_id=uid,
                        sec_uid=str(info.get("sec_uid") or ""),
                        unique_id=str(info.get("unique_id")
                                      or info.get("short_id") or unique_id),
                        nickname=str(info.get("nickname") or "")))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return out


async def im_user_info_users(session: ApiSession, sec_uids: Sequence[str], *,
                             client: httpx.AsyncClient | None = None) -> list[ImUser]:
    """``sec_uid`` -> full user records, through the IM route the page hydrates with.

    ``POST /aweme/v1/web/im/user/info/`` with a form body of
    ``sec_user_ids=<json list>``; it answers ``status_code=0`` and ``data[]`` of
    user nodes. Captured 2026-12-30 14:57, right after the page's typeahead.
    """
    tokens = [str(token) for token in sec_uids if token]
    if not tokens:
        return []
    own = client is None
    client = client or httpx.AsyncClient(cookies=_session_cookies(session), timeout=25,
                                         follow_redirects=False)
    try:
        response = await client.post(
            "%s%s?version_code=170400" % (WEB_BASE, ROUTE_IM_USER_INFO),
            data={"sec_user_ids": json.dumps(tokens[:10])},
            headers={"accept": "application/json, text/plain, */*",
                     "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
                     "referer": WEB_BASE + "/", "x-secsdk-csrf-token": "DOWNGRADE",
                     "user-agent": session.user_agent})
        if response.status_code != 200:
            return []
        rows: list[ImUser] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                uid = str(node.get("uid") or node.get("user_id") or "")
                sec = str(node.get("sec_uid") or "")
                if uid and sec:
                    rows.append(ImUser(
                        user_id=uid, sec_uid=sec,
                        unique_id=str(node.get("unique_id")
                                      or node.get("short_id") or ""),
                        nickname=str(node.get("nickname") or "")))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        try:
            walk(response.json())
        except ValueError:
            return []
        return rows
    finally:
        if own:
            await client.aclose()


async def resolve_user_by_unique_id(session: ApiSession, unique_id: str, *,
                                   attempts: int = 6, delay: float = 3.0,
                                   routes: Sequence[str] = (),
                                   client: httpx.AsyncClient | None = None) -> ImUser:
    """抖音号 -> ``user_id``, through the search endpoints the web client uses.

    ``search_channel=aweme_general`` is the channel that reports ``unique_id``
    back, so the match is verified rather than trusted by position. The site's
    own 「用户」 tab asks ``search/item`` with ``aweme_user_web`` instead; it
    returns the same accounts, so the channel is not what decides a hit.

    What decides it is the throttle: asked in a burst, the search starts coming
    back with nothing in it -- ``status_code=0`` and no user node -- and a handle
    that resolves now returns ``[]`` a minute later. Measured on 2026-12-30, eight
    handles at 0.5 s apart resolved three, then ``88880921821``, known to exist,
    also came back empty; the same eight at 6 s apart resolved six. So the
    attempts back off, a hit is cached in ``im-users.json``, and a cached hit
    skips the network entirely.

    Two endpoints are tried, because they do not fail the same way. ``single/``
    is small (737 B when empty) and reports the 抖音号 as ``unique_id``. The
    page's own search box asks ``stream/``, which carries the whole result set
    and names the 抖音号 as ``user_info.short_id``; on 2026-12-30 14:13 it
    answered ``341453184`` with ``uid=71560664602`` in a 779 kB body while
    ``single/`` gave the same handle ``status_code=0`` and nothing. Both are
    quota-limited, so a miss on one is worth a look at the other, and a miss on
    both is recorded (:func:`miss_user`) so the next run waits it out instead of
    spending the backoff again.

    But the typeahead is a *fourth* route, and the one that does not fail: while
    the handle is typed, the page fires ``search/sug`` (no ``a_bogus``, 3–20 kB)
    and its ``sug_list[].extra_info`` already carries ``rich_sug_user_id``,
    ``rich_sug_sec_uid`` and ``rich_sug_nickname``. Measured 2026-12-30 14:59,
    ``search/sug`` answered all five test handles -- including ``621399436`` and
    ``36503413386``, which both general-search endpoints had been returning empty
    for over an hour -- while the two search routes sat throttled. So it runs
    first, and the general search is the fallback rather than the other way round.
    """
    known = cached_user(unique_id)
    if known:
        return known
    missed = miss_age_ms(unique_id)
    ttl = 20 * 60 * 1000
    path = users_file()
    try:
        entry = (json.loads(path.read_text(encoding="utf-8")).get(str(unique_id)) or {})
        ttl = int(entry.get("miss_ttl_ms") or ttl)
    except (OSError, ValueError):
        pass
    if 0 <= missed < ttl:
        raise ImError("user_not_found",
                      "抖音号 %s 上次也是空结果（%d 秒前），窗口还没过" % (unique_id, missed // 1000),
                      hint="搜索接口会限流；再等 %d 秒，或直接用对方的数字 user_id。"
                           % ((ttl - missed) // 1000 + 1))
    channels = tuple(routes) or (ROUTE_SEARCH_SUG, ROUTE_SEARCH_STREAM,
                                 ROUTE_SEARCH_USER)
    own = client is None
    client = client or httpx.AsyncClient(cookies=_session_cookies(session), timeout=25,
                                        follow_redirects=False)
    reason = ""
    try:
        for attempt in range(max(1, attempts)):
            for route in channels:
                params = {"keyword": unique_id, "search_channel": "aweme_general",
                          "search_source": "normal_search", "query_correct_type": "1",
                          "is_filter_search": "0", "offset": "0", "count": "10"}
                if route == ROUTE_SEARCH_SUG:
                    params = {"keyword": unique_id, "source": "aweme_video_web",
                              "version_code": "170400"}
                url = "%s%s?%s" % (WEB_BASE, route, web_query(session, params))
                response = await client.get(url, headers={
                    "accept": "application/json, text/javascript, */*; q=0.01",
                    "referer": WEB_BASE + "/?recommend=1", "sec-fetch-site": "same-origin",
                    "sec-fetch-mode": "cors", "sec-fetch-dest": "empty",
                    "user-agent": session.user_agent})
                if response.status_code != 200:
                    reason = "HTTP %d" % response.status_code
                    continue
                if route == ROUTE_SEARCH_SUG:
                    try:
                        payload = response.json()
                    except ValueError:
                        reason = reason or "sug 非 JSON"
                        continue
                    for found in sug_users(payload, unique_id):
                        remember_user(unique_id, found)
                        return found
                    tokens = sug_sec_uids(payload, unique_id)
                    if tokens:
                        for found in await im_user_info_users(session, tokens, client=client):
                            if matches_handle({"short_id": found.unique_id,
                                               "unique_id": found.unique_id}, unique_id):
                                remember_user(unique_id, found)
                                return found
                    reason = reason or "sug 空结果"
                    continue
                if route == ROUTE_SEARCH_STREAM:
                    for frame in stream_frames(response.text):
                        if isinstance(frame, dict) and frame.get("status_code") not in (0, None):
                            reason = "status_code=%s" % frame.get("status_code")
                            break
                        for found in stream_users(frame, unique_id):
                            remember_user(unique_id, found)
                            return found
                    else:
                        reason = reason or "stream 空结果"
                    continue
                payload = response.json()
                if isinstance(payload, dict) and payload.get("status_code") not in (0, None):
                    reason = "status_code=%s" % payload.get("status_code")
                else:
                    found = find_unique_id(payload, unique_id)
                    if found:
                        remember_user(unique_id, found)
                        return found
                    reason = reason or "空结果"
            if attempt + 1 < attempts:
                await asyncio.sleep(delay * (attempt + 1))
        miss_user(unique_id, reason or "空结果")
        raise ImError("user_not_found", "抖音号 %s 没搜到对应账号（%s）" % (unique_id, reason),
                      hint="sug / stream / single 三个接口都没给结果；"
                           "等一二十分钟再试，或直接用对方的数字 user_id。")
    finally:
        if own:
            await client.aclose()


def _parse_short_id(short_id: str) -> tuple[str, str]:
    parts = short_id.split(":")
    if len(parts) != 4:
        raise ImError("bad_target", "会话短 id 应是 <type>:<channel>:<peer>:<self>，收到 %r" % short_id)
    return parts[2], parts[3]


class ImError(RuntimeError):
    """Structured IM failure: ``kind`` plus a Chinese hint for the caller."""

    def __init__(self, kind: str, message: str, *, hint: str = ""):
        super().__init__(message)
        self.kind = kind
        self.hint = hint


# --------------------------------------------------------------------- envelope
def text_content_json(text: str, *, awe_type: int = 700) -> str:
    """The plain-text message body, byte for byte what the web client sends."""
    return json.dumps({"aweType": awe_type, "type": 0, "richTextInfos": [], "text": text},
                      ensure_ascii=False, separators=(",", ":"))


def _stime() -> str:
    """``<milliseconds>.<4 digits>`` -- the client-side send timestamp."""
    microseconds = int(time() * 1_000_000)
    return "%d.%04d" % (microseconds // 1000, microseconds % 10000)


def meta_from_session(session: ApiSession, *, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The ``f15`` metadata map, built from the saved login session.

    Key order follows the capture; ``identity_security_token`` is the only entry
    the capture carried that the session does not (it is optional -- sending
    without it still returns ``OK``).
    """
    common = dict(session.common_params)
    user_agent = session.user_agent
    meta: dict[str, str] = {}

    def put(key: str, value: Any) -> None:
        if value is not None and value != "":
            meta[key] = str(value)

    put("session_aid", common.get("aid") or AID)
    put("session_did", "0")
    put("app_name", "douyin_pc")
    put("priority_region", "cn")
    put("user_agent", user_agent)
    put("cookie_enabled", "true")
    put("browser_language", common.get("browser_language", "zh-CN"))
    put("browser_platform", common.get("browser_platform", "Win32"))
    # The site reports "Mozilla" here, not the real browser family -- the capture
    # disagrees with the user agent it also sends, so follow the capture.
    put("browser_name", "Mozilla")
    put("browser_version", user_agent[len("Mozilla/"):] if user_agent.startswith("Mozilla/")
        else common.get("browser_version", ""))
    put("browser_online", "true")
    put("screen_width", common.get("screen_width", "1440"))
    put("screen_height", common.get("screen_height", "960"))
    put("referer", IM_PAGE)
    put("timezone_name", "Asia/Shanghai")
    put("deviceId", "0")
    put("is-retry", "0")
    put("identity_security_device_id", common.get("webid", ""))
    meta["identity_security_aid"] = ""          # captured empty, but present
    if extra:
        meta.update({str(key): str(value) for key, value in extra.items()})
    return meta


_SEQUENCE_BASE = int(os.getenv("DOUYIN_IM_SEQ_BASE", "") or 0) or (
    10000 + (int(time() * 1000) % 89000))
_SEQUENCE_STEP = 0


def next_sequence_id() -> int:
    """A monotonic request id in the range the web client uses.

    Two shapes are real, and both land. The December capture pins ``f2 = 10014``
    with ``f3 = "0.1.8"``, ``f7`` = the build number and ``f14 = "NaN"`` -- which
    is what :func:`build_envelope` reproduces byte for byte. A later capture
    (2026-12-30 09:21) runs the same SDK leaner instead: ``f2`` counting up from
    955 across every imapi command, ``f3``/``f7`` empty, ``f14 = "0"``, and three
    extra ``f15`` keys (``aid``, ``flow-tag``, ``id_token_abtest_group``). Since
    both shapes get receipts, the envelope is not what decides a send; set
    ``DOUYIN_IM_SEQ_BASE`` to line a run up with a live page counter.
    """
    global _SEQUENCE_STEP
    _SEQUENCE_STEP += 1
    return _SEQUENCE_BASE + _SEQUENCE_STEP


def build_send_body(target: ImTarget, *, text: str = "", content: bytes | None = None,
                    client_message_id: str = "", stime: str = "",
                    conversation_type: int = 1, kind: int = 7) -> bytes:
    """The ``f8`` body of a SEND_MESSAGE request (``f8.f100`` = SendMessageBody)."""
    content = text_content_json(text).encode("utf-8") if content is None else content
    client_message_id = client_message_id or str(uuid.uuid4())
    stime = stime or _stime()
    out = field_str(1, target.short_id)
    out += field_varint(2, conversation_type)
    if target.conversation_id:
        out += field_varint(3, target.conversation_id)
    out += field_bytes(4, content)
    out += field_bytes(5, field_str(1, "s:mentioned_users") + field_bytes(2, b""))
    out += field_bytes(5, field_str(1, "s:client_message_id") + field_str(2, client_message_id))
    out += field_bytes(5, field_str(1, "s:stime") + field_str(2, stime))
    out += field_varint(6, kind)
    if target.conversation_token:
        out += field_str(7, target.conversation_token)
    out += field_str(8, client_message_id)
    return field_bytes(100, out)


def build_envelope(*, cmd: int, body: bytes, sequence_id: int | None = None,
                   meta: Mapping[str, str] | None = None, token: bytes = b"",
                   inbox_type: int = 0, refer: int = 3,
                   app_name: str = "douyin_pc", biz: str = "douyin_web") -> bytes:
    """Wrap a command body in ``im_proto.Request``.

    Field order matches the capture: 1,2,3,4,5,6,7,8,9,11,14,15…,18,21,22.
    """
    sequence_id = next_sequence_id() if sequence_id is None else sequence_id
    out = field_varint(1, cmd)
    out += field_varint(2, sequence_id)
    out += field_str(3, SDK_VERSION)
    out += field_bytes(4, token)
    out += field_varint(5, refer)
    out += field_varint(6, inbox_type)
    out += field_str(7, BUILD_NUMBER)
    out += field_bytes(8, body)
    out += field_str(9, "0")
    out += field_str(11, app_name)
    out += field_str(14, "NaN")
    for key, value in (meta or {}).items():
        out += field_bytes(15, field_str(1, key) + field_str(2, value))
    out += field_varint(18, 1)
    out += field_str(21, biz)
    out += field_str(22, "web_sdk")
    return out


def build_conversation_info_body(short_ids: Sequence[str], *, known_ids: Sequence[int] = (),
                                 conversation_type: int = 1) -> bytes:
    """``f8`` body of GET_CONVERSATION_INFO_LIST (cmd 610).

    Shape (verified against the capture, 53 B): ``f610 { f1 { short_id,
    conversation_id, type } }`` -- ``f1`` is a repeated *message*, not a string.
    Flattening it makes the server reply with an empty ``f6`` (2 bytes) instead of
    an error, which is easy to mistake for "conversation not found".
    """
    out = b""
    for index, short_id in enumerate(short_ids):
        entry = field_str(1, short_id)
        if index < len(known_ids) and known_ids[index]:
            entry += field_varint(2, known_ids[index])
        entry += field_varint(3, conversation_type)
        out += field_bytes(1, entry)
    return field_bytes(CMD_GET_CONVERSATION_INFO, out)


# ------------------------------------------------------------------------ receipt
@dataclass
class ImSendResult:
    """What a send came back with. ``message_id`` is only set on the HTTP path."""

    transport: str
    status_code: int
    status_message: str
    sequence_id: int
    client_message_id: str
    short_id: str
    conversation_id: str
    message_id: str = ""
    state: int | None = None
    direction: int | None = None
    check: dict[str, Any] | None = None
    frames_seen: int = 0
    signer: str = ""
    identity: str = ""
    body_length: int = 0
    confirmed: bool | None = None

    @property
    def ok(self) -> bool:
        """The transport answered OK -- not that the message was accepted."""
        return self.status_code == 0 and self.status_message.upper() == "OK"

    @property
    def refused(self) -> bool:
        """True when the receipt said OK but the server gave no message id.

        This is the risk-control shape: ``status_code=0`` / ``status_message=OK``
        at the top, and the decision buried in ``f6.f100.f3=3`` plus
        ``check.status_code`` (``8610`` over HTTP, ``8611`` over the socket).
        Reading ``ok`` alone would call these sends successful.
        """
        return self.ok and self.delivered is False

    @property
    def delivered(self) -> bool | None:
        """True when the server assigned a message id; ``None`` when unconfirmed."""
        if self.transport == "http":
            return bool(self.message_id)
        return None

    def as_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "transport": self.transport, "ok": self.ok, "delivered": self.delivered,
            "refused": self.refused,
            "status_code": self.status_code, "status_message": self.status_message,
            "sequence_id": self.sequence_id, "client_message_id": self.client_message_id,
            "conversation_short_id": self.short_id, "conversation_id": self.conversation_id,
            "message_id": self.message_id, "body_length": self.body_length,
            "signer": self.signer, "identity": self.identity,
        }
        if self.state is not None:
            row["state"] = self.state
        if self.direction is not None:
            row["direction"] = self.direction
        if self.check:
            row["check"] = self.check
        if self.frames_seen:
            row["frames_seen"] = self.frames_seen
        if self.confirmed is not None:
            row["confirmed_by_readback"] = self.confirmed
        if not self.ok:
            row["hint"] = "回执 status_code=%r desc=%r，可能是会话或签名问题。" % (
                self.status_code, self.status_message)
        elif self.refused:
            row["hint"] = ("回执写的是 OK，但服务端没给消息 id（state=%s，"
                           "check.status_code=%s）：这条没落地，是风控拒收，不是签名"
                           "或会话的问题。隔一二十分钟重发，并用 list_im_messages 读回"
                           "确认（看 outgoing=True 的那条）。" % (self.state,
                           (self.check or {}).get("status_code")))
        elif self.delivered is None:
            row["hint"] = ("WebSocket 通道只回受理状态（无服务端消息 id）；"
                           "要确认是否落地请改用 transport='http'。")
        return row


def parse_send_receipt(data: bytes, *, transport: str, sequence_id: int,
                       short_id: str, conversation_id: str,
                       client_message_id: str = "") -> ImSendResult:
    """Read an ``im_proto`` send receipt (HTTP response or WS payload)."""
    fields = parse(data)
    row = ImSendResult(
        transport=transport,
        status_code=first_of(fields, 3, 0) or 0,
        status_message=_text(first_of(fields, 4)),
        sequence_id=first_of(fields, 2, sequence_id) or sequence_id,
        client_message_id=client_message_id,
        short_id=short_id,
        conversation_id=conversation_id,
    )
    body = first_of(fields, 6)
    sent = first_of(parse(body), CMD_SEND_MESSAGE) if body else None
    if sent:
        items = parse(sent)
        row.message_id = str(first_of(items, 1) or "")
        row.state = first_of(items, 3)
        row.client_message_id = row.client_message_id or _text(first_of(items, 4))
        row.direction = first_of(items, 5)
        check = first_of(items, 6)
        if check:
            try:
                row.check = json.loads(check.decode("utf-8", "replace"))
            except ValueError:
                row.check = {"raw": check.hex()[:160]}
    return row


# ------------------------------------------------------------------------- HTTP
_HTTP_DROP = {"host", "content-length", "cookie"}


def _session_cookies(session: ApiSession) -> httpx.Cookies:
    cookies = httpx.Cookies()
    for cookie in session.cookies:
        cookies.set(str(cookie["name"]), str(cookie["value"]),
                    domain=str(cookie.get("domain", ".douyin.com")),
                    path=str(cookie.get("path", "/")))
    return cookies


def _http_headers(session: ApiSession, *, content_type: str) -> dict[str, str]:
    headers = {
        "accept": "*/*",
        "accept-language": session.headers.get("accept-language", "zh-CN,zh;q=0.9"),
        "content-type": content_type,
        "origin": "https://www.douyin.com",
        "referer": IM_PAGE,
        "user-agent": session.user_agent,
    }
    for key in ("sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform"):
        if key in session.headers:
            headers[key] = session.headers[key]
    return headers


def http_query(session: ApiSession, body: bytes) -> str:
    """Sign the captured imapi query (``verifyFp``/``fp``/``msToken`` + ``a_bogus``)."""
    common = dict(session.common_params)
    kept = [(key, common[key]) for key in ("verifyFp", "fp", "msToken") if common.get(key)]
    unsigned = urlencode(kept)
    signature = get_a_bogus(unsigned, body.decode("latin-1"), session.user_agent)
    if not signature:
        raise ImError("sign_error", "本地 a_bogus 签名返回空值",
                      hint="检查 DOUYIN_SIGN_BACKEND 或重新登录刷新 msToken。")
    return urlencode(kept + [("a_bogus", signature)])


async def _post_imapi(session: ApiSession, *, route: str, body: bytes,
                      client: httpx.AsyncClient | None = None) -> bytes:
    query = http_query(session, body)
    url = "%s%s?%s" % (IM_API_BASE, route, query)
    own = client is None
    client = client or httpx.AsyncClient(cookies=_session_cookies(session), timeout=20,
                                         follow_redirects=False)
    try:
        response = await client.post(url, headers=_http_headers(session,
                                                             content_type="application/x-protobuf"),
                                     content=body)
    finally:
        if own:
            await client.aclose()
    if response.status_code == 401:
        raise ImError("auth_expired", "imapi 返回 HTTP 401（%s）" % route,
                      hint="登录态已失效，请调用 get_login_qrcode 重新扫码。")
    if response.status_code != 200 or not response.content:
        raise ImError("http_error", "imapi %s 返回 HTTP %d、%d 字节"
                      % (route, response.status_code, len(response.content)),
                      hint="可能是签名不匹配或风控拦截。")
    return response.content


# ------------------------------------------------------------------- WebSocket
async def _open_frontier(session: ApiSession, device_id: str, *,
                         app_key: str = FRONTIER_APP_KEY, fpid: str = FRONTIER_FPID):
    """Connect to the frontier WebSocket. Imported lazily so ``websockets`` stays optional."""
    try:
        import websockets
    except ImportError as error:                     # pragma: no cover - depends on env
        raise ImError("missing_dependency", "WebSocket 通道需要 websockets 包",
                      hint="pip install websockets，或改用 transport='http'。") from error
    url = ("%s?aid=%s&fpid=%s&device_id=%s&access_key=%s"
           "&device_platform=douyin_pc&version_code=NaN"
           % (FRONTIER_URL, AID, fpid, device_id, frontier_access_key(app_key, device_id, fpid=fpid)))
    headers = [("Origin", "https://www.douyin.com"), ("User-Agent", session.user_agent),
               ("Cookie", "; ".join("%s=%s" % (c["name"], c["value"]) for c in session.cookies)),
               ("Accept-Language", session.headers.get("accept-language", "zh-CN,zh;q=0.9"))]
    for key in ("sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform"):
        if key in session.headers:
            headers.append((key, session.headers[key]))
    return await websockets.connect(url, additional_headers=headers,
                                    subprotocols=[FRONTIER_SUBPROTOCOL],
                                    origin="https://www.douyin.com", max_size=None,
                                    ping_interval=20, close_timeout=5, open_timeout=20)


async def send_via_ws(session: ApiSession, target: ImTarget, *, envelope: bytes,
                      heartbeat_seconds: float = FRONTIER_HEARTBEAT_SECONDS,
                      wait_seconds: float = 15.0) -> ImSendResult:
    """Send one envelope over the frontier WebSocket and await its receipt.

    Correlation is by the ``sequence_id`` inside the payload, not the frame
    header's seqid -- that is how the web SDK matches replies.
    """
    fields = parse(envelope)
    sequence_id = first_of(fields, 2, 0) or 0
    cmd = first_of(fields, 1, 0) or 0
    device_id = target.self_uid or dict(session.common_params).get("webid") or ""
    if not device_id:
        raise ImError("bad_target", "WebSocket 通道需要 device_id（会话里的 webid）")
    result = ImSendResult(transport="ws", status_code=-1, status_message="",
                          sequence_id=sequence_id, client_message_id="",
                          short_id=target.short_id,
                          conversation_id=str(target.conversation_id or ""))
    socket = await _open_frontier(session, device_id)
    try:
        seqid = int(time() * 1000) % 0xFFFFFFFF
        frame = encode_frame(seqid=seqid, payload=envelope,
                             service=FRONTIER_SERVICE, method=FRONTIER_METHOD)
        result.body_length = len(envelope)
        await socket.send(frame)
        deadline = time() + wait_seconds
        last_ping = time()
        while time() < deadline:
            try:
                message = await asyncio.wait_for(socket.recv(),
                                                 timeout=max(1.0, deadline - time()))
            except (asyncio.TimeoutError, TimeoutError):
                break
            if heartbeat_seconds and time() - last_ping >= heartbeat_seconds:
                await socket.send(FRONTIER_HEARTBEAT)
                last_ping = time()
            if isinstance(message, (bytes, bytearray)):
                row = parse_frame(bytes(message))
                result.frames_seen += 1
                inner = parse(row.payload) if row.payload else []
                if (first_of(inner, 1, 0) or 0) == cmd and (first_of(inner, 2, -1) or -1) == sequence_id:
                    parsed = parse_send_receipt(row.payload, transport="ws",
                                                sequence_id=sequence_id,
                                                short_id=target.short_id,
                                                conversation_id=str(target.conversation_id or ""))
                    parsed.frames_seen = result.frames_seen
                    parsed.body_length = result.body_length
                    return parsed
            elif isinstance(message, str) and message.strip() == FRONTIER_HEARTBEAT:
                await socket.send(FRONTIER_HEARTBEAT)
                last_ping = time()
    finally:
        try:
            closing = socket.close()
            if asyncio.iscoroutine(closing):
                await closing
        except Exception:
            pass
    return result


# ---------------------------------------------------------------------- targets
def parse_conversations(data: bytes, self_uid: str = "") -> list[ImConversation]:
    """Read a GET_CONVERSATION_INFO_LIST response (cmd 610)."""
    rows: list[ImConversation] = []
    wrapper = first_of(parse(data), 6)
    payload = (first_of(parse(wrapper), CMD_GET_CONVERSATION_INFO)
               if isinstance(wrapper, bytes) else None)
    for entry in values_of(parse(payload), 1) if payload else []:
        items = parse(entry)
        participants = []
        group = first_of(items, 6)
        for participant in values_of(parse(group), 1) if group else []:
            fields = parse(participant)
            uid = _text(first_of(fields, 1))
            sec_uid = _text(first_of(fields, 5))
            if uid:
                participants.append({"user_id": uid, "sec_user_id": sec_uid})
        peer = next((item["user_id"] for item in participants
                     if self_uid and item["user_id"] != self_uid), "")
        peer_sec = next((item["sec_user_id"] for item in participants
                         if self_uid and item["user_id"] != self_uid), "")
        rows.append(ImConversation(
            short_id=_text(first_of(items, 1)),
            conversation_id=first_of(items, 2, 0) or 0,
            token=_text(first_of(items, 4)),
            peer_uid=peer, peer_sec_uid=peer_sec, participants=participants))
    return rows


async def resolve_conversation(session: ApiSession, *, peer_uid: str = "",
                               unique_id: str = "", short_id: str = "",
                               conversation_id: int = 0,
                               conversation_token: str = "",
                               client: httpx.AsyncClient | None = None) -> ImTarget:
    """Turn a peer uid (or 抖音号) into a sendable target.

    Asks the server when needed: ``unique_id`` goes through the web search
    first, and the conversation key is looked up in cmd 610.
    """
    self_uid = session.account_user_id or ""
    if not self_uid:
        raise ImError("no_session", "登录会话里没有 account_user_id",
                      hint="重新扫码登录后再试。")
    if unique_id and not peer_uid and not short_id:
        peer_uid = (await resolve_user_by_unique_id(session, unique_id,
                                                   client=client)).user_id
    if not short_id:
        if not peer_uid:
            raise ImError("bad_target", "需要 peer_uid（或完整会话短 id）",
                          hint="传对方 user_id，或直接给 conversation_id + conversation_token。")
        short_id = conversation_short_id(str(peer_uid), self_uid)
    else:
        peer, _self = _parse_short_id(short_id)
        peer_uid = peer_uid or peer
    if conversation_id and conversation_token:
        return ImTarget(short_id, self_uid, str(peer_uid), conversation_id, conversation_token)
    meta = meta_from_session(session)

    async def lookup() -> ImConversation | None:
        """Ask the server for this one conversation key."""
        body = build_envelope(cmd=CMD_GET_CONVERSATION_INFO,
                              body=build_conversation_info_body([short_id],
                                                               known_ids=(conversation_id,)),
                              meta=meta)
        data = await _post_imapi(session, route="/v2/conversation/get_info_list",
                                 body=body, client=client)
        return next((row for row in parse_conversations(data, self_uid)
                     if row.short_id == short_id or row.conversation_id == conversation_id),
                    None)

    found = await lookup()
    if not found or not found.conversation_id:
        # Asking about a peer we have never messaged is what creates the
        # conversation: the first answer names it with the id still unset, the
        # next one carries the id and the token. Ask again before giving up --
        # otherwise the first send to anyone new always fails.
        await asyncio.sleep(0.6)
        found = await lookup()
    if not found or not found.conversation_id:
        raise ImError("conversation_not_found",
                      "会话 %s 查不到 conversation_id/token" % short_id,
                      hint="确认对方 uid，或先用网页版打开一次会话再重试。")
    return ImTarget(found.short_id, self_uid, found.peer_uid or str(peer_uid),
                    found.conversation_id, found.token)


async def bare_target(session: ApiSession, *, peer_uid: str = "", unique_id: str = "",
                      short_id: str = "") -> ImTarget:
    """Address a peer with no conversation yet, using just the short id.

    ``f8`` only needs ``f1`` (the short id): the server creates the
    conversation on the first send, so ``f3`` (conversation id) and ``f7``
    (token) are left out. That is what reaches people the user has never
    messaged -- ``resolve_conversation`` raises for them, because the id
    shows up only after the conversation exists.
    """
    self_uid = session.account_user_id or ""
    if not self_uid:
        raise ImError("no_session", "登录会话里没有 account_user_id",
                      hint="重新扫码登录后再试。")
    if unique_id and not peer_uid and not short_id:
        peer_uid = (await resolve_user_by_unique_id(session, unique_id)).user_id
    if not short_id:
        if not peer_uid:
            raise ImError("bad_target", "需要 peer_uid（或完整会话短 id）",
                          hint="传对方 user_id，或直接给 conversation_id + conversation_token。")
        short_id = conversation_short_id(str(peer_uid), self_uid)
    peer, _self = _parse_short_id(short_id)
    return ImTarget(short_id, self_uid, str(peer_uid or peer), 0, "")


# ------------------------------------------------------------------ read-back
@dataclass
class ImMessage:
    """One stored message, as ``get_by_conversation`` reports it."""

    message_id: str
    text: str
    content: str
    client_message_id: str
    sender_uid: str
    created_ms: int = 0
    own_uid: str = ""
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def outgoing(self) -> bool:
        """True when this side sent it.

        Field 7 names whoever wrote the message, so it is only "mine" once the
        account's own uid is known -- otherwise a peer's reply would read as an
        outgoing one and look like proof that a send landed.
        """
        if not self.sender_uid:
            return False
        return self.sender_uid == self.own_uid if self.own_uid else True

    def as_dict(self) -> dict[str, Any]:
        return {"message_id": self.message_id, "text": self.text,
                "client_message_id": self.client_message_id,
                "sender_user_id": self.sender_uid, "outgoing": self.outgoing,
                "created_ms": self.created_ms}


def build_message_query_body(target: ImTarget, *, cursor_us: int, count: int = 50,
                             direction: int = 1) -> bytes:
    """``f8`` body of GET_BY_CONVERSATION (cmd 301).

    ``cursor_us`` is a microsecond "up to" cursor; the capture used
    ``1672502400100000`` (2023-01-01) with ``count=50``.
    """
    inner = (field_str(1, target.short_id) + field_varint(2, direction)
             + field_varint(3, target.conversation_id) + field_varint(4, 1)
             + field_varint(5, cursor_us) + field_varint(6, count))
    return field_bytes(CMD_GET_BY_CONVERSATION, inner)


def parse_messages(data: bytes) -> list[ImMessage]:
    """Read a GET_BY_CONVERSATION response into messages, oldest first.

    Shape: ``f6 { f301 { f1 {short id, 1, message id, index, conversation id, 7,
    sender, content json, f9 key/value …} } }``.
    """
    rows: list[ImMessage] = []
    wrapper = first_of(parse(data), 6)
    payload = (first_of(parse(wrapper), CMD_GET_BY_CONVERSATION)
               if isinstance(wrapper, bytes) else None)
    for entry in values_of(parse(payload), 1) if payload else []:
        items = parse(entry)
        meta: dict[str, str] = {}
        for pair in values_of(items, 9):
            inner = parse(pair)
            meta[_text(first_of(inner, 1))] = _text(first_of(inner, 2))
        content = _text(first_of(items, 8))
        text = ""
        try:
            text = str(json.loads(content).get("text", ""))
        except ValueError:
            text = content
        rows.append(ImMessage(
            message_id=str(first_of(items, 3) or ""),
            text=text, content=content,
            client_message_id=meta.get("s:client_message_id", ""),
            sender_uid=_text(first_of(items, 7)),
            created_ms=int(meta.get("s:server_message_create_time") or 0),
            metadata=meta))
    rows.sort(key=lambda row: row.created_ms)
    return rows


async def list_messages(session: ApiSession, *, peer_uid: str = "", unique_id: str = "",
                        short_id: str = "", conversation_id: int = 0,
                        conversation_token: str = "",
                        limit: int = 20, count: int = 50,
                        client: httpx.AsyncClient | None = None) -> list[ImMessage]:
    """Read a conversation's recent messages -- the way to confirm a send landed.

    A send whose receipt carried no ``message_id`` (the WebSocket path, or an
    HTTP send the server deferred with ``state=3``) shows up here only if it
    really was stored.
    """
    target = await resolve_conversation(session, peer_uid=peer_uid, unique_id=unique_id,
                                        short_id=short_id, conversation_id=conversation_id,
                                        conversation_token=conversation_token, client=client)
    envelope = build_envelope(
        cmd=CMD_GET_BY_CONVERSATION,
        body=build_message_query_body(target, cursor_us=int(time() * 1_000_000),
                                      count=max(2, min(count, 50))),
        meta=meta_from_session(session))
    data = await _post_imapi(session, route="/v1/message/get_by_conversation",
                             body=envelope, client=client)
    rows = parse_messages(data)[-max(1, min(limit, 50)):]
    own = str(getattr(session, "account_user_id", "") or "")
    for row in rows:
        row.own_uid = own
    return rows


# ------------------------------------------------------------------------ send
async def _confirm_landed(session: ApiSession, target: ImTarget, client_message_id: str, *,
                          wait_seconds: float, count: int = 10,
                          client: httpx.AsyncClient | None = None) -> bool:
    """Poll the conversation until this send shows up, or the wait runs out.

    A refused receipt (``state=3`` with a check payload) is an explicit failure and
    has never been seen to land late, but "nothing new appeared" is worth more
    than "probably nothing" -- and the read-back is the definition of ``delivered``
    anyway, so confirming with the same tool keeps the two from disagreeing.
    """
    deadline = time() + max(0.0, wait_seconds)
    while True:
        try:
            rows = await list_messages(session, short_id=target.short_id, limit=count,
                                       client=client)
        except ImError:
            rows = []
        for row in rows:
            if client_message_id and row.client_message_id == client_message_id:
                return True
        if time() >= deadline:
            return False
        await asyncio.sleep(1.5)


async def send_message(session: ApiSession, *, text: str, peer_uid: str = "",
                       unique_id: str = "", short_id: str = "",
                       conversation_id: int = 0,
                       conversation_token: str = "",
                       transport: str = "http", sequence_id: int | None = None,
                       client_message_id: str = "",
                       wait_seconds: float = 15.0,
                       client: httpx.AsyncClient | None = None) -> ImSendResult:
    """Send one plain-text IM message over ``transport`` (``http`` or ``ws``)."""
    mode = (transport or "http").strip().lower()
    if mode not in TRANSPORTS:
        raise ImError("bad_transport", "transport 只能是 %s，收到 %r" % ("/".join(TRANSPORTS), transport))
    try:
        target = await resolve_conversation(session, peer_uid=peer_uid, unique_id=unique_id,
                                            short_id=short_id, conversation_id=conversation_id,
                                            conversation_token=conversation_token, client=client)
    except ImError as error:
        if error.kind != "conversation_not_found":
            raise
        # No conversation yet: the short id alone is a valid send target, and
        # the server opens the conversation with this very message.
        target = await bare_target(session, peer_uid=peer_uid, unique_id=unique_id,
                                   short_id=short_id)
    client_message_id = client_message_id or str(uuid.uuid4())
    body = build_send_body(target, text=text, client_message_id=client_message_id)
    identity, identity_note = await identity_for_send(session, client=client)
    envelope = build_envelope(cmd=CMD_SEND_MESSAGE, body=body, sequence_id=sequence_id,
                              meta=send_meta(session, identity=identity))
    if mode == "ws":
        result = await send_via_ws(session, target, envelope=envelope,
                                   wait_seconds=wait_seconds)
    else:
        data = await _post_imapi(session, route="/v1/message/send", body=envelope,
                                 client=client)
        result = parse_send_receipt(data, transport="http",
                                    sequence_id=first_of(parse(envelope), 2, 0) or 0,
                                    short_id=target.short_id,
                                    conversation_id=str(target.conversation_id or ""))
        result.body_length = len(envelope)
        if wait_seconds > 0:
            result.confirmed = await _confirm_landed(
                session, target, client_message_id or result.client_message_id,
                wait_seconds=wait_seconds, client=client)
    result.signer = signer_status().get("signer", "")
    result.identity = identity_note
    return result

