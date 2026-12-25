"""The `web` kind: a page that lists articles and has no feed, read with the
rules an AI model wrote once for it (`rules.py`). No model is called here.

A pasted URL never gives a `web` source: one is stored with its rules once an
analysis of the page was approved. Each fetch asks the page as a page,
conditionally, and reads its articles with the rules. When every article of
the page is new and the source has articles already, the list moved on by
more than a page since the last fetch: its next pages are read too, until one
holds a known article, `MAX_PAGES` at most.
"""

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

from trafilatura.utils import load_html

from feedora.browser.pages import Check, read_page
from feedora.browser.webdriver import Browser
from feedora.core.db import db_time
from feedora.core.http import (
    REFUSED,
    Fetched,
    Fetcher,
    FetchError,
    Purpose,
    check_public_url,
    link_base,
    mask_url,
    same_site,
)
from feedora.core.threads import on_parsing_thread
from feedora.items.access import challenge_page
from feedora.items.urls import url_key
from feedora.sources import rules
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    FetchedKind,
    NotAFeed,
    Polled,
    UnsupportedUrl,
    key_of,
)
from feedora.sources.rss import MAX_ENTRIES
from feedora.sources.rules import Listing, PageTooLarge, RuleError, Rules
from feedora.sources.skeleton import (
    asks_for_a_password,
    has_links,
    links_to_sign_in,
    login_address,
    says_blocked,
)

MAX_PAGES = 3
# The page changed once this many fetches in a row found no article, the
# first of them at least this long ago: a list may be empty for a while.
BROKEN_FETCHES = 3
BROKEN_AFTER = timedelta(hours=24)
NAME: FetchedKind = "web"


class Web:
    name = NAME
    default_icon = "globe"
    site_icons = True
    home: str | None = None
    posts_own_text = False
    # Its articles' text comes as its rules and page give it (§11.9).
    text_choice = False
    site = "Pages read with rules"
    enabled = True

    def accepts(self, url: str) -> bool:
        """Never: a page becomes a source through its analysis, not by its
        address alone."""
        return False

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        raise UnsupportedUrl(f"{mask_url(url)} is read with rules, not as a feed")

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        """The page alone, which names no site or icon of its own: its
        articles are read by `poll`, with the source's rules."""
        fetched = await _get(fetcher, url, headers, as_browser)
        return Polled(fetched, None, moved_to=fetched.moved_to)

    def opml_url(self, url: str) -> str:
        return url

    def source_key(self, url: str) -> str:
        """The page, whatever its rules: two lists of one page are told
        apart by the articles they find (`page_rules`)."""
        try:
            return url_key(url)
        except ValueError as error:
            raise UnsupportedUrl(f"{mask_url(url)} is not a web address") from error


WEB = Web()

# Whether the source `s` is read through the signed-in browser.
VIA_BROWSER_SQL = "s.id IN (SELECT source_id FROM source_rules WHERE via_browser)"
# Whether the source `s` has its site asked as a browser when Feedora fetches
# from it itself (an icon, Re-fetch article): one that refuses feed readers,
# or one read through the signed-in browser, whose site never sees Feedora's
# own identity (architecture §7.6).
AS_BROWSER_SQL = f"(s.as_browser OR {VIA_BROWSER_SQL})"


@dataclass(frozen=True)
class Known:
    """What a source holds already, which decides whether a fetch reads the
    list's next pages."""

    any: bool
    """Whether the source has an article."""
    has: Callable[[str], bool]
    """Whether it has the article with this guid."""


