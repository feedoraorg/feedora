"""The extract loop: the readable text of each visible article, as Markdown.

Page mode fetches the article's page and extracts its main text, keeping images,
tables and links. Fragment mode converts the feed's own content instead: for a
source set to "Feed", and for a post that links back to its own platform, such
as an Ask HN post whose page is its discussion. A page that fails, yields less
text than the feed carries when that is too little, or is a short page that
shares next to none of the feed text's words, such as a bot check or an app
that needs JavaScript, falls back to the feed text; when the feed text has too
few words to compare, the page's own description is compared instead. So does a
page text less than half as long as a long feed text, such as a paywall's
opening when the feed carries the whole article. With neither, the article is
title-only. A page blocked by a paywall, a bot check or its region, told from
its structure (`access`), records why; a paywalled one keeps the longer of its
text and the feed's, and is not asked again. A PDF stays
title-only. Both modes first turn embedded videos into links and keep image
sizes (`embeds`). A feed text of images alone, such as a comic, is kept as its
images.
A video of a YouTube source gets its transcript after its description
(`sources/youtube_transcripts.py`), asked again as a page is when it may come
later.
A page on the site of a source read as a browser is asked as one too
(`core/http.py`); a page elsewhere never is.
A fetched page's canonical URL becomes the article's address and key, or merges
the article into the visible one that already has it.

A page that could not be had for a reason that may not last (no answer, a rate
limit, a refusal, a host left alone) is asked again 30 minutes later, then 3
hours after that; the feed text shows meanwhile, and stays if the page never
comes. A pass takes at most 2 articles of one host, so that a slow or refusing
host holds back only its own.

Fetches run on the event loop, the extraction itself on the parsing thread, and
the results are written back on the event loop.
"""

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urljoin, urlsplit

import trafilatura
from lxml.html import HtmlElement
from starlette.datastructures import State
from trafilatura.metadata import METANAME_DESCRIPTION
from trafilatura.settings import use_config
from trafilatura.utils import load_html

from feedora.core.db import db_time, transaction
from feedora.core.http import (
    MAX_PER_HOST,
    Fetcher,
    FetchError,
    HostPaused,
    Purpose,
    Unreachable,
    mask_url,
    same_site,
)
from feedora.core.jobs import Pass
from feedora.core.threads import on_parsing_thread
from feedora.items.access import Blocked, answer_blocked, declared_paywall
from feedora.items.embeds import MAX_PAGE_ELEMENTS, prepare
from feedora.items.fences import code_fences
from feedora.items.pictures import page_picture, text_picture
from feedora.items.query import fold
from feedora.items.storage import (
    LOWER_LISTED,
    compress,
    decompress,
    merge_item,
    primary_subtag,
)
from feedora.items.urls import url_key
from feedora.sources import google_news
from feedora.sources.registry import KINDS
from feedora.sources.web import AS_BROWSER_SQL
from feedora.sources.youtube_transcripts import Transcript, transcript

# The job's name, which the fetch loop wakes after storing new articles.
EXTRACT_JOB = "extract"
# Articles handled in one pass; a longer backlog goes on in the next, at once.
PER_PASS = 20
# The newest waiting articles a pass chooses among, to find PER_PASS of them on
# enough different hosts.
WINDOW = 500
# A page asked for in vain is asked again this long after each try, then no more.
RETRY_AFTER = (timedelta(minutes=30), timedelta(hours=3))
# The answers that may not last: a refusal or rate limit, which a burst of
# requests brings on, and a server's own trouble.
RETRY_STATUSES = frozenset({403, 406, 408, 429, 500, 502, 503, 504})
# A feed text at least this long, in characters of plain text, and this many
# times as long as the page's stands in for it: the page gave only a part.
MIN_FULLER_FEED_CHARS = 2000
FULLER_FEED_RATIO = 2
# Page text shorter than this, in characters of plain text, is too little when
# the feed carries more. trafilatura's own minimum for a page's main text.
MIN_PAGE_CHARS = 250
# A page text shorter than this, in characters of plain text, that shares less
# than MIN_SHARED of the feed text's words is no article: a bot check, a cookie
# wall or an app that needs JavaScript. Real articles are longer, and a longer
# page that differs from a feed text under MIN_ARTICLE_FEED_CHARS, such as one
# an aggregator's feed only links to, stays.
MAX_STUB_CHARS = 1000
MIN_SHARED = 0.5
# A feed text at least this long, in characters of plain text, is the article:
# a page of any length must share MIN_SHARED of its words, or it is something
# else, such as a block of the site's other headlines.
MIN_ARTICLE_FEED_CHARS = 1000
# A feed text with fewer words than this outside its links can't tell: an
# aggregator's "Comments" link, or its "Article URL: … Points: …" lines. The
# page's own description is compared instead, as for a photo caption's feed.
MIN_FEED_WORDS = 4
# The words compared: 4 letters or more, folded as search folds them.
_WORD = re.compile(r"[^\W\d_]{4,}")
# A Markdown link, its text included: a feed's links point to the article
# rather than describe it. Images stay, as a comic's alt text describes it.
_LINK = re.compile(r"(?<![!\\])\[(?:[^\]\\]|\\.)*\]\((?:<[^>]*>|[^)\s]*)\)")
# Without <article>, trafilatura drops images in <figure> or <div> and leading
# headings; the opening <p> keeps text that comes before the first block.
FRAGMENT_WRAPPER = "<html><body><article><p>{}</article></body></html>"

