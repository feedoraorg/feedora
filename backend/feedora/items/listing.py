"""`GET /api/items`: the article list of a view, newest first, 50 rows a page.

Pages are cut by keyset: the cursor is the sort key of the page's last row, so
articles that arrive while the user scrolls never shift or repeat rows. They
show up on the next refresh, at the top.
"""

import base64
import binascii
import json
import sqlite3
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem

router = APIRouter()
PAGE_SIZE = 50
# SQLite's largest integer; a larger one would fail in the query.
MAX_ID = 2**63 - 1


class View(StrEnum):
    STREAM = "stream"  # every article
    SOURCE = "source"  # the articles of one source, given by `id`
    STARRED = "starred"  # starred articles, by star time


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
    first_seen_at: str
    read: bool
    starred: bool
    # title_only: no readable text could be extracted.
    label: Label | None


class ItemPage(BaseModel):
    items: list[ItemRow]
    # Passed back as `cursor` for the next page; null on the last page.
    next_cursor: str | None


_LABELS: dict[str | None, Label] = {"none": "title_only", "pdf": "pdf"}


@router.get("/items")
async def list_items(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    view: View = View.STREAM,
    id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    unread: bool = False,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ItemPage:
    """One page of a view. `id` names the source of the source view. `unread`
    keeps only unread articles."""
    db = request.app.state.db.reader
    if (view is View.SOURCE) != (id is not None):
        raise Problem(
            422, "validation_error", "id: given with view=source, and only then"
        )
    if view is View.SOURCE and not _source_exists(db, id):
        raise Problem(404, "not_found", "This source doesn't exist.")
    after = _decode(cursor) if cursor else None
    return find_page(db, session.user_id, view, id, unread, after)


def find_page(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    source_id: int | None,
    unread: bool,
    after: tuple[str, int] | None,
) -> ItemPage:
    # Only fixed fragments are joined into the SQL; values are bound.
    if view is View.STARRED:
        key, item = "s.starred_at", "s.item_id"
        join = "JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        where = ["s.starred_at IS NOT NULL"]
    else:
        key, item = "i.first_seen_at", "i.id"
        join = "LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        where = []
    if source_id is not None:
        where.append(
            # EXISTS lets the scan follow the sort order and stop after a page,
            # however many articles the source has.
            "EXISTS (SELECT 1 FROM item_sources a"
            " WHERE a.item_id = i.id AND a.source_id = :source)"
        )
    if unread:
        where.append("s.read_at IS NULL")
    if after:
        where.append(f"({key}, {item}) < (:key, :id)")
    rows = db.execute(
        f"SELECT i.id, i.title, i.url, i.first_seen_at, i.content_from,"
        f" s.read_at IS NOT NULL, s.starred_at IS NOT NULL, {key}"
        f" FROM items i {join}"
        f" {'WHERE ' + ' AND '.join(where) if where else ''}"
        f" ORDER BY {key} DESC, {item} DESC LIMIT :limit",
        {
            "user": user_id,
            "source": source_id,
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            # One more row than a page tells whether another page follows.
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    page = rows[:PAGE_SIZE]
    sources = _sources_of(db, [row[0] for row in page])
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return ItemPage(
        items=[_row(row, sources.get(row[0], [])) for row in page],
        next_cursor=_encode(last[7], last[0]) if last else None,
    )


def _row(row: tuple, sources: list[RowSource]) -> ItemRow:
    item_id, title, url, first_seen_at, content_from, read, starred, _ = row
    return ItemRow(
        id=item_id,
        title=title,
        url=url,
        sources=sources,
        first_seen_at=first_seen_at,
        read=bool(read),
        starred=bool(starred),
        label=_LABELS.get(content_from),
    )


def _sources_of(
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


def _source_exists(db: sqlite3.Connection, source_id: int | None) -> bool:
    row = db.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone()
    return row is not None


def _encode(key: str, item_id: int) -> str:
    """Opaque to the client: the sort key and id of the last row sent."""
    data = json.dumps([key, item_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode(cursor: str) -> tuple[str, int]:
    try:
        data = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        match json.loads(data):
            case [str(key), int(item_id)] if (
                not isinstance(item_id, bool) and 0 < item_id <= MAX_ID
            ):
                return key, item_id
    except (binascii.Error, ValueError):
        pass
    raise Problem(422, "validation_error", "cursor: not one this list gave")
