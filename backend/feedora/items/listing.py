"""`GET /api/items`: the article list of a view, newest first, oldest first or
Top, 50 rows a page; `GET /api/items/{id}/neighbors`: the articles before and
after one in a view.

Pages are cut by keyset: the cursor is the sort key of the page's last row, so
articles that arrive while the user scrolls never shift or repeat rows. They
show up on the next refresh, at the top.

Top orders by the user's score (`item_scores`), best first, then the articles
without one, newest first: a scored row's cursor is its (score, id), an
unscored one's its (listed_at, id), as in Latest. A story's row is its
best-ranked member in the view.
"""

import base64
import binascii
import json
import math
import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time
from feedora.core.problems import Problem
from feedora.items.pictures import pictures_of
from feedora.items.query import parse

router = APIRouter()
PAGE_SIZE = 50
# SQLite's largest integer; a larger one would fail in the query.
MAX_ID = 2**63 - 1


# The articles of a story with several members, which the counts count once:
# the few that joined another's story give them away (index items_story_members).
IN_A_STORY = "i.cluster_id IN (SELECT cluster_id FROM items WHERE cluster_id != id)"


# Member m of i's story comes first in a view listing both: the story's first
# member, or else the one listed earlier.
FIRST_IN_STORY = (
    "(m.id = m.cluster_id OR (i.id != i.cluster_id"
    " AND (m.listed_at, m.id) < (i.listed_at, i.id)))"
)

# In Top, member m of i's story ranks before it: scored before unscored, then
# by (score, id), the unscored by (listed_at, id), newest first.
FIRST_IN_TOP = (
    "(msc.score IS NOT NULL AND (sc.score IS NULL"
    " OR (msc.score, m.id) > (sc.score, i.id)))"
    " OR (msc.score IS NULL AND sc.score IS NULL"
    " AND (m.listed_at, m.id) > (i.listed_at, i.id))"
)


def score_join(i: str = "i", sc: str = "sc", kind: str = "LEFT JOIN") -> str:
    """The user's score of article `i`, as `sc.score`, NULL without one; only
    the scored articles with an inner join, and a CROSS JOIN keeps SQLite
    from scanning the scores first."""
    return f" {kind} item_scores {sc} ON {sc}.user_id = :user AND {sc}.item_id = {i}.id"


class View(StrEnum):
    STREAM = "stream"  # every article
    TODAY = "today"  # the articles published in the last 24 hours
    SOURCE = "source"  # the articles of one source, given by `id`
    STARRED = "starred"  # starred articles, by star time
    PICKED = "picked"  # articles picked for the next digest, by pick time
    SAVED = "saved"  # the articles matching a saved search, given by `id`
    TOPIC = "topic"  # the articles tagged with a topic, given by `id`
    CATEGORY = "category"  # the articles of a category's sources, given by `id`
    TREND = "trend"  # the articles of a trend, given by `id`


# The views of the user's own marks, ordered by when each was made: the
# item_state column of each.
_BY_STATE = {View.STARRED: "starred_at", View.PICKED: "picked_at"}
# The views that list every article rather than one row per story: Starred and
# Picked, the user's own choices, and a trend, whose row names its articles.
_EVERY_ARTICLE = (View.STARRED, View.PICKED, View.TREND)

# The views of one source, saved search, topic, category or trend, named by `id`.
_WITH_ID = (View.SOURCE, View.SAVED, View.TOPIC, View.CATEGORY, View.TREND)

# Article {i} comes from a source shown in Stream.
IN_STREAM = (
    "EXISTS (SELECT 1 FROM item_sources a JOIN sources so ON so.id = a.source_id"
    " WHERE a.item_id = {i}.id AND so.in_stream)"
)

# Article {i} comes from a source of category :category.
IN_CATEGORY = (
    "EXISTS (SELECT 1 FROM item_sources a JOIN sources so ON so.id = a.source_id"
    " WHERE a.item_id = {i}.id AND so.category_id = :category)"
)