# The kinds whose entry text is its post's own words (a Show HN write-up).
_OWN_TEXT = tuple(kind.name for kind in KINDS if kind.posts_own_text)
_VIA_BROWSER_SQL = "s.id IN (SELECT source_id FROM source_rules WHERE via_browser)"

ContentFrom = Literal["page", "feed", "fallback", "none", "pdf"]

log = logging.getLogger(__name__)


def _config(fragment: bool):
    config = use_config()
    # trafilatura's timeout uses signals, which work on the main thread only.
    config.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")
    if fragment:
        # A feed fragment is the whole text, however short.
        for key in (
            "MIN_EXTRACTED_SIZE",
            "MIN_OUTPUT_SIZE",
            "MIN_EXTRACTED_COMM_SIZE",
            "MIN_OUTPUT_COMM_SIZE",
        ):
            config.set("DEFAULT", key, "1")
    return config


_PAGE_CONFIG = _config(fragment=False)
_FRAGMENT_CONFIG = _config(fragment=True)


def _markdown(tree: HtmlElement, url: str, fragment: bool) -> str | None:
    embeds = prepare(tree, url)
    text = trafilatura.extract(
        tree,
        url=url,
        output_format="markdown",
        include_images=True,
        include_tables=True,
        include_links=True,
        include_comments=False,
        favor_recall=fragment,
        config=_FRAGMENT_CONFIG if fragment else _PAGE_CONFIG,
    )
    return embeds.restore(code_fences(text)).strip() or None if text else None


@dataclass(frozen=True)
class Page:
    """What a fetched page gave."""

    markdown: str | None
    # The page's declared language, as a primary subtag.
    lang: str | None = None
    # The page's declared canonical URL, when it may stand for it.
    canonical: str | None = None
    # Whether the page could not be had for a reason that may not last.
    again: bool = False
    # The page's declared description, which its text should share words with.
    description: str | None = None
    # Why the page gave no text, or only a part.
    blocked: Blocked | None = None
    # When the page says it was published.
    published_at: datetime | None = None
    # The page's preview picture (`og:image`), for the list's rows.
    picture: str | None = None


def page_text(body: bytes, url: str) -> Page:
    """The main text of an article page at `url`, after its redirects, its
    `<html lang>` and its canonical URL."""
    tree = load_html(body)
    if tree is None:
        return Page(None)
    return tree_text(tree, url)


def tree_text(tree: HtmlElement, url: str) -> Page:
    """`page_text` of a page already parsed. Extraction changes the tree, so
    nothing reads it afterwards."""
    # Read first: extraction changes the tree.
    lang = primary_subtag(tree.get("lang"))
    canonical = canonical_url(tree, url)
    if sum(1 for _ in tree.iter()) > MAX_PAGE_ELEMENTS:
        return Page(None, lang, canonical)
    blocked: Blocked | None = "paywall" if declared_paywall(tree) else None
    description = declared_description(tree)
    published_at = declared_date(tree)
    picture = page_picture(tree, url)
    return Page(
        _markdown(tree, url, fragment=False),
        lang,
        canonical,
        description=description,
        blocked=blocked,
        published_at=published_at,
        picture=picture,
    )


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


