"""`GET /api/items`: the article list of a view, newest first, 50 rows a page;
`GET /api/items/{id}/neighbors`: the articles before and after one in a view.

Pages are cut by keyset: the cursor is the sort key of the page's last row, so
articles that arrive while the user scrolls never shift or repeat rows. They
show up on the next refresh, at the top.
"""

import base64
import binascii
import json
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import snapshot
from feedora.core.problems import Problem
from feedora.items.query import parse

router = APIRouter()
PAGE_SIZE = 50
# SQLite's largest integer; a larger one would fail in the query.
MAX_ID = 2**63 - 1


class View(StrEnum):
    STREAM = "stream"  # every article
    SOURCE = "source"  # the articles of one source, given by `id`
    STARRED = "starred"  # starred articles, by star time
    SAVED = "saved"  # the articles matching a saved search, given by `id`


@dataclass(frozen=True)
class Scope:
    """What narrows a view to some articles: a source, a search's FTS
    expression, or both."""

    source: int | None = None
    match: str | None = None


class Direction(StrEnum):
    NEWEST = "newest"  # newest first, the default
    OLDEST = "oldest"  # oldest first


Label = Literal["title_only", "pdf"]


class RowSource(BaseModel):
    id: int
    title: str


class ItemRow(BaseModel):
    id: int
    title: str
    url: str
    # The sources carrying the article, in the order they brought it.
    sources: list[RowSource]
    # The publisher's date, when the feed gives one; the row shows it, else
    # first_seen_at.
    published_at: str | None
    first_seen_at: str
    read: bool
    starred: bool
    # title_only: no readable text could be extracted.
    label: Label | None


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
    order: Direction = Direction.NEWEST,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ItemPage:
    """One page of a view. `id` names the source of the source view or the saved
    search of the saved view. `unread` keeps only unread articles. `order` is
    the direction of the view's order."""
    db = request.app.state.db.reader
    after = decode_key(cursor, "cursor") if cursor else None
    with snapshot(db):
        scope = check_view(db, session.user_id, view, id)
        return find_page(db, session.user_id, view, scope, unread, order, after)


