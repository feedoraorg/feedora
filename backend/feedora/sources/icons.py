# SPDX-License-Identifier: AGPL-3.0-only

"""The icon loop: each source shows its site's icon.

A source's icon is looked for in order: the icon or image its feed declares,
then the icon links of its site's page (largest first, none declared under
32 px), then the site's `/favicon.ico`. The first answer that is an image of at
most 100 KB is stored in the source, as given. The search is repeated every 30
days, and a search that finds nothing keeps the icon already stored. A source
that is paused, or whose last fetch failed, is searched once it is fetched
again.

A source on a platform, such as an X account or a subreddit, shows the
platform's own icon, which its home page gives: never the feed's image, such as
an account's picture. A kind whose sources have no site, such as a mail folder,
always shows its default icon.

Fetches run on the event loop, the page's parsing on the parsing thread.
"""

import asyncio
import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from starlette.datastructures import State

from feedora.ai.reddit import HOSTS as REDDIT_HOSTS
from feedora.core.db import db_time
from feedora.core.http import Fetched, Fetcher, FetchError, Purpose, same_site
from feedora.core.jobs import Pass, seconds_until
from feedora.core.threads import on_parsing_thread
from feedora.sources.kinds import FetchedKind, SourceError, SourceKind, is_web
from feedora.sources.registry import BY_NAME, turned_off_sources
from feedora.sources.rss import decode
from feedora.sources.web import AS_BROWSER_SQL, WEB

# The job's name, which Add and a new URL wake.
ICON_JOB = "icons"
REFRESH = timedelta(days=30)
# A pass looks at least this often for a source that is fetched again.
MAX_WAIT = timedelta(days=1)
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

