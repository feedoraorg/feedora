"""The extract loop: the readable text of each visible article, as Markdown.

Page mode fetches the article's page and extracts its main text, keeping images,
tables and links. Fragment mode converts the feed's own content instead: for a
source set to "Feed", and for a post that links back to its own platform, such
as an Ask HN post whose page is its discussion. A page that fails, or yields
less text than the feed carries when that is too little, falls back to the feed
text; with neither, the article is title-only. A PDF stays title-only. Both
modes first turn embedded videos into links and keep image sizes (`embeds`).

Fetches run on the event loop, the extraction itself on the parsing thread, and
the results are written back on the event loop.
"""

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from typing import Literal

import trafilatura
from lxml.html import HtmlElement
from starlette.datastructures import State
from trafilatura.settings import use_config
from trafilatura.utils import load_html

from feedora.core.db import transaction
from feedora.core.http import FetchError, Purpose, mask_url
from feedora.core.jobs import Pass
from feedora.core.threads import on_parsing_thread
from feedora.items.embeds import prepare
from feedora.items.storage import compress, decompress, primary_subtag
from feedora.items.urls import url_key

# The job's name, which the fetch loop wakes after storing new articles.
EXTRACT_JOB = "extract"
# Articles handled in one pass; a longer backlog goes on in the next, at once.
PER_PASS = 20
# Page text shorter than this, in characters of plain text, is too little when
# the feed carries more. trafilatura's own minimum for a page's main text.
MIN_PAGE_CHARS = 250
# Without <article>, trafilatura drops images in <figure> or <div> and leading
# headings; the opening <p> keeps text that comes before the first block.
FRAGMENT_WRAPPER = "<html><body><article><p>{}</article></body></html>"
# Pages with more elements are not extracted, as trafilatura has no time limit
# off the main thread and such a tree can hold the parsing thread for seconds.
# Real articles stay far below it.
MAX_PAGE_ELEMENTS = 50_000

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
    return embeds.restore(text).strip() or None if text else None


@dataclass(frozen=True)
class Page:
    """What a fetched page gave."""

    markdown: str | None
    # The page's declared language, as a primary subtag.
    lang: str | None


def page_text(body: bytes, url: str) -> Page:
    """The main text of an article page, and its `<html lang>`."""
    tree = load_html(body)
    if tree is None:
        return Page(None, None)
    # Read first: extraction changes the tree.
    lang = primary_subtag(tree.get("lang"))
    if sum(1 for _ in tree.iter()) > MAX_PAGE_ELEMENTS:
        return Page(None, lang)
    return Page(_markdown(tree, url, fragment=False), lang)


def fragment_text(html: str, url: str) -> str | None:
    """A feed's content as Markdown; `url` resolves its relative links."""
    tree = load_html(FRAGMENT_WRAPPER.format(html))
    if tree is None:
        return None
    return _markdown(tree, url, fragment=True)


# The target of a Markdown link or image, which is no text of the article:
# `](url)` or `](<url>)`, the form trafilatura writes for URLs with parentheses.
_LINK_TARGET = re.compile(r"(?<!\\)\]\((?:<[^>]*>|[^)\s]*)\)")


def plain_text(markdown: str) -> str:
    """The text that search indexes: the Markdown without link and image targets.
    The search tokenizer already ignores Markdown's marks."""
    return _LINK_TARGET.sub("] ", markdown)


