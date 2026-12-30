# SPDX-License-Identifier: AGPL-3.0-only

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
An article left title-only comes back here once if its feed gives its text later
(`storage`).

A page that could not be had for a reason that may not last (no answer, a rate
limit, a refusal) is asked again 30 minutes later, then 3 hours after that, or
later when the site says so; the feed text shows meanwhile, and stays if the
page never comes. One whose host is left alone is asked once the pause ends,
and has lost no try, during its first 2 days. A pass takes at most 2 articles of
one host, so that a slow or refusing host holds back only its own.

Fetches run on the event loop, the extraction itself on the parsing thread, and
the results are written back on the event loop.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from starlette.datastructures import State

from feedora.core.db import db_time, transaction
from feedora.core.http import (
    Fetcher,
    FetchError,
    HostPaused,
    Purpose,
    Unreachable,
    mask_url,
    retry_after,
    same_site,
    spread,
)
from feedora.core.jobs import Pass, seconds_until
from feedora.core.threads import on_parsing_thread
from feedora.items.access import answer_blocked
from feedora.items.agreement import agrees, describes, feed_wins, shorter, tells
from feedora.items.markdown import Page, fragment_text, page_text
from feedora.items.storage import (
    FIRST_SOURCE_SQL,
    decompress,
    merge_item,
)
from feedora.items.texts import Text, write_text
from feedora.items.urls import url_key
from feedora.sources import google_news
from feedora.sources.registry import KINDS
from feedora.sources.web import AS_BROWSER_SQL, VIA_BROWSER_SQL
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
# The longest a site's `Retry-After` puts such a try off.
MAX_WAIT = timedelta(hours=12)
# How long after an article came the pauses of its host cost it no try: a host
# that refuses for good must not gather articles forever.
PAUSES_FREE = timedelta(days=2)
# The answers that may not last: a refusal or rate limit, which a burst of
# requests brings on. A server's own trouble (5xx) may not either.
RETRY_STATUSES = frozenset({403, 406, 408, 429})

# The kinds whose entry text is its post's own words (a Show HN write-up).
_OWN_TEXT = tuple(kind.name for kind in KINDS if kind.posts_own_text)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Pending:
    id: int
    url: str
    key: str
    title: str
    feed_z: bytes | None
    from_feed: bool
    # Its comments' addresses, one per appearance that has one.
    discussions: list[str]
    # Whether its page is asked as a browser.
    as_browser: bool = False
    # The page of the source read through the signed-in browser that brought
    # it: its page is never read on that site, even after a redirect.
    via_site: str | None = None
    # Whether it already shows its feed text, or none, while its page waits
    # for another try, and the tries already made for it.
    retry: bool = False
    tries: int = 0
    # Whether it came less than PAUSES_FREE ago.
    recent: bool = True
    # A video of a YouTube source, whose transcript follows its description.
    video: bool = False


async def feed_text(
    item_id: int, url: str, feed_z: bytes | None, discussions: list[str]
) -> str | None:
    """The article's feed content as Markdown, if it has any; `discussions` are
    its comments' addresses."""
    if feed_z is None:
        return None
    try:
        html = decompress(feed_z)
        return await on_parsing_thread(fragment_text, html, url, discussions)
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
        if isinstance(error, HostPaused):
            return Page(None, again=True, wait=error.delay, asked=False)
        return Page(None, again=isinstance(error, Unreachable))
    if not_on is not None and same_site(fetched.url, not_on):
        log.info(
            "Page not read: its site is read through the browser",
            extra={"fields": fields},
        )
        return Page(None)
    if fetched.pdf:
        return None
    blocked = answer_blocked(fetched.status, fetched.headers)
    if blocked == "challenge" or not fetched.ok:
        log.info(
            "Page not fetched",
            extra={"fields": {**fields, "status": fetched.status, "blocked": blocked}},
        )
        # A bot check may pass at another try, as a refusal may.
        again = (
            blocked == "challenge"
            or fetched.status in RETRY_STATUSES
            or fetched.status >= 500
        )
        wait = retry_after(fetched.headers, datetime.now(UTC)) if again else None
        return Page(None, again=again, wait=wait, blocked=blocked)
    try:
        return await on_parsing_thread(page_text, fetched.markup(), fetched.url)
    except Exception as error:
        # A bug or a page trafilatura can't read: the feed text stands in.
        log.error("Page not extracted", exc_info=error, extra={"fields": fields})
        return Page(None)


