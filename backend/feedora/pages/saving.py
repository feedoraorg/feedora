"""Saving a web page as an article, in the one Saved pages source.

The page is fetched and extracted once, while the save waits, so the answer is
the article or the reason there is none. It is stored like a feed entry whose
text is already known: the extract loop skips it, and filters never run on it.
A page already known only gains the Saved pages appearance, and shows again if
a filter hid it.

A discussion thread's link, such as an HN item page, saves the thread's post
rather than the site's page: the page it links to, or the post's own text (Ask
HN), with the thread as the appearance's comments link, as a feed of the site
would have brought it. The discussion-site table (ai/discussion.py) gives the
post, so a new site needs nothing here.
"""

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

import trafilatura
from lxml.html import HtmlElement
from trafilatura.utils import load_html

from feedora.ai.discussion import NoPost, thread_at
from feedora.core.db import db_time, transaction
from feedora.core.http import Fetcher, FetchError, Purpose, UnsupportedContentType
from feedora.core.problems import Problem
from feedora.core.threads import on_parsing_thread
from feedora.filters.hidden import restore_items
from feedora.items.access import answer_blocked
from feedora.items.extraction import (
    MAX_PAGE_ELEMENTS,
    Page,
    Text,
    fragment_text,
    tree_text,
    write_text,
)
from feedora.items.storage import Entry, Outcome, one_line, store_entry
from feedora.items.urls import url_key

KIND = "pages"
# Not fetched: a placeholder for the column, which no kind accepts as pasted.
URL = "feedora:pages"
TITLE = "Saved pages"
# As feed titles are cut.
MAX_TITLE_LENGTH = 300
# The <meta> names and properties that declare when an article was published,
# lowercase. Only a declared date counts: a date guessed from the page's text,
# such as a copyright year or another article's date, would misplace the page.
DATE_META = frozenset(
    {
        "article:published_time",
        "og:article:published_time",
        "datepublished",
        "date",
        "pubdate",
        "publish-date",
        "dc.date",
        "dc.date.issued",
        "dcterms.created",
        "dcterms.issued",
        "parsely-pub-date",
        "sailthru.date",
    }
)
_JSON_LD_DATE = re.compile(r'"datePublished"\s*:\s*"([^"]+)"')


class PageError(Exception):
    """The page can't be saved. The message can be shown to the user."""


class Unreachable(PageError):
    pass


class NotAPage(PageError):
    pass


@dataclass(frozen=True)
class Saved:
    item_id: int
    # Already an article, from a feed or an earlier save.
    known: bool
    # The Saved pages source.
    source_id: int


@dataclass(frozen=True)
class _Read:
    """What the fetched page gave."""

    url: str
    """The address after redirects."""
    title: str
    published_at: datetime | None
    text: Text

    @property
    def address(self) -> str:
        """The article's address: the page's canonical URL, else its own."""
        return self.text.canonical or self.url


async def save_page(db: sqlite3.Connection, fetcher: Fetcher, url: str) -> Saved:
    """Saves the page at the http(s) `url`, or the post of the discussion thread
    it is. Raises PageError, NoPost for a thread link without one, ValueError
    for a URL that isn't http(s). The caller wakes the extract loop when
    `known`, for an article a filter hid."""
    url_key(url)
    if (thread := thread_at(url)) is None:
        return await _save(db, fetcher, url, None)
    site, key = thread
    try:
        post = await site.post(fetcher, site, key)
    except Problem as error:
        raise Unreachable(error.detail) from error
    if post is None:
        raise NoPost(f"{site.name} has no post at this address.")
    assert post.comments_url is not None
    if _links_away(post):
        return await _save(db, fetcher, post.url, post.comments_url, post.title)
    # The post is the article, at its thread's address.
    return _save_post(db, replace(post, url=post.comments_url))


def _links_away(post: Entry) -> bool:
    """Whether the post links to a page of its own to save, rather than being
    its own article: a link back to a discussion thread, its own or another,
    a thread address that names no post, or one Feedora can't key, leaves
    the post as the article."""
    try:
        if thread_at(post.url) is not None:
            return False
        return url_key(post.url) != url_key(post.comments_url or "")
    except (NoPost, ValueError):
        return False