def text_hash(markdown: str) -> str:
    """What summaries, chats and audio record of the text they were made from."""
    return hashlib.sha256(markdown.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class _Pending:
    id: int
    url: str
    title: str
    feed_z: bytes | None
    from_feed: bool


@dataclass(frozen=True)
class Text:
    content_from: ContentFrom
    markdown: str | None = None
    # Declared by the page, when one was read.
    lang: str | None = None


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


class ExtractLoop:
    """The pass of the `extract` job, on the app's writer connection and shared
    fetcher."""

    def __init__(self, state: State) -> None:
        self._state = state

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    async def run_pass(self) -> Pass:
        # Visible articles only, newest first, as the reader is most likely to
        # open those; a restored article is new again. Text comes from the feed
        # when the first source that brought the article is set to "Feed", or
        # when an appearance's discussion is the article itself.
        rows = self._db.execute(
            "SELECT i.id, i.url, i.url_key, i.title, i.feed_content_z,"
            " (SELECT s.text_from = 'feed' FROM item_sources a"
            "  JOIN sources s ON s.id = a.source_id WHERE a.item_id = i.id"
            "  ORDER BY a.first_seen_at, s.id LIMIT 1),"
            " (SELECT json_group_array(a.comments_url) FROM item_sources a"
            "  WHERE a.item_id = i.id AND a.comments_url IS NOT NULL)"
            " FROM items i WHERE i.content_from IS NULL AND i.hidden_at IS NULL"
            " ORDER BY i.first_seen_at DESC, i.id DESC LIMIT ?",
            (PER_PASS + 1,),
        ).fetchall()
        pending = [
            _Pending(
                id=item_id,
                url=url,
                title=title,
                feed_z=feed_z,
                from_feed=bool(feed_source) or _links_back(key, json.loads(comments)),
            )
            for item_id, url, key, title, feed_z, feed_source, comments in rows
        ]
        async with asyncio.TaskGroup() as group:
            for item in pending[:PER_PASS]:
                group.create_task(self._extract(item))
        if len(pending) > PER_PASS:
            [backlog] = self._db.execute(
                "SELECT count(*) FROM items"
                " WHERE content_from IS NULL AND hidden_at IS NULL"
            ).fetchone()
            return Pass(backlog=backlog, next_check=0)
        return Pass()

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
        self._store(item, text)

    async def _text(self, item: _Pending) -> Text:
        if item.from_feed:
            feed = await self._feed_text(item)
            return Text("feed", feed) if feed else Text("none")
        page = await self._page(item)
        if page is None:
            return Text("pdf")
        if page.markdown is None or len(plain_text(page.markdown)) < MIN_PAGE_CHARS:
            feed = await self._feed_text(item)
            if feed and len(plain_text(feed)) > len(plain_text(page.markdown or "")):
                return Text("fallback", feed, page.lang)
        if page.markdown:
            return Text("page", page.markdown, page.lang)
        return Text("none", lang=page.lang)

    async def _feed_text(self, item: _Pending) -> str | None:
        if item.feed_z is None:
            return None
        try:
            html = decompress(item.feed_z)
            return await on_parsing_thread(fragment_text, html, item.url)
        except Exception as error:
            log.error(
                "Feed text not extracted",
                exc_info=error,
                extra={"fields": {"item": item.id}},
            )
            return None

    async def _page(self, item: _Pending) -> Page | None:
        """The page's text, empty when it could not be had; None for a PDF."""
        fields: dict[str, object] = {"item": item.id, "url": mask_url(item.url)}
        try:
            fetched = await self._state.fetcher.fetch(item.url, Purpose.PAGE)
        except FetchError as error:
            log.info("Page not fetched", extra={"fields": {**fields, "error": error}})
            return Page(None, None)
        if fetched.pdf:
            return None
        if not 200 <= fetched.status < 300:
            log.info(
                "Page not fetched",
                extra={"fields": {**fields, "status": fetched.status}},
            )
            return Page(None, None)
        try:
            return await on_parsing_thread(page_text, fetched.body, fetched.url)
        except Exception as error:
            # A bug or a page trafilatura can't read: the feed text stands in.
            log.error("Page not extracted", exc_info=error, extra={"fields": fields})
            return Page(None, None)

    def _store(self, item: _Pending, text: Text) -> None:
        """Writes the text, its search row, length and hash. An article deleted
        or given a text meanwhile is left as it is."""
        markdown = text.markdown
        plain = plain_text(markdown) if markdown else ""
        with transaction(self._db):
            cursor = self._db.execute(
                "UPDATE items SET content_from = ?, content_md_z = ?,"
                " content_len = ?, text_hash = ?, lang = coalesce(?, lang)"
                " WHERE id = ? AND content_from IS NULL",
                (
                    text.content_from,
                    compress(markdown) if markdown else None,
                    len(plain) if markdown else None,
                    text_hash(markdown) if markdown else None,
                    text.lang,
                    item.id,
                ),
            )
            if cursor.rowcount and markdown:
                # A contentless-delete table updates all its columns at once.
                self._db.execute(
                    "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
                    (item.title, plain, item.id),
                )
