# SPDX-License-Identifier: AGPL-3.0-only

"""Reading a page through the signed-in browser (architecture §7.6): for the
fetch of a source read through it, for its analysis, and for the answers the
page's own scripts get, when the page holds nothing itself (`read_answers`).

The browser loads the page as a person's browser would, signed in, with its
scripts: what it shows is read once it holds what the caller waits for, then
once more after one scroll to its end, which loads the rest of a list such as
a subreddit's; nothing else is scrolled or clicked. The page's address passes
the SSRF guard before the load and after it, and the string the guard returns
is the one opened.
"""

import asyncio
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from feedora.browser.webdriver import Browser, BrowserError, Session
from feedora.core.http import (
    BODY_CAPS,
    Fetched,
    Purpose,
    Unreachable,
    check_public_url,
)

# How long a page may take to show what is waited for, after its load.
SHOW_TIMEOUT = 15.0
POLL_INTERVAL = 1.0
# The least a page gets after its load: a list's first items can be in the
# page as served (Reddit's first 3 posts) and the rest come by script after.
SETTLE = 3.0
# How many reads in a row must count the same, more than none, for the page
# to be shown whole.
STEADY_READS = 3
# Scrolls the page to its end, where a list loads its next items: signed out,
# Reddit shows 3 posts until then, 27 after.
SCROLL_TO_END = "window.scrollTo(0, document.documentElement.scrollHeight)"

# How many answers of a page's scripts are read at most.
MAX_ANSWERS = 50

Check = Callable[[str], Awaitable[str]]
# What a load that failed leaves the browser on, rather than a page.
_NO_PAGE = ("about:blank", "chrome-error:")
# The error Chromium's own page names (`ERR_EMPTY_RESPONSE`).
_ERROR_NAME = re.compile(r"\bERR_[A-Z0-9_]{1,60}\b")


async def read_page(
    browser: Browser,
    writer: sqlite3.Connection,
    url: str,
    counts: Callable[[bytes], Awaitable[int]],
    check: Check = check_public_url,
    max_wait: float | None = None,
    on_wait: Callable[[bool], None] | None = None,
    served_whole: bool = False,
) -> Fetched:
    """The page at `url` as the browser shows it, as a fetched page: its
    address after the load, status 200 and no headers (WebDriver gives
    neither). `counts` counts what the caller looks for on the page as shown
    so far (the rules' articles, or links), and the page is read once that
    count stops growing (`_shown`). Waiting for the browser over `max_wait`
    seconds raises BrowserError `busy`; `on_wait(True)` is called when it
    has to wait, and `on_wait(False)` once its session opens. Only the first
    5 MB of the page are read, as for a fetched page. A page `served_whole`,
    never built by script (a thread's JSON), is read as soon as `counts`
    finds anything on it, without a scroll. Raises BlockedAddress,
    Unreachable or BrowserError."""
    target = await check(url)
    waited = False

    def waits() -> None:
        nonlocal waited
        waited = True
        if on_wait is not None:
            on_wait(True)

    async with browser.session(writer, max_wait=max_wait, on_wait=waits) as session:
        if waited and on_wait is not None:
            on_wait(False)
        try:
            await session.navigate(target)
        except BrowserError as error:
            # A page that never ends loading (a stream, an ad) can still show
            # its list: what it shows is read, and judged, as any other.
            if error.code != "timeout":
                raise
        await _check_shown(session, check)
        body, read_at = await _shown(session, counts, served_whole)
        await _check_shown(session, check)
        # Where the body was read, which a script may have left since.
        address = await check(read_at)
    return shown_page(address, body)


def shown_page(url: str, body: bytes) -> Fetched:
    """What the browser showed at `url`, as a fetched page."""
    return Fetched(
        url=url,
        status=200,
        headers=httpx2.Headers({"Content-Type": "text/html; charset=utf-8"}),
        body=body,
    )


