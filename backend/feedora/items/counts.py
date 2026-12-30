# SPDX-License-Identifier: AGPL-3.0-only

"""The counts in the status poll: unread stories per view (Stream, Today,
sources, saved searches, topics, categories and trends), starred articles,
and the rows that arrived after the newest article a list was loaded with. A
story counts once, as the lists show it."""

import sqlite3

from pydantic import BaseModel

from feedora.core.problems import Problem
from feedora.items import saved_searches
from feedora.items.listing import (
    FIRST_IN_STORY,
    IN_A_STORY,
    Scope,
    View,
    check_view,
    story_rows,
    view_sql,
)
from feedora.sources import categories
from feedora.topics import counts as topic_counts


class SourceCount(BaseModel):
    id: int
    count: int


class Counts(BaseModel):
    stream: int
    today: int
    # Only the sources with a count above zero.
    sources: list[SourceCount]
    # Only the user's saved searches with a count above zero.
    saved: list[SourceCount]
    # Only the user's topics with a count above zero.
    topics: list[SourceCount]
    # Only the categories with a count above zero.
    categories: list[SourceCount]
    # Only the trends, current or ended, with a count above zero.
    trends: list[SourceCount]


def starred_count(db: sqlite3.Connection, user_id: int) -> int:
    [count] = db.execute(
        "SELECT count(*) FROM item_state s JOIN items i ON i.id = s.item_id"
        " WHERE s.user_id = ? AND s.starred_at IS NOT NULL AND i.hidden_at IS NULL",
        (user_id,),
    ).fetchone()
    return count


def picked_count(db: sqlite3.Connection, user_id: int) -> int:
    [count] = db.execute(
        "SELECT count(*) FROM item_state s JOIN items i ON i.id = s.item_id"
        " WHERE s.user_id = ? AND s.picked_at IS NOT NULL AND i.hidden_at IS NULL",
        (user_id,),
    ).fetchone()
    return count


def unread_counts(db: sqlite3.Connection, user_id: int, today: Scope) -> Counts:
    """Each view's unread stories, Today's in `today`, its scope (`stream_scope`:
    while a source is left out of Stream, Stream's too)."""
    # These read the user's read articles and the few hidden ones once, rather
    # than looking up each article: about 20 ms on 50k articles, however many
    # are read.
    rows = db.execute(
        # DISTINCT: an article can appear twice in a source, under two guids.
        "SELECT source_id, count(DISTINCT item_id) FROM item_sources"
        " WHERE item_id NOT IN (SELECT item_id FROM item_state"
        "  WHERE user_id = :user AND read_at IS NOT NULL)"
        " AND item_id NOT IN (SELECT id FROM items WHERE hidden_at IS NOT NULL)"
        " GROUP BY source_id ORDER BY source_id",
        {"user": user_id},
    )
    extra, by_source = _extra_members(db, "s.read_at IS NULL", {"user": user_id})
    if today.shown:
        # Some articles are left out: the shown sources' are counted.
        stream = _shown_unread(db, user_id)
    else:
        [stream] = db.execute(
            "SELECT (SELECT count(*) FROM items WHERE hidden_at IS NULL)"
            " - (SELECT count(*) FROM item_state s JOIN items i ON i.id = s.item_id"
            "    WHERE s.user_id = :user AND s.read_at IS NOT NULL"
            "    AND i.hidden_at IS NULL)",
            {"user": user_id},
        ).fetchone()
        stream -= extra
    return Counts(
        stream=stream,
        today=_count(db, user_id, View.TODAY, today, unread=True),
        sources=_source_counts(rows, by_source),
        saved=_by_id(saved_searches.unread_counts(db, user_id)),
        topics=_by_id(topic_counts.unread_counts(db, user_id)),
        categories=_by_id(categories.unread_counts(db, user_id)),
        trends=_trend_counts(db, user_id, unread=True),
    )


def new_counts(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int], today: Scope
) -> Counts:
    """The rows after marker `after` in the Latest order, read or not: the
    visible articles that arrived since and are their story's row, the story
    of an older first member staying in its place. Today's are in `today`, its
    scope, which says whether a source is left out of Stream (`stream_scope`)."""
    new = "(i.first_seen_at, i.id) > (:seen_at, :last) AND i.hidden_at IS NULL"
    params = {"seen_at": after[0], "last": after[1]}
    if today.shown:
        stream = _count(
            db, user_id, View.STREAM, Scope(shown=True), unread=False, after=after
        )
    else:
        [stream] = db.execute(
            f"SELECT count(*) FROM items i WHERE {new} AND {_first_in_view('')}",
            params,
        ).fetchone()
    in_source = "JOIN item_sources b ON b.item_id = m.id AND b.source_id = a.source_id"
    rows = db.execute(
        # CROSS JOIN keeps this order: the few new articles, then their sources.
        "SELECT a.source_id, count(DISTINCT a.item_id)"
        " FROM items i CROSS JOIN item_sources a ON a.item_id = i.id"
        f" WHERE {new} AND {_first_in_view(in_source)}"
        " GROUP BY a.source_id ORDER BY a.source_id",
        params,
    )
    return Counts(
        stream=stream,
        today=_count(db, user_id, View.TODAY, today, unread=False, after=after),
        sources=_source_counts(rows, {}),
        saved=_by_id(saved_searches.new_counts(db, user_id, after)),
        topics=_by_id(topic_counts.new_counts(db, user_id, after)),
        categories=_by_id(categories.new_counts(db, user_id, after)),
        trends=_trend_counts(db, user_id, unread=False, after=after),
    )


