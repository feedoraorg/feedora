"""`/api/saved-searches`: the user's saved searches, each a list view (`view=saved`)
over the articles that match its query as the search box reads it, of one
source when it has one. Their unread counts come with the status poll."""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.items.listing import IN_A_STORY, MAX_ID, View, saved_scope, story_rows
from feedora.items.query import parse

router = APIRouter(prefix="/saved-searches")
SavedSearchId = Annotated[int, Path(ge=1, le=MAX_ID)]

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
# As long as the search box takes.
QueryText = Annotated[str, Field(max_length=500)]
SourceId = Annotated[int, Field(ge=1, le=MAX_ID)]


class SavedSearch(BaseModel):
    id: int
    name: str
    # As typed in the search box.
    query: str
    # Only this source's articles, or every source's when null.
    source_id: int | None


class NewSavedSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    query: QueryText
    source_id: SourceId | None = None


class SavedSearchChange(BaseModel):
    """The fields to change; the others, left out, stay as they are. A null
    `source_id` widens the search to every source."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    query: QueryText | None = None
    source_id: SourceId | None = None

    @model_validator(mode="after")
    def _no_null_name_or_query(self) -> "SavedSearchChange":
        for field in ("name", "query"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field}: null is no {field}")
        return self


@router.get("")
async def list_saved_searches(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[SavedSearch]:
    """The user's saved searches, by name."""
    rows = request.app.state.db.reader.execute(
        "SELECT id, name, query, source_id FROM saved_searches WHERE user_id = ?"
        " ORDER BY name COLLATE NOCASE, id",
        (session.user_id,),
    )
    return [_saved_search(row) for row in rows]


@router.post("", status_code=201)
async def create(
    body: NewSavedSearch,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedSearch:
    db = request.app.state.db.writer
    _check_query(body.query)
    with transaction(db):
        _check_source(db, body.source_id)
        row = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, source_id, created_at)"
            " VALUES (?, ?, ?, ?, ?) RETURNING id, name, query, source_id",
            (
                session.user_id,
                body.name,
                body.query,
                body.source_id,
                db_time(datetime.now(UTC)),
            ),
        ).fetchone()
    return _saved_search(row)


@router.patch("/{saved_search_id}")
async def change(
    saved_search_id: SavedSearchId,
    body: SavedSearchChange,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedSearch:
    """Rename, change the query, or choose another source or every source."""
    db = request.app.state.db.writer
    if body.query is not None:
        _check_query(body.query)
    with transaction(db):
        if "source_id" in body.model_fields_set:
            _check_source(db, body.source_id)
        # Only fixed fragments are joined into the SQL; values are bound.
        changes = [
            f"{field} = :{field}"
            for field in ("name", "query", "source_id")
            if field in body.model_fields_set
        ]
        row = db.execute(
            f"UPDATE saved_searches SET {', '.join(changes or ['id = id'])}"
            " WHERE id = :id AND user_id = :user RETURNING id, name, query, source_id",
            {**body.model_dump(), "id": saved_search_id, "user": session.user_id},
        ).fetchone()
    if row is None:
        raise _not_found()
    return _saved_search(row)


@router.delete("/{saved_search_id}", status_code=204)
async def delete(
    saved_search_id: SavedSearchId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Deletes the saved search only: its articles and their state stay."""
    db = request.app.state.db.writer
    with transaction(db):
        row = db.execute(
            "DELETE FROM saved_searches WHERE id = ? AND user_id = ? RETURNING id",
            (saved_search_id, session.user_id),
        ).fetchone()
    if row is None:
        raise _not_found()
    return Response(status_code=204)


def unread_counts(db: sqlite3.Connection, user_id: int) -> list[tuple[int, int]]:
    """Each saved search's unread articles, as (id, count) when not zero."""
    return _counts(db, user_id, unread=True, after=None)


def new_counts(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int]
) -> list[tuple[int, int]]:
    """Each saved search's articles after marker `after`, read or not, as (id,
    count) when not zero."""
    return _counts(db, user_id, unread=False, after=after)


def _counts(
    db: sqlite3.Connection,
    user_id: int,
    unread: bool,
    after: tuple[str, int] | None,
) -> list[tuple[int, int]]:
    # One FTS match per saved search: under 15 ms for words of 2+ letters over
    # 20k articles. Only fixed fragments are joined into the SQL; values are bound.
    counts = []
    saved = db.execute(
        "SELECT id, query, source_id FROM saved_searches WHERE user_id = ? ORDER BY id",
        (user_id,),
    ).fetchall()
    for saved_id, query, source_id in saved:
        scope = saved_scope(query, source_id)
        # From the matches, rather than view_sql's lookup in them: about twice
        # as fast for a query that matches most articles.
        where = ["items_fts MATCH :match", "i.hidden_at IS NULL"]
        if unread:
            where.append("s.read_at IS NULL")
        if after:
            where.append("(i.first_seen_at, i.id) > (:seen_at, :last)")
        if scope.source is not None:
            where.append(
                "EXISTS (SELECT 1 FROM item_sources a"
                " WHERE a.item_id = i.id AND a.source_id = :source)"
            )
        if after:
            # The new rows: the new articles that are their story's row.
            where.extend(story_rows(View.SAVED, scope, unread=False))
            counted = "count(*)"
        else:
            # A story counts once: the members of stories with several give
            # way to their stories, each article looked up once.
            counted = (
                "count(*) - count(CASE WHEN shared THEN 1 END)"
                " + count(DISTINCT CASE WHEN shared THEN cluster_id END)"
            )
        [count] = db.execute(
            f"SELECT {counted} FROM (SELECT i.cluster_id, {IN_A_STORY} AS shared"
            " FROM items_fts f JOIN items i ON i.id = f.rowid"
            " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
            f" WHERE {' AND '.join(where)})",
            {
                "user": user_id,
                "match": scope.match,
                "source": scope.source,
                "seen_at": after[0] if after else None,
                "last": after[1] if after else None,
            },
        ).fetchone()
        if count:
            counts.append((saved_id, count))
    return counts


def _saved_search(row: tuple) -> SavedSearch:
    saved_id, name, query, source_id = row
    return SavedSearch(id=saved_id, name=name, query=query, source_id=source_id)


def _check_query(query: str) -> None:
    if parse(query) is None:
        raise Problem(422, "validation_error", "query: nothing to search")


def _check_source(db: sqlite3.Connection, source_id: int | None) -> None:
    if source_id is None:
        return
    if not db.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone():
        raise Problem(404, "not_found", "This source doesn't exist.")


def _not_found() -> Problem:
    return Problem(404, "not_found", "This saved search doesn't exist.")