def page_as_browser(db: sqlite3.Connection, item_id: int, url: str) -> bool:
    """Whether the article's page is asked as a browser: the first source that
    brought it is read as one, and the page is on that source's site."""
    row = db.execute(
        f"SELECT s.url, {AS_BROWSER_SQL} FROM items i"
        f" JOIN sources s ON s.id = {FIRST_SOURCE_SQL} WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    return bool(row and row[1]) and same_site(url, row[0])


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
    # try of their page. Both newest first. The few due are named by their
    # index: SQLite would rather read every article in the asked order.
    _UNEXTRACTED = "items WHERE hidden_at IS NULL AND content_from IS NULL"
    _RETRY = (
        "items INDEXED BY items_page_retry_at"
        " WHERE hidden_at IS NULL AND content_from IS NOT NULL"
        " AND page_retry_at <= :now"
    )

    async def run_pass(self) -> Pass:
        now = db_time(self._now())
        # Those without a text first, newest first, as the reader is most
        # likely to open those; a restored article is new again.
        waiting = self._waiting(self._UNEXTRACTED, now, WINDOW + 1)
        if len(waiting) <= WINDOW:
            waiting += self._waiting(self._RETRY, now, WINDOW + 1 - len(waiting))
        chosen = spread(waiting[:WINDOW], PER_PASS)
        pending = self._load([item_id for item_id, _ in chosen])
        async with asyncio.TaskGroup() as group:
            for item in pending:
                group.create_task(self._extract(item))
        if len(waiting) > len(chosen):
            [backlog] = self._db.execute(
                f"SELECT (SELECT count(*) FROM {self._UNEXTRACTED})"
                f" + (SELECT count(*) FROM {self._RETRY})",
                {"now": db_time(self._now())},
            ).fetchone()
            return Pass(backlog=backlog, next_check=0)
        return Pass(next_check=self._until_next())

    def _waiting(self, articles: str, now: str, limit: int) -> list[tuple[int, str]]:
        return self._db.execute(
            f"SELECT id, url FROM {articles}"
            " ORDER BY first_seen_at DESC, id DESC LIMIT :limit",
            {"now": now, "limit": limit},
        ).fetchall()

    def _until_next(self) -> float | None:
        """The seconds until the next page is due for another try, if any."""
        [next_at] = self._db.execute(
            # The condition lets SQLite use the index of the few waiting.
            "SELECT min(page_retry_at) FROM items"
            " WHERE hidden_at IS NULL AND page_retry_at IS NOT NULL"
        ).fetchone()
        if next_at is None:
            return None
        return seconds_until(datetime.fromisoformat(next_at), self._now())

    def _load(self, ids: list[int]) -> list[_Pending]:
        """The chosen articles, in their order. Text comes from the feed when
        the first source that brought the article is set to "Feed", or is read
        through the signed-in browser and the article is on its site (whose
        pages Feedora never fetches; a link post leading off it is fetched),
        or is of a kind whose entry text is the post's own and the article has
        some, or when an appearance's discussion is the article itself, or
        when the article's address is its media file."""
        rows = self._db.execute(
            "SELECT i.id, i.url, i.url_key, i.title, t.feed_content_z,"
            " i.content_from IS NOT NULL,"
            " CASE WHEN i.content_from IS NULL THEN 0 ELSE i.page_tries END,"
            " i.first_seen_at > ?,"
            " i.media_url IS NOT NULL AND i.media_url = i.url,"
            " (SELECT json_group_array(a.comments_url) FROM item_sources a"
            "  WHERE a.item_id = i.id AND a.comments_url IS NOT NULL),"
            f" s.url, s.kind, s.text_from, {VIA_BROWSER_SQL}, {AS_BROWSER_SQL}"
            " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
            f" LEFT JOIN sources s ON s.id = {FIRST_SOURCE_SQL}"
            f" WHERE i.id IN ({', '.join('?' * len(ids))})",
            (db_time(self._now() - PAUSES_FREE), *ids),
        ).fetchall()
        by_id = {}
        for (
            item_id,
            url,
            key,
            title,
            feed_z,
            retry,
            tries,
            recent,
            is_file,
            comments,
            source_url,
            kind,
            text_from,
            via_browser,
            as_browser,
        ) in rows:
            via_site = source_url if via_browser else None
            discussions = json.loads(comments)
            by_id[item_id] = _Pending(
                id=item_id,
                url=url,
                key=key,
                title=title,
                feed_z=feed_z,
                from_feed=(text_from == "feed" and not via_browser)
                or (kind in _OWN_TEXT and feed_z is not None)
                or (via_site is not None and same_site(url, via_site))
                # An entry whose address is its media file has no page.
                or bool(is_file)
                or _links_back(key, discussions),
                discussions=discussions,
                as_browser=bool(as_browser) and same_site(url, source_url),
                via_site=via_site,
                retry=bool(retry),
                tries=tries,
                recent=bool(recent),
                video=kind == "youtube",
            )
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
        if item.retry:
            self._store_retry(item, text)
        else:
            self._store(item, text)

    async def _text(self, item: _Pending) -> Text:
        if item.from_feed:
            feed = await feed_text(item.id, item.url, item.feed_z, item.discussions)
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
        feed = await feed_text(item.id, item.url, item.feed_z, item.discussions)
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
            shorter(page.markdown, feed)
            if page.blocked == "paywall"
            else feed_wins(page.markdown, feed)
        ):
            # The page's language and canonical URL stand for a page that is
            # not the article shown.
            return Text(
                "fallback",
                feed,
                again=page.again,
                wait=page.wait,
                asked=page.asked,
                blocked=page.blocked,
            )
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
            wait=page.wait,
            asked=page.asked,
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
            return Text(
                "feed" if feed else "none",
                feed,
                again=found.again,
                wait=found.wait,
                asked=found.asked,
            )
        markdown = f"{feed}\n\n{found.markdown}" if feed else found.markdown
        return Text("feed", markdown, found.lang, transcript=True)

    def _retry(self, item: _Pending, text: Text) -> tuple[str | None, int]:
        """When the page is asked again after this try, and the tries to record;
        no time once the tries are spent or none is needed."""
        if not text.again:
            return None, 0
        wait = min(text.wait or timedelta(), MAX_WAIT)
        if not text.asked and item.recent:
            # Kept in whole seconds: one more, not to come before the end.
            return db_time(self._now() + wait + timedelta(seconds=1)), item.tries
        tries = item.tries + 1
        if tries > len(RETRY_AFTER):
            return None, 0
        return db_time(self._now() + max(RETRY_AFTER[tries - 1], wait)), tries

    def _store(self, item: _Pending, text: Text) -> None:
        """Writes the text, its search row, length and hash. An article deleted
        or given a text meanwhile is left as it is, and so is another article
        given its id since (its key differs).

        A canonical URL that another visible article already has merges this
        one into it, which keeps its own text, or takes this one when it was
        left without any. Else it becomes this article's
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
                    "SELECT id, title, hidden_at IS NULL,"
                    " content_from IS 'none' AND text_removed_at IS NULL"
                    " FROM items WHERE url_key = ?",
                    (key,),
                ).fetchone()
                if row and row[2]:
                    [into, title, _, title_only] = row
                    merge_item(self._db, item.id, into)
                    if title_only and text.markdown:
                        write_text(self._db, into, title, text, pending_only=False)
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
            retry_at, tries = self._retry(item, text)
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
            retry_at, tries = self._retry(item, text)
            self._db.execute(
                "UPDATE items SET page_retry_at = ?, page_tries = ?, page_blocked = ?"
                " WHERE id = ? AND url_key = ? AND page_retry_at IS NOT NULL",
                (retry_at, tries, text.blocked, item.id, item.key),
            )
