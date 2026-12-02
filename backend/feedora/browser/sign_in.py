"""Sign-in sessions of the signed-in browser (architecture §7.6): the browser's
window, visible, on a site the maintainer signs in to, for 15 minutes at most.

The session holds the browser's lock while it is open, so fetches and analyses
through the browser wait for it. The person types and clicks through the view
relay; Feedora only types what the Type or paste box sends and reads what
the window copied, when asked. When it ends, by Done or by its time
limit, the sources of that site that were signed out are fetched again.
"""

import asyncio
import contextlib
import ipaddress
import logging
import re
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx2

from feedora.browser.pages import Check, loaded
from feedora.browser.screen import type_keys
from feedora.browser.webdriver import (
    SCREEN,
    Browser,
    BrowserError,
    Session,
    SessionGone,
)
from feedora.core.db import db_time, transaction
from feedora.core.http import check_public_url, same_site

LIMIT = timedelta(minutes=15)
# What is typed as keys on the screen: an address, search words, a code.
MAX_KEYS = 2_000
# What Sign out of every site waits for a fetch or an analysis under way.
SIGN_OUT_WAIT = 90.0
log = logging.getLogger(__name__)


class Busy(Exception):
    """A sign-in is open already."""


class Ended(Exception):
    """The sign-in was ended before its window showed."""


class NoSignIn(Exception):
    """No sign-in's window shows."""


class WindowClosed(Exception):
    """The window closed while Feedora acted on it."""


class Typing(Exception):
    """Text is being typed already."""


class TooLongForKeys(Exception):
    """Text too long to type as keys, which take 40 ms a character."""


class CopyFailed(Exception):
    """The window's clipboard couldn't be read."""


class CopyNotSecure(Exception):
    """The window's page isn't a secure context, which Chrome shares no
    clipboard with."""


class SignIn:
    """The open sign-in: the task that holds the browser's session."""

    def __init__(self, url: str, expires_at: datetime) -> None:
        self.url = url
        self.expires_at = expires_at
        self.task: asyncio.Task[None] | None = None
        self.done = asyncio.Event()
        # Whether its window showed: until then, ending it cancels it.
        self.shown = False
        # Whether a page shows it through the view relay: one at a time.
        self.viewed = False
        # The browser's session, once its window shows.
        self.session: Session | None = None
        # Held while text is typed: one text at a time, and the session ends
        # only once none is being typed, so no key reaches what the browser
        # shows next.
        self.typing = asyncio.Lock()