def _date(value: str | None) -> datetime | None:
    """An ISO 8601 date or time, in UTC; a day such as 2026-10-30 or a time
    without offset as UTC. None for one that UTC can't hold, at either end of
    the calendar."""
    try:
        moment = datetime.fromisoformat(value.strip()) if value else None
        if moment and moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(UTC) if moment else None
    except (ValueError, OverflowError):
        return None


def declared_description(tree: HtmlElement) -> str | None:
    """The page's description: the first `<meta>` among `og:description` and
    the names trafilatura's metadata reads it from. Read here rather than with
    trafilatura's whole metadata, which copies the tree twice for its author
    and date."""
    for element in tree.iter("meta"):
        name = (element.get("property") or element.get("name") or "").strip()
        if name.lower() in _DESCRIPTION_META and (element.get("content") or "").strip():
            return element.get("content").strip()
    return None


_DESCRIPTION_META = METANAME_DESCRIPTION | {"og:description"}


def canonical_url(tree: HtmlElement, url: str) -> str | None:
    """The first `<link rel="canonical">` of the page at `url`, resolved.

    It counts only on the page's own host, `www.` aside, so that a page can't
    take the place of another site's article, nor of another user's on a shared
    host such as `user.medium.com`. It never counts when it is the site's root:
    some sites declare their home page as the canonical URL of every post.
    """
    for link in tree.iter("link"):
        if "canonical" not in (link.get("rel") or "").lower().split():
            continue
        canonical = urljoin(url, (link.get("href") or "").strip())
        try:
            parts = urlsplit(url_key(canonical))
            page_host = urlsplit(url_key(url)).netloc
        except ValueError:
            return None
        if not parts.path and not parts.query:
            return None
        return canonical if parts.netloc == page_host else None
    return None


def fragment_text(html: str, url: str) -> str | None:
    """A feed's content as Markdown; `url` resolves its relative links."""
    tree = load_html(FRAGMENT_WRAPPER.format(html))
    if tree is None:
        return None
    return _markdown(tree, url, fragment=True) or _images(html, url)


def _images(html: str, url: str) -> str | None:
    """The images of a feed content that has no text, which trafilatura drops,
    such as a comic: each as a Markdown image, its `title` (a comic's caption)
    under it when it differs from its `alt`."""
    tree = load_html(FRAGMENT_WRAPPER.format(html))
    if tree is None:
        return None
    # Kept sizes and video links, as for any text.
    prepare(tree, url)
    parts = []
    for image in tree.iter("img"):
        src = (image.get("src") or "").strip()
        if not src:
            continue
        alt = " ".join((image.get("alt") or "").split())
        title = " ".join((image.get("title") or "").split())
        target = urljoin(url, src)
        if re.search(r"[\s()<>]", target):
            target = f"<{target.replace('<', '%3C').replace('>', '%3E')}>"
        parts.append(f"![{_escaped(alt)}]({target})")
        if title and title != alt:
            parts.append(_escaped(title))
    return "\n\n".join(parts) or None


def _escaped(text: str) -> str:
    """Text with Markdown's marks escaped, for an image's alt or caption."""
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", text)


# The target of a Markdown link or image, which is no text of the article:
# `](url)` or `](<url>)`, the form trafilatura writes for URLs with parentheses.
_LINK_TARGET = re.compile(r"(?<!\\)\]\((?:<[^>]*>|[^)\s]*)\)")


def plain_text(markdown: str) -> str:
    """The text that search indexes: the Markdown without link and image targets.
    The search tokenizer already ignores Markdown's marks."""
    return _LINK_TARGET.sub("] ", markdown)


# A Markdown heading's line, and its text.
_HEADING = re.compile(r"#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*")


def _comparable(text: str) -> str:
    return " ".join(text.split()).casefold()


def _words(text: str) -> set[str]:
    """The words of a Markdown text that are compared, outside its links."""
    return set(_WORD.findall(fold(plain_text(_LINK.sub(" ", text)))))


def tells(text: str | None) -> bool:
    """Whether a text has enough words to compare a page's with."""
    return text is not None and len(_words(text)) >= MIN_FEED_WORDS


def describes(description: str | None, title: str) -> bool:
    """Whether a page's description is about its article, sharing a word with
    its title, rather than a site-wide one such as "News and analysis"."""
    return bool(description) and not _words(description or "").isdisjoint(_words(title))