# The platforms of the kinds that read any site: a source whose URL is on one of
# their hosts shows the platform's icon. Reddit's are pages read with rules.
_PLATFORMS = {host: "https://www.reddit.com/" for host in REDDIT_HOSTS}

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
# A comment ends at its first `-->` and nothing read is read again: a page of
# comments and no <svg> would else be tried in every way they can be grouped.
_SVG = re.compile(
    rb"\s*(?:<\?xml[^>]*>\s*)?(?:(?><!--.*?-->)\s*|<!doctype[^>]*>\s*)*+<svg[\s>]",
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


def platform(kind: SourceKind, url: str) -> str | None:
    """The home page of the platform the source at `url` is on, whose icon it
    shows, else None."""
    if kind.home is not None:
        return kind.home
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    return _PLATFORMS.get(host)


def preview_icon(kind: SourceKind, url: str) -> str | None:
    """The address of the icon Preview shows for the source at `url`, when it
    is on a platform: the feed's own image is not its icon."""
    home = platform(kind, url)
    return home and home + "favicon.ico"


class _Tries:
    """The icons tried in one search, each once; one on the source's site is
    asked as a browser for a source read as one, and any with `anywhere`."""

    def __init__(
        self, fetcher: Fetcher, url: str, as_browser: bool, anywhere: bool = False
    ) -> None:
        self._fetcher = fetcher
        self._url = url
        self._as_browser = as_browser
        self._anywhere = anywhere
        self._tried: set[str] = set()

    def browser(self, other: str) -> bool:
        return self._anywhere or (self._as_browser and same_site(other, self._url))

    def new(self, urls: list[str]) -> list[str]:
        return [url for url in urls if url not in self._tried]

    async def first_of(self, urls: list[str]) -> Icon | None:
        for icon_url in self.new(urls):
            self._tried.add(icon_url)
            if icon := await _icon_at(self._fetcher, icon_url, self.browser(icon_url)):
                return icon
        return None


async def find_icon(
    fetcher: Fetcher, kind: SourceKind, url: str, as_browser: bool = False
) -> Icon | None:
    """The icon of the source at `url`, or None when none of its candidates gave
    one. For a source read `as_browser`, what is on its site is asked as one."""
    if (home := platform(kind, url)) is not None:
        return await home_icon(fetcher, home, as_browser)
    # A page read without a feed may keep its icon on another host.
    tries = _Tries(fetcher, url, as_browser, anywhere=kind.name == WEB.name)
    site_url = None
    try:
        polled = await kind.fetch(fetcher, url, None, as_browser)
    except (FetchError, SourceError):
        polled = None
    if polled and polled.feed:
        site_url = polled.feed.site_url
        if polled.feed.icon_url and (
            icon := await tries.first_of([polled.feed.icon_url])
        ):
            return icon
    # The feed's own host when it names no site.
    page_url = site_url or _root(url)
    page = await _page(fetcher, page_url, tries.browser(page_url))
    if page is not None:
        links = await on_parsing_thread(page_icons, page)
        if icon := await tries.first_of(tries.new(links)[:PAGE_ICONS]):
            return icon
        page_url = page.url
    return await tries.first_of([_root(page_url) + "favicon.ico"])


async def home_icon(fetcher: Fetcher, home: str, as_browser: bool) -> Icon | None:
    """A platform's own icon: the icon links of its home page, when the page
    came from the platform's host (a consent or sign-in page elsewhere names
    another icon), then the home's `/favicon.ico`."""
    tries = _Tries(fetcher, home, as_browser)
    page = await _page(fetcher, home, tries.browser(home))
    if page is not None and _host(page.url) == _host(home):
        links = await on_parsing_thread(page_icons, page)
        if icon := await tries.first_of(links[:PAGE_ICONS]):
            return icon
    return await tries.first_of([home + "favicon.ico"])


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _root(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}/"


async def _page(fetcher: Fetcher, url: str, as_browser: bool) -> Fetched | None:
    try:
        page = await fetcher.fetch(url, Purpose.PAGE, as_browser=as_browser)
    except FetchError:
        return None
    # A PDF's body is not downloaded.
    return page if page.ok and not page.pdf else None


async def _icon_at(fetcher: Fetcher, url: str, as_browser: bool) -> Icon | None:
    try:
        fetched = await fetcher.fetch(url, Purpose.ICON, as_browser=as_browser)
    except FetchError:  # including a body over 100 KB
        return None
    if not fetched.ok:
        return None
    media_type = image_type(fetched.body)
    return Icon(fetched.body, media_type) if media_type else None


# A pass's searches of platform homes, by home and whether asked as a browser.
_Homes = dict[tuple[str, bool], "asyncio.Future[Icon | None]"]


@dataclass(frozen=True)
class _Due:
    id: int
    kind: FetchedKind
    url: str
    as_browser: bool


# The kinds whose sources have an icon of their own, and the sources whose
# icon is looked for: those being fetched, whose site doesn't refuse them.
_WITH_ICONS = tuple(kind.name for kind in BY_NAME.values() if kind.site_icons)
# Nor are those of a site turned off (§7.7), which is never asked.
_SEARCHED = (
    "status = 'active' AND error_count = 0"
    f" AND kind IN ({', '.join('?' * len(_WITH_ICONS))})"
    " AND id NOT IN (SELECT value FROM json_each(?))"
)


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
            (*_WITH_ICONS, turned_off_sources(self._db), stale, PER_PASS + 1),
        ).fetchall()
        due = [_Due(*row) for row in rows]
        homes: _Homes = {}
        async with asyncio.TaskGroup() as group:
            for source in due[:PER_PASS]:
                group.create_task(self._refresh(source, homes))
        if len(due) > PER_PASS:
            [backlog] = self._db.execute(
                f"SELECT count(*) FROM sources WHERE {_SEARCHED}"
                " AND (icon_fetched_at IS NULL OR icon_fetched_at <= ?)",
                (*_WITH_ICONS, turned_off_sources(self._db), stale),
            ).fetchone()
            return Pass(backlog=backlog, next_check=0)
        return Pass(next_check=self._until_next())

    def _until_next(self) -> float:
        row = self._db.execute(
            f"SELECT icon_fetched_at FROM sources WHERE {_SEARCHED}"
            " ORDER BY icon_fetched_at IS NOT NULL, icon_fetched_at LIMIT 1",
            (*_WITH_ICONS, turned_off_sources(self._db)),
        ).fetchone()
        longest = MAX_WAIT.total_seconds()
        if row is None:
            return longest
        if row[0] is None:
            return 0
        due = datetime.fromisoformat(row[0]) + REFRESH
        return min(seconds_until(due, self._now()), longest)

    async def _refresh(self, source: _Due, homes: _Homes) -> None:
        """One source's search, whose failure is its own: a bug keeps the icon
        it has until the next search, rather than ending the pass. A platform's
        home is searched once in a pass, for all its sources."""
        fetcher = self._state.fetcher
        kind = BY_NAME[source.kind]
        as_browser = bool(source.as_browser)
        try:
            if (home := platform(kind, source.url)) is not None:
                key = (home, as_browser)
                if key not in homes:
                    homes[key] = asyncio.ensure_future(
                        home_icon(fetcher, home, as_browser)
                    )
                icon = await asyncio.shield(homes[key])
            else:
                icon = await find_icon(fetcher, kind, source.url, as_browser)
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
