"""The icon loop: each source shows its site's icon.

A source's icon is looked for in order: the icon or image its feed declares,
then the icon links of its site's page (largest first, none declared under
32 px), then the site's `/favicon.ico`. The first answer that is an image of at
most 100 KB is stored in the source, as given. The search is repeated every 30
days, and a search that finds nothing keeps the icon already stored. A kind
whose sources have no site of their own, such as Hacker News, always shows its
default icon.

Fetches run on the event loop, the page's parsing on the parsing thread.
"""

import asyncio
import json
import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from starlette.datastructures import State

from feedora.core.db import db_time
from feedora.core.http import Fetched, Fetcher, FetchError, Purpose, same_site
from feedora.core.jobs import Pass
from feedora.core.threads import on_parsing_thread
from feedora.sources.kinds import FetchedKind, SourceError, SourceKind, is_web
from feedora.sources.registry import BY_NAME, turned_off_kinds
from feedora.sources.rss import decode
from feedora.sources.web import AS_BROWSER_SQL

# The job's name, which Add and a new URL wake.
ICON_JOB = "icons"
REFRESH = timedelta(days=30)
# Sources handled in one pass; a longer backlog goes on in the next, at once.
PER_PASS = 20
# Page icon links declared smaller than this are not tried.
MIN_SIZE = 32
# The page's icon links tried, largest first, before `/favicon.ico`.
PAGE_ICONS = 2
# An apple-touch-icon without `sizes` is this size, by Apple's convention.
TOUCH_ICON_SIZE = 180
# A vector icon (`sizes="any"`, or SVG) counts as larger than any other.
ANY_SIZE = 1_000_000

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Icon:
    body: bytes
    type: str
    """The image type found in the body, which is what the icon is served as."""


# Leading bytes of the image formats that browsers show in <img>.
_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x00\x00\x01\x00", "image/x-icon"),
)
# An SVG document: an optional XML declaration, comments and doctype, then <svg>.
_SVG = re.compile(
    rb"\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*|<!doctype[^>]*>\s*)*<svg[\s>]",
    re.IGNORECASE | re.DOTALL,
)


def image_type(body: bytes) -> str | None:
    """The image type of a body, read from its content: servers often send icons
    with a wrong type, and a soft 404 page is no image."""
    for signature, media_type in _SIGNATURES:
        if body.startswith(signature):
            return media_type
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    if body[4:12] == b"ftypavif":
        return "image/avif"
    if _SVG.match(body.removeprefix(b"\xef\xbb\xbf")):
        return "image/svg+xml"
    return None


def page_icons(fetched: Fetched) -> list[str]:
    """The icon links in a page's head, largest first: a declared size under
    32 px is left out, and links of unknown size come after the others."""
    finder = _IconFinder()
    finder.feed(decode(fetched))
    finder.close()
    found: dict[str, int] = {}
    for href, size in finder.found:
        try:
            url = urljoin(fetched.url, href.strip())
        except ValueError:  # such as a broken IPv6 address
            continue
        if is_web(url) and (size is None or size >= MIN_SIZE):
            found[url] = max(found.get(url, 0), size or 0)
    # Stable: links of the same size keep the page's order.
    return sorted(found, key=lambda url: -found[url])


class _IconFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[str, int | None]] = []
        self._in_body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._in_body = True
        if tag != "link" or self._in_body:
            return
        values = {name: value or "" for name, value in attrs}
        rel = values.get("rel", "").lower().split()
        href = values.get("href", "")
        touch = "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel
        if not href or not (touch or "icon" in rel):
            return
        size = _size(values.get("sizes", ""))
        if size is None and values.get("type", "").lower() == "image/svg+xml":
            size = ANY_SIZE
        if size is None and touch:
            size = TOUCH_ICON_SIZE
        self.found.append((href, size))


def _size(sizes: str) -> int | None:
    """The largest side in a `sizes` attribute, such as "16x16 32x32"."""
    largest = None
    for size in sizes.lower().split():
        if size == "any":
            return ANY_SIZE
        if match := re.fullmatch(r"([0-9]{1,5})x([0-9]{1,5})", size):
            side = max(int(match[1]), int(match[2]))
            largest = max(largest or 0, side)
    return largest