async def read_answers(
    browser: Browser,
    writer: sqlite3.Connection,
    url: str,
    wanted: re.Pattern[str],
    enough: Callable[[list[str]], Awaitable[bool]],
    check: Check = check_public_url,
    max_wait: float | None = None,
) -> list[str]:
    """What the scripts of the page at `url` were answered from the addresses
    that `wanted` matches, in the order they asked, as a visitor signed in
    nowhere: once `enough` says so of them, or as they are after
    `SHOW_TIMEOUT`. Only what the page asked for itself is read. Raises
    BlockedAddress, Unreachable or BrowserError, `busy` past `max_wait`
    seconds of waiting for the browser."""
    target = await check(url)
    async with browser.session(writer, visitor=True, max_wait=max_wait) as session:
        try:
            await session.navigate(target)
        except BrowserError as error:
            # As `read_page`: a page that never ends loading has its answers.
            if error.code != "timeout":
                raise
        await _check_shown(session, check)
        start = time.monotonic()
        # By request, None until its answer has come whole.
        answers: dict[str, str | None] = {}
        while True:
            for event in await session.network_events():
                await _take(session, event, wanted, answers)
            come = [body for body in answers.values() if body is not None]
            if await enough(come) or time.monotonic() - start >= SHOW_TIMEOUT:
                break
            await asyncio.sleep(POLL_INTERVAL)
        await _check_shown(session, check)
    return come


async def _take(
    session: Session,
    event: Any,
    wanted: re.Pattern[str],
    answers: dict[str, str | None],
) -> None:
    """Notes in `answers` a request that `wanted` matches, and its body once
    it has come."""
    match event:
        case {
            "method": "Network.responseReceived",
            "params": {
                "requestId": str(request),
                "type": "Fetch" | "XHR",
                "response": {"url": str(address), "status": 200},
            },
        } if wanted.match(address) and len(answers) < MAX_ANSWERS:
            answers.setdefault(request, None)
        case {
            "method": "Network.loadingFinished",
            "params": {"requestId": str(request)},
        } if request in answers:
            try:
                body = await session.cdp(
                    "Network.getResponseBody", {"requestId": request}
                )
            except BrowserError as error:
                # Chromium may have dropped it: the others are read.
                if error.code is None:
                    raise
                return
            if isinstance(body, dict) and isinstance(body.get("body"), str):
                answers[request] = body["body"]


async def _check_shown(session: Session, check: Check) -> str:
    """The address the browser shows, once it passes the guard."""
    return await check(await loaded(session))


async def loaded(session: Session) -> str:
    """The address the browser shows, unless the load failed and left it on
    no page or on Chromium's own error page: Unreachable, naming the error
    that page shows."""
    address = await session.current_url()
    if not address.startswith(_NO_PAGE):
        return address
    named = _ERROR_NAME.search(_capped(await session.source()).decode())
    raise Unreachable(
        "The page didn't load" + (f": {named[0]}" if named is not None else "")
    )


async def _shown(
    session: Session,
    counts: Callable[[bytes], Awaitable[int]],
    served_whole: bool = False,
) -> tuple[bytes, str]:
    """The page's first 5 MB, and the address it was read at, once,
    `SETTLE` seconds at least after its load, `counts` found the same number,
    more than none, `STEADY_READS` reads in a row at one address, then again
    after one scroll to its end; or as they are after `SHOW_TIMEOUT`. A page
    that moves by script (a challenge that leads back to the page) is
    counted, and scrolled, again where it lands."""
    start = time.monotonic()
    counted: list[int] = []
    address, scrolled = None, False
    while True:
        shown_at = await session.current_url()
        if shown_at != address:
            address, counted, scrolled = shown_at, [], False
        body = _capped(await session.source())
        counted.append(await counts(body))
        if served_whole and counted[-1] > 0:
            return body, shown_at
        last = counted[-STEADY_READS:]
        steady = len(last) == STEADY_READS and last[0] > 0 and len(set(last)) == 1
        elapsed = time.monotonic() - start
        if (steady and elapsed >= SETTLE and scrolled) or elapsed >= SHOW_TIMEOUT:
            return body, shown_at
        if steady and elapsed >= SETTLE:
            scrolled, counted = True, []
            await _scroll_to_end(session)
        await asyncio.sleep(POLL_INTERVAL)


async def _scroll_to_end(session: Session) -> None:
    """Scrolls the page to its end; a page whose script refuses it (it
    replaced `window.scrollTo`) is read as it is."""
    try:
        await session.execute(SCROLL_TO_END)
    except BrowserError as error:
        if error.code != "javascript error":
            raise


def _capped(page: str) -> bytes:
    """The page's first 5 MB as UTF-8, cut between two characters."""
    cap = BODY_CAPS[Purpose.PAGE]
    # No character takes more than 4 bytes: the slice bounds what is encoded.
    # A page's script can leave a lone surrogate in it, which UTF-8 can't hold.
    encoded = page[:cap].encode("utf-8", "replace")
    return encoded[:cap].decode("utf-8", "ignore").encode()
