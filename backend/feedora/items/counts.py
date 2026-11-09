"""The counts in the status poll: unread articles per view (Stream, sources and
saved searches), starred articles, and the articles that arrived after the
newest one a list was loaded with."""

import sqlite3

from pydantic import BaseModel

from feedora.items import saved_searches


class SourceCount(BaseModel):
    id: int
    count: int


class Counts(BaseModel):
    stream: int
    # Only the sources with a count above zero.
    sources: list[SourceCount]
    # Only the user's saved searches with a count above zero.
    saved: list[SourceCount]


def starred_count(db: sqlite3.Connection, user_id: int) -> int:
    [count] = db.execute(
        "SELECT count(*) FROM item_state s JOIN items i ON i.id = s.item_id"
        " WHERE s.user_id = ? AND s.starred_at IS NOT NULL AND i.hidden_at IS NULL",
        (user_id,),
    ).fetchone()
    return count


def unread_counts(db: sqlite3.Connection, user_id: int) -> Counts:
    # Both read the user's read articles and the few hidden ones once, rather
    # than looking up each article: about 20 ms on 50k articles, however many
    # are read.
    [stream] = db.execute(
        "SELECT (SELECT count(*) FROM items WHERE hidden_at IS NULL)"
        " - (SELECT count(*) FROM item_state s JOIN items i ON i.id = s.item_id"
        "    WHERE s.user_id = :user AND s.read_at IS NOT NULL"
        "    AND i.hidden_at IS NULL)",
        {"user": user_id},
    ).fetchone()
    rows = db.execute(
        # DISTINCT: an article can appear twice in a source, under two guids.
        "SELECT source_id, count(DISTINCT item_id) FROM item_sources"
        " WHERE item_id NOT IN (SELECT item_id FROM item_state"
        "  WHERE user_id = :user AND read_at IS NOT NULL)"
        " AND item_id NOT IN (SELECT id FROM items WHERE hidden_at IS NOT NULL)"
        " GROUP BY source_id ORDER BY source_id",
        {"user": user_id},
    )
    return Counts(
        stream=stream,
        sources=_source_counts(rows),
        saved=_saved(saved_searches.unread_counts(db, user_id)),
    )


def new_counts(db: sqlite3.Connection, user_id: int, after: tuple[str, int]) -> Counts:
    """The visible articles after marker `after` in the Latest order, read or
    not."""
    [stream] = db.execute(
        "SELECT count(*) FROM items"
        " WHERE (first_seen_at, id) > (?, ?) AND hidden_at IS NULL",
        after,
    ).fetchone()
    rows = db.execute(
        # CROSS JOIN keeps this order: the few new articles, then their sources.
        "SELECT a.source_id, count(DISTINCT a.item_id)"
        " FROM items i CROSS JOIN item_sources a ON a.item_id = i.id"
        " WHERE (i.first_seen_at, i.id) > (?, ?) AND i.hidden_at IS NULL"
        " GROUP BY a.source_id ORDER BY a.source_id",
        after,
    )
    return Counts(
        stream=stream,
        sources=_source_counts(rows),
        saved=_saved(saved_searches.new_counts(db, user_id, after)),
    )


def _saved(counts: list[tuple[int, int]]) -> list[SourceCount]:
    return [SourceCount(id=saved_id, count=count) for saved_id, count in counts]


def _source_counts(rows: sqlite3.Cursor) -> list[SourceCount]:
    return [SourceCount(id=source_id, count=count) for source_id, count in rows]
