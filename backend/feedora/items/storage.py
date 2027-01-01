# SPDX-License-Identifier: AGPL-3.0-only

"""Storing feed entries as articles: one item per normalized URL, with one
appearance per source that carries it."""

import re
import sqlite3
import zlib
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.items.media import Media
from feedora.items.search_index import index_text
from feedora.items.urls import url_key


@dataclass(frozen=True)
class Entry:
    """One entry of a source's feed, as its kind parsed it."""

    guid: str
    url: str
    title: str
    author: str | None = None
    published_at: datetime | None = None
    # The entry's content as the feed gives it.
    content: str | None = None
    comments_url: str | None = None
    # The declared language, as a primary subtag such as "fr".
    lang: str | None = None
    # Its audio or video file, such as a podcast episode's.
    media: Media | None = None
    # The address of its picture, for the list's rows (Article pictures).
    picture: str | None = None


def oldest_first(entries: Sequence[Entry]) -> list[Entry]:
    """A feed's entries in the order to store them: by publisher date, undated
    ones last, ties and undated ones in the feed's order reversed. One fetch's
    entries share their first-seen time, so their ids then follow publication
    in the Latest order (feeds list the newest first)."""
    return sorted(
        reversed(entries),
        key=lambda entry: (entry.published_at is None, entry.published_at or 0),
    )


class Outcome(StrEnum):
    NEW = "new"  # a new item
    ATTACHED = "attached"  # a new appearance of an item known from elsewhere
    KNOWN = "known"  # an appearance already stored
    FILLED = "filled"  # one known without a text, extracted again with its feed's


@dataclass(frozen=True)
class Stored:
    item_id: int
    outcome: Outcome


# The id of the filter rule that hides a new item, given its URL's key, the entry
# and the time it was first seen; None to keep it visible.
Hide = Callable[[str, Entry, datetime], int | None]


# The source that brought the article `i` first, by its id.
FIRST_SOURCE_SQL = (
    "(SELECT a.source_id FROM item_sources a WHERE a.item_id = i.id"
    " ORDER BY a.first_seen_at, a.source_id LIMIT 1)"
)

# A publisher's date filled in after the article was stored, bound twice as
# `?`: older than its listed_at, it lowers it (architecture §6), except in
# Saved pages, which keep their save time. A SET clause of an UPDATE of items,
# before published_at changes.
LOWER_LISTED = (
    "listed_at = CASE WHEN published_at IS NULL AND ? < listed_at"
    " AND NOT EXISTS (SELECT 1 FROM item_sources a"
    " JOIN sources s ON s.id = a.source_id"
    " WHERE a.item_id = items.id AND s.kind = 'pages')"
    " THEN ? ELSE listed_at END"
)


def store_entry(
    connection: sqlite3.Connection,
    source_id: int,
    entry: Entry,
    now: datetime,
    hide: Hide = lambda key, entry, now: None,
    listed_now: bool = False,
) -> Stored:
    """Insert the entry as a new item, or attach it to the item it already is.

    The appearance is found by the entry's guid in this source, else the item by
    the URL's key. Another guid with the same URL in the same source, such as a
    repost on Hacker News, is one more appearance of the item, with its own
    comments link. A known entry that changed only fills gaps, such as a missing
    feed text: the rest of a later edit is ignored. One whose address and title
    both changed fills none: its guid may be another article's now. Raises
    ValueError when the URL is not an http(s) URL.

    A new item is hidden when `hide` names a rule: the source's filters
    (filters/rules.py), which never run again on a known item.

    A new item lists in Latest by its publisher's date, or by `now` with
    `listed_now`: a saved page, saved to be read next, or a story that reached
    a front page (`Feed.by_arrival`).
    """
    with transaction(connection):
        return _store(connection, source_id, entry, now, hide, listed_now)


