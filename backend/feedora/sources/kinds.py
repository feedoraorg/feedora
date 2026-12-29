# SPDX-License-Identifier: AGPL-3.0-only

"""The `SourceKind` protocol: what each kind of source provides."""

import re
import sqlite3
from collections.abc import Awaitable, Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit

from feedora.browser.webdriver import Browser
from feedora.core.http import Fetched, Fetcher, mask_url
from feedora.items.storage import Entry

# How sources are listed, as in the sidebar: Saved pages first, then by name.
SOURCE_ORDER = (
    "s.kind != 'pages', coalesce(s.custom_title, s.title) COLLATE NOCASE, s.id"
)


@dataclass(frozen=True)
class Feed:
    """A source's feed, parsed."""

    url: str
    """The URL to store for the source: the one requested, before redirects."""
    title: str
    entries: tuple[Entry, ...]
    icon_url: str | None = None
    """The https icon or logo the feed declares, if any."""
    site_url: str | None = None
    """The web site the feed is for, whose page declares the site's icons."""
    as_browser: bool = False
    """Whether the site refused Feedora's identity and answered a browser's."""
    by_arrival: bool = False
    """Whether it ranks what others posted earlier, such as a front page: its
    new articles are listed at their arrival, not their date (§6)."""
    answer: Fetched | None = None
    """The answer it was read from, without its body, for a kind whose Add
    stores what it gave."""


@dataclass(frozen=True)
class FeedLink:
    """One of several feeds found on a page, for the user to pick from."""

    url: str
    title: str | None


@dataclass(frozen=True)
class Polled:
    """The answer to a fetch of a source: parsed when its status is 2xx."""

    fetched: Fetched
    feed: Feed | None
    moved_to: str | None = None
    """The URL to store for the source from now on, after a permanent redirect."""
    signed_in: bool = False
    """Read through the signed-in browser with articles and no link to sign in
    (architecture §7.6, Signed out)."""
    needs_browser: bool = False
    """Read through the browser because the site's page came empty."""


class SourceError(Exception):
    """The URL gives no usable source. The message can be shown to the user."""


class NoFeedFound(SourceError):
    pass


class IsThread(NoFeedFound):
    """A discussion thread, which can be saved as an article. The message
    names its site."""


class NotAFeed(SourceError):
    """A source's URL answered with something that isn't its feed."""


class PageChanged(NotAFeed):
    """A site changed its page: its data isn't where it was (§7.7)."""


# What reads a source through the browser, given the writer its session is
# recorded on and how many seconds it may wait for the browser. Raises
# SourceError, FetchError or BrowserError.
Browse = Callable[[Browser, sqlite3.Connection, float | None], Awaitable[Feed]]


class NeedsBrowser(SourceError):
    """A site's page came empty, its scripts loading what it shows: `browse`
    reads it through the browser (§7.2, X)."""

    def __init__(self, site: str, browse: Browse) -> None:
        super().__init__(
            f"{site} is read through the signed-in browser, which isn't reachable"
        )
        self.browse = browse


class SourceUnreachable(SourceError):
    """The URL could not be fetched, or answered with an error status."""


class SourceRefused(SourceUnreachable):
    """The site refuses feed readers: it answered 403 to every identity tried."""


class SourceDown(SourceUnreachable):
    """No answer, or a server error: the URL may work later."""


class SourceBusy(SourceDown):
    """The site answered 429: it takes no more requests from Feedora for now."""


class SiteTurnedOff(SourceError):
    """A URL of a site this version turned off; the message names the site."""


class MailLoginRefused(SourceError):
    """The mail server refused the user name or password."""


class MailNoFolder(SourceError):
    """The mailbox has no folder of that name."""


class UnsupportedUrl(SourceError):
    """A URL of a known site that maps to no source; the message lists the forms
    that do."""


# The kinds a pasted URL can be, and filter rules can be limited to.
Kind = Literal["rss", "hn", "youtube", "x", "facebook", "mail"]
# The kinds that are fetched: those, and a page read with rules (web.py).
FetchedKind = Literal["rss", "hn", "youtube", "x", "facebook", "mail", "web"]
# The values of `sources.kind`: those, and the one Saved pages source (pages/).
StoredKind = Literal["rss", "hn", "youtube", "x", "facebook", "mail", "web", "pages"]


class SourceKind(Protocol):
    @property
    def name(self) -> FetchedKind:
        """The value of `sources.kind`."""
        ...

    default_icon: str
    """The frontend icon shown for a source of this kind that has none."""
    site_icons: bool
    """Whether its sources show their site's icon, else always the default one."""
    home: str | None
    """The home page of the one platform all its sources are on, whose own
    icon they all show (§7.4); None when each source has a site of its own."""
    posts_own_text: bool
    """Whether an entry's text is its post's own words, such as a Show HN
    write-up, which is the article's text, rather than an excerpt of the page
    it links to."""

    text_choice: bool
    """Whether its sources offer the Article text choice: an entry links to a
    page whose text can be read instead of the feed's (§7.7)."""

    site: str
    """The site it reads, as messages name it."""
    enabled: bool
    """False when this version turns the site off, for a legal issue or a site
    that broke: its addresses are refused and its sources never due (§7.7).
    Set in a release only, never by a setting."""

    def accepts(self, url: str) -> bool:
        """Whether a pasted URL is for this kind."""
        ...

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        """The source a pasted URL leads to, or the feeds to choose from when there
        are several. Raises SourceError."""
        ...

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        """One fetch of a source's stored URL, `as_browser` for a source whose
        site refuses Feedora's identity. Raises FetchError when no response came,
        NotAFeed when a 2xx response can't be parsed."""
        ...

    def source_key(self, url: str) -> str:
        """Equal for the URLs of this kind that read the same source, so a source
        is added only once. Raises SourceError for a URL that maps to none."""
        ...


@contextmanager
def web_address(url: str) -> Generator[None]:
    """Around a kind's `url_key` of the pasted `url`: one that is no web
    address is refused as such."""
    try:
        yield
    except ValueError as error:
        raise UnsupportedUrl(f"{mask_url(url)} is not a web address") from error


def key_of(kind: SourceKind, url: str) -> str | None:
    """The URL's `source_key` as stored, None for one that maps to no source."""
    try:
        return kind.source_key(url)
    except SourceError:
        return None


# What starts an address typed without its scheme: a host name with a dot, such
# as `example.com` or `blog.example.co.uk:8443`, then a path, query or nothing.
_BARE_HOST = re.compile(
    r"[^\W_](?:[\w-]*[^\W_])?(?:\.[^\W_](?:[\w-]*[^\W_])?)+(?::\d+)?"
)


def with_scheme(text: str) -> str:
    """A pasted address, with `https://` added when it is typed without a scheme,
    such as `simonwillison.net` or `example.com/feed`, and a `feed:` address
    as browsers' subscribe buttons write it read as a web address
    (`feed://example.com/rss`, `feed:https://example.com/rss`); anything else
    as given."""
    if text[:5].lower() == "feed:":
        rest = text[5:]
        if rest.startswith("//"):
            return f"https:{rest}"
        if rest[:8].lower() == "https://" or rest[:7].lower() == "http://":
            return rest
    if "://" in text or any(c.isspace() for c in text):
        return text
    host = re.split(r"[/?#]", text, maxsplit=1)[0]
    return f"https://{text}" if _BARE_HOST.fullmatch(host) else text


def is_web(url: str) -> bool:
    """Whether a URL is an http(s) URL with a host."""
    try:
        parts = urlsplit(url)
    except ValueError:  # such as a broken IPv6 address
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)