async def find_icon(
    fetcher: Fetcher, kind: SourceKind, url: str, as_browser: bool = False
) -> Icon | None:
    """The icon of the source at `url`, or None when none of its candidates gave
    one. For a source read `as_browser`, what is on its site is asked as one."""
    tried: set[str] = set()

    def browser(other: str) -> bool:
        return as_browser and same_site(other, url)

    async def first_of(urls: list[str]) -> Icon | None:
        for icon_url in urls:
            if icon_url not in tried:
                tried.add(icon_url)
                if icon := await _icon_at(fetcher, icon_url, browser(icon_url)):
                    return icon
        return None

    site_url = None
    try:
        polled = await kind.fetch(fetcher, url, None, as_browser)
    except (FetchError, SourceError):
        polled = None
    if polled and polled.feed:
        site_url = polled.feed.site_url
        if polled.feed.icon_url and (icon := await first_of([polled.feed.icon_url])):
            return icon
    # The feed's own host when it names no site.
    page_url = site_url or _root(url)
    page = await _page(fetcher, page_url, browser(page_url))
    if page is not None:
        links = await on_parsing_thread(page_icons, page)
        if icon := await first_of([u for u in links if u not in tried][:PAGE_ICONS]):
            return icon
        page_url = page.url
    return await first_of([_root(page_url) + "favicon.ico"])


def _root(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}/"


async def _page(fetcher: Fetcher, url: str, as_browser: bool) -> Fetched | None:
    try:
        page = await fetcher.fetch(url, Purpose.PAGE, as_browser=as_browser)
    except FetchError:
        return None
    # A PDF's body is not downloaded.
    return page if 200 <= page.status < 300 and not page.pdf else None


async def _icon_at(fetcher: Fetcher, url: str, as_browser: bool) -> Icon | None:
    try:
        fetched = await fetcher.fetch(url, Purpose.ICON, as_browser=as_browser)
    except FetchError:  # including a body over 100 KB
        return None
    if not 200 <= fetched.status < 300:
        return None
    media_type = image_type(fetched.body)
    return Icon(fetched.body, media_type) if media_type else None


@dataclass(frozen=True)
class _Due:
    id: int
    kind: FetchedKind
    url: str
    as_browser: bool


# The kinds whose sources have an icon of their own, and the sources whose
# icon is looked for: gone ones are not.
_WITH_ICONS = tuple(kind.name for kind in BY_NAME.values() if kind.site_icons)
# Nor are those of a site turned off (§7.7), which is never asked.
_SEARCHED = (
    f"status != 'gone' AND kind IN ({', '.join('?' * len(_WITH_ICONS))})"
    " AND kind NOT IN (SELECT value FROM json_each(?))"
)


def _off() -> str:
    return json.dumps(turned_off_kinds())


class IconLoop:
    """The pass of the `icons` job, on the app's writer connection and shared
    fetcher; `now` is the clock."""

    def __init__(
        self, state: State, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._state = state
        self._now = now

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    async def run_pass(self) -> Pass:
        stale = db_time(self._now() - REFRESH)
        rows = self._db.execute(
            f"SELECT id, kind, url, {AS_BROWSER_SQL} FROM sources s WHERE {_SEARCHED}"
            " AND (icon_fetched_at IS NULL OR icon_fetched_at <= ?)"
            " ORDER BY icon_fetched_at IS NOT NULL, icon_fetched_at, id LIMIT ?",
            (*_WITH_ICONS, _off(), stale, PER_PASS + 1),
        ).fetchall()
        due = [_Due(*row) for row in rows]
        async with asyncio.TaskGroup() as group:
            for source in due[:PER_PASS]:
                group.create_task(self._refresh(source))
        if len(due) > PER_PASS:
            [backlog] = self._db.execute(
                f"SELECT count(*) FROM sources WHERE {_SEARCHED}"
                " AND (icon_fetched_at IS NULL OR icon_fetched_at <= ?)",
                (*_WITH_ICONS, _off(), stale),
            ).fetchone()
            return Pass(backlog=backlog, next_check=0)
        return Pass(next_check=self._until_next())

    def _until_next(self) -> float | None:
        row = self._db.execute(
            f"SELECT icon_fetched_at FROM sources WHERE {_SEARCHED}"
            " ORDER BY icon_fetched_at IS NOT NULL, icon_fetched_at LIMIT 1",
            (*_WITH_ICONS, _off()),
        ).fetchone()
        if row is None:
            return None
        if row[0] is None:
            return 0
        wait = datetime.fromisoformat(row[0]) + REFRESH - self._now()
        return max(wait.total_seconds(), 0.0)

    async def _refresh(self, source: _Due) -> None:
        """One source's search, whose failure is its own: a bug keeps the icon
        it has until the next search, rather than ending the pass."""
        try:
            icon = await find_icon(
                self._state.fetcher,
                BY_NAME[source.kind],
                source.url,
                bool(source.as_browser),
            )
        except Exception as error:
            log.error(
                "Source icon search failed",
                exc_info=error,
                extra={"fields": {"source": source.id}},
            )
            icon = None
        # Deleted, or given a new URL, while it was searched: the answer is
        # for no source.
        self._db.execute(
            "UPDATE sources SET icon = coalesce(?, icon),"
            " icon_type = coalesce(?, icon_type), icon_fetched_at = ?"
            " WHERE id = ? AND url = ?",
            (
                icon and icon.body,
                icon and icon.type,
                db_time(self._now()),
                source.id,
                source.url,
            ),
        )