def store_entries(
    connection: sqlite3.Connection,
    source_id: int,
    entries: Sequence[Entry],
    now: datetime,
    hide: Hide = lambda key, entry, now: None,
    listed_now: bool = False,
) -> Counter[Outcome]:
    """`store_entry` for each entry of one fetch, in the order given and in one
    transaction: a feed's 200 entries are one write to the disk, not 200. An
    entry whose URL is not an http(s) URL once normalized is skipped. Returns
    how many had each outcome."""
    outcomes = Counter[Outcome]()
    with transaction(connection):
        for entry in entries:
            try:
                stored = _store(connection, source_id, entry, now, hide, listed_now)
            except ValueError:
                # Raised before anything is written for the entry.
                continue
            outcomes[stored.outcome] += 1
    return outcomes


def _store(
    connection: sqlite3.Connection,
    source_id: int,
    entry: Entry,
    now: datetime,
    hide: Hide,
    listed_now: bool,
) -> Stored:
    """`store_entry`, in the caller's transaction."""
    # A site's JSON can cut an emoji in half, which SQLite refuses.
    entry = replace(
        entry,
        guid=whole_characters(entry.guid),
        title=whole_characters(entry.title),
        author=whole_characters(entry.author) if entry.author else entry.author,
        content=whole_characters(entry.content) if entry.content else entry.content,
    )
    key = url_key(entry.url)
    published_at = db_time(entry.published_at) if entry.published_at else None
    seen_at = db_time(now)
    media = entry.media
    media_row = (media.url, media.type, media.seconds) if media else (None,) * 3
    row = connection.execute(
        "SELECT i.id, i.url_key != ? AND i.title != ?"
        " FROM item_sources a JOIN items i ON i.id = a.item_id"
        " WHERE a.source_id = ? AND a.guid = ?",
        (key, entry.title, source_id, entry.guid),
    ).fetchone()
    if row:
        [item_id, reused] = row
        outcome = Outcome.KNOWN
        if reused:
            return Stored(item_id, outcome)
        connection.execute(
            "UPDATE item_sources SET comments_url = coalesce(comments_url, ?)"
            " WHERE source_id = ? AND guid = ?",
            (entry.comments_url, source_id, entry.guid),
        )
    else:
        row = connection.execute(
            "SELECT id FROM items WHERE url_key = ?", (key,)
        ).fetchone()
        if row:
            [item_id] = row
            outcome = Outcome.ATTACHED
        else:
            rule_id = hide(key, entry, now)
            [item_id] = connection.execute(
                "INSERT INTO items (url, url_key, title, author, published_at,"
                " first_seen_at, listed_at, lang, feed_lang,"
                " hidden_by_rule_id, hidden_at, media_url, media_type, media_seconds,"
                " picture_url)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " RETURNING id",
                (
                    entry.url,
                    key,
                    entry.title,
                    entry.author,
                    published_at,
                    seen_at,
                    # The Latest order's time: a date after the arrival
                    # counts as the arrival.
                    seen_at if listed_now else min(published_at or seen_at, seen_at),
                    entry.lang,
                    entry.lang,
                    rule_id,
                    seen_at if rule_id else None,
                    *media_row,
                    entry.picture,
                ),
            ).fetchone()
            connection.execute(
                "INSERT INTO items_fts (rowid, title, content) VALUES (?, ?, '')",
                (item_id, index_text(entry.title)),
            )
            outcome = Outcome.NEW
        connection.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, comments_url,"
            " first_seen_at) VALUES (?, ?, ?, ?, ?)",
            (item_id, source_id, entry.guid, entry.comments_url, seen_at),
        )
    if outcome is not Outcome.NEW:
        connection.execute(
            f"UPDATE items SET author = coalesce(author, ?), {LOWER_LISTED},"
            " published_at = coalesce(published_at, ?),"
            " lang = coalesce(lang, ?), feed_lang = coalesce(feed_lang, ?),"
            " picture_url = coalesce(picture_url, ?)"
            " WHERE id = ?",
            (
                entry.author,
                published_at,
                published_at,
                published_at,
                entry.lang,
                entry.lang,
                entry.picture,
                item_id,
            ),
        )
        if media:
            # A file once known stays: only an article without one gets it.
            connection.execute(
                "UPDATE items SET media_url = ?, media_type = ?, media_seconds = ?"
                " WHERE id = ? AND media_url IS NULL",
                (*media_row, item_id),
            )
    if entry.content and _keep_feed_text(connection, item_id, entry.content):
        outcome = Outcome.FILLED
    return Stored(item_id, outcome)