@dataclass(frozen=True)
class Scope:
    """What narrows a view to some articles: a source, a search's FTS
    expression, or both, or a topic, or a category; or, for Today, the stored
    time its articles are listed from. `shown`: only the articles a source
    shown in Stream brought, for Stream and Today while a source is left out
    (`stream_scope`)."""

    source: int | None = None
    match: str | None = None
    topic: int | None = None
    category: int | None = None
    trend: int | None = None
    since: str | None = None
    shown: bool = False

    def bound(self) -> dict[str, object]:
        """The values `view_sql` binds."""
        return {
            "source": self.source,
            "match": self.match,
            "topic": self.topic,
            "category": self.category,
            "trend": self.trend,
            "since": self.since,
        }


# How far back Today reaches.
DAY = timedelta(hours=24)


def today_scope(now: datetime) -> Scope:
    """The Today view's scope at `now`: the articles whose row date (the
    publisher's, never later than the arrival) is in the 24 hours before."""
    return Scope(since=db_time(now - DAY))


class ListOrder(StrEnum):
    NEWEST = "newest"  # Latest, newest first, the default
    OLDEST = "oldest"  # Latest, oldest first
    TOP = "top"  # best score first, then the unscored, newest first


Label = Literal["title_only", "pdf"]


class RowSource(BaseModel):
    id: int
    title: str
    # Who sent it, for an email of a mail folder; null for other sources.
    sender: str | None = None


class ItemRow(BaseModel):
    id: int
    title: str
    url: str
    # The sources carrying the article, in the order they brought it.
    sources: list[RowSource]
    # The publisher's date, when the feed or the page gives one.
    published_at: str | None
    first_seen_at: str
    # The article's date, which the row shows and Newest sorts by: the
    # publisher's, never later than the arrival, else the arrival; a saved
    # page's save time.
    listed_at: str
    read: bool
    starred: bool
    # Picked for the next digest.
    picked: bool
    # title_only: no readable text could be extracted.
    label: Label | None
    # Its story's other visible articles; with its own sources after the first,
    # the row's "+N more".
    story_others: int
    # The address of the picture Feedora keeps of it (Article pictures), else
    # null.
    picture: str | None


class ItemPage(BaseModel):
    items: list[ItemRow]
    # Passed back as `cursor` for the next page; null on the last page.
    next_cursor: str | None
    # The newest article when the page was read, in any view: passed back as
    # `since` to the status poll, which counts what arrived after it.
    newest: str | None


class Neighbor(BaseModel):
    id: int
    title: str


class Neighbors(BaseModel):
    """The articles shown before and after one in a view's order, null at
    either end."""

    previous: Neighbor | None
    next: Neighbor | None


_LABELS: dict[str | None, Label] = {"none": "title_only", "pdf": "pdf"}