def agrees(page: str, reference: str) -> bool:
    """Whether a page's text can be the article that its feed text, or its own
    description, describes: long beside a reference too short to be the
    article, or sharing most of its words. Both are Markdown."""
    page_plain = plain_text(page)
    if not tells(reference) or (
        len(page_plain) >= MAX_STUB_CHARS
        and len(plain_text(reference)) < MIN_ARTICLE_FEED_CHARS
    ):
        return True
    reference_words = _words(reference)
    shared = reference_words & set(_WORD.findall(fold(page_plain)))
    return len(shared) >= MIN_SHARED * len(reference_words)


def without_title(markdown: str, title: str) -> str:
    """The text without a first line that is a heading repeating the article's
    title, case and spacing aside: the reader shows the title already, as pages
    do above their text."""
    first, _, rest = markdown.lstrip("\n").partition("\n")
    heading = _HEADING.fullmatch(first.strip())
    if heading and _comparable(heading[1]) == _comparable(title):
        return rest.lstrip("\n")
    return markdown


def text_hash(markdown: str) -> str:
    """What summaries, chats and audio record of the text they were made from."""
    return hashlib.sha256(markdown.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class _Pending:
    id: int
    url: str
    key: str
    title: str
    feed_z: bytes | None
    from_feed: bool
    # Whether its page is asked as a browser.
    as_browser: bool = False
    # The page of the source read through the signed-in browser that brought
    # it: its page is never read on that site, even after a redirect.
    via_site: str | None = None
    # The tries already made for its page: one or more for an article that
    # shows its feed text, or none, while it waits for another.
    tries: int = 0
    # A video of a YouTube source, whose transcript follows its description.
    video: bool = False


@dataclass(frozen=True)
class Text:
    content_from: ContentFrom
    markdown: str | None = None
    # Declared by the page, when one was read.
    lang: str | None = None
    # The page's canonical URL.
    canonical: str | None = None
    # Whether the page is worth another try later.
    again: bool = False
    # Why the page read gave no text, or only a part. A text from the feed by
    # choice ("feed") leaves the stored reason as it is.
    blocked: Blocked | None = None
    # When the page read says it was published: the date of an article that
    # came without one.
    published_at: datetime | None = None
    # The page's preview picture, for an article that has none yet.
    picture: str | None = None
    # A text with a video's transcript: it replaces the description shown
    # until a later try, and its language is the transcript's.
    transcript: bool = False


async def feed_text(item_id: int, url: str, feed_z: bytes | None) -> str | None:
    """The article's feed content as Markdown, if it has any."""
    if feed_z is None:
        return None
    try:
        html = decompress(feed_z)
        return await on_parsing_thread(fragment_text, html, url)
    except Exception as error:
        log.error(
            "Feed text not extracted",
            exc_info=error,
            extra={"fields": {"item": item_id}},
        )
        return None


async def fetch_page(
    fetcher: Fetcher,
    item_id: int,
    url: str,
    as_browser: bool = False,
    in_bulk: bool = False,
    not_on: str | None = None,
) -> Page | None:
    """The page's text, empty when it could not be had, and `again` when that
    may not last; None for a PDF. `in_bulk` is for the loop's fetches, which
    leave alone a host that keeps refusing. A Google News article is never
    asked: its page only sends a browser on to the publisher. A page that a
    redirect leads onto the site of `not_on`, a page read only through the
    signed-in browser, is not read and not asked again: that site refuses
    feed readers (a subreddit's `v.redd.it` link leads to its comments)."""
    if google_news.is_article_link(url):
        return Page(None)
    fields: dict[str, object] = {"item": item_id, "url": mask_url(url)}
    try:
        fetched = await fetcher.fetch(
            url, Purpose.PAGE, as_browser=as_browser, in_bulk=in_bulk
        )
    except FetchError as error:
        log.info("Page not fetched", extra={"fields": {**fields, "error": error}})
        return Page(None, again=isinstance(error, (Unreachable, HostPaused)))
    if not_on is not None and same_site(fetched.url, not_on):
        log.info(
            "Page not read: its site is read through the browser",
            extra={"fields": fields},
        )
        return Page(None)
    if fetched.pdf:
        return None
    blocked = answer_blocked(fetched.status, fetched.headers)
    if blocked == "challenge" or not 200 <= fetched.status < 300:
        log.info(
            "Page not fetched",
            extra={"fields": {**fields, "status": fetched.status, "blocked": blocked}},
        )
        # A bot check may pass at another try, as a refusal may.
        again = blocked == "challenge" or fetched.status in RETRY_STATUSES
        return Page(None, again=again, blocked=blocked)
    try:
        return await on_parsing_thread(page_text, fetched.body, fetched.url)
    except Exception as error:
        # A bug or a page trafilatura can't read: the feed text stands in.
        log.error("Page not extracted", exc_info=error, extra={"fields": fields})
        return Page(None)


def page_as_browser(db: sqlite3.Connection, item_id: int, url: str) -> bool:
    """Whether the article's page is asked as a browser: the first source that
    brought it is read as one, or through the signed-in browser, and the page
    is on that source's site."""
    row = db.execute(
        f"SELECT s.url, {AS_BROWSER_SQL} FROM item_sources a"
        " JOIN sources s ON s.id = a.source_id WHERE a.item_id = ?"
        " ORDER BY a.first_seen_at, s.id LIMIT 1",
        (item_id,),
    ).fetchone()
    return bool(row and row[1]) and same_site(url, row[0])


def write_text(
    db: sqlite3.Connection,
    item_id: int,
    title: str,
    text: Text,
    pending_only: bool,
    retry_at: str | None = None,
    tries: int = 0,
    key: str | None = None,
) -> bool:
    """Writes the article's text with its search row, length and hash, and
    deletes its vector, in the caller's transaction; False when the article is
    gone, no longer has the URL key `key` when one is given, or already has a
    text with `pending_only`. `retry_at` is when its page is asked again, after
    `tries` tries; without it no other try is due, as after a text the reader
    chose. A text fetched over a wait needs `key`: a deleted article's id may
    be another one's by then, as SQLite gives a freed highest id again."""
    markdown = without_title(text.markdown, title) if text.markdown else None
    plain = plain_text(markdown) if markdown else ""
    # The page's or the transcript's language for its text, else the feed's
    # (`feed_lang`).
    lang = text.lang if text.content_from == "page" or text.transcript else None
    published_at = db_time(text.published_at) if text.published_at else None
    # The page's preview picture, else the text's first large image, for an
    # article whose feed named none.
    picture = (text.picture if text.content_from == "page" else None) or (
        text_picture(markdown)
    )
    cursor = db.execute(
        "UPDATE items SET content_from = ?,"
        " content_len = ?, text_hash = ?, lang = coalesce(?, feed_lang),"
        " text_removed_at = NULL, page_retry_at = ?, page_tries = ?,"
        " page_blocked = CASE WHEN ? THEN ? ELSE page_blocked END,"
        f" {LOWER_LISTED},"
        # Not a date after the article came, a day aside for a time written
        # without its zone: a page can declare any.
        " published_at = coalesce(published_at, CASE WHEN ? <= strftime("
        "'%Y-%m-%dT%H:%M:%SZ', first_seen_at, '+1 day') THEN ? END),"
        " picture_url = coalesce(picture_url, ?)"
        " WHERE id = ?"
        + (" AND content_from IS NULL" if pending_only else "")
        + (" AND url_key = ?" if key is not None else ""),
        (
            text.content_from,
            len(plain) if markdown else None,
            text_hash(markdown) if markdown else None,
            lang,
            retry_at,
            tries,
            text.content_from != "feed",
            text.blocked,
            published_at,
            published_at,
            published_at,
            published_at,
            picture,
            item_id,
            *((key,) if key is not None else ()),
        ),
    )
    if cursor.rowcount and markdown:
        db.execute(
            "INSERT INTO item_texts (item_id, content_md_z) VALUES (?, ?)"
            " ON CONFLICT (item_id) DO UPDATE SET content_md_z = excluded.content_md_z",
            (item_id, compress(markdown)),
        )
    elif cursor.rowcount:
        # No row is kept without a text.
        db.execute(
            "UPDATE item_texts SET content_md_z = NULL WHERE item_id = ?", (item_id,)
        )
        db.execute(
            "DELETE FROM item_texts WHERE item_id = ? AND feed_content_z IS NULL",
            (item_id,),
        )
    if cursor.rowcount and markdown:
        # A contentless-delete table updates all its columns at once.
        db.execute(
            "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
            (title, plain, item_id),
        )
    if cursor.rowcount:
        # The embed loop embeds the new text.
        db.execute("DELETE FROM embeddings WHERE item_id = ?", (item_id,))
    return bool(cursor.rowcount)


def _links_back(key: str, comments_urls: list[str]) -> bool:
    """Whether a discussion of the article is the article itself, as for an Ask
    HN post: its page is no article to extract. A link to a part of the page,
    such as a blog's `#comments`, is the article's own page."""
    for comments_url in comments_urls:
        if "#" in comments_url:
            continue
        try:
            if url_key(comments_url) == key:
                return True
        except ValueError:
            continue
    return False


def _feed_wins(page: str | None, feed: str) -> bool:
    """Whether the feed text stands in for the page's: the page gave none, too
    little when the feed carries more, a part of what a long feed text carries
    whole, or a text that isn't the article."""
    if page is None:
        return True
    page_chars, feed_chars = len(plain_text(page)), len(plain_text(feed))
    if page_chars < MIN_PAGE_CHARS and feed_chars > page_chars:
        return True
    if (
        feed_chars >= MIN_FULLER_FEED_CHARS
        and feed_chars >= FULLER_FEED_RATIO * page_chars
    ):
        return True
    return not agrees(page, feed)


def _shorter(page: str | None, feed: str) -> bool:
    """Whether a paywalled page's text is shorter than the feed's: both are
    parts, and the longer one is shown."""
    return page is None or len(plain_text(page)) < len(plain_text(feed))


class ExtractLoop:
    """The pass of the `extract` job, on the app's writer connection and shared
    fetcher; `now` is the clock."""

    def __init__(
        self, state: State, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._state = state
        self._now = now

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    # The articles a pass may take: visible, and without a text yet (through
    # the partial index items_unextracted), or extracted and due for another
    # try of their page (items_page_retry_at). Both newest first.
    _UNEXTRACTED = "hidden_at IS NULL AND content_from IS NULL"
    _RETRY = "hidden_at IS NULL AND content_from IS NOT NULL AND page_retry_at <= :now"

    async def run_pass(self) -> Pass:
        now = db_time(self._now())
        # Those without a text first, newest first, as the reader is most
        # likely to open those; a restored article is new again.
        waiting = self._waiting(self._UNEXTRACTED, now, WINDOW + 1)
        if len(waiting) <= WINDOW:
            waiting += self._waiting(self._RETRY, now, WINDOW + 1 - len(waiting))
        chosen = _spread(waiting[:WINDOW])
        pending = self._load(chosen)
        async with asyncio.TaskGroup() as group:
            for item in pending:
                group.create_task(self._extract(item))
        if len(waiting) > len(chosen):
            [backlog] = self._db.execute(
                f"SELECT (SELECT count(*) FROM items WHERE {self._UNEXTRACTED})"
                f" + (SELECT count(*) FROM items WHERE {self._RETRY})",
                {"now": db_time(self._now())},
            ).fetchone()
            return Pass(backlog=backlog, next_check=0)
        return Pass(next_check=self._until_next())

    def _waiting(self, where: str, now: str, limit: int) -> list[tuple[int, str]]:
        return self._db.execute(
            f"SELECT id, url FROM items WHERE {where}"
            " ORDER BY first_seen_at DESC, id DESC LIMIT :limit",
            {"now": now, "limit": limit},
        ).fetchall()

    def _until_next(self) -> float | None:
        """The seconds until the next page is due for another try, if any."""
        [next_at] = self._db.execute(
            "SELECT min(page_retry_at) FROM items WHERE hidden_at IS NULL"
        ).fetchone()
        if next_at is None:
            return None
        wait = datetime.fromisoformat(next_at) - self._now()
        return max(wait.total_seconds(), 0.0)

    def _load(self, ids: list[int]) -> list[_Pending]:
        """The chosen articles, in their order. Text comes from the feed when
        the first source that brought the article is set to "Feed", or is read
        through the signed-in browser and the article is on its site (whose
        pages Feedora never fetches; a link post leading off it is fetched),
        or is of a kind whose entry text is the post's own and the article has
        some, or when an appearance's discussion is the article itself, or
        when the article's address is its media file."""
        own = ", ".join("?" * len(_OWN_TEXT))
        rows = self._db.execute(
            "SELECT i.id, i.url, i.url_key, i.title, t.feed_content_z,"
            f" (SELECT (s.text_from = 'feed' AND NOT {_VIA_BROWSER_SQL})"
            "  OR (s.kind IN ("
            + own
            + ") AND t.feed_content_z IS NOT NULL) FROM item_sources a"
            "  JOIN sources s ON s.id = a.source_id WHERE a.item_id = i.id"
            "  ORDER BY a.first_seen_at, s.id LIMIT 1),"
            f" (SELECT CASE WHEN {_VIA_BROWSER_SQL} THEN s.url END"
            "  FROM item_sources a JOIN sources s ON s.id = a.source_id"
            "  WHERE a.item_id = i.id ORDER BY a.first_seen_at, s.id LIMIT 1),"
            " (SELECT json_group_array(a.comments_url) FROM item_sources a"
            "  WHERE a.item_id = i.id AND a.comments_url IS NOT NULL),"
            f" (SELECT CASE WHEN {AS_BROWSER_SQL} THEN s.url END FROM item_sources a"
            "  JOIN sources s ON s.id = a.source_id WHERE a.item_id = i.id"
            "  ORDER BY a.first_seen_at, s.id LIMIT 1),"
            " CASE WHEN i.content_from IS NULL THEN 0 ELSE i.page_tries END,"
            " i.media_url IS NOT NULL AND i.media_url = i.url,"
            " (SELECT s.kind = 'youtube' FROM item_sources a"
            "  JOIN sources s ON s.id = a.source_id WHERE a.item_id = i.id"
            "  ORDER BY a.first_seen_at, s.id LIMIT 1)"
            " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
            f" WHERE i.id IN ({', '.join('?' * len(ids))})",
            (*_OWN_TEXT, *ids),
        ).fetchall()
        by_id = {
            item_id: _Pending(
                id=item_id,
                url=url,
                key=key,
                title=title,
                feed_z=feed_z,
                # An entry whose address is its media file has no page.
                from_feed=bool(feed_source)
                or (via_site is not None and same_site(url, via_site))
                or bool(is_file)
                or _links_back(key, json.loads(comments)),
                as_browser=bool(browser_site) and same_site(url, browser_site),
                via_site=via_site,
                tries=tries,
                video=bool(video),
            )
            for (
                item_id,
                url,
                key,
                title,
                feed_z,
                feed_source,
                via_site,
                comments,
                browser_site,
                tries,
                is_file,
                video,
            ) in rows
        }
        return [by_id[item_id] for item_id in ids if item_id in by_id]

    async def _extract(self, item: _Pending) -> None:
        """One article's extraction, whose failure is its own: a bug leaves it
        title-only rather than ending the pass, which would retry it forever."""
        try:
            text = await self._text(item)
        except Exception as error:
            log.error(
                "Article not extracted",
                exc_info=error,
                extra={"fields": {"item": item.id}},
            )
            text = Text("none")
        if item.tries:
            self._store_retry(item, text)
        else:
            self._store(item, text)

    async def _text(self, item: _Pending) -> Text:
        if item.from_feed:
            feed = await feed_text(item.id, item.url, item.feed_z)
            if item.video:
                return await self._video_text(item, feed)
            return Text("feed", feed) if feed else Text("none")
        page = await fetch_page(
            self._state.fetcher,
            item.id,
            item.url,
            item.as_browser,
            in_bulk=True,
            not_on=item.via_site,
        )
        if page is None:
            return Text("pdf")
        feed = await feed_text(item.id, item.url, item.feed_z)
        if (
            page.markdown
            and describes(page.description, item.title)
            and not tells(feed)
            and not agrees(page.markdown, page.description or "")
        ):
            # A notice in place of the article it describes: no text at all,
            # so the feed's stands in, however short.
            page = replace(page, markdown=None)
        if feed and (
            _shorter(page.markdown, feed)
            if page.blocked == "paywall"
            else _feed_wins(page.markdown, feed)
        ):
            # The page's language and canonical URL stand for a page that is
            # not the article shown.
            return Text("fallback", feed, again=page.again, blocked=page.blocked)
        if page.markdown:
            return Text(
                "page",
                page.markdown,
                page.lang,
                page.canonical,
                blocked=page.blocked,
                published_at=page.published_at,
                picture=page.picture,
            )
        return Text(
            "none",
            lang=page.lang,
            canonical=page.canonical,
            again=page.again,
            blocked=page.blocked,
        )

    async def _video_text(self, item: _Pending, feed: str | None) -> Text:
        """A video's description, then its transcript when YouTube gives one;
        without it, the description alone, and another try when it may come."""
        try:
            found = await transcript(self._state.fetcher, item.url)
        except Exception as error:
            # A bug, or an answer no test foresaw: the description stays.
            log.error(
                "Transcript not read",
                exc_info=error,
                extra={"fields": {"item": item.id}},
            )
            found = Transcript()
        if found.markdown is None:
            again = found.again
            return (
                Text("feed", feed, again=again) if feed else Text("none", again=again)
            )
        markdown = f"{feed}\n\n{found.markdown}" if feed else found.markdown
        return Text("feed", markdown, found.lang, transcript=True)

    def _retry(self, text: Text, tries: int) -> tuple[str | None, int]:
        """When the page is asked again after this try, the `tries`th, and the
        tries to record; no time once the tries are spent or none is needed."""
        if not text.again or tries > len(RETRY_AFTER):
            return None, 0
        return db_time(self._now() + RETRY_AFTER[tries - 1]), tries

    def _store(self, item: _Pending, text: Text) -> None:
        """Writes the text, its search row, length and hash. An article deleted
        or given a text meanwhile is left as it is, and so is another article
        given its id since (its key differs).

        A canonical URL that another visible article already has merges this
        one into it, which keeps its own text. Else it becomes this article's
        address and key: the page it names is the one that was read, wherever
        the feed's link redirected. A hidden article keeps its own: merged,
        the user's state would go with it at the purge."""
        with transaction(self._db):
            pending = self._db.execute(
                "SELECT 1 FROM items"
                " WHERE id = ? AND url_key = ? AND content_from IS NULL",
                (item.id, item.key),
            ).fetchone()
            if not pending:
                return
            key = url_key(text.canonical) if text.canonical else item.key
            if key != item.key:
                row = self._db.execute(
                    "SELECT id, hidden_at IS NULL FROM items WHERE url_key = ?",
                    (key,),
                ).fetchone()
                if row and row[1]:
                    [into, _] = row
                    merge_item(self._db, item.id, into)
                    log.info(
                        "Article merged by its canonical URL",
                        extra={"fields": {"item": item.id, "into": into}},
                    )
                    return
                if row is None:
                    self._db.execute(
                        "UPDATE items SET url = ?, url_key = ? WHERE id = ?",
                        (text.canonical, key, item.id),
                    )
            retry_at, tries = self._retry(text, 1)
            write_text(
                self._db,
                item.id,
                item.title,
                text,
                pending_only=True,
                retry_at=retry_at,
                tries=tries,
            )

    def _store_retry(self, item: _Pending, text: Text) -> None:
        """After another try of a page: its text replaces the feed text shown
        meanwhile. Without one, the text shown stays, and the next try is set
        or the tries end. An article deleted, or given a text by the reader
        meanwhile, is left as it is, and so is another article given its id
        since; its address stays the feed's."""
        with transaction(self._db):
            if text.content_from == "page" or text.transcript:
                due = self._db.execute(
                    "SELECT 1 FROM items"
                    " WHERE id = ? AND url_key = ? AND page_retry_at IS NOT NULL",
                    (item.id, item.key),
                ).fetchone()
                if due:
                    write_text(self._db, item.id, item.title, text, pending_only=False)
                    log.info(
                        "Page read at another try",
                        extra={"fields": {"item": item.id, "tries": item.tries + 1}},
                    )
                return
            retry_at, tries = self._retry(text, item.tries + 1)
            self._db.execute(
                "UPDATE items SET page_retry_at = ?, page_tries = ?, page_blocked = ?"
                " WHERE id = ? AND url_key = ? AND page_retry_at IS NOT NULL",
                (retry_at, tries, text.blocked, item.id, item.key),
            )


def _spread(waiting: list[tuple[int, str]]) -> list[int]:
    """The ids of at most PER_PASS waiting articles, in their order, with no
    more of one host than the fetcher asks at once: the others of that host
    would only wait behind them, and hold the pass with them."""
    taken: dict[str, int] = {}
    chosen = []
    for item_id, url in waiting:
        host = (urlsplit(url).hostname or "").lower()
        if taken.get(host, 0) >= MAX_PER_HOST:
            continue
        taken[host] = taken.get(host, 0) + 1
        chosen.append(item_id)
        if len(chosen) == PER_PASS:
            break
    return chosen