def _keep_feed_text(connection: sqlite3.Connection, item_id: int, content: str) -> bool:
    """Keeps the feed's text of an article without one, unless Keep article
    text removed its text. One that was left without any text is then to be
    extracted again, which happens once as the text is kept: True for it."""
    [kept, title_only] = connection.execute(
        "SELECT i.text_removed_at IS NOT NULL OR t.feed_content_z IS NOT NULL,"
        " i.content_from IS 'none'"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if kept:
        return False
    connection.execute(
        "INSERT INTO item_texts (item_id, feed_content_z) VALUES (?, ?)"
        " ON CONFLICT (item_id) DO UPDATE SET feed_content_z = excluded.feed_content_z",
        (item_id, compress(content)),
    )
    if title_only:
        connection.execute(
            "UPDATE items SET content_from = NULL, page_retry_at = NULL,"
            " page_tries = 0 WHERE id = ?",
            (item_id,),
        )
    return bool(title_only)


def merge_item(connection: sqlite3.Connection, item_id: int, into: int) -> None:
    """Moves the item's appearances and each user's state to the item `into`,
    then deletes it, in the caller's transaction.

    The state merges field by field: read, starred, picked, feedback and AI use that
    either item has stay, `into`'s own first; reading times add up. Highlights
    move over as they are, and so do the topics the user chose, places in digests
    and the chat, unless `into` has its own.
    """
    connection.execute(
        "UPDATE item_sources SET item_id = ? WHERE item_id = ?", (into, item_id)
    )
    connection.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at,"
        " feedback, feedback_at, read_seconds, read_seconds_at, ai_action_at,"
        " picked_at, learned_seconds)"
        " SELECT user_id, ?, read_at, read_via, starred_at, feedback, feedback_at,"
        " read_seconds, read_seconds_at, ai_action_at, picked_at, learned_seconds"
        " FROM item_state WHERE item_id = ?"
        " ON CONFLICT (user_id, item_id) DO UPDATE SET"
        " read_via = CASE WHEN read_at IS NULL THEN excluded.read_via"
        "  ELSE read_via END,"
        " read_at = coalesce(read_at, excluded.read_at),"
        " starred_at = coalesce(starred_at, excluded.starred_at),"
        " picked_at = coalesce(picked_at, excluded.picked_at),"
        " feedback_at = CASE WHEN feedback IS NULL THEN excluded.feedback_at"
        "  ELSE feedback_at END,"
        " feedback = coalesce(feedback, excluded.feedback),"
        " read_seconds = CASE WHEN read_seconds IS NULL THEN excluded.read_seconds"
        "  ELSE read_seconds + coalesce(excluded.read_seconds, 0) END,"
        " learned_seconds = CASE WHEN learned_seconds IS NULL"
        "  THEN excluded.learned_seconds"
        "  ELSE learned_seconds + coalesce(excluded.learned_seconds, 0) END,"
        " read_seconds_at = coalesce("
        "  max(read_seconds_at, excluded.read_seconds_at),"
        "  read_seconds_at, excluded.read_seconds_at),"
        " ai_action_at = coalesce(ai_action_at, excluded.ai_action_at)",
        (into, item_id),
    )
    connection.execute(
        "UPDATE highlights SET item_id = ? WHERE item_id = ?", (into, item_id)
    )
    connection.execute(
        "UPDATE digests SET text = replace(text, ?, ?)"
        " WHERE id IN (SELECT digest_id FROM digest_items WHERE item_id = ?)",
        (f"(feedora:item/{item_id})", f"(feedora:item/{into})", item_id),
    )
    for table in ("topic_examples", "digest_items", "chats"):
        connection.execute(
            f"UPDATE OR IGNORE {table} SET item_id = ? WHERE item_id = ?",
            (into, item_id),
        )
    # The tags of the choices moved: the model never undoes one.
    connection.execute(
        "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
        " SELECT item_id, topic_id, NULL, 'user' FROM topic_examples"
        " WHERE item_id = ? AND positive = 1"
        " ON CONFLICT (item_id, topic_id)"
        " DO UPDATE SET confidence = NULL, source = 'user'",
        (into,),
    )
    connection.execute(
        "DELETE FROM item_topics WHERE item_id = ? AND topic_id IN"
        " (SELECT topic_id FROM topic_examples WHERE item_id = ? AND positive = 0)",
        (into, into),
    )
    # Its media file and picture go over to an article without one.
    connection.execute(
        "UPDATE items SET (media_url, media_type, media_seconds) ="
        " (SELECT media_url, media_type, media_seconds FROM items WHERE id = ?)"
        " WHERE id = ? AND media_url IS NULL",
        (item_id, into),
    )
    connection.execute(
        "UPDATE items SET picture_url = (SELECT picture_url FROM items WHERE id = ?)"
        " WHERE id = ? AND picture_url IS NULL",
        (item_id, into),
    )
    # A picture already downloaded goes with it, unless `into` has its own.
    connection.execute(
        "UPDATE OR IGNORE item_pictures SET item_id = ? WHERE item_id = ?",
        (into, item_id),
    )
    connection.execute("DELETE FROM items_fts WHERE rowid = ?", (item_id,))
    connection.execute("DELETE FROM items WHERE id = ?", (item_id,))


