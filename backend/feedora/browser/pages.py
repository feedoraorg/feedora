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
# What an analysis waits after the load, with no rules to wait for yet.
SETTLE = 3.0

Check = Callable[[str], Awaitable[str]]
# What a load that failed leaves the browser on, rather than a page.
_NO_PAGE = ("about:blank", "chrome-error:")


async def read_page(
    browser: Browser,
    writer: sqlite3.Connection,
    url: str,
    shows: Callable[[bytes], Awaitable[bool]] | None = None,
    check: Check = check_public_url,
    max_wait: float | None = None,
) -> Fetched:
    """The page at `url` as the browser shows it, as a fetched page: its
    address after the load, status 200 and no headers (WebDriver gives
    neither). `shows` tells when the page holds what the caller looks for;
    without it the page gets `SETTLE` seconds after its load. Waiting for the
    browser over `max_wait` seconds raises BrowserError `busy`. Only the first
    5 MB of the page are read, as for a fetched page. Raises BlockedAddress,
    Unreachable or BrowserError."""
    target = await check(url)
    async with browser.session(writer, max_wait=max_wait) as session:
        try:
            await session.navigate(target)
        except BrowserError as error:
            # A page that never ends loading (a stream, an ad) can still show
            # its list: what it shows is read, and judged, as any other.
            if error.code != "timeout":
                raise
        await _check_shown(session, check)
        if shows is None:
            await asyncio.sleep(SETTLE)
            body = _capped(await session.source())
        else:
            body = await _shown(session.source, shows)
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
    source: Callable[[], Awaitable[str]], shows: Callable[[bytes], Awaitable[bool]]
) -> bytes:
    """The page's first 5 MB once `shows` finds them complete, or as they are
    after `SHOW_TIMEOUT`."""
    end = time.monotonic() + SHOW_TIMEOUT
    while True:
        body = _capped(await source())
        if await shows(body) or time.monotonic() >= end:
            return body
        await asyncio.sleep(POLL_INTERVAL)


def _capped(page: str) -> bytes:
    """The page's first 5 MB as UTF-8, cut between two characters."""
    cap = BODY_CAPS[Purpose.PAGE]
    # No character takes more than 4 bytes: the slice bounds what is encoded.
    # A page's script can leave a lone surrogate in it, which UTF-8 can't hold.
    encoded = page[:cap].encode("utf-8", "replace")
    return encoded[:cap].decode("utf-8", "ignore").encode()
