# SPDX-License-Identifier: AGPL-3.0-only

"""The signed-in browser's WebDriver client (architecture §7.6).

The W3C WebDriver protocol is plain HTTP and JSON, so chromedriver is called
with httpx2, without the Selenium library. One session is open at a time: the
browser's profile can't be opened twice. Feedora only drives the browser
through the commands below, and never reads its cookies or storage.
"""

import asyncio
import contextlib
import json
import logging
import re
import sqlite3
from collections.abc import AsyncGenerator, Callable, Generator
from enum import StrEnum
from typing import Any

import httpx2

from feedora.core.db import transaction
from feedora.core.http import Unreachable
from feedora.core.stored import forget, store, stored_json
from feedora.core.threads import on_parsing_thread

log = logging.getLogger(__name__)

# How often the browser's availability is checked: a start or a stop shows
# within half a minute.
CHECK_INTERVAL = 30.0
# chromedriver answers its status at once; a new session starts Chromium.
STATUS_TIMEOUT = 5.0
COMMAND_TIMEOUT = 60.0
# The largest answer read, such as the source of a page built to fill memory;
# a large one is decoded on the parsing thread, off the event loop.
MAX_ANSWER = 32 * 1024 * 1024
ANSWER_ON_THREAD = 256 * 1024
# The profile, in the browser's own volume (browser/Dockerfile).
PROFILE = "/profile"
# Debian's launcher, which reads /etc/chromium.d (browser/chromium-sandbox: no
# sandbox where the container can't give it one). chromedriver would start the
# binary behind it, which then exits without a usable sandbox.
CHROMIUM = "/usr/bin/chromium"
# The image's screen (Xvfb, browser/entrypoint.sh), which every window fills.
SCREEN = (1280, 800)
# The instance setting that holds the open session's id, so that a session left
# behind by a restart is ended at the next start.
SESSION_KEY = "browser_session"

# Chromium's reason for a navigation that failed, in chromedriver's message.
_NET_ERROR = re.compile(r"net::ERR_[A-Z0-9_]+")


class Availability(StrEnum):
    # Nothing has answered since Feedora started: nothing of it shows.
    ABSENT = "absent"
    READY = "ready"
    # It answered before and stopped: the System page says so.
    UNREACHABLE = "unreachable"
    # A sign-in is open (only in the status poll, sign_in.py).
    SIGNING_IN = "signing_in"


