# SPDX-License-Identifier: AGPL-3.0-only

"""The counts in the status poll: unread stories per view (Stream, Today,
sources, saved searches, topics, categories and trends), starred articles,
and the rows that arrived after the newest article a list was loaded with. A
story counts once, as the lists show it."""

import sqlite3
from collections.abc import Generator, Iterable
from contextlib import contextmanager

from pydantic import BaseModel

from feedora.core.problems import Problem
from feedora.items import saved_searches
from feedora.items.listing import (
    FIRST_IN_STORY,
    IN_A_STORY,
    IN_STREAM,
    Scope,
    View,
    check_view,
    decode_key,
    newest_marker,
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
    while a source is left out of Stream, Stream's too). A view's rows are the
    distinct stories of its unread articles."""
    with unread_articles(db, user_id):
        # Some articles are left out: the shown sources' are counted.
        shown = f" AND {IN_STREAM.format(i='u')}" if today.shown else ""
        [stream] = db.execute(
            f"SELECT count(DISTINCT u.story) FROM unread u WHERE true{shown}"
        ).fetchone()
        # CROSS JOIN keeps this order: the day's articles, then the unread ones.
        [day] = db.execute(
            "SELECT count(DISTINCT u.story) FROM items i"
            " CROSS JOIN unread u ON u.id = i.id"
            f" WHERE i.listed_at >= :since{shown}",
            {"since": today.since},
        ).fetchone()
        sources = db.execute(
            "SELECT a.source_id, count(DISTINCT u.story) FROM unread u"
            " CROSS JOIN item_sources a ON a.item_id = u.id"
            " GROUP BY a.source_id ORDER BY a.source_id"
        ).fetchall()
        return Counts(
            stream=stream,
            today=day,
            sources=_by_id(sources),
            saved=_by_id(saved_searches.unread_counts(db, user_id)),
            topics=_by_id(topic_counts.unread_counts(db, user_id)),
            categories=_by_id(categories.unread_counts(db)),
            trends=_trend_counts(db, user_id, unread=True),
        )


@contextmanager
def unread_articles(db: sqlite3.Connection, user_id: int) -> Generator[None]:
    """For the block, a temporary table `unread` of the user's visible unread
    articles, `id` and `story`: the articles of one story share the value.
    The archive is read once for all the counts, from an index alone, and each
    count then follows the unread articles. In the caller's snapshot
    (`core.db.snapshot`), whose end would drop the table too."""
    db.execute(
        "CREATE TEMP TABLE unread (id INTEGER PRIMARY KEY, story INTEGER NOT NULL)"
    )
    try:
        db.execute(
            # An article waiting for its story has none: minus its id, which is
            # no other's story. The index holds all that is read of an article.
            "INSERT INTO unread SELECT id, coalesce(cluster_id, -id)"
            " FROM items INDEXED BY items_cluster_id"
            " WHERE id NOT IN (SELECT item_id FROM item_state"
            "  WHERE user_id = ? AND read_at IS NOT NULL)"
            " AND id NOT IN (SELECT id FROM items WHERE hidden_at IS NOT NULL)",
            (user_id,),
        )
        yield
    finally:
        db.execute("DROP TABLE unread")


def new_counts(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int], today: Scope
) -> Counts:
    """The rows after marker `after` in the Latest order, read or not: the
    visible articles that arrived since and are their story's row, the story
    of an older first member staying in its place. Today's are in `today`, its
    scope, which says whether a source is left out of Stream (`stream_scope`)."""
    newest = newest_marker(db)
    if newest is None or decode_key(newest, "newest") <= after:
        # As most polls find: nothing to look for in each view.
        return Counts(
            stream=0, today=0, sources=[], saved=[], topics=[], categories=[], trends=[]
        )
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
        sources=_by_id(rows),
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


def _first_in_view(join: str) -> str:
    """Article i is its story's row among the visible articles `join`, a fixed
    fragment, keeps: no other comes first (listing.story_rows)."""
    return (
        f"(NOT {IN_A_STORY} OR NOT EXISTS (SELECT 1 FROM items m {join}"
        " WHERE m.cluster_id = i.cluster_id AND m.id != i.id"
        f" AND m.hidden_at IS NULL AND {FIRST_IN_STORY}))"
    )


def _by_id(counts: Iterable[tuple[int, int]]) -> list[SourceCount]:
    return [SourceCount(id=id, count=count) for id, count in counts]