def compress(text: str) -> bytes:
    return zlib.compress(text.encode())


def decompress(data: bytes) -> str:
    return zlib.decompress(data).decode()


def primary_subtag(tag: str | None) -> str | None:
    """`fr` for `fr-FR` or `fr_FR`; None for anything that is no language tag."""
    primary = re.split(r"[-_]", (tag or "").strip(), maxsplit=1)[0].lower()
    return primary if re.fullmatch(r"[a-z]{2,3}", primary) else None


def text_language(tag: str | None) -> str | None:
    """The language of a text, as an article keeps it: a declared tag's primary
    subtag, and its script for Traditional Chinese, which has characters, a
    font and a translation of its own."""
    primary = primary_subtag(tag)
    if primary != "zh":
        return primary
    subtags = set(re.split(r"[-_]", (tag or "").strip().lower()))
    if "hant" in subtags or ("hans" not in subtags and subtags & {"tw", "hk", "mo"}):
        return "zh-Hant"
    return primary


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
"""Unicode's control characters (`Cc`), line breaks and tabs among them."""
_INVISIBLE = re.compile("[\u200b\ufeff\u202a-\u202e\u2066-\u2069]+")
"""The invisible characters that can hide or reorder text: the zero-width
space, U+FEFF, and the bidi embeddings, overrides and isolates. The joiners,
which emoji and some scripts need, and the direction marks, which can't
reverse a run of text, stay."""


def whole_characters(text: str) -> str:
    """Text without half characters, such as half an emoji from a JSON escape,
    which neither UTF-8 nor SQLite holds."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def one_line(text: str) -> str:
    """A title as one line of plain text: without half or control characters,
    such as a NUL from a pasted address, or invisible ones that hide or reverse
    part of it, and with each run of spaces as one."""
    text = _INVISIBLE.sub("", whole_characters(text))
    return " ".join(_CONTROL.sub(" ", text).split())


@dataclass(frozen=True)
class ItemText:
    title: str
    text_z: bytes | None
    text_hash: str | None

    @property
    def text(self) -> str:
        """Its Markdown, empty while it has none."""
        return decompress(self.text_z) if self.text_z is not None else ""


def item_text(db: sqlite3.Connection, item_id: int) -> ItemText:
    """The article a request reads, or its refusal when it doesn't exist."""
    row = db.execute(
        "SELECT i.title, t.content_md_z, i.text_hash"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    return ItemText(*row)


def check_item(db: sqlite3.Connection, item_id: int) -> None:
    """Refuses a request for an article that doesn't exist."""
    if db.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