class SignIns:
    """At most one sign-in at a time, on the app's browser and writer.
    `on_end` runs once a sign-in has ended, with the sources it made due."""

    def __init__(
        self,
        browser: Browser,
        writer: sqlite3.Connection,
        on_end: Callable[[], None] = lambda: None,
        check: Check = check_public_url,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        limit: timedelta = LIMIT,
    ) -> None:
        self._browser = browser
        self._writer = writer
        self._on_end = on_end
        self._check = check
        self._now = now
        self._limit = limit
        self.open: SignIn | None = None

    async def start(self, url: str) -> SignIn:
        """Opens a visible session on `url`, once it passes the SSRF guard, and
        answers once the page is loading. Raises Busy, Ended, BlockedAddress,
        Unreachable or BrowserError."""
        if self.open is not None:
            raise Busy
        # Claimed before any wait, so a second request is refused at once.
        sign_in = SignIn(url, self._now() + self._limit)
        self.open = sign_in
        try:
            sign_in.url = await self._check(url)
        except BaseException:
            self.open = None
            raise
        opened: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        sign_in.task = asyncio.create_task(
            self._hold(sign_in, opened), name="browser-sign-in"
        )
        try:
            # Shielded: a request that goes away ends the sign-in below.
            await asyncio.shield(opened)
        except asyncio.CancelledError:
            self._stop(sign_in)
            # Its outcome is no one's now.
            opened.add_done_callback(lambda f: f.cancelled() or f.exception())
            raise
        except BaseException:
            sign_in.done.set()
            raise
        # The limit runs from the moment the window shows.
        sign_in.expires_at = self._now() + self._limit
        return sign_in

    def _stop(self, sign_in: SignIn) -> None:
        """Ends a sign-in: one whose window hasn't shown yet is cancelled
        while it waits, so it never shows."""
        sign_in.done.set()
        if not sign_in.shown and sign_in.task is not None:
            sign_in.task.cancel()

    async def end(self) -> None:
        """Ends the open sign-in, if any, and waits until its session is
        deleted."""
        sign_in = self.open
        if sign_in is None or sign_in.task is None:
            return
        self._stop(sign_in)
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await asyncio.shield(sign_in.task)

    async def close(self) -> None:
        """At shutdown: the open sign-in ends."""
        sign_in = self.open
        if sign_in is None or sign_in.task is None:
            return
        sign_in.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sign_in.task

    async def _hold(self, sign_in: SignIn, opened: asyncio.Future[None]) -> None:
        shown = False
        try:
            async with self._browser.session(
                self._writer, images=True, window=SCREEN
            ) as session:
                await _open(session, sign_in.url)
                sign_in.session = session
                shown = sign_in.shown = True
                if not opened.done():
                    opened.set_result(None)
                try:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            sign_in.done.wait(), self._limit.total_seconds()
                        )
                finally:
                    # Keys being typed stop at the next one.
                    sign_in.done.set()
                    async with sign_in.typing:
                        pass
        except BaseException as error:
            if not opened.done():
                ended = isinstance(error, asyncio.CancelledError)
                opened.set_exception(Ended() if ended else error)
            if not isinstance(error, Exception):
                raise
            log.warning(
                "The sign-in session failed",
                extra={"fields": {"error": type(error).__name__}},
            )
        finally:
            sign_in.session = None
            if self.open is sign_in:
                self.open = None
            if shown:
                with contextlib.suppress(sqlite3.ProgrammingError):
                    due = due_after_sign_in(self._writer, sign_in.url, self._now())
                    log.info("Sign-in ended", extra={"fields": {"sources_due": due}})
                    self._on_end()

    async def type(self, text: str) -> None:
        """Types `text` where the newest window's focus is: into the page's
        field in focus through DevTools, else (the address bar, a browser
        dialog) as keys on the screen, which DevTools can't reach. Raises
        NoSignIn, WindowClosed, Typing, TooLongForKeys or BrowserError."""
        sign_in = self.open
        if sign_in is None:
            raise NoSignIn
        if sign_in.typing.locked():
            raise Typing
        async with sign_in.typing:
            if sign_in.done.is_set():
                raise NoSignIn
            session = await self._newest()
            if await _on_window(focus_in_a_page(session)):
                await _on_window(type_text(session, text))
                return
            if len(text) > MAX_KEYS:
                raise TooLongForKeys
            host = urlsplit(self._browser.url).hostname or ""
            await type_keys(host, text, sign_in.done)

    async def copied(self) -> str:
        """What the newest window copied last. Raises NoSignIn, WindowClosed,
        CopyFailed, CopyNotSecure or BrowserError."""
        session = await self._newest()
        return await _on_window(copied_text(session))

    async def _newest(self) -> Session:
        sign_in = self.open
        session = sign_in.session if sign_in is not None else None
        if session is None:
            raise NoSignIn
        try:
            await newest_window(session)
        except SessionGone as error:
            raise NoSignIn from error
        return session


async def _on_window[T](action: Awaitable[T]) -> T:
    """Runs an action on the current window: one the site closed meanwhile is
    WindowClosed, a session ended meanwhile NoSignIn."""
    try:
        return await action
    except SessionGone as error:
        raise NoSignIn from error
    except BrowserError as error:
        if error.code == "no such window":
            raise WindowClosed from error
        raise


async def newest_window(session: Session) -> None:
    """Makes the newest window the current one: a sign-in popup while it is
    open, else the window Feedora opened. It is the one on top, where the
    person is signing in. Decided by the browser alone: a page's scripts
    can't move what is typed elsewhere."""
    handles = await session.windows()
    if not handles:
        raise WindowClosed
    await session.switch_to(handles[-1])