async def poll(
    fetcher: Fetcher,
    url: str,
    found: Rules,
    known: Known,
    headers: Mapping[str, str] | None = None,
    as_browser: bool = False,
) -> Polled:
    """One fetch of a `web` source. Raises FetchError when no response came,
    NotAFeed when the page can't be read with the rules."""
    fetched = await _get(fetcher, url, headers, as_browser)
    # A source keeps its address, wherever the page moved: the rules were
    # written for it, and a move may lead to a page without any article.
    if not fetched.ok:
        return Polled(fetched, None)
    listing = await _listing(fetched, found, url)
    entries = {entry.guid: entry for entry in listing.entries}
    # Links come without the source's user and password (`link_base`).
    seen = {link_base(fetched.url)}
    for _ in range(MAX_PAGES - 1):
        behind = known.any and listing.entries
        if not behind or any(known.has(entry.guid) for entry in listing.entries):
            break
        # A list goes on within its site, and never in a circle.
        more = listing.next_url
        if more is None or more in seen or not same_site(more, fetched.url):
            break
        seen.add(more)
        try:
            page = await _get(fetcher, _signed(more, url), None, fetched.as_browser)
            # A redirect off the site ends the list as a link off it does.
            if not page.ok or not same_site(page.url, fetched.url):
                break
            listing = await _listing(page, found, more)
        except (FetchError, NotAFeed):
            # A catch-up is a best effort: what the pages before gave is
            # stored, and the articles further back are not asked for again.
            break
        for entry in listing.entries:
            entries.setdefault(entry.guid, entry)
    feed = Feed(
        url=url,
        title=urlsplit(fetched.url).hostname or url,
        entries=tuple(entries.values())[:MAX_ENTRIES],
    )
    return Polled(fetched, feed)


class BotCheck(NotAFeed):
    """The page read through the browser was a bot check, or showed no list
    where the rules found one before: the site is left alone a while."""


class SignedOut(NotAFeed):
    """The page read through the browser asked to sign in again: the site
    signed the browser out (architecture §7.6)."""


async def poll_browser(
    browser: Browser,
    writer: sqlite3.Connection,
    url: str,
    found: Rules,
    check: Check = check_public_url,
    signed_in_seen: bool = False,
) -> Polled:
    """One fetch of a `web` source read through the signed-in browser
    (architecture §7.6): its first screen only, never its next pages. Once
    the source was `signed_in_seen`, a link to sign in means signed out.
    Raises SignedOut, BotCheck, NotAFeed, FetchError or BrowserError."""

    async def counts(page: bytes) -> int:
        return await on_parsing_thread(_finds, page, found, url)

    fetched = await read_page(browser, writer, url, counts, check)
    listing, to_sign_in = await on_parsing_thread(_read_shown, fetched, found, url)
    if to_sign_in and signed_in_seen:
        # Public signed out, as Reddit is: what it shows isn't the source's.
        raise SignedOut("The site shows a link to sign in again")
    feed = Feed(
        url=url,
        title=urlsplit(fetched.url).hostname or url,
        entries=listing.entries[:MAX_ENTRIES],
    )
    return Polled(fetched, feed, signed_in=bool(listing.entries) and not to_sign_in)


def _finds(page: bytes, found: Rules, url: str) -> int:
    """How many articles the rules find on the page as shown so far."""
    tree = load_html(page)
    if tree is None:
        return 0
    try:
        return len(rules.read(tree, found, url).entries)
    except (RuleError, PageTooLarge):
        return 0


def _read_shown(fetched: Fetched, found: Rules, url: str) -> tuple[Listing, bool]:
    """The articles of a page as the browser showed it, and whether it links
    to a sign-in. A page with none that loads a bot check, or holds too few
    links for any list, or says it blocked the browser, is a bot check: a
    signed-in site shows that, or a page it built to stop the browser. A
    login page, by its address or as a password field without a list, means
    the browser was signed out (§11.9's two tests)."""
    tree = load_html(fetched.body)
    if tree is None:
        raise NotAFeed(f"{mask_url(url)} is not a web page")
    if login_address(fetched.url) and asks_for_a_password(tree):
        raise SignedOut("The site asked to sign in again")
    if challenge_page(tree):
        raise BotCheck("The site asked to check for a robot")
    try:
        listing = rules.read(tree, found, fetched.url)
    except (RuleError, PageTooLarge) as error:
        raise NotAFeed(f"{mask_url(url)} can't be read: {error}") from error
    if not listing.entries and says_blocked(tree):
        # Reddit's "Prove your humanity" holds links enough for a list.
        raise BotCheck("The site said it blocked the browser")
    if not listing.entries and not has_links(tree, fetched.url):
        if asks_for_a_password(tree):
            raise SignedOut("The site asked to sign in again")
        raise BotCheck(
            "The site showed no list: it may have asked to check for a robot"
        )
    return listing, links_to_sign_in(tree, fetched.url)