async def _save(
    db: sqlite3.Connection,
    fetcher: Fetcher,
    url: str,
    comments_url: str | None,
    known_title: str = "",
) -> Saved:
    """Saves the page at `url`, whose discussion is `comments_url`, if any,
    titled `known_title` (the post's) when the page gives no title."""
    key = url_key(url)
    if saved := _attach(db, key, comments_url):
        return saved
    read = await _read(fetcher, url)
    # The address after redirects, and the canonical one, may be known too.
    for known_url in (read.url, read.address):
        if saved := _attach(db, url_key(known_url), comments_url):
            return saved
    # A page without a title is titled by its address.
    title = (
        (known_title[:MAX_TITLE_LENGTH] or read.title)
        if read.title == read.url
        else read.title
    )
    now = datetime.now(UTC)
    entry = Entry(
        guid=url_key(read.address),
        url=read.address,
        title=title,
        published_at=read.published_at,
        comments_url=comments_url,
        lang=read.text.lang,
    )
    source_id = _source(db, now)
    stored = store_entry(db, source_id, entry, now, listed_now=True)
    if stored.outcome is not Outcome.NEW:
        # Stored meanwhile, by a fetch or another save: its text stays.
        return _attach(db, entry.guid, comments_url) or Saved(
            stored.item_id, True, source_id
        )
    with transaction(db):
        write_text(db, stored.item_id, title, read.text, pending_only=False)
    return Saved(stored.item_id, False, source_id)


def _save_post(db: sqlite3.Connection, post: Entry) -> Saved:
    """Saves a post that is its own article, such as an Ask HN question: its
    text is the post's, converted as a feed's (fragment mode)."""
    key = url_key(post.url)
    if saved := _attach(db, key, post.comments_url):
        return saved
    now = datetime.now(UTC)
    source_id = _source(db, now)
    entry = Entry(
        guid=key,
        url=post.url,
        title=post.title[:MAX_TITLE_LENGTH],
        author=post.author,
        published_at=post.published_at,
        content=post.content,
        comments_url=post.comments_url,
    )
    stored = store_entry(db, source_id, entry, now, listed_now=True)
    if stored.outcome is not Outcome.NEW:
        return _attach(db, key, post.comments_url) or Saved(
            stored.item_id, True, source_id
        )
    markdown = fragment_text(post.content, post.url) if post.content else None
    text = Text("feed", markdown) if markdown else Text("none")
    with transaction(db):
        write_text(db, stored.item_id, entry.title, text, pending_only=False)
    return Saved(stored.item_id, False, source_id)


def delete_page(db: sqlite3.Connection, item_id: int) -> bool:
    """Takes the article out of Saved pages: an article in no other source is
    deleted with its text, state and search row; one also in a feed only loses
    the Saved pages appearance. False when it isn't in Saved pages."""
    with transaction(db):
        row = db.execute(
            "SELECT a.source_id, EXISTS (SELECT 1 FROM item_sources o"
            "  WHERE o.item_id = a.item_id AND o.source_id != a.source_id)"
            " FROM item_sources a JOIN sources s ON s.id = a.source_id"
            " WHERE a.item_id = ? AND s.kind = ?",
            (item_id, KIND),
        ).fetchone()
        if row is None:
            return False
        source_id, elsewhere = row
        if elsewhere:
            db.execute(
                "DELETE FROM item_sources WHERE item_id = ? AND source_id = ?",
                (item_id, source_id),
            )
        else:
            # No foreign key reaches the search index.
            db.execute("DELETE FROM items_fts WHERE rowid = ?", (item_id,))
            # Cascades to its state and appearance.
            db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        return True


def _attach(
    db: sqlite3.Connection, key: str, comments_url: str | None = None
) -> Saved | None:
    """Adds the Saved pages appearance to the article with this key, if there is
    one, with the discussion `comments_url` if its appearance has none yet, and
    shows it again if it was hidden."""
    row = db.execute("SELECT id, url FROM items WHERE url_key = ?", (key,)).fetchone()
    if row is None:
        return None
    item_id, url = row
    now = datetime.now(UTC)
    source_id = _source(db, now)
    entry = Entry(guid=key, url=url, title="", comments_url=comments_url)
    store_entry(db, source_id, entry, now)
    with transaction(db):
        restore_items(db, "id = ?", (item_id,))
    return Saved(item_id, True, source_id)