async def focus_in_a_page(session: Session) -> bool:
    """Whether a page holds the focus: the newest window's, or another
    window's (then the text still goes to the newest window's page through
    DevTools, never as keys into another site's window). None does while the
    person is in the browser's own bar: the address bar, a browser dialog.
    Leaves the newest window current."""
    if await page_has_focus(session):
        return True
    handles = await session.windows()
    found = False
    for handle in handles[:-1]:
        try:
            await session.switch_to(handle)
            found = await page_has_focus(session)
        except BrowserError as error:
            if isinstance(error, SessionGone):
                raise
        if found:
            break
    await newest_window(session)
    return found


async def page_has_focus(session: Session) -> bool:
    """Whether the current window's page holds the focus, asked in an
    isolated world (the page's scripts can't answer for it). A page that
    can't be asked (one loading meanwhile, a dialog open) counts as holding
    it."""
    try:
        return await _asked_focus(session)
    except SessionGone:
        raise
    except BrowserError as error:
        if error.code == "no such window":
            raise
        return True


async def _asked_focus(session: Session) -> bool:
    tree = await session.cdp("Page.getFrameTree", {})
    try:
        frame_id = tree["frameTree"]["frame"]["id"]
    except (KeyError, TypeError):
        return True
    world = await session.cdp(
        "Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "feedora"}
    )
    try:
        context = world["executionContextId"]
    except (KeyError, TypeError):
        return True
    answer = await session.cdp(
        "Runtime.evaluate",
        {
            "expression": "document.hasFocus()",
            "contextId": context,
            "returnByValue": True,
        },
    )
    try:
        return answer["result"]["value"] is not False
    except (KeyError, TypeError):
        return True