class BrowserError(Exception):
    """The browser didn't answer, or refused a command. `code` is WebDriver's
    error code when it refused, such as `timeout`, and `said` its message."""

    def __init__(self, message: str, code: str | None = None, said: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.said = said


class SessionGone(BrowserError):
    """The session named no longer exists."""


class Session:
    """An open WebDriver session; `Browser.session` opens and ends it."""

    def __init__(self, browser: "Browser", session_id: str) -> None:
        self._browser = browser
        self.id = session_id

    async def navigate(self, url: str) -> None:
        """Opens `url` as it is: the caller checks it with the SSRF guard first,
        and the page's address after it (architecture §7.6). A site Chromium
        can't load (refused, reset, a certificate error) raises Unreachable:
        the browser answered, the site didn't."""
        try:
            await self._command("POST", "/url", {"url": url})
        except BrowserError as error:
            reason = (
                _NET_ERROR.search(error.said) if error.code == "unknown error" else None
            )
            if reason is None:
                raise
            raise Unreachable(f"The page didn't load: {reason[0]}") from error

    async def current_url(self) -> str:
        return _text(await self._command("GET", "/url"))

    async def source(self) -> str:
        return _text(await self._command("GET", "/source"))

    async def execute(self, script: str) -> Any:
        """Runs `script` in the page, as WebDriver's synchronous script."""
        return await self._command(
            "POST", "/execute/sync", {"script": script, "args": []}
        )

    async def windows(self) -> list[str]:
        """Every window's handle, in the order they opened."""
        value = await self._command("GET", "/window/handles")
        if not isinstance(value, list) or not all(isinstance(h, str) for h in value):
            raise BrowserError("The browser gave no windows")
        return value

    async def switch_to(self, handle: str) -> None:
        await self._command("POST", "/window", {"handle": handle})

    async def cdp(self, command: str, params: dict[str, Any]) -> Any:
        """A Chrome DevTools command, through chromedriver's own endpoint."""
        return await self._command(
            "POST", "/goog/cdp/execute", {"cmd": command, "params": params}
        )

    async def network_events(self) -> list[Any]:
        """The DevTools network events since the last call, in a visitor's
        window (`Browser.session`)."""
        entries = await self._command("POST", "/se/log", {"type": "performance"})
        try:
            return [json.loads(entry["message"])["message"] for entry in entries]
        except (KeyError, TypeError, ValueError) as error:
            raise BrowserError("The browser gave no network log") from error

    async def _command(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        return await self._browser.call(method, f"/session/{self.id}{path}", body)


class Browser:
    def __init__(
        self,
        url: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        time_zone: Callable[[sqlite3.Connection], str] = lambda _db: "UTC",
    ) -> None:
        self.url = url.rstrip("/")
        # Feedora's time zone, read at each session: a change applies at the
        # next one.
        self._time_zone = time_zone
        self.availability = Availability.ABSENT
        # One session at a time, whatever opens it.
        self.lock = asyncio.Lock()
        self._client = httpx2.AsyncClient(
            timeout=httpx2.Timeout(COMMAND_TIMEOUT, connect=STATUS_TIMEOUT),
            follow_redirects=False,
            # On the compose network: never through an outbound proxy.
            trust_env=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def check(self) -> Availability:
        """Asks chromedriver whether it can open a session."""
        try:
            value = await self.call("GET", "/status", timeout=STATUS_TIMEOUT)
            ready = isinstance(value, dict) and value.get("ready") is True
        except BrowserError:
            ready = False
        if ready:
            if self.availability is not Availability.READY:
                log.info("The signed-in browser is ready")
            self.availability = Availability.READY
        elif self.availability is Availability.READY:
            log.warning("The signed-in browser stopped answering")
            self.availability = Availability.UNREACHABLE
        return self.availability

    async def watch(self, writer: sqlite3.Connection) -> None:
        """Checks the browser now and every `CHECK_INTERVAL`; while it answers,
        ends a session a restart or a lost answer left open."""
        while True:
            try:
                if await self.check() is Availability.READY and not self.lock.locked():
                    async with self.lock:
                        await self._end_left_behind(writer)
            except Exception:
                log.exception("Checking the signed-in browser failed")
            await asyncio.sleep(CHECK_INTERVAL)

    async def _end_left_behind(self, writer: sqlite3.Connection) -> None:
        """Ends the session whose id is stored, if any; called under the lock.
        A session that is already gone counts as ended."""
        left_behind = stored_json(writer, SESSION_KEY)
        if left_behind is None:
            return
        with contextlib.suppress(SessionGone):
            await self.call("DELETE", f"/session/{json.loads(left_behind)}")
        _forget_session(writer)

    @contextlib.asynccontextmanager
    async def session(
        self,
        writer: sqlite3.Connection,
        *,
        images: bool = False,
        visitor: bool = False,
        window: tuple[int, int] = SCREEN,
        page_load_timeout: float = 30.0,
        on_wait: Callable[[], None] | None = None,
        max_wait: float | None = None,
    ) -> AsyncGenerator[Session]:
        """Opens a session on the profile, waiting for any other one to end, and
        ends it on the way out. `on_wait` is called when it has to wait; past
        `max_wait` seconds of waiting it raises BrowserError `busy`.

        `visitor` opens a private window, signed in nowhere and forgotten at
        its end, and logs the network for `network_events`.

        Opening and ending run to their end even when the caller is cancelled:
        a session left open would keep the profile from every later one. Its id
        is stored while it is open, so one that still escapes is ended by the
        next session or the next check."""
        if self.lock.locked() and on_wait is not None:
            on_wait()
        try:
            await asyncio.wait_for(self.lock.acquire(), max_wait)
        except TimeoutError as e:
            raise BrowserError("The browser is busy", "busy") from e
        try:
            await self._end_left_behind(writer)
            capabilities = _capabilities(
                images, visitor, window, page_load_timeout, self._time_zone(writer)
            )
            opening = asyncio.ensure_future(self._open(writer, capabilities))
            try:
                session_id = await asyncio.shield(opening)
            except asyncio.CancelledError:
                # Ended as soon as it opens: no session outlives its caller.
                await asyncio.shield(
                    asyncio.ensure_future(self._end_opened(writer, opening))
                )
                raise
            try:
                yield Session(self, session_id)
            finally:
                await asyncio.shield(
                    asyncio.ensure_future(self._end(writer, session_id))
                )
        finally:
            self.lock.release()

    async def _end_opened(
        self, writer: sqlite3.Connection, opening: "asyncio.Future[str]"
    ) -> None:
        try:
            session_id = await opening
        except Exception:
            return
        await self._end(writer, session_id)

    async def _open(self, writer: sqlite3.Connection, capabilities: dict) -> str:
        value = await self.call("POST", "/session", capabilities)
        session_id = value.get("sessionId") if isinstance(value, dict) else None
        if not isinstance(session_id, str) or not session_id:
            raise BrowserError("The browser opened no session")
        _remember_session(writer, session_id)
        return session_id

    async def _end(self, writer: sqlite3.Connection, session_id: str) -> None:
        try:
            await self.call("DELETE", f"/session/{session_id}")
        except SessionGone:
            pass
        except BrowserError as e:
            # Its id stays stored: the next session or check ends it.
            log.warning(
                "The browser didn't end its session", extra={"fields": {"error": e}}
            )
            return
        _forget_session(writer)

    async def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float = COMMAND_TIMEOUT,
    ) -> Any:
        """A WebDriver command; returns its `value`."""
        data = bytearray()
        try:
            async with self._client.stream(
                method,
                f"{self.url}{path}",
                json=body if method == "POST" else None,
                timeout=timeout,
            ) as response:
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_ANSWER:
                        raise BrowserError("The page was too large", "too large")
        except httpx2.ConnectError as e:
            # Stopped: it says so now, not at the next check.
            if self.availability is Availability.READY:
                log.warning("The signed-in browser stopped answering")
                self.availability = Availability.UNREACHABLE
            raise BrowserError(f"The browser didn't answer: {type(e).__name__}") from e
        except httpx2.HTTPError as e:
            raise BrowserError(f"The browser didn't answer: {type(e).__name__}") from e
        try:
            if len(data) > ANSWER_ON_THREAD:
                answer = await on_parsing_thread(json.loads, bytes(data))
            else:
                answer = json.loads(data)
            value = answer["value"]
        except (ValueError, KeyError, TypeError) as e:
            raise BrowserError(f"The browser answered {response.status_code}") from e
        if response.status_code >= 400:
            error = value.get("error") if isinstance(value, dict) else None
            if error == "invalid session id":
                raise SessionGone("The browser has no such session")
            said = value.get("message") if isinstance(value, dict) else None
            raise BrowserError(
                f"The browser refused: {error or response.status_code}",
                error if isinstance(error, str) else None,
                said if isinstance(said, str) else "",
            )
        return value


def _capabilities(
    images: bool,
    visitor: bool,
    window: tuple[int, int],
    page_load_timeout: float,
    time_zone: str,
) -> dict[str, Any]:
    # Never headless: sites such as Reddit answer headless Chrome with a block
    # page. Every session is a window on the image's screen.
    # As the maintainer's own browser: no "controlled by automated test
    # software" bar in the sign-in window, and `navigator.webdriver` false.
    args = [
        f"--user-data-dir={PROFILE}",
        f"--window-size={window[0]},{window[1]}",
        "--disable-blink-features=AutomationControlled",
        # Feedora's own switch, which Chromium ignores: the image's launcher
        # sets TZ from it (browser/chromium-time-zone), so the browser runs in
        # Feedora's time zone.
        f"--feedora-time-zone={time_zone}",
    ]
    if not images:
        # A switch, for this session alone: a preference would be saved in
        # the profile and block images in the sign-in window too.
        args.append("--blink-settings=imagesEnabled=false")
    # Images allowed in the profile, undoing a block an earlier version saved.
    options: dict[str, Any] = {
        "binary": CHROMIUM,
        "args": args,
        "excludeSwitches": ["enable-automation"],
        "prefs": {"profile.managed_default_content_settings.images": 1},
    }
    wanted: dict[str, Any] = {
        "browserName": "chrome",
        "pageLoadStrategy": "normal",
        "timeouts": {"pageLoad": int(page_load_timeout * 1000)},
        # A dialog a page opens (`alert()`) closes at the next command, which
        # it would fail otherwise.
        "unhandledPromptBehavior": "dismiss",
        "goog:chromeOptions": options,
    }
    if visitor:
        args.append("--incognito")
        options["perfLoggingPrefs"] = {"enableNetwork": True, "enablePage": False}
        wanted["goog:loggingPrefs"] = {"performance": "ALL"}
    return {"capabilities": {"alwaysMatch": wanted}}


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise BrowserError("The browser gave no text")
    return value


def _remember_session(writer: sqlite3.Connection, session_id: str) -> None:
    with transaction(writer):
        store(writer, SESSION_KEY, session_id)


@contextlib.contextmanager
def keep_open_session(writer: sqlite3.Connection) -> Generator[None]:
    """Around emptying the database: keeps the id of a session the browser
    didn't end, which would hold the profile, so that the next check ends it."""
    left_behind = stored_json(writer, SESSION_KEY)
    try:
        yield
    finally:
        if left_behind is not None:
            _remember_session(writer, json.loads(left_behind))


def _forget_session(writer: sqlite3.Connection) -> None:
    with transaction(writer):
        forget(writer, SESSION_KEY)