def _source(db: sqlite3.Connection, now: datetime) -> int:
    """The Saved pages source, created at the first save. Never due: the fetch
    loop takes sources at their `next_fetch_at`, which stays NULL."""
    with transaction(db):
        row = db.execute("SELECT id FROM sources WHERE kind = ?", (KIND,)).fetchone()
        if row:
            return row[0]
        [source_id] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at) VALUES (?, ?, ?, ?)"
            " RETURNING id",
            (KIND, URL, TITLE, db_time(now)),
        ).fetchone()
        return source_id


async def _read(fetcher: Fetcher, url: str) -> _Read:
    try:
        fetched = await fetcher.fetch(url, Purpose.PAGE)
    except UnsupportedContentType as error:
        raise NotAPage("This address isn't a web page.") from error
    except FetchError as error:
        raise Unreachable(f"The page couldn't be fetched: {error}") from error
    if answer_blocked(fetched.status, fetched.headers) == "challenge":
        # A bot check is no page to save, whatever its status, and usually
        # answers 403: it is named before the status is.
        raise Unreachable("The site asked for a bot check.")
    if not 200 <= fetched.status < 300:
        raise Unreachable(f"The page answered with HTTP {fetched.status}.")
    if fetched.pdf:
        return _Read(fetched.url, _file_name(fetched.url), None, Text("pdf"))
    media_type = fetched.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if "html" not in media_type:
        raise NotAPage("This address isn't a web page.")
    return await on_parsing_thread(_extract, fetched.body, fetched.url)


def _extract(body: bytes, url: str) -> _Read:
    """The page's text, title and publisher's date, on the parsing thread."""
    # Before the text: extraction changes the tree it reads.
    tree = load_html(body)
    if tree is None:
        return _Read(url, url, None, Text("none"))
    tag = tree.find(".//title")
    # As tree_text, no metadata either from a tree too large to read in time.
    meta = None
    published_at = None
    if sum(1 for _ in tree.iter()) <= MAX_PAGE_ELEMENTS:
        meta = trafilatura.extract_metadata(tree, default_url=url, extensive=False)
        published_at = declared_date(tree)
    title = (
        (meta.title if meta else None)
        or (tag.text_content() if tag is not None else None)
        or url
    )
    # Last: extraction changes the tree.
    page = tree_text(tree, url)
    return _Read(
        url,
        one_line(title)[:MAX_TITLE_LENGTH] or url,
        published_at,
        _text(page),
    )


def declared_date(tree: HtmlElement) -> datetime | None:
    """The publication date the page declares: a <meta> of DATE_META, an
    element with `itemprop="datePublished"`, or JSON-LD's `datePublished`; the
    first that is a valid date."""
    for value in _declared_dates(tree):
        if moment := _date(value):
            return moment
    return None


def _declared_dates(tree: HtmlElement) -> Iterator[str]:
    for element in tree.iter("meta"):
        name = element.get("property") or element.get("name") or ""
        if name.strip().lower() in DATE_META:
            yield element.get("content") or ""
    for element in tree.xpath("//*[@itemprop='datePublished']"):
        yield element.get("content") or element.get("datetime") or ""
    for script in tree.iter("script"):
        if (script.get("type") or "").strip().lower() == "application/ld+json":
            yield from _JSON_LD_DATE.findall(script.text or "")


def _text(page: Page) -> Text:
    if page.markdown:
        return Text(
            "page", page.markdown, page.lang, page.canonical, blocked=page.blocked
        )
    return Text("none", lang=page.lang, canonical=page.canonical, blocked=page.blocked)


def _date(value: str | None) -> datetime | None:
    """An ISO 8601 date or time; a day such as 2026-10-30 or a time without
    offset as UTC."""
    try:
        moment = datetime.fromisoformat(value.strip()) if value else None
        if moment and moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment
    except ValueError:
        return None


def _file_name(url: str) -> str:
    """A PDF's title: its file name, else the URL."""
    name = one_line(PurePosixPath(unquote(urlsplit(url).path)).name)
    return name[:MAX_TITLE_LENGTH] or url
