# SPDX-License-Identifier: AGPL-3.0-only

"""Google News, read as headlines through its RSS feeds.

Its pages are built in the browser, and Google answers a consent page instead
in Europe, but each topic, search or home page has its feed at the same path
under `/rss`. An article's link there is a Google News page that sends a
browser on to the publisher with JavaScript: no text to fetch from it, and its
feed text is only the headline and the publisher again. Following it through
Google's undocumented internal API is left alone: it changes without notice.
"""

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlsplit

from feedora.items.storage import Entry, one_line

HOST = "news.google.com"
# The pages that have a feed: the home page, a topic or one of its sections,
# a search.
_WITH_FEED = re.compile(r"/(?:home)?|/topics/[^/]{1,300}(?:/sections/[^/]{1,300})?")
_SEARCH = "/search"
# An article's address: in a feed, and on Google News's pages.
_ARTICLE = re.compile(r"/(?:rss/articles|articles|read)/[^/]+/?")


def _parts(url: str) -> SplitResult | None:
    """The parts of a Google News http(s) address, else None."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    return parts if parts.scheme in ("http", "https") and host == HOST else None


def feed_url(url: str) -> str | None:
    """The feed of the Google News page at `url`, with its query (language,
    region, search terms); None for any other address, a feed's included."""
    parts = _parts(url)
    if parts is None:
        return None
    path = parts.path.rstrip("/")
    if path == _SEARCH:
        if not any(term.strip() for term in parse_qs(parts.query).get("q", [])):
            return None
    elif not _WITH_FEED.fullmatch(path or "/"):
        return None
    path = "" if path in ("", "/home") else path
    query = f"?{parts.query}" if parts.query else ""
    return f"https://{HOST}/rss{path}{query}"


def is_page(url: str) -> bool:
    """Whether `url` is a Google News page, not a feed: one without a feed, such
    as a story's full coverage, is no source."""
    parts = _parts(url)
    return parts is not None and not re.match(r"/rss(?:/|$)", parts.path)


def is_article_link(url: str) -> bool:
    """Whether `url` is a Google News article address, which only a browser
    follows to the article."""
    parts = _parts(url)
    return parts is not None and bool(_ARTICLE.fullmatch(parts.path))


def headline(entry: Entry, raw: Mapping[str, Any]) -> Entry:
    """An entry linking to a Google News article: no feed text, its publisher
    as its author and out of its title ("Title - Publisher")."""
    source = raw.get("source") or {}
    publisher = (
        one_line(source.get("title") or "") if isinstance(source, Mapping) else ""
    )
    title = entry.title
    if publisher and title.endswith(f" - {publisher}"):
        title = title.removesuffix(f" - {publisher}").rstrip() or title
    return replace(entry, title=title, author=publisher or entry.author, content=None)
