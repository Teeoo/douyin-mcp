"""Send Douyin IM messages through the browser UI, addressed by 抖音号.

The IM panel's own search box only filters conversations you already have.
Measured on `https://www.douyin.com/chat` (2026-12-30): typing a 抖音号 fires no
request at all -- seven seconds of typing produced zero search requests -- and
the panel answers 「未搜索到相关内容」. Typing a nickname only matches when that
person is already in the list. So neither the 抖音号 nor a nickname the person
changed survives that box.

The route that does honour the 抖音号 is the global search:

    https://www.douyin.com/search/<抖音号>?type=user
        -> click the person            (opens https://www.douyin.com/user/<sec_uid>)
        -> guard 「抖音号：<抖音号>」     (the profile states it verbatim)
        -> click 「私信」                (two buttons share the text; the first is
                                         a 0x0 hidden node, the second is real)
        -> composer appears -> type -> Enter

Each step is checked, so a wrong person cannot receive the message silently: the
new tab's URL carries the expected `sec_uid`, and the profile prints
`抖音号：<handle>`. `landed` is then read back from the page itself -- the own
bubble with the text, once the composer has cleared.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "SEARCH_URL", "SEARCH_TYPE", "USER_URL", "STEP_TIMEOUT_MS", "SETTLE_MS", "SEND_MS",
    "UiSendResult", "UiSendError", "click_visible", "search_url", "profile_url",
    "open_person", "open_chat", "send_one", "send_many", "click_href",
    "open_by_nickname", "ui_send", "send_via_panel", "panel_row", "PANEL_ROW",
    "click_any",
]

#: Selector for the profile links on a search results page.
USER_LINK = "a[href*='/user/']"

#: The IM panel's conversation rows and its local-filter search box. ``data-e2e``
#: is the attribute the rows carry; the class is kept as a fallback.
PANEL_ROW = "[data-e2e='conversation-item'], div[class*='conversationConversationItemwrapper']"
#: The panel's own search box. Matching contenteditables here as well would hit
#: the composer, so the filter would silently never run.
PANEL_SEARCH = 'input[placeholder="搜索"]'

#: Reads a row's peer identity out of its React props: ``virtualItem.id`` is the
#: short conversation id ``0:1:<self>:<peer>`` and ``conversation`` carries the
#: peer's sec_uid. Groups have a plain numeric id, so neither match is loose.
PANEL_IDENTITY_JS = """
el => {
  const out = {id: "", sec: ""};
  for (const key of Object.keys(el)) {
    if (key.indexOf('__reactFiber$') !== 0) continue;
    let node = el[key];
    for (let depth = 0; depth < 14 && node; depth += 1) {
      const props = node.memoizedProps || node.pendingProps;
      if (props && typeof props === 'object') {
        const virtual = props.virtualItem;
        if (virtual && typeof virtual === 'object' && virtual.id) {
          out.id = String(virtual.id);
        }
        const conversation = props.conversation;
        if (conversation && typeof conversation === 'object'
            && conversation.toParticipantSecUserId) {
          out.sec = String(conversation.toParticipantSecUserId);
        }
      }
      node = node.return;
    }
    if (out.id && out.sec) break;
  }
  return out;
}
"""

SEARCH_URL = "https://www.douyin.com/search/{handle}?type={kind}"
SEARCH_TYPE = "user"
USER_URL = "https://www.douyin.com/user/{sec_uid}"

STEP_TIMEOUT_MS = 8000
SETTLE_MS = 7000
SEND_MS = 9000

COMPOSER = 'div[contenteditable="true"], textarea'


class UiSendError(Exception):
    """The chain broke somewhere, with the step named."""

    def __init__(self, step: str, hint: str = "") -> None:
        super().__init__("%s%s" % (step, " -- " + hint if hint else ""))
        self.step = step
        self.hint = hint


@dataclass
class UiSendResult:
    """One UI send, and the evidence for each step of it."""

    handle: str
    sec_uid: str
    peer_user_id: str | None = None
    opened: bool = False
    guard: bool = False
    chat: bool = False
    composer: bool = False
    sent: bool = False
    landed: bool | None = None
    note: str = ""

    @property
    def ok(self) -> bool:
        """Typed and sent, whatever the read-back says."""
        return self.sent

    def as_dict(self) -> dict[str, Any]:
        return {"handle": self.handle, "sec_uid": self.sec_uid,
                "peer_user_id": self.peer_user_id, "opened": self.opened,
                "guard": self.guard, "chat": self.chat, "composer": self.composer,
                "sent": self.sent, "landed": self.landed, "note": self.note,
                "ok": self.ok}


def search_url(handle: str, kind: str = SEARCH_TYPE) -> str:
    """The global search results page for one 抖音号."""
    return SEARCH_URL.format(handle=handle, kind=kind)


def profile_url(sec_uid: str) -> str:
    """The person's own profile page."""
    return USER_URL.format(sec_uid=sec_uid)