def _signed(link: str, url: str) -> str:
    """A next page of the list with the user and password of the source's
    address, when it is on the same origin: the list's own pages need them,
    no other address gets them."""
    source, page = urlsplit(url), urlsplit(link)
    if "@" not in source.netloc or (
        source.scheme,
        source.netloc.rpartition("@")[2],
    ) != (
        page.scheme,
        page.netloc,
    ):
        return link
    return urlunsplit(page._replace(netloc=source.netloc))


async def _get(
    fetcher: Fetcher, url: str, headers: Mapping[str, str] | None, as_browser: bool
) -> Fetched:
    return await fetcher.fetch(
        url, Purpose.PAGE, headers, as_browser=as_browser, or_browser=REFUSED
    )


async def _listing(fetched: Fetched, found: Rules, url: str) -> Listing:
    if fetched.pdf:
        raise NotAFeed(f"{mask_url(url)} is a PDF, not a page that lists articles")
    return await on_parsing_thread(_read, fetched, found, url)


def _read(fetched: Fetched, found: Rules, url: str) -> Listing:
    tree = load_html(fetched.body)
    if tree is None:
        raise NotAFeed(f"{mask_url(url)} is not a web page")
    try:
        return rules.read(tree, found, fetched.url)
    except (RuleError, PageTooLarge) as error:
        raise NotAFeed(f"{mask_url(url)} can't be read: {error}") from error


def stored_rules(db: sqlite3.Connection, source_id: int) -> Rules:
    """A `web` source's rules, checked again. Raises NotAFeed."""
    row = db.execute(
        "SELECT rules_json FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone()
    if row is None:
        raise NotAFeed("This source has no rules to read its page with")
    try:
        return Rules.from_json(row[0])
    except RuleError as error:
        raise NotAFeed(f"This source's rules can't be used: {error}") from error


def known_of(db: sqlite3.Connection, source_id: int) -> Known:
    def has(guid: str) -> bool:
        row = db.execute(
            "SELECT 1 FROM item_sources WHERE source_id = ? AND guid = ?",
            (source_id, guid),
        ).fetchone()
        return row is not None

    row = db.execute(
        "SELECT 1 FROM item_sources WHERE source_id = ? LIMIT 1", (source_id,)
    ).fetchone()
    return Known(row is not None, has)


def record(db: sqlite3.Connection, source_id: int, found: int, now: datetime) -> None:
    """Counts a fetch whose page answered with `found` articles, to tell a
    page that changed: one that gives none `BROKEN_FETCHES` times in a row,
    over `BROKEN_AFTER` at least, sets `broken_since` to the first of them.
    An article clears it. A fetch under a third of what the rules found when
    approved is counted apart: it shows a note, no more."""
    db.execute(
        "UPDATE source_rules SET"
        " empty_fetches = CASE WHEN :found = 0 THEN empty_fetches + 1 ELSE 0 END,"
        " empty_since = CASE WHEN :found = 0 THEN coalesce(empty_since, :now) END,"
        " low_fetches = CASE WHEN :found * 3 < baseline_items"
        "  THEN low_fetches + 1 ELSE 0 END"
        " WHERE source_id = :id",
        {"found": found, "now": db_time(now), "id": source_id},
    )
    db.execute(
        "UPDATE source_rules SET broken_since = CASE"
        " WHEN empty_fetches >= :fetches AND empty_since <= :before"
        " THEN empty_since END WHERE source_id = :id",
        {
            "fetches": BROKEN_FETCHES,
            "before": db_time(now - BROKEN_AFTER),
            "id": source_id,
        },
    )


def page_rules(db: sqlite3.Connection, url: str) -> list[tuple[int, Rules]]:
    """The `web` sources of the page at `url`, by its `url_key`, with their
    rules: a page may hold several lists, and which one a source reads is
    what its rules find there. Rules that no longer pass are left out."""
    key = url_key(url)
    rows = db.execute(
        "SELECT s.id, s.url, r.rules_json FROM sources s"
        " JOIN source_rules r ON r.source_id = s.id WHERE s.kind = ?",
        (NAME,),
    )
    found = []
    for source_id, stored_url, rules_json in rows:
        try:
            if url_key(stored_url) == key:
                found.append((source_id, Rules.from_json(rules_json)))
        except ValueError:  # RuleError too
            continue
    return found


@dataclass(frozen=True)
class Origin:
    """Where a source's rules come from, kept with them."""

    pattern: str
    """The model's line on what the rules select."""
    model: str
    prompt_hash: str
    baseline_items: int
    """How many articles the rules found on the page when approved."""


def store_web_source(
    db: sqlite3.Connection,
    url: str,
    title: str,
    found: Rules,
    origin: Origin,
    as_browser: bool = False,
    via_browser: bool = False,
) -> int:
    """Stores a new `web` source with its rules, due at once, and returns its
    id; the caller holds the transaction. The fetch loop's first fetch imports
    its articles. One read through the signed-in browser takes its articles'
    text from the list (architecture §7.6)."""
    now = db_time(datetime.now(UTC))
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, source_key, title, next_fetch_at,"
        " created_at, as_browser, text_from) VALUES (?, ?, ?, ?, ?, ?, ?,"
        " CASE WHEN ? THEN 'feed' ELSE 'page' END) RETURNING id",
        (NAME, url, key_of(WEB, url), title, now, now, as_browser, via_browser),
    ).fetchone()
    db.execute(
        "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
        " prompt_hash, created_at, baseline_items, via_browser)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            source_id,
            found.to_json(),
            origin.pattern,
            origin.model,
            origin.prompt_hash,
            now,
            origin.baseline_items,
            via_browser,
        ),
    )
    if via_browser:
        wait_for_site(db, source_id, url)
    return source_id