def new_unread_count(
    db: sqlite3.Connection,
    user_id: int,
    after: tuple[str, int],
    view: View,
    view_id: int | None,
) -> int | None:
    """The view's unread rows after marker `after`: what Mark all as read leaves
    of its unread count. None for a view that no longer exists."""
    try:
        scope = check_view(db, user_id, view, view_id)
    except Problem:
        return None
    return _count(db, user_id, view, scope, unread=True, after=after)


def _trend_counts(
    db: sqlite3.Connection,
    user_id: int,
    unread: bool,
    after: tuple[str, int] | None = None,
) -> list[SourceCount]:
    """Each trend's rows, as its list shows them: at most 8 current trends and
    those ended in the last 7 days, each a few dozen articles."""
    counts = []
    for [trend_id] in db.execute("SELECT id FROM trends ORDER BY id").fetchall():
        scope = Scope(trend=trend_id)
        count = _count(db, user_id, View.TREND, scope, unread=unread, after=after)
        if count:
            counts.append(SourceCount(id=trend_id, count=count))
    return counts


def _count(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    after: tuple[str, int] | None = None,
) -> int:
    """A view's rows, as its list shows them: the unread ones, or those after
    marker `after`. Today's date bounds the scan (index items_listed_at)."""
    _, _, join, where = view_sql(view, scope, unread)
    where = [*where, *story_rows(view, scope, unread)]
    params: dict[str, object] = {"user": user_id, **scope.bound()}
    if after is not None:
        where.append("(i.first_seen_at, i.id) > (:seen_at, :last)")
        params |= {"seen_at": after[0], "last": after[1]}
    # Only fixed fragments are joined into the SQL; values are bound.
    [count] = db.execute(
        f"SELECT count(*) FROM items i {join} WHERE {' AND '.join(where)}", params
    ).fetchone()
    return count


def _shown_unread(db: sqlite3.Connection, user_id: int) -> int:
    """Stream's unread stories while a source is left out: the shown sources'
    unread articles, each once, a story's members giving way to their story
    (as categories.unread_counts, which reads the read articles once)."""
    [count] = db.execute(
        "SELECT count(*) - count(CASE WHEN shared THEN 1 END)"
        " + count(DISTINCT CASE WHEN shared THEN cluster_id END)"
        " FROM (SELECT DISTINCT i.id, i.cluster_id,"
        f" {IN_A_STORY} AS shared"
        " FROM sources so JOIN item_sources a ON a.source_id = so.id"
        " JOIN items i ON i.id = a.item_id"
        " WHERE so.in_stream AND i.hidden_at IS NULL"
        " AND a.item_id NOT IN (SELECT item_id FROM item_state"
        "  WHERE user_id = :user AND read_at IS NOT NULL))",
        {"user": user_id},
    ).fetchone()
    return count


def _first_in_view(join: str) -> str:
    """Article i is its story's row among the visible articles `join`, a fixed
    fragment, keeps: no other comes first (listing.story_rows)."""
    return (
        f"(NOT {IN_A_STORY} OR NOT EXISTS (SELECT 1 FROM items m {join}"
        " WHERE m.cluster_id = i.cluster_id AND m.id != i.id"
        f" AND m.hidden_at IS NULL AND {FIRST_IN_STORY}))"
    )


def _by_id(counts: list[tuple[int, int]]) -> list[SourceCount]:
    return [SourceCount(id=saved_id, count=count) for saved_id, count in counts]


def _extra_members(
    db: sqlite3.Connection, condition: str, params: dict
) -> tuple[int, dict[int, int]]:
    """Among the visible articles meeting `condition`, a fixed fragment, the
    members of a story beyond the first: in all, and by source. The rows of
    such a view are its stories."""
    state = "LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
    where = f"WHERE {IN_A_STORY} AND i.hidden_at IS NULL AND {condition}"
    [extra] = db.execute(
        f"SELECT count(*) - count(DISTINCT i.cluster_id) FROM items i {state} {where}",
        params,
    ).fetchone()
    by_source = db.execute(
        "SELECT a.source_id, count(DISTINCT i.id) - count(DISTINCT i.cluster_id)"
        f" FROM items i JOIN item_sources a ON a.item_id = i.id {state} {where}"
        " GROUP BY a.source_id",
        params,
    )
    return extra, dict(by_source.fetchall())


def _source_counts(rows: sqlite3.Cursor, extra: dict[int, int]) -> list[SourceCount]:
    """The sources' counts less their stories' extra members, those above zero."""
    counts = (
        SourceCount(id=source_id, count=count - extra.get(source_id, 0))
        for source_id, count in rows
    )
    return [count for count in counts if count.count > 0]
