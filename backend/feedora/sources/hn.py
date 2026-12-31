# SPDX-License-Identifier: AGPL-3.0-only

"""Hacker News, read through the Algolia search API.

A pasted Hacker News page or hn.algolia.com search URL maps to one Algolia
query. The query is built again at each fetch, so a time window such as the
last 48 hours of `/best` moves with it. Points and comment counts are not read.
"""

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from feedora.core.http import Fetched, Fetcher, FetchError, Purpose
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry, one_line
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    NotAFeed,
    Polled,
    SourceUnreachable,
    UnsupportedUrl,
    is_web,
)

SITE = "news.ycombinator.com"
SEARCH = "hn.algolia.com"
API = "https://hn.algolia.com/api/v1"
# One page of hits per fetch. HN's own pages show 30 stories; the newest
# stories of a busy half hour fit too.
HITS = 50
HOUR = 3600
DAY = 24 * HOUR
SUPPORTED = (
    "Feedora reads these Hacker News URLs: news.ycombinator.com/ (or /news), "
    "/newest, /show, /ask, /best, and searches on hn.algolia.com."
)


@dataclass(frozen=True)
class Query:
    """One Algolia search, and the title of the source it reads."""

    title: str
    by_date: bool
    tags: str
    query: str = ""
    # The oldest creation time, as seconds back from now.
    max_age: int | None = None
    # Absolute creation times, for a custom date range.
    start: int | None = None
    end: int | None = None
    # Whether its stories rose to it, perhaps long after they were posted. Not
    # in the repr, which `source_key` stores.
    ranked: bool = field(default=False, repr=False)

    def url(self, now: float) -> str:
        filters = []
        if self.max_age is not None:
            filters.append(f"created_at_i>{int(now) - self.max_age}")
        if self.start is not None:
            filters.append(f"created_at_i>={self.start}")
        if self.end is not None:
            filters.append(f"created_at_i<={self.end}")
        params = {"tags": self.tags, "hitsPerPage": HITS}
        if self.query:
            params["query"] = self.query
        if filters:
            params["numericFilters"] = ",".join(filters)
        endpoint = "search_by_date" if self.by_date else "search"
        return f"{API}/{endpoint}?{urlencode(params)}"


# HN's pages, by path. Algolia's `search` without a query orders by points, so
# the front page keeps HN's order, Show and Ask take their newest posts, and
# Best takes the most-voted stories of the last 48 hours.
PAGES = {
    "/": Query("Hacker News", by_date=False, tags="front_page", ranked=True),
    "/news": Query("Hacker News", by_date=False, tags="front_page", ranked=True),
    "/newest": Query("Hacker News: newest", by_date=True, tags="story"),
    "/show": Query("Show HN", by_date=True, tags="show_hn"),
    "/ask": Query("Ask HN", by_date=True, tags="ask_hn"),
    "/best": Query(
        "Hacker News: best", by_date=False, tags="story", max_age=2 * DAY, ranked=True
    ),
}
# hn.algolia.com's `type` values that are stories. "all" also finds comments,
# which are no articles, so it reads stories only.
TYPES = {
    "story": "story",
    "all": "story",
    "show_hn": "show_hn",
    "ask_hn": "ask_hn",
    "launch_hn": "launch_hn",
    "job": "job",
    "poll": "poll",
}
DATE_RANGES = {
    "last24h": DAY,
    "pastWeek": 7 * DAY,
    "pastMonth": 30 * DAY,
    "pastYear": 365 * DAY,
}


def query(url: str) -> Query:
    """The Algolia search a pasted URL stands for. Raises UnsupportedUrl."""
    if not is_web(url):
        raise UnsupportedUrl(SUPPORTED)
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = _path(parts.path)
    if host == SITE and path in PAGES:
        return PAGES[path]
    if host == SEARCH and path == "/":
        return _search(parse_qs(parts.query))
    raise UnsupportedUrl(SUPPORTED)


def _path(path: str) -> str:
    """HN's own links have no trailing slash; a pasted one is forgiven."""
    return path.rstrip("/") or "/"


def _search(params: Mapping[str, list[str]]) -> Query:
    """The hn.algolia.com page's own parameters; the page number is ignored."""

    def param(name: str, default: str = "") -> str:
        return params.get(name, [default])[0].strip()

    kind = param("type", "story")
    if kind == "comment":
        raise UnsupportedUrl(f"Feedora reads stories, not comments. {SUPPORTED}")
    tags = TYPES.get(kind)
    if tags is None:
        raise UnsupportedUrl(f"Unknown search type {kind!r}. {SUPPORTED}")
    text = one_line(param("query"))
    date_range = param("dateRange", "all")
    start = end = None
    if date_range == "custom":
        start, end = _second(param("dateStart")), _second(param("dateEnd"))
        if start is None or end is None:
            raise UnsupportedUrl(f"A custom date range needs its dates. {SUPPORTED}")
    elif date_range != "all" and date_range not in DATE_RANGES:
        raise UnsupportedUrl(f"Unknown date range {date_range!r}. {SUPPORTED}")
    return Query(
        title=f"HN search: {text}" if text else "HN search",
        by_date=param("sort") == "byDate",
        tags=tags,
        query=text,
        max_age=DATE_RANGES.get(date_range),
        start=start,
        end=end,
    )