def wait_for_site(db: sqlite3.Connection, source_id: int, url: str) -> None:
    """A source read through the browser joins its site's pause after a bot
    check, if any, and comes no earlier than an hour after its last fetch
    (architecture §7.6); the caller holds the transaction."""
    host = urlsplit(url).hostname
    rows = db.execute(
        "SELECT s.url, r.paused_until FROM sources s JOIN source_rules r"
        " ON r.source_id = s.id WHERE r.via_browser AND r.paused_until IS NOT NULL"
    ).fetchall()
    pause = max(
        (until for other, until in rows if urlsplit(other).hostname == host),
        default=None,
    )
    db.execute(
        "UPDATE source_rules SET paused_until = ? WHERE source_id = ?",
        (pause, source_id),
    )
    # One hour is BROWSER_FLOOR (sources/fetching.py).
    db.execute(
        "UPDATE sources SET next_fetch_at = max(next_fetch_at,"
        " coalesce(strftime('%Y-%m-%dT%H:%M:%SZ', last_fetch_at, '+1 hour'), ''),"
        " coalesce(?, '')) WHERE id = ?",
        (pause, source_id),
    )


def replace_rules(
    db: sqlite3.Connection,
    source_id: int,
    url: str,
    found: Rules,
    origin: Origin,
    as_browser: bool = False,
    via_browser: bool = False,
) -> None:
    """Gives a `web` source the rules of a new analysis, of its page or of
    the one at a new address, and makes it due at once; the caller holds the
    transaction. Its articles, their read states and its name stay. What the
    old rules counted and the old page's validators, errors and icon don't
    apply to the new ones; a source that was gone is read again. One read
    through the signed-in browser takes its text from the list, and waits
    for its site's pause (architecture §7.6)."""
    now = db_time(datetime.now(UTC))
    db.execute(
        "UPDATE sources SET url = ?, source_key = ?, as_browser = ?, etag = NULL,"
        " last_modified = NULL, next_fetch_at = ?, error_count = 0,"
        " error_since = NULL, last_error = NULL, icon = NULL, icon_type = NULL,"
        " icon_fetched_at = NULL,"
        " text_from = CASE WHEN ? THEN 'feed' ELSE text_from END,"
        " status = CASE status WHEN 'gone' THEN 'active' ELSE status END"
        " WHERE id = ?",
        (url, key_of(WEB, url), as_browser, now, via_browser, source_id),
    )
    db.execute(
        "UPDATE source_rules SET rules_json = ?, pattern = ?, model = ?,"
        " prompt_hash = ?, created_at = ?, baseline_items = ?, empty_fetches = 0,"
        " empty_since = NULL, broken_since = NULL, low_fetches = 0,"
        " via_browser = ?, signed_out_since = NULL WHERE source_id = ?",
        (
            found.to_json(),
            origin.pattern,
            origin.model,
            origin.prompt_hash,
            now,
            origin.baseline_items,
            via_browser,
            source_id,
        ),
    )
    if via_browser:
        wait_for_site(db, source_id, url)