def _identity(handle: str, sec_uid: str = "") -> str:
    """The line the profile prints under the nickname.

    ``sec_uid`` is accepted but unused; it stays so callers can pass the pair they
    already hold without splitting it apart — and so a one-argument call cannot
    break the guard the way it did on the first unattended run.
    """
    return "抖音号：%s" % handle


async def click_visible(page: Any, locator: Any, *, timeout: int = STEP_TIMEOUT_MS) -> bool:
    """Click the first visible match. Doubles and hidden copies are common."""
    total = await locator.count()
    for index in range(total):
        item = locator.nth(index)
        try:
            if not await item.is_visible():
                continue
            await item.click(timeout=timeout)
            return True
        except Exception:
            continue
    return False


async def _body(page: Any, tries: int = 6, pause: int = 700) -> str:
    """The page's visible text, retrying while it is still rendering."""
    text = ""
    for _ in range(max(1, tries)):
        try:
            text = await page.inner_text("body")
        except Exception:
            text = ""
        if text.strip():
            return text
        await asyncio.sleep(pause / 1000)
    return text


async def _new_page(context: Any, before: int, *, timeout: int = SETTLE_MS) -> Any | None:
    """Wait for a tab the click opened, without guessing whether it did."""
    deadline = asyncio.get_running_loop().time() + timeout / 1000
    while asyncio.get_running_loop().time() < deadline:
        pages = context.pages
        if len(pages) > before:
            for one in pages[before:]:
                if one.url and one.url != "about:blank":
                    return one
        await asyncio.sleep(0.3)
    return None


async def click_href(page: Any, href: str, *, timeout: int = STEP_TIMEOUT_MS) -> bool:
    """Click the link whose href contains ``href``, visible or not.

    Search cards keep the row's text inside a collapsed container, so a plain
    visibility check rejects the very link that carries the right person.
    """
    links = page.locator(USER_LINK)
    total = await links.count()
    for index in range(total):
        item = links.nth(index)
        try:
            found = await item.get_attribute("href") or ""
        except Exception:
            continue
        if href not in found:
            continue
        for kwargs in ({"timeout": timeout}, {"timeout": timeout, "force": True},
                       {"timeout": timeout, "no_wait_after": True}):
            try:
                await item.click(**kwargs)
                return True
            except Exception:
                continue
        try:
            await item.evaluate("node => node.click()")
            return True
        except Exception:
            continue
    return False


async def _result_link(page: Any, sec_uid: str) -> Any | None:
    """The search result whose href carries the expected ``sec_uid``.

    Picking the visible ``handle`` text is fragile: the row renders it inside a
    collapsed container, and near-identical 抖音号 (``wanwano66614`` sitting right
    next to ``wanwano6o1r9``) are one row away. The href is exact, so the right
    person is the only one this can match.
    """
    if not sec_uid:
        return None
    links = page.locator(USER_LINK)
    total = await links.count()
    for index in range(total):
        item = links.nth(index)
        try:
            href = await item.get_attribute("href") or ""
        except Exception:
            continue
        if sec_uid in href:
            return item
    return None