def _second(value: str) -> int | None:
    """A Unix time written as plain digits."""
    return int(value) if re.fullmatch(r"[0-9]{1,12}", value) else None


class HackerNews:
    name: Kind = "hn"
    default_icon = "hn"
    # The stories come from every site; the source's icon is Hacker News's.
    site_icons = True
    home: str | None = f"https://{SITE}/"
    # A story's text is its author's write-up (Show HN), not the linked page's.
    posts_own_text = True
    # A story links to its article's page.
    text_choice = True
    site = "Hacker News"
    enabled = True

    def accepts(self, url: str) -> bool:
        """Any http(s) URL of HN or of its search: `discover` refuses the
        unsupported ones with the supported ones. HN's own RSS feeds and its
        threads are left to the RSS kind, which reads the first and says what
        the second are."""
        if not is_web(url):
            return False
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        path = _path(parts.path)
        return host == SEARCH or (
            host == SITE and path != "/item" and not path.endswith("rss")
        )

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        search = query(url)
        try:
            fetched = await fetcher.fetch(search.url(time.time()), Purpose.FEED)
        except FetchError as error:
            raise SourceUnreachable(f"Could not reach Hacker News: {error}") from error
        if not fetched.ok:
            raise SourceUnreachable(f"Hacker News search answered {fetched.status}")
        return await on_parsing_thread(parse, fetched, url, search)

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        # The search API serves every client: it is never read as a browser.
        search = query(url)
        fetched = await fetcher.fetch(search.url(time.time()), Purpose.FEED, headers)
        if not fetched.ok:
            return Polled(fetched, None)
        return Polled(fetched, await on_parsing_thread(parse, fetched, url, search))

    def source_key(self, url: str) -> str:
        """The Algolia search: `/` and `/news`, or a search pasted from page 2,
        are one source."""
        return f"hn {replace(query(url), title='')!r}"


HN = HackerNews()


def parse(fetched: Fetched, url: str, search: Query) -> Feed:
    """An Algolia answer to `search` as a feed. Raises NotAFeed when it is none."""
    try:
        answer = json.loads(fetched.body)
    except (ValueError, UnicodeDecodeError) as error:
        raise NotAFeed(
            "Hacker News search answered something other than JSON"
        ) from error
    hits = answer.get("hits") if isinstance(answer, dict) else None
    if not isinstance(hits, list):
        raise NotAFeed("Hacker News search answered without hits")
    entries = tuple(e for hit in hits if isinstance(hit, dict) and (e := _entry(hit)))
    if hits and not entries:
        # Every search asks for stories alone: none readable is no empty list.
        raise NotAFeed("Hacker News search answered stories that can't be read")
    return Feed(url=url, title=search.title, entries=entries, by_arrival=search.ranked)


def item_entry(item: Mapping[str, Any]) -> Entry | None:
    """A story as Algolia's items API gives it, as the feed entry a search hit
    of it would be; None for an item that is no story, such as a comment."""
    return _entry(
        {
            "objectID": str(item.get("id", "")),
            "title": item.get("title"),
            "url": item.get("url"),
            "story_text": item.get("text"),
            "author": item.get("author"),
            "created_at_i": item.get("created_at_i"),
        }
    )


def _entry(hit: Mapping[str, Any]) -> Entry | None:
    item_id = _string(hit, "objectID")
    title = one_line(_string(hit, "title"))
    # Comments have no title; they are no articles.
    if not (item_id.isascii() and item_id.isdigit()) or not title:
        return None
    discussion = f"https://{SITE}/item?id={item_id}"
    link = _string(hit, "url")
    # Ask and Show posts without a link are read on HN, from their text.
    url = link if is_web(link) else discussion
    text = _string(hit, "story_text")
    return Entry(
        guid=item_id,
        url=url,
        title=title,
        author=_string(hit, "author") or None,
        published_at=_time(hit.get("created_at_i")),
        content=text if text.strip() else None,
        comments_url=discussion,
    )


def _string(hit: Mapping[str, Any], name: str) -> str:
    """A text field; any other value counts as missing."""
    value = hit.get(name)
    return value if isinstance(value, str) else ""


def _time(value: object) -> datetime | None:
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, OSError, ValueError):
        return None