def find_page(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
    unread: bool,
    order: Direction,
    after: tuple[str, int] | None,
) -> ItemPage:
    # Only fixed fragments are joined into the SQL; values are bound.
    key, item, join, where = view_sql(view, scope, unread)
    direction, beyond = ("ASC", ">") if order is Direction.OLDEST else ("DESC", "<")
    if after:
        where.append(f"({key}, {item}) {beyond} (:key, :id)")
    rows = db.execute(
        f"SELECT i.id, i.title, i.url, i.published_at, i.first_seen_at,"
        f" i.content_from, s.read_at IS NOT NULL, s.starred_at IS NOT NULL, {key}"
        f" FROM items i {join}"
        f" {'WHERE ' + ' AND '.join(where) if where else ''}"
        f" ORDER BY {key} {direction}, {item} {direction} LIMIT :limit",
        {
            "user": user_id,
            "source": scope.source,
            "match": scope.match,
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            # One more row than a page tells whether another page follows.
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    page = rows[:PAGE_SIZE]
    sources = sources_of(db, [row[0] for row in page])
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return ItemPage(
        items=[item_row(row, sources.get(row[0], [])) for row in page],
        next_cursor=encode_key(last[8], last[0]) if last else None,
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
    order: Direction = Direction.NEWEST,
) -> Neighbors:
    """Previous and Next of an article opened by its URL, which the loaded list
    may not hold (pages away, or read in an Unread view): the articles around
    its place in the view, whether or not the view lists it."""
    db = request.app.state.db.reader
    with snapshot(db):
        scope = check_view(db, session.user_id, view, id)
        if (
            db.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone()
            is None
        ):
            raise Problem(404, "not_found", "This article doesn't exist.")
        if view is View.STARRED:
            row = db.execute(
                "SELECT starred_at FROM item_state"
                " WHERE user_id = ? AND item_id = ? AND starred_at IS NOT NULL",
                (session.user_id, item_id),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT listed_at FROM items WHERE id = ?", (item_id,)
            ).fetchone()
        if row is None:
            return Neighbors(previous=None, next=None)
        at = (row[0], item_id)
        newer = _beside(db, session.user_id, view, scope, unread, at, newer=True)
        older = _beside(db, session.user_id, view, scope, unread, at, newer=False)
    if order is Direction.OLDEST:
        return Neighbors(previous=older, next=newer)
    return Neighbors(previous=newer, next=older)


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
    beyond, direction = (">", "ASC") if newer else ("<", "DESC")
    where.append(f"({key}, {item}) {beyond} (:key, :id)")
    row = db.execute(
        f"SELECT i.id, i.title FROM items i {join} WHERE {' AND '.join(where)}"
        f" ORDER BY {key} {direction}, {item} {direction} LIMIT 1",
        {
            "user": user_id,
            "source": scope.source,
            "match": scope.match,
            "key": at[0],
            "id": at[1],
        },
    ).fetchone()
    return Neighbor(id=row[0], title=row[1]) if row else None


def view_sql(view: View, scope: Scope, unread: bool) -> tuple[str, str, str, list[str]]:
    """The sort key, item id, join and conditions that select a view's articles,
    as fixed SQL fragments, hidden articles left out. Values are bound as :user,
    :source and :match."""
    if view is View.STARRED:
        key, item = "s.starred_at", "s.item_id"
        join = "JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        where = ["s.starred_at IS NOT NULL", "i.hidden_at IS NULL"]
    else:
        key, item = "i.listed_at", "i.id"
        join = "LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        where = ["i.hidden_at IS NULL"]
    if scope.match is not None:
        # The matches are found once, then each row is looked up in them.
        where.append(
            "i.id IN (SELECT rowid FROM items_fts WHERE items_fts MATCH :match)"
        )
    if scope.source is not None:
        where.append(
            # EXISTS lets the scan follow the sort order and stop after a page,
            # however many articles the source has.
            "EXISTS (SELECT 1 FROM item_sources a"
            " WHERE a.item_id = i.id AND a.source_id = :source)"
        )
    if unread:
        where.append("s.read_at IS NULL")
    return key, item, join, where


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


def item_row(row: tuple, sources: list[RowSource]) -> ItemRow:
    """An article's row from its id, title, url, published_at, first_seen_at,
    content_from, read and starred, in that order; later columns are ignored."""
    (item_id, title, url, published_at, first_seen_at, content_from, read, starred) = (
        row[:8]
    )
    return ItemRow(
        id=item_id,
        title=title,
        url=url,
        sources=sources,
        published_at=published_at,
        first_seen_at=first_seen_at,
        read=bool(read),
        starred=bool(starred),
        label=_LABELS.get(content_from),
    )


def sources_of(
    db: sqlite3.Connection, item_ids: list[int]
) -> dict[int, list[RowSource]]:
    sources: dict[int, list[RowSource]] = {}
    rows = db.execute(
        "SELECT a.item_id, s.id, coalesce(s.custom_title, s.title)"
        " FROM item_sources a JOIN sources s ON s.id = a.source_id"
        " WHERE a.item_id IN (SELECT value FROM json_each(?))"
        " ORDER BY a.first_seen_at, s.id",
        (json.dumps(item_ids),),
    )
    for item_id, source_id, title in rows:
        sources.setdefault(item_id, []).append(RowSource(id=source_id, title=title))
    return sources


def check_view(
    db: sqlite3.Connection, user_id: int, view: View, view_id: int | None
) -> Scope:
    """The scope of a view. Refuses an id without the source or saved view or the
    reverse, and a source or the user's saved search that doesn't exist."""
    if (view in (View.SOURCE, View.SAVED)) != (view_id is not None):
        raise Problem(
            422,
            "validation_error",
            "id: given with view=source or saved, and only then",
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
    return Scope()


def saved_scope(query: str, source_id: int | None) -> Scope:
    """The scope of a saved search's query and source. A stored query always has
    something to match; an empty phrase stands in should the rules change."""
    parsed = parse(query)
    return Scope(source=source_id, match=parsed.match if parsed else '""')


def encode_key(key: str | float, item_id: int) -> str:
    """A row's sort key and id, opaque to the client: a cursor gives the last row
    of a page, the status marker the newest article. A float key is a search
    rank, which JSON gives back exactly."""
    data = json.dumps([key, item_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def decode_key(token: str, name: str) -> tuple[str, int]:
    """The sort key and id of `encode_key`; parameter `name` sent the token."""
    match _decode(token):
        case (str(key), item_id):
            return key, item_id
    raise _not_ours(name)


def decode_rank(token: str, name: str) -> tuple[float, int]:
    """The search rank and id of `encode_key`."""
    match _decode(token):
        case (float(rank), item_id):
            return rank, item_id
    raise _not_ours(name)


def _decode(token: str) -> tuple[object, int] | None:
    try:
        data = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        match json.loads(data):
            case [key, int(item_id)] if (
                not isinstance(item_id, bool) and 0 < item_id <= MAX_ID
            ):
                return key, item_id
    except (binascii.Error, ValueError):
        pass
    return None


def _not_ours(name: str) -> Problem:
    return Problem(422, "validation_error", f"{name}: not one Feedora gave")