async def open_person(page: Any, *, handle: str, sec_uid: str = "",
                      settle: int = SETTLE_MS) -> Any:
    """Search the 抖音号 and follow the person, returning the page they landed on.

    The search results page opens the profile in a new tab, so the caller gets
    whichever page actually holds the person.
    """
    before = len(page.context.pages)
    await page.goto(search_url(handle), wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(settle)
    opened = await click_href(page, sec_uid) if sec_uid else False
    if not opened:
        opened = await click_visible(page, page.get_by_text(handle, exact=True))
    if not opened and sec_uid:
        # Back-to-back rounds leave the results page half rendered; the row for
        # this person usually arrives a moment later.
        for _ in range(4):
            await page.wait_for_timeout(1500)
            if await click_href(page, sec_uid):
                opened = True
                break
    if not opened:
        opened = await click_visible(page, page.get_by_text(handle))
    if not opened:
        raise UiSendError("search", "no result row for %s" % handle)
    tab = await _new_page(page.context, before)
    if tab is None:
        tab = page
    await tab.wait_for_timeout(settle)
    body = await _body(tab)
    if sec_uid and sec_uid not in tab.url and _identity(handle, sec_uid) not in body:
        # That row may have been a video or a comment; try the person once more.
        again = await _result_link(tab, sec_uid) or tab.get_by_text(handle, exact=True)
        if await click_visible(tab, again):
            extra = await _new_page(tab.context, len(tab.context.pages))
            if extra is not None:
                tab = extra
                await tab.wait_for_timeout(settle)
            body = await _body(tab)
        if sec_uid and sec_uid not in tab.url and _identity(handle, sec_uid) not in body:
            raise UiSendError("guard", "%s is not the profile of %s" % (tab.url[:60], handle))
    return tab


async def open_chat(page: Any, *, settle: int = SETTLE_MS) -> Any:
    """Click 「私信」 on a profile and return the page holding the composer."""
    # The profile renders its 「抖音号：」 line a moment after load, so read it with
    # retries rather than sampling once — a slow render must not read as a stranger.
    body = await _body(page)
    if "抖音号：" not in body:
        raise UiSendError("guard", "the profile does not state a 抖音号")
    before = len(page.context.pages)
    clicked = await click_visible(page, page.locator('button:has-text("私信")'))
    if not clicked:
        clicked = await click_visible(page, page.get_by_text("私信", exact=True))
    if not clicked:
        raise UiSendError("私信", "no visible button")
    await page.wait_for_timeout(settle)
    tab = await _new_page(page.context, before, timeout=settle) or page
    for _ in range(10):
        if await tab.locator(COMPOSER).count():
            break
        await asyncio.sleep(0.5)
    if not await tab.locator(COMPOSER).count():
        raise UiSendError("composer", "no composer after 私信")
    return tab


async def open_by_nickname(page: Any, *, nickname: str, settle: int = SETTLE_MS) -> Any:
    """Open the conversation from the IM panel's own search box.

    That box filters the conversations already in the list, so it only reaches
    people you have a thread with — but for those it needs no search page at all,
    which is what makes it the fallback when the global search renders nothing.
    """
    box = page.locator('input[placeholder="搜索"], [contenteditable="true"][data-placeholder]')
    for index in range(await box.count()):
        item = box.nth(index)
        try:
            if not await item.is_visible():
                continue
            await item.click()
            await item.fill(nickname)
            break
        except Exception:
            continue
    else:
        raise UiSendError("panel", "no visible search box")
    await page.wait_for_timeout(settle)
    row = page.locator('text="%s"' % nickname.replace('"', '\\"')).first
    if not await click_visible(page, row):
        raise UiSendError("panel", "no conversation row for %s" % nickname)
    tab = await _new_page(page.context, len(page.context.pages) - 1) or page
    await tab.wait_for_timeout(settle)
    for _ in range(10):
        if await tab.locator(COMPOSER).count():
            return tab
        await asyncio.sleep(0.5)
    raise UiSendError("composer", "no composer from the panel row")


async def send_one(page: Any, *, handle: str, sec_uid: str, text: str,
                   peer_user_id: str | None = None, settle: int = SETTLE_MS,
                   send_ms: int = SEND_MS) -> UiSendResult:
    """Drive the whole chain for one person."""
    result = UiSendResult(handle=handle, sec_uid=sec_uid, peer_user_id=peer_user_id)
    tab = await open_person(page, handle=handle, sec_uid=sec_uid, settle=settle)
    result.opened = True
    result.guard = True

    tab = await open_chat(tab, settle=settle)
    result.chat = True
    result.composer = True

    composer = tab.locator(COMPOSER).last
    await composer.click(timeout=STEP_TIMEOUT_MS)
    await tab.keyboard.type(text, delay=70)
    await tab.wait_for_timeout(1500)
    await tab.keyboard.press("Enter")
    result.sent = True
    await tab.wait_for_timeout(send_ms)

    result.landed = await _landed(tab, text, tries=12, pause=900)
    return result


async def _type_into(tab: Any, text: str, *, send_ms: int = SEND_MS) -> tuple[bool, Any]:
    """Type the text, press Enter, and read back whether it landed."""
    composer = tab.locator(COMPOSER).last
    await composer.click(timeout=STEP_TIMEOUT_MS)
    await tab.keyboard.type(text, delay=70)
    await tab.wait_for_timeout(1500)
    await tab.keyboard.press("Enter")
    await tab.wait_for_timeout(send_ms)
    return True, await _landed(tab, text)


async def click_any(locator: Any, *, timeout: int = STEP_TIMEOUT_MS) -> bool:
    """Click through to a JS click.

    A virtualised list keeps rows whose box has collapsed, so Playwright's
    visibility wait reports "element is not visible" on a row that is genuinely
    the one — forcing the click, and finally dispatching it, gets past that.
    """
    for kwargs in ({"timeout": timeout}, {"timeout": timeout, "force": True},
                   {"timeout": timeout, "no_wait_after": True}):
        try:
            await locator.click(**kwargs)
            return True
        except Exception:
            continue
    try:
        await locator.evaluate("node => node.click()")
        return True
    except Exception:
        return False


async def panel_row(page: Any, *, peer_user_id: str = "",
                    sec_uid: str = "") -> int | None:
    """Index of the conversation row that names this person, if it is on screen.

    The rows are plain divs — no href, and opening one leaves the URL on /chat —
    so the identity lives in the React props: ``virtualItem.id`` is the short
    conversation id ``0:1:<self>:<peer>`` and ``conversation.toParticipantSecUserId``
    is the peer's sec_uid. Either one pins the person exactly, which is what makes
    the panel route safe to prefer over a nickname match.
    """
    rows = page.locator(PANEL_ROW)
    total = await rows.count()
    for strict in (True, False):
        for index in range(total):
            row = rows.nth(index)
            try:
                data = await row.evaluate(PANEL_IDENTITY_JS)
            except Exception:
                continue
            short_id = str(data.get("id") or "")
            named = (bool(peer_user_id) and short_id.endswith(":" + str(peer_user_id))) \
                or (bool(sec_uid) and data.get("sec") and str(data["sec"]) == sec_uid)
            if not named:
                continue
            if not strict:
                return index
            try:
                if await row.is_visible():
                    return index
            except Exception:
                continue
    return None


async def send_via_panel(page: Any, *, handle: str, nickname: str, text: str,
                         peer_user_id: str = "", sec_uid: str = "",
                         settle: int = SETTLE_MS, send_ms: int = SEND_MS) -> UiSendResult:
    """Send through the IM panel's own conversation list.

    The panel search filters conversations already in the list, so this only
    reaches people there — but when it does, the row's props name the peer
    exactly and no search page is involved, which is both faster and steadier
    than the global search.
    """
    result = UiSendResult(handle=handle, sec_uid=sec_uid, peer_user_id=peer_user_id)
    if not nickname:
        raise UiSendError("panel", "no nickname to filter the list by")
    await page.goto("https://www.douyin.com/chat", wait_until="domcontentloaded",
                    timeout=45000)
    await page.wait_for_timeout(settle)
    # Scan the list as it stands first: typing into the search box puts the pane
    # into a filtered state whose conversation never renders, so the filter is the
    # last resort, reserved for rows further down than the virtual list keeps.
    index = await panel_row(page, peer_user_id=peer_user_id, sec_uid=sec_uid)
    if index is None and nickname:
        box = page.locator(PANEL_SEARCH)
        typed = False
        for position in range(await box.count()):
            item = box.nth(position)
            try:
                if not await item.is_visible():
                    continue
                await item.click()
                await item.fill(nickname)
                typed = True
                break
            except Exception:
                continue
        if not typed:
            raise UiSendError("panel", "no visible search box")
        await page.wait_for_timeout(min(settle, 4000))
        index = await panel_row(page, peer_user_id=peer_user_id, sec_uid=sec_uid)
    if index is None:
        raise UiSendError("panel", "no conversation row for %s" % nickname)
    row = page.locator(PANEL_ROW).nth(index)
    try:
        await row.scroll_into_view_if_needed(timeout=STEP_TIMEOUT_MS)
    except Exception:
        pass
    # The filtered row carries its own 「发消息」 button; clicking the row body only
    # starts the pane loading and leaves it spinning.
    opened = await click_any(row.locator('button:has-text("发消息")').first)
    if not opened:
        opened = await click_visible(page, page.locator('button:has-text("发消息")'))
    if not opened:
        opened = await click_any(row)
    if not opened:
        raise UiSendError("panel", "the row for %s would not click" % nickname)
    await page.wait_for_timeout(min(settle, 5000))
    for _ in range(60):
        if await page.locator(COMPOSER).count():
            break
        await asyncio.sleep(0.5)
    if not await page.locator(COMPOSER).count():
        raise UiSendError("composer", "no composer after the panel row")
    result.opened = True
    result.guard = True
    result.chat = True
    result.composer = True
    result.sent, result.landed = await _type_into(page, text, send_ms=send_ms)
    result.note = "panel"
    return result


_SEND_LOCK = asyncio.Lock()


async def ui_send(*, text: str, unique_id: str, peer_user_id: str = "",
                  settle: int = SETTLE_MS, shot_dir: str = "",
                  prefer_panel: bool = True) -> UiSendResult:
    """One send, serialised against the others.

    The browser context is a module global and this closes it when it is done, so
    two sends overlapping — a long-lived MCP server can be called in parallel —
    would tear down the one the other is typing into.
    """
    async with _SEND_LOCK:
        return await _ui_send(text=text, unique_id=unique_id, peer_user_id=peer_user_id,
                              settle=settle, shot_dir=shot_dir,
                              prefer_panel=prefer_panel)


async def _ui_send(*, text: str, unique_id: str, peer_user_id: str = "",
                   settle: int = SETTLE_MS, shot_dir: str = "",
                   prefer_panel: bool = True) -> UiSendResult:
    """Send one text message to one 抖音号, through the browser.

    The chain is: the global search results page, the result whose ``href``
    carries the expected ``sec_uid``, the person's profile, its 「私信」 button,
    then the composer. When the search page renders nothing for a 抖音号 — a few
    of them do — the profile page is opened straight from the cache instead,
    which needs no search at all.
    """
    from . import browser
    from .im import ImUser, cached_user

    user = cached_user(unique_id) or ImUser(user_id=peer_user_id, unique_id=unique_id)
    sec_uid = user.sec_uid or ""
    peer = peer_user_id or user.user_id
    page = await browser.page_at("https://www.douyin.com/")
    try:
        await page.wait_for_timeout(4000)
        result = None
        if prefer_panel:
            try:
                result = await send_via_panel(page, handle=unique_id,
                                              nickname=user.nickname, text=text,
                                              peer_user_id=peer, sec_uid=sec_uid,
                                              settle=settle)
            except UiSendError:
                result = None
        if result is None:
            try:
                result = await send_one(page, handle=unique_id, sec_uid=sec_uid, text=text,
                                        peer_user_id=peer, settle=settle)
            except UiSendError as error:
                if not sec_uid or error.step not in {"search", "guard"}:
                    raise
                tab = await page.goto(profile_url(sec_uid), wait_until="domcontentloaded",
                                      timeout=45000)
                await page.wait_for_timeout(settle)
                body = await _body(page)
                result = UiSendResult(handle=unique_id, sec_uid=sec_uid, peer_user_id=peer,
                                      opened=True,
                                      guard=sec_uid in page.url
                                      or _identity(unique_id, sec_uid) in body,
                                      note="profile fallback (%s)" % error.step)
                tab = await open_chat(page, settle=settle)
                result.chat = True
                result.composer = True
                result.sent, result.landed = await _type_into(tab, text)
        if result.landed is None:
            result.landed = False
        if shot_dir:
            directory = Path(shot_dir)
            directory.mkdir(parents=True, exist_ok=True)
            try:
                open_pages = page.context.pages
                target = open_pages[-1] if open_pages else page
                await target.screenshot(path=str(
                    directory / ("%s.png" % re.sub(r"[^0-9A-Za-z_.-]+", "_", unique_id))))
            except Exception:
                pass
        return result
    finally:
        try:
            await browser.close()
        except Exception:
            pass


async def _landed(tab: Any, text: str, *, tries: int = 12, pause: int = 900) -> bool | None:
    """Did the message reach the conversation?

    The own bubble shows the text once the composer clears, but the conversation
    list preview can lag a few seconds behind, so poll instead of sampling once.
    Returns ``None`` when the page stopped answering altogether.
    """
    seen = 0
    for _ in range(max(1, tries)):
        try:
            seen = await tab.get_by_text(text, exact=True).count()
            composer = ""
            if await tab.locator(COMPOSER).count():
                composer = await tab.locator(COMPOSER).last.inner_text()
        except Exception:
            return None if not seen else False
        if seen and not composer.strip("\u200b \t\n"):
            return True
        await asyncio.sleep(pause / 1000)
    return bool(seen)


async def send_many(pages: Any, targets: Iterable[tuple[str, str, str | None]],
                    text: str, *, gap: float = 6.0, settle: int = SETTLE_MS,
                    send_ms: int = SEND_MS, close_tabs: bool = True,
                    screenshot_dir: str = "", report: Any = None) -> list[UiSendResult]:
    """Send to each `(handle, sec_uid, peer_user_id)` in turn.

    `pages` is the shared Playwright page; the person's profile usually opens in
    a new tab, which is closed again before the next target so one context does
    not accumulate twenty tabs. When ``screenshot_dir`` is set, the final state of
    each conversation is written there as ``<handle>.png`` before the tab closes.
    """
    results: list[UiSendResult] = []
    for handle, sec_uid, peer_user_id in targets:
        tab_count = len(pages.context.pages)
        try:
            result = await send_one(pages, handle=handle, sec_uid=sec_uid, text=text,
                                    peer_user_id=peer_user_id, settle=settle,
                                    send_ms=send_ms)
        except UiSendError as error:
            result = UiSendResult(handle=handle, sec_uid=sec_uid,
                                  peer_user_id=peer_user_id, note=error.step,
                                  landed=None)
        except Exception as error:
            result = UiSendResult(handle=handle, sec_uid=sec_uid,
                                  peer_user_id=peer_user_id,
                                  note="%s: %s" % (type(error).__name__, str(error)[:60]),
                                  landed=None)
        results.append(result)
        if screenshot_dir:
            directory = Path(screenshot_dir)
            directory.mkdir(parents=True, exist_ok=True)
            for one in list(pages.context.pages)[tab_count:]:
                try:
                    await one.screenshot(path=str(
                        directory / ("%s.png" % re.sub(r"[^0-9A-Za-z_.-]+", "_", handle))))
                except Exception:
                    pass
        if report is not None:
            report(result)
        if close_tabs:
            for one in list(pages.context.pages)[tab_count:]:
                try:
                    await one.close()
                except Exception:
                    pass
        await asyncio.sleep(gap)
    return results