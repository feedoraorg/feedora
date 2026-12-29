# SPDX-License-Identifier: AGPL-3.0-only

"""An article's stored text: written with its search row, length and hash."""

import hashlib
import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from feedora.core.db import db_time, transaction
from feedora.core.stored import store, stored_json
from feedora.items.access import Blocked
from feedora.items.markdown import plain_text
from feedora.items.pictures import text_picture
from feedora.items.search_index import UNSPACED_TEXT, VERSION, index_text
from feedora.items.storage import (
    LOWER_LISTED,
    compress,
    decompress,
)

log = logging.getLogger(__name__)

ContentFrom = Literal["page", "feed", "fallback", "none", "pdf"]


# A Markdown heading's line, and its text.
_HEADING = re.compile(r"#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*")


def _comparable(text: str) -> str:
    return " ".join(text.split()).casefold()


# What a page sets between its top and its title: an author, a date, a link.
_MAX_LINES_ABOVE_TITLE = 5
_MAX_LINE_ABOVE_TITLE = 80
_SENTENCE_END = tuple(".!?:…。\uff01\uff1f\uff1a")


def without_title(markdown: str, title: str) -> str:
    """The text without a heading at its start that repeats the article's
    title, case and spacing aside: the reader shows the title already, as pages
    do above their text. A few short lines may come before it, such as the
    author's name and the date, which stay."""
    lines = markdown.lstrip("\n").split("\n")
    above = 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        heading = _HEADING.fullmatch(line.strip())
        if heading:
            if _comparable(heading[1]) != _comparable(title):
                return markdown
            rest = "\n".join(lines[i + 1 :]).lstrip("\n")
            return "\n".join([*lines[:i], rest])
        shown = plain_text(line).strip(" []*_")
        above += 1
        if (
            above > _MAX_LINES_ABOVE_TITLE
            or len(shown) > _MAX_LINE_ABOVE_TITLE
            or shown.endswith(_SENTENCE_END)
            or not shown[:1].isalnum()
        ):
            return markdown
    return markdown


def text_hash(markdown: str) -> str:
    """What summaries, chats and audio record of the text they were made from."""
    return hashlib.sha256(markdown.encode()).hexdigest()[:12]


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
    # How long to wait at least before it, and whether the page was asked for
    # at all (`Page`).
    wait: timedelta | None = None
    asked: bool = True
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
    if not cursor.rowcount:
        return False
    if markdown:
        db.execute(
            "INSERT INTO item_texts (item_id, content_md_z) VALUES (?, ?)"
            " ON CONFLICT (item_id) DO UPDATE SET content_md_z = excluded.content_md_z",
            (item_id, compress(markdown)),
        )
        # A contentless-delete table updates all its columns at once.
        db.execute(
            "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
            (index_text(title), index_text(plain), item_id),
        )
    else:
        # No row is kept without a text.
        db.execute(
            "UPDATE item_texts SET content_md_z = NULL WHERE item_id = ?", (item_id,)
        )
        db.execute(
            "DELETE FROM item_texts WHERE item_id = ? AND feed_content_z IS NULL",
            (item_id,),
        )
    # The embed loop embeds the new text.
    db.execute("DELETE FROM embeddings WHERE item_id = ?", (item_id,))
    return True


SEARCH_INDEX_KEY = "search_index"


def update_search_index(db: sqlite3.Connection) -> None:
    """Startup: writes again the search rows written under older rules, those of
    the articles with a script without spaces. A failure is tried again at the
    next start: only words inside a sentence aren't found meanwhile."""
    if stored_json(db, SEARCH_INDEX_KEY) == str(VERSION):
        return
    count = 0
    try:
        with transaction(db):
            rows = db.execute(
                "SELECT i.id, i.title, t.content_md_z FROM items i"
                " LEFT JOIN item_texts t ON t.item_id = i.id"
            )
            for item_id, title, text_z in rows:
                plain = plain_text(decompress(text_z)) if text_z else ""
                if UNSPACED_TEXT.search(title) or UNSPACED_TEXT.search(plain):
                    count += db.execute(
                        "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
                        (index_text(title), index_text(plain), item_id),
                    ).rowcount
            store(db, SEARCH_INDEX_KEY, VERSION)
    except sqlite3.Error as error:  # such as a full disk
        log.warning(
            "Search index not updated: tried again at the next start",
            extra={"fields": {"error": error}},
        )
        return
    if count:
        log.info("Search index updated", extra={"fields": {"articles": count}})