# A new line, as any device writes it, or a tab: each typed as its key.
KEYS = re.compile(r"(\r\n|\r|\n|\t)")
ENTER = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}
TAB = {"key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}


async def type_text(session: Session, text: str) -> None:
    """Inserts `text` into the field in focus as an input method does: any
    character, in a frame of another site too. Never logged."""
    for part in KEYS.split(text):
        if part == "":
            continue
        if part == "\t":
            await _press(session, TAB, "\t")
        elif part in ("\r\n", "\r", "\n"):
            await _press(session, ENTER, "\r")
        else:
            await session.cdp("Input.insertText", {"text": part})


async def _press(session: Session, key: dict[str, Any], text: str) -> None:
    down = {"type": "keyDown", **key, "text": text}
    await session.cdp("Input.dispatchKeyEvent", down)
    await session.cdp("Input.dispatchKeyEvent", {"type": "keyUp", **key})


# Ctrl+C, carrying Chrome's own copy command: the key alone copies nothing.
COPY = {
    "key": "c",
    "code": "KeyC",
    "windowsVirtualKeyCode": 67,
    "modifiers": 2,
}


async def copied_text(session: Session) -> str:
    """Copies the window's selection, as Ctrl+C does (with nothing selected the
    clipboard keeps what it held), then reads the browser's clipboard as text,
    in an isolated world of the window's page (the page's scripts can't
    replace `readText` there), with the permission granted to its origin for
    that read only. Never logged."""
    tree = await session.cdp("Page.getFrameTree", {})
    try:
        frame = tree["frameTree"]["frame"]
        frame_id, origin = frame["id"], frame["securityOrigin"]
    except (KeyError, TypeError) as error:
        raise CopyFailed from error
    # An error page, about:blank or data: has no origin to grant.
    if not isinstance(origin, str) or not origin.startswith(("https://", "http://")):
        raise CopyFailed
    if not _secure(origin):
        raise CopyNotSecure
    await session.cdp(
        "Input.dispatchKeyEvent", {"type": "rawKeyDown", **COPY, "commands": ["copy"]}
    )
    await session.cdp("Input.dispatchKeyEvent", {"type": "keyUp", **COPY})
    await session.cdp(
        "Browser.grantPermissions",
        {"permissions": ["clipboardReadWrite"], "origin": origin},
    )
    try:
        world = await session.cdp(
            "Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "feedora"}
        )
        try:
            context = world["executionContextId"]
        except (KeyError, TypeError) as error:
            raise CopyFailed from error
        answer = await session.cdp(
            "Runtime.evaluate",
            {
                "expression": "navigator.clipboard.readText()",
                "contextId": context,
                "awaitPromise": True,
                "returnByValue": True,
            },
        )
    finally:
        await _reset_permissions(session)
    try:
        text = answer["result"]["value"]
    except (KeyError, TypeError) as error:
        raise CopyFailed from error
    if "exceptionDetails" in answer or not isinstance(text, str):
        raise CopyFailed
    return text


def _secure(origin: str) -> bool:
    """Whether Chrome counts the origin as a secure context: https, or plain
    http on localhost or a loopback address."""
    if origin.startswith("https://"):
        return True
    host = urlsplit(origin).hostname or ""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


async def _reset_permissions(session: Session) -> None:
    """Takes the grant back, for the whole browser. A window that closed
    meanwhile can't carry the command: another one does."""
    try:
        await session.cdp("Browser.resetPermissions", {})
        return
    except SessionGone:
        # The session, and Chromium with its grants, ended.
        return
    except BrowserError as error:
        if error.code != "no such window":
            raise
    await newest_window(session)
    await session.cdp("Browser.resetPermissions", {})


async def _open(session: Session, url: str) -> None:
    """Opens `url` in the window; a load that left it on Chromium's own
    error page (an empty response) is Unreachable, and never shown."""
    try:
        await session.navigate(url)
    except BrowserError as error:
        # A page still loading is shown as it is: the person is there.
        if error.code != "timeout":
            raise
    await loaded(session)


def due_after_sign_in(db: sqlite3.Connection, url: str, now: datetime) -> int:
    """Makes due at once each source read through the browser, signed out,
    on the site signed in to (its subdomains too), unless its site is paused
    after a bot check: then at the pause's end. How many."""
    rows = db.execute(
        "SELECT s.id, s.url FROM sources s JOIN source_rules r"
        " ON r.source_id = s.id WHERE r.via_browser AND r.signed_out_since"
        " IS NOT NULL AND s.status = 'active'"
    ).fetchall()
    due = [source_id for source_id, other in rows if same_site(other, url)]
    with transaction(db):
        for source_id in due:
            db.execute(
                "UPDATE sources SET next_fetch_at = max(:now, coalesce((SELECT"
                " paused_until FROM source_rules WHERE source_id = :id), :now))"
                " WHERE id = :id",
                {"now": db_time(now), "id": source_id},
            )
    return len(due)


async def sign_out_all(browser: Browser, writer: sqlite3.Connection) -> None:
    """Clears every cookie of the browser's profile, and the storage of the
    origin of each source read through it (architecture §7.6). Raises
    BrowserError."""
    rows = writer.execute(
        "SELECT s.url FROM sources s JOIN source_rules r"
        " ON r.source_id = s.id WHERE r.via_browser"
    ).fetchall()
    origins = sorted({origin for [url] in rows if (origin := _origin(url))})
    # A sign-in that started meanwhile holds the browser: not waited for.
    async with browser.session(writer, max_wait=SIGN_OUT_WAIT) as session:
        await session.cdp("Storage.clearCookies", {})
        for origin in origins:
            await session.cdp(
                "Storage.clearDataForOrigin",
                {"origin": origin, "storageTypes": "all"},
            )


def _origin(url: str) -> str | None:
    """The origin as browsers write it: scheme and host in lower case, the
    port only when it isn't the scheme's own."""
    try:
        parts = httpx2.URL(url)
    except httpx2.InvalidURL:
        return None
    if parts.scheme not in ("http", "https") or not parts.host:
        return None
    host = parts.raw_host.decode("ascii").lower()
    if ":" in host:
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port is not None else ""
    return f"{parts.scheme}://{host}{port}"