@router.get("/items")
async def list_items(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    view: View = View.STREAM,
    id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    unread: bool = False,
    order: ListOrder = ListOrder.NEWEST,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ItemPage:
    """One page of a view. `id` names the source of the source view, the saved
    search of the saved view or the topic of the topic view. `unread` keeps
    only unread articles. `order` is Latest's direction or Top, which Starred
    ignores."""
    order = _order(view, order)
    after = None
    if cursor:
        top = order is ListOrder.TOP
        after = (
            decode_position(cursor, "cursor") if top else decode_key(cursor, "cursor")
        )
    return await request.app.state.db.reads.run(
        _view_page,
        session.user_id,
        view,
        id,
        unread,
        order,
        after,
    )


def _view_page(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    view_id: int | None,
    unread: bool,
    order: ListOrder,
    after: tuple[str | float, int] | None,
) -> ItemPage:
    """`list_items`' reads, on a read thread."""
    scope = check_view(db, user_id, view, view_id)
    return find_page(db, user_id, view, scope, unread, order, after)


def find_page(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    order: ListOrder,
    after: tuple[str | float, int] | None,
) -> ItemPage:
    if order is ListOrder.TOP:
        return _top_page(db, user_id, view, scope, unread, after)
    # Only fixed fragments are joined into the SQL; values are bound.
    key, item, join, where = view_sql(view, scope, unread)
    where.extend(story_rows(view, scope, unread))
    direction, beyond = ("ASC", ">") if order is ListOrder.OLDEST else ("DESC", "<")
    if after:
        where.append(f"({key}, {item}) {beyond} (:key, :id)")
    rows = db.execute(
        f"SELECT {_COLUMNS}, {key} FROM items i {join}"
        f" {'WHERE ' + ' AND '.join(where) if where else ''}"
        f" ORDER BY {key} {direction}, {item} {direction} LIMIT :limit",
        {
            "user": user_id,
            **scope.bound(),
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            # One more row than a page tells whether another page follows.
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    return _page(db, rows, stories=view is not View.TREND)


_COLUMNS = (
    "i.id, i.title, i.url, i.published_at, i.first_seen_at, i.listed_at,"
    " i.content_from, s.read_at IS NOT NULL, s.starred_at IS NOT NULL,"
    " s.picked_at IS NOT NULL"
)


def _top_page(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    after: tuple[str | float, int] | None,
) -> ItemPage:
    """A page of Top: the scored rows after the cursor, then, once they run
    out, the unscored ones."""
    rows = []
    scored = after is None or isinstance(after[0], float)
    if scored:
        rows = _top_rows(db, user_id, view, scope, unread, True, after, PAGE_SIZE + 1)
    if len(rows) <= PAGE_SIZE:
        tail_after = None if scored else after
        rows += _top_rows(
            db,
            user_id,
            view,
            scope,
            unread,
            False,
            tail_after,
            PAGE_SIZE + 1 - len(rows),
        )
    return _page(db, rows, stories=view is not View.TREND)


def _top_rows(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    scored: bool,
    after: tuple[str | float, int] | None,
    limit: int,
    columns: str = _COLUMNS,
    forward: bool = True,
) -> list[tuple]:
    """Top's rows after `after`: the scored ones by (score, id), or the
    unscored ones by (listed_at, id), best or newest first, or the reverse when
    not `forward`. The last column is the row's sort key."""
    small = _small_scope(db, scope)
    key, item, join, where = view_sql(view, scope, unread, from_scope=small)
    where.extend(story_rows(view, scope, unread, top=True))
    sort = "sc.score" if scored else key
    if scored and (small or unread):
        # Few articles: found first, from the scope or as the unread ones,
        # then sorted by score. Following the scores would walk past all the
        # others.
        join += score_join(kind="CROSS JOIN")
    elif scored:
        # From the user's scores, best first (index item_scores_rank),
        # stopping after a page.
        join = score_join(kind="JOIN") + " " + join
        item = "sc.item_id"
    else:
        join += score_join()
        where.append("sc.score IS NULL")
    beyond, direction = ("<", "DESC") if forward else (">", "ASC")
    if after:
        where.append(f"({sort}, {item}) {beyond} (:key, :id)")
    return db.execute(
        f"SELECT {columns}, {sort} FROM items i {join} WHERE {' AND '.join(where)}"
        f" ORDER BY {sort} {direction}, {item} {direction} LIMIT :limit",
        {
            "user": user_id,
            **scope.bound(),
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def _small_scope(db: sqlite3.Connection, scope: Scope) -> bool:
    """Whether the scope holds under a tenth of the articles, which a page of
    Top finds faster from the scope. A search's matches and a day's articles
    (Today) always count as few."""
    if scope.match is not None or scope.since is not None or scope.trend is not None:
        return True
    if scope.source is not None:
        count = (
            "SELECT count(DISTINCT item_id) FROM item_sources WHERE source_id = :source"
        )
    elif scope.topic is not None:
        count = "SELECT count(*) FROM item_topics WHERE topic_id = :topic"
    elif scope.category is not None:
        count = (
            "SELECT count(DISTINCT a.item_id) FROM item_sources a"
            " JOIN sources so ON so.id = a.source_id WHERE so.category_id = :category"
        )
    else:
        return False
    [size] = db.execute(count, scope.bound()).fetchone()
    # The largest id stands for the number of articles, without counting them.
    [articles] = db.execute("SELECT coalesce(max(id), 0) FROM items").fetchone()
    return size * 10 < articles


def _page(db: sqlite3.Connection, rows: list[tuple], stories: bool) -> ItemPage:
    """The page of up to PAGE_SIZE + 1 rows of `_COLUMNS` and the sort key.
    Without `stories`, as in a trend whose list holds its stories' other
    articles, a row's "+N more" counts only its own other sources."""
    page = rows[:PAGE_SIZE]
    ids = [row[0] for row in page]
    sources = sources_of(db, ids)
    more = story_others_of(db, ids) if stories else {}
    pictures = pictures_of(db, ids)
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return ItemPage(
        items=[
            item_row(
                row, sources.get(row[0], []), more.get(row[0], 0), pictures.get(row[0])
            )
            for row in page
        ],
        next_cursor=encode_key(last[-1], last[0]) if last else None,
        newest=newest_marker(db),
    )


@router.get("/items/{item_id}/neighbors")
async def item_neighbors(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    view: View = View.STREAM,
    id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    unread: bool = False,
    order: ListOrder = ListOrder.NEWEST,
) -> Neighbors:
    """Previous and Next of an article opened by its URL, which the loaded list
    may not hold (pages away, or read in an Unread view): the articles around
    its place in the view, whether or not the view lists it."""
    return await request.app.state.db.reads.run(
        _neighbors,
        session.user_id,
        item_id,
        view,
        id,
        unread,
        _order(view, order),
    )


def _neighbors(
    db: sqlite3.Connection,
    user_id: int,
    item_id: int,
    view: View,
    view_id: int | None,
    unread: bool,
    order: ListOrder,
) -> Neighbors:
    """`item_neighbors`' reads, on a read thread."""
    scope = check_view(db, user_id, view, view_id)
    if db.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    if order is ListOrder.TOP:
        return _top_neighbors(db, user_id, view, scope, unread, item_id)
    if view in _BY_STATE:
        column = _BY_STATE[view]
        row = db.execute(
            f"SELECT {column} FROM item_state"
            f" WHERE user_id = ? AND item_id = ? AND {column} IS NOT NULL",
            (user_id, item_id),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT listed_at FROM items WHERE id = ?", (item_id,)
        ).fetchone()
    if row is None:
        return Neighbors(previous=None, next=None)
    at = (row[0], item_id)
    newer = _beside(db, user_id, view, scope, unread, at, newer=True)
    older = _beside(db, user_id, view, scope, unread, at, newer=False)
    if order is ListOrder.OLDEST:
        return Neighbors(previous=older, next=newer)
    return Neighbors(previous=newer, next=older)


def _order(view: View, order: ListOrder) -> ListOrder:
    """Starred and Picked, ordered by star or pick time, have no Top."""
    return ListOrder.NEWEST if view in _BY_STATE and order is ListOrder.TOP else order


def _top_neighbors(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    item_id: int,
) -> Neighbors:
    """Previous and Next around an article's place in Top: its score, or its
    listed_at among the unscored. Past the last scored row comes the first
    unscored one, and the reverse."""
    row = db.execute(
        "SELECT sc.score, i.listed_at FROM items i"
        + score_join()
        + " WHERE i.id = :id",
        {"user": user_id, "id": item_id},
    ).fetchone()
    score, listed_at = row
    at = (score if score is not None else listed_at, item_id)

    def beside(scored: bool, after: tuple | None, forward: bool) -> Neighbor | None:
        found = _top_rows(
            db, user_id, view, scope, unread, scored, after, 1, "i.id, i.title", forward
        )
        return Neighbor(id=found[0][0], title=found[0][1]) if found else None

    if score is not None:
        following = beside(True, at, True) or beside(False, None, True)
        preceding = beside(True, at, False)
    else:
        following = beside(False, at, True)
        preceding = beside(False, at, False) or beside(True, None, False)
    return Neighbors(previous=preceding, next=following)


def _beside(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    at: tuple[str, int],
    *,
    newer: bool,
) -> Neighbor | None:
    """The view's article right after sort key `at`, on its newer or older side."""
    key, item, join, where = view_sql(view, scope, unread)
    where.extend(story_rows(view, scope, unread))
    beyond, direction = (">", "ASC") if newer else ("<", "DESC")
    where.append(f"({key}, {item}) {beyond} (:key, :id)")
    row = db.execute(
        f"SELECT i.id, i.title FROM items i {join} WHERE {' AND '.join(where)}"
        f" ORDER BY {key} {direction}, {item} {direction} LIMIT 1",
        {
            "user": user_id,
            **scope.bound(),
            "key": at[0],
            "id": at[1],
        },
    ).fetchone()
    return Neighbor(id=row[0], title=row[1]) if row else None


def view_sql(
    view: View,
    scope: Scope,
    unread: bool,
    i: str = "i",
    s: str = "s",
    from_scope: bool = False,
) -> tuple[str, str, str, list[str]]:
    """The sort key, item id, join and conditions that select a view's articles,
    as fixed SQL fragments, hidden articles left out. `i` and `s` name the
    items and item_state tables: the main query's `i` may be found from the
    search matches, another's is only checked against them. Values are bound
    as :user, :source, :match, :topic, :category and :since. With `from_scope`, the
    articles are found from their source, topic or category rather than checked
    against it."""
    if view in _BY_STATE:
        column = _BY_STATE[view]
        key, item = f"{s}.{column}", f"{s}.item_id"
        join = f"JOIN item_state {s} ON {s}.item_id = {i}.id AND {s}.user_id = :user"
        where = [f"{s}.{column} IS NOT NULL", f"{i}.hidden_at IS NULL"]
    else:
        key, item = f"{i}.listed_at", f"{i}.id"
        join = (
            f"LEFT JOIN item_state {s} ON {s}.item_id = {i}.id AND {s}.user_id = :user"
        )
        where = [f"{i}.hidden_at IS NULL"]
    if scope.match is not None:
        # The matches are found once, then each row is looked up in them. In
        # a story's lookup, + keeps SQLite from scanning the matches for each
        # row rather than the story's few members.
        plus = "" if i == "i" else "+"
        where.append(
            f"{plus}{i}.id IN"
            " (SELECT rowid FROM items_fts WHERE items_fts MATCH :match)"
        )
    if scope.source is not None and from_scope:
        where.append(
            f"{i}.id IN (SELECT item_id FROM item_sources WHERE source_id = :source)"
        )
    elif scope.source is not None:
        where.append(
            # EXISTS lets the scan follow the sort order and stop after a page,
            # however many articles the source has.
            "EXISTS (SELECT 1 FROM item_sources a"
            f" WHERE a.item_id = {i}.id AND a.source_id = :source)"
        )
    if scope.topic is not None and from_scope:
        where.append(
            f"{i}.id IN (SELECT item_id FROM item_topics WHERE topic_id = :topic)"
        )
    elif scope.topic is not None:
        # Its tags, model's and user's alike: as for a source, EXISTS lets
        # the scan follow the sort order and stop after a page.
        where.append(
            "EXISTS (SELECT 1 FROM item_topics t"
            f" WHERE t.item_id = {i}.id AND t.topic_id = :topic)"
        )
    if scope.category is not None and from_scope:
        where.append(
            f"{i}.id IN (SELECT a.item_id FROM item_sources a"
            " JOIN sources so ON so.id = a.source_id WHERE so.category_id = :category)"
        )
    elif scope.category is not None:
        # As for a source, EXISTS lets the scan follow the sort order.
        where.append(IN_CATEGORY.format(i=i))
    if scope.trend is not None and from_scope:
        where.append(
            f"{i}.id IN (SELECT item_id FROM trend_items WHERE trend_id = :trend)"
        )
    elif scope.trend is not None:
        where.append(
            "EXISTS (SELECT 1 FROM trend_items x"
            f" WHERE x.item_id = {i}.id AND x.trend_id = :trend)"
        )
    if scope.shown:
        where.append(IN_STREAM.format(i=i))
    if scope.since is not None:
        where.append(f"{i}.listed_at >= :since")
    if unread:
        where.append(f"{s}.read_at IS NULL")
    return key, item, join, where


def story_rows(view: View, scope: Scope, unread: bool, top: bool = False) -> list[str]:
    """The condition that keeps one row per story in a view of `view_sql`: the
    story's first member (its cluster id's article), or when the view doesn't
    list it, the view's earliest member; in Top (`top`, with `score_join`'s
    `sc`), its best-ranked member. The views of `_EVERY_ARTICLE` keep every
    article in them."""
    if view in _EVERY_ARTICLE:
        return []
    _, _, join, where = view_sql(view, scope, unread, i="m", s="ms")
    if top:
        join += score_join("m", "msc")
    # Most articles are alone in their story: a look in the few stories with
    # several members spares them the search for another member.
    return [
        f"(NOT {IN_A_STORY} OR NOT EXISTS (SELECT 1 FROM items m {join}"
        " WHERE m.cluster_id = i.cluster_id AND m.id != i.id"
        f" AND {' AND '.join(where)}"
        f" AND ({FIRST_IN_TOP if top else FIRST_IN_STORY})))"
    ]


def newest_marker(db: sqlite3.Connection) -> str | None:
    """The newest visible arrival, (first_seen_at, id): what "N new" counts after
    and Mark all as read marks up to, whatever the list's order.
    Ids alone can't mark it: SQLite gives the id of a deleted newest article to
    the next one."""
    row = db.execute(
        "SELECT first_seen_at, id FROM items WHERE hidden_at IS NULL"
        " ORDER BY first_seen_at DESC, id DESC LIMIT 1"
    ).fetchone()
    return encode_key(*row) if row else None


def item_row(
    row: tuple, sources: list[RowSource], story_others: int, picture: str | None
) -> ItemRow:
    """An article's row from its id, title, url, published_at, first_seen_at,
    listed_at, content_from, read, starred and picked, in that order; later
    columns are ignored."""
    (item_id, title, url, published_at, first_seen_at, listed_at) = row[:6]
    content_from, read, starred, picked = row[6:10]
    return ItemRow(
        id=item_id,
        title=title,
        url=url,
        sources=sources,
        published_at=published_at,
        first_seen_at=first_seen_at,
        listed_at=listed_at,
        read=bool(read),
        starred=bool(starred),
        picked=bool(picked),
        label=_LABELS.get(content_from),
        story_others=story_others,
        picture=picture,
    )


def sources_of(
    db: sqlite3.Connection, item_ids: list[int]
) -> dict[int, list[RowSource]]:
    sources: dict[int, list[RowSource]] = {}
    rows = db.execute(
        # Once each: a feed can list one article under two entries.
        "SELECT a.item_id, s.id, coalesce(s.custom_title, s.title),"
        " CASE s.kind WHEN 'mail' THEN i.author END"
        " FROM item_sources a JOIN sources s ON s.id = a.source_id"
        " JOIN items i ON i.id = a.item_id"
        " WHERE a.item_id IN (SELECT value FROM json_each(?))"
        " GROUP BY a.item_id, s.id ORDER BY min(a.first_seen_at), s.id",
        (json.dumps(item_ids),),
    )
    for item_id, source_id, title, sender in rows:
        sources.setdefault(item_id, []).append(
            RowSource(id=source_id, title=title, sender=sender)
        )
    return sources


def story_others_of(db: sqlite3.Connection, item_ids: list[int]) -> dict[int, int]:
    """For each article in a story, its story's other visible articles; articles
    alone are left out."""
    rows = db.execute(
        "SELECT i.id, count(*) FROM items i"
        " JOIN items m ON m.cluster_id = i.cluster_id AND m.id != i.id"
        " WHERE i.id IN (SELECT value FROM json_each(?)) AND m.hidden_at IS NULL"
        " GROUP BY i.id",
        (json.dumps(item_ids),),
    )
    return dict(rows.fetchall())


def check_view(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    view_id: int | None,
) -> Scope:
    """The scope of a view, Today's from 24 hours ago.
    Refuses an id without the source, saved, topic or category view or the
    reverse, and a source, category or the user's saved search or topic that
    doesn't exist."""
    if (view in _WITH_ID) != (view_id is not None):
        raise Problem(
            422,
            "validation_error",
            "id: given with view=source, saved, topic, category or trend,"
            " and only then",
        )
    if view is View.SOURCE:
        row = db.execute("SELECT 1 FROM sources WHERE id = ?", (view_id,))
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This source doesn't exist.")
        return Scope(source=view_id)
    if view is View.SAVED:
        row = db.execute(
            "SELECT query, source_id FROM saved_searches WHERE id = ? AND user_id = ?",
            (view_id, user_id),
        ).fetchone()
        if row is None:
            raise Problem(404, "not_found", "This saved search doesn't exist.")
        return saved_scope(*row)
    if view is View.TOPIC:
        row = db.execute(
            "SELECT 1 FROM topics WHERE id = ? AND user_id = ?", (view_id, user_id)
        ).fetchone()
        if row is None:
            raise Problem(404, "not_found", "This topic doesn't exist.")
        return Scope(topic=view_id)
    if view is View.CATEGORY:
        row = db.execute("SELECT 1 FROM categories WHERE id = ?", (view_id,))
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This category doesn't exist.")
        return Scope(category=view_id)
    if view is View.TREND:
        row = db.execute("SELECT 1 FROM trends WHERE id = ?", (view_id,))
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This trend doesn't exist.")
        return Scope(trend=view_id)
    if view is View.TODAY:
        return stream_scope(db, today_scope(datetime.now(UTC)))
    if view is View.STREAM:
        return stream_scope(db, Scope())
    return Scope()


def stream_scope(db: sqlite3.Connection, scope: Scope) -> Scope:
    """Stream's or Today's `scope`, left to the articles of sources shown in
    Stream while one isn't; with every source shown, its SQL is unchanged."""
    left_out = db.execute("SELECT 1 FROM sources WHERE NOT in_stream LIMIT 1")
    return replace(scope, shown=True) if left_out.fetchone() else scope


def saved_scope(query: str, source_id: int | None) -> Scope:
    """The scope of a saved search's query and source. A stored query always has
    something to match; an empty phrase stands in should the rules change."""
    parsed = parse(query)
    return Scope(source=source_id, match=parsed.match if parsed else '""')


# Marks the key of a search cursor in the order of fused ranks.
FUSED = "fused"


def encode_key(key: str | float | list[str | float], item_id: int) -> str:
    """A row's sort key and id, opaque to the client: a cursor gives the last row
    of a page, the status marker the newest article. A float key is a search
    rank or a Top score, which JSON gives back exactly."""
    data = json.dumps([key, item_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def decode_key(token: str, name: str) -> tuple[str, int]:
    """The sort key and id of `encode_key`; parameter `name` sent the token."""
    match _decode(token):
        case (str(key), item_id):
            return key, item_id
    raise _not_ours(name)


def decode_position(token: str, name: str) -> tuple[str | float, int]:
    """A Top cursor: a score and id, or among the unscored, a sort key and id."""
    match _decode(token):
        case (str(key) | float(key), item_id):
            return key, item_id
    raise _not_ours(name)


def decode_rank(token: str, name: str) -> tuple[float, int]:
    """The search rank and id of `encode_key`."""
    match _decode(token):
        case (float(rank), item_id):
            return rank, item_id
    raise _not_ours(name)


def decode_fused(token: str) -> tuple[float, int] | None:
    """The fused search score and id of a cursor that `encode_key` gave for
    `[FUSED, score]`; None for any other token."""
    match _decode(token):
        case ([str(mark), float(score)], item_id) if mark == FUSED and math.isfinite(
            score
        ):
            return score, item_id
    return None


def _decode(token: str) -> tuple[object, int] | None:
    try:
        data = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        match json.loads(data):
            case [key, int(item_id)] if (
                not isinstance(item_id, bool)
                and 0 < item_id <= MAX_ID
                # JSON from Python reads NaN and Infinity, which SQLite
                # can't compare.
                and not (isinstance(key, float) and not math.isfinite(key))
            ):
                return key, item_id
    except (binascii.Error, ValueError):
        pass
    return None


def _not_ours(name: str) -> Problem:
    return Problem(422, "validation_error", f"{name}: not one Feedora gave")
