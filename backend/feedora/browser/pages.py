"""Reading a page through the signed-in browser (architecture §7.6): for the
fetch of a source read through it, and for its analysis.

The browser loads the page as a person's browser would, signed in, with its
scripts: what it shows is read once it holds what the caller waits for. Only
the first screen is read; nothing is scrolled or clicked. The page's address
passes the SSRF guard before the load and after it, and the string the
guard returns is the one opened.
"""

import asyncio
import sqlite3
import time
from collections.abc import Awaitable, Callable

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

Check = Callable[[str], Awaitable[str]]
# What a load that failed leaves the browser on, rather than a page.
_NO_PAGE = ("about:blank", "chrome-error:")


async def read_page(
    browser: Browser,
    writer: sqlite3.Connection,
    url: str,
    counts: Callable[[bytes], Awaitable[int]],
    check: Check = check_public_url,
    max_wait: float | None = None,
    on_wait: Callable[[bool], None] | None = None,
) -> Fetched:
    """The page at `url` as the browser shows it, as a fetched page: its
    address after the load, status 200 and no headers (WebDriver gives
    neither). `counts` counts what the caller looks for on the page as shown
    so far (the rules' articles, or links), and the page is read once that
    count stops growing (`_shown`). Waiting for the browser over `max_wait`
    seconds raises BrowserError `busy`; `on_wait(True)` is called when it
    has to wait, and `on_wait(False)` once its session opens. Only the first
    5 MB of the page are read, as for a fetched page. Raises BlockedAddress,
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
        body = await _shown(session.source, counts)
        address = await _check_shown(session, check)
    return Fetched(
        url=address,
        status=200,
        headers=httpx2.Headers({"Content-Type": "text/html; charset=utf-8"}),
        body=body,
    )


async def _check_shown(session: Session, check: Check) -> str:
    """The address the browser shows, once it passes the guard."""
    address = await session.current_url()
    if address.startswith(_NO_PAGE):
        raise Unreachable("The page didn't load")
    return await check(address)


async def _shown(
    source: Callable[[], Awaitable[str]], counts: Callable[[bytes], Awaitable[int]]
) -> bytes:
    """The page's first 5 MB once, `SETTLE` seconds at least after its load,
    `counts` found the same number, more than none, `STEADY_READS` reads in a
    row; or as they are after `SHOW_TIMEOUT`."""
    start = time.monotonic()
    counted: list[int] = []
    while True:
        body = _capped(await source())
        counted.append(await counts(body))
        last = counted[-STEADY_READS:]
        steady = len(last) == STEADY_READS and last[0] > 0 and len(set(last)) == 1
        elapsed = time.monotonic() - start
        if (steady and elapsed >= SETTLE) or elapsed >= SHOW_TIMEOUT:
            return body
        await asyncio.sleep(POLL_INTERVAL)


def _capped(page: str) -> bytes:
    """The page's first 5 MB as UTF-8, cut between two characters."""
    cap = BODY_CAPS[Purpose.PAGE]
    # No character takes more than 4 bytes: the slice bounds what is encoded.
    # A page's script can leave a lone surrogate in it, which UTF-8 can't hold.
    encoded = page[:cap].encode("utf-8", "replace")
    return encoded[:cap].decode("utf-8", "ignore").encode()
