"""Storing feed entries as articles: one item per normalized URL, with one
appearance per source that carries it."""

import re
import sqlite3
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from feedora.core.db import db_time, transaction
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


class Outcome(StrEnum):
    NEW = "new"  # a new item
    ATTACHED = "attached"  # a new appearance of an item known from elsewhere
    KNOWN = "known"  # an appearance already stored


@dataclass(frozen=True)
class Stored:
    item_id: int
    outcome: Outcome


# The id of the filter rule that hides a new item, given its URL's key, the entry
# and the time it was first seen; None to keep it visible.
Hide = Callable[[str, Entry, datetime], int | None]


def store_entry(
    connection: sqlite3.Connection,
    source_id: int,
    entry: Entry,
    now: datetime,
    hide: Hide = lambda key, entry, now: None,
) -> Stored:
    """Insert the entry as a new item, or attach it to the item it already is.

    The appearance is found by the entry's guid in this source, else the item by
    the URL's key. Another guid with the same URL in the same source, such as a
    repost on Hacker News, is one more appearance of the item, with its own
    comments link. A known entry that changed only fills gaps, such as a missing
    feed text: the rest of a later edit is ignored. Raises ValueError when the URL
    is not an http(s) URL.

    A new item is hidden when `hide` names a rule: the source's filters
    (filters/rules.py), which never run again on a known item.
    """
    key = url_key(entry.url)
    content = compress(entry.content) if entry.content else None
    published_at = db_time(entry.published_at) if entry.published_at else None
    seen_at = db_time(now)
    with transaction(connection):
        row = connection.execute(
            "SELECT item_id FROM item_sources WHERE source_id = ? AND guid = ?",
            (source_id, entry.guid),
        ).fetchone()
        if row:
            [item_id] = row
            outcome = Outcome.KNOWN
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
                    " first_seen_at, feed_content_z, lang, hidden_by_rule_id,"
                    " hidden_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " RETURNING id",
                    (
                        entry.url,
                        key,
                        entry.title,
                        entry.author,
                        published_at,
                        seen_at,
                        content,
                        entry.lang,
                        rule_id,
                        seen_at if rule_id else None,
                    ),
                ).fetchone()
                connection.execute(
                    "INSERT INTO items_fts (rowid, title, content) VALUES (?, ?, '')",
                    (item_id, entry.title),
                )
                outcome = Outcome.NEW
            connection.execute(
                "INSERT INTO item_sources (item_id, source_id, guid, comments_url,"
                " first_seen_at) VALUES (?, ?, ?, ?, ?)",
                (item_id, source_id, entry.guid, entry.comments_url, seen_at),
            )
        if outcome is not Outcome.NEW:
            connection.execute(
                "UPDATE items SET author = coalesce(author, ?),"
                " published_at = coalesce(published_at, ?),"
                " feed_content_z = coalesce(feed_content_z, ?),"
                " lang = coalesce(lang, ?) WHERE id = ?",
                (entry.author, published_at, content, entry.lang, item_id),
            )
    return Stored(item_id, outcome)


def compress(text: str) -> bytes:
    return zlib.compress(text.encode())


def decompress(data: bytes) -> str:
    return zlib.decompress(data).decode()


def primary_subtag(tag: str | None) -> str | None:
    """`fr` for `fr-FR` or `fr_FR`; None for anything that is no language tag."""
    primary = re.split(r"[-_]", (tag or "").strip(), maxsplit=1)[0].lower()
    return primary if re.fullmatch(r"[a-z]{2,3}", primary) else None
