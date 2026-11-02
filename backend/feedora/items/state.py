"""A user's state actions on articles: read, star, 👍/👎, Mark all as read and its
Undo, and reading time.

The state is one `item_state` row per user and article, written only when it
changes: no row means unread, unstarred and no feedback.
"""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.items.listing import MAX_ID, View, check_view, view_sql
from feedora.items.reader import Feedback, ItemId

router = APIRouter()
# A longer stay sends several beacons: the timer pauses after 60 s without input.
MAX_READING_SECONDS = 24 * 60 * 60
# Marking an article read again keeps the first time but takes the stronger
# `read_via`: an opened article is a ranking signal, and an article marked read by
# hand stays read when Mark all as read or its story is undone.
_READ_VIA_STRENGTH = {"bulk": 0, "cluster": 0, "manual": 1, "open": 2}


class StateChange(BaseModel):
    """The fields to change; the others stay as they are."""

    model_config = ConfigDict(extra="forbid")

    # Strict: "yes" or 1 is no answer to a yes-or-no field.
    read: StrictBool | None = None
    # How it was read, with `read: true`. `open` is for the reader opening it.
    read_via: Literal["open", "manual"] = "manual"
    starred: StrictBool | None = None
    # null takes the feedback back. 👎 on an unread article also marks it read.
    feedback: Feedback | None = None

    @model_validator(mode="after")
    def _read_via_with_read(self) -> "StateChange":
        if "read_via" in self.model_fields_set and self.read is not True:
            raise ValueError("read_via: given with read: true, and only then")
        return self


class ItemState(BaseModel):
    read: bool
    starred: bool
    feedback: Feedback | None


class MarkRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: View
    # The source of the source view.
    id: Annotated[int | None, Field(ge=1, le=MAX_ID)] = None
    # The top article of the view as the user saw it, by the view's own order:
    # articles listed above it, which arrived or were starred since, stay unread.
    up_to: Annotated[int, Field(ge=1, le=MAX_ID)]


class MarkUnread(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The ids Mark all as read returned.
    ids: list[Annotated[int, Field(ge=1, le=MAX_ID)]]


class MarkedItems(BaseModel):
    # Ascending.
    ids: list[int]


class ReadingTime(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Active seconds in the reader since the last report.
    seconds: Annotated[int, Field(ge=1, le=MAX_READING_SECONDS)]


@router.put("/items/{item_id}/state")
async def change_state(
    item_id: ItemId,
    body: StateChange,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> ItemState:
    """Mark read or unread, star or unstar, give or take back 👍/👎. Returns the
    state after the change."""
    return apply_change(
        request.app.state.db.writer,
        session.user_id,
        item_id,
        body,
        datetime.now(UTC),
    )


def apply_change(
    db: sqlite3.Connection,
    user_id: int,
    item_id: int,
    change: StateChange,
    now: datetime,
) -> ItemState:
    """Times record when a state began: reading an article again or starring it
    twice keeps the first time."""
    given = change.model_fields_set
    at = db_time(now)
    with transaction(db):
        _check_item(db, item_id)
        row = db.execute(
            "SELECT read_at, read_via, starred_at, feedback, feedback_at"
            " FROM item_state WHERE user_id = ? AND item_id = ?",
            (user_id, item_id),
        ).fetchone()
        before = row or (None,) * 5
        read_at, read_via, starred_at, feedback, feedback_at = before
        if "feedback" in given and change.feedback != feedback:
            feedback = change.feedback
            feedback_at = at if feedback is not None else None
            if feedback == -1 and read_at is None and "read" not in given:
                read_at, read_via = at, "manual"
        if change.read is True:
            if read_at is None:
                read_at, read_via = at, change.read_via
            elif read_via is None or (
                _READ_VIA_STRENGTH[change.read_via] > _READ_VIA_STRENGTH[read_via]
            ):
                read_via = change.read_via
        elif change.read is False:
            read_at = read_via = None
        if change.starred is True:
            starred_at = starred_at or at
        elif change.starred is False:
            starred_at = None
        after = (read_at, read_via, starred_at, feedback, feedback_at)
        if after != before:
            _write_state(db, user_id, item_id, after)
    return ItemState(
        read=read_at is not None, starred=starred_at is not None, feedback=feedback
    )


def _write_state(
    db: sqlite3.Connection, user_id: int, item_id: int, state: tuple
) -> None:
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at,"
        " feedback, feedback_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (user_id, item_id) DO UPDATE SET read_at = excluded.read_at,"
        " read_via = excluded.read_via, starred_at = excluded.starred_at,"
        " feedback = excluded.feedback, feedback_at = excluded.feedback_at",
        (user_id, item_id, *state),
    )


@router.post("/items/mark-read")
async def mark_read(
    body: MarkRead,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> MarkedItems:
    """Mark all as read: every unread article of the view from `up_to` down, in
    the view's order. Returns the ids it marked, for Undo."""
    db = request.app.state.db.writer
    check_view(db, body.view, body.id)
    key, item, join, where = view_sql(body.view, body.id is not None, unread=False)
    params = {
        "user": session.user_id,
        "source": body.id,
        "up_to": body.up_to,
        "at": db_time(datetime.now(UTC)),
    }
    # Only fixed fragments are joined into the SQL; values are bound.
    with transaction(db):
        marker = db.execute(
            f"SELECT {key} FROM items i {join}"
            f" WHERE {' AND '.join([*where, 'i.id = :up_to'])}",
            params,
        ).fetchone()
        if marker is None:
            raise Problem(404, "not_found", "This article isn't in this view.")
        [params["key"]] = marker
        where = [*where, "s.read_at IS NULL", f"({key}, {item}) <= (:key, :up_to)"]
        # The WHERE, never empty, keeps SQLite's parser from taking ON CONFLICT
        # for a join constraint.
        rows = db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
            f" SELECT :user, i.id, :at, 'bulk' FROM items i {join}"
            f" WHERE {' AND '.join(where)}"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET read_at = excluded.read_at, read_via = excluded.read_via"
            " RETURNING item_id",
            params,
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for [item_id] in rows))


@router.post("/items/mark-unread")
async def mark_unread(
    body: MarkUnread,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> MarkedItems:
    """Undo of Mark all as read: the given articles become unread again, unless
    read since in another way, such as opened. Returns the ids it changed."""
    db = request.app.state.db.writer
    with transaction(db):
        rows = db.execute(
            "UPDATE item_state SET read_at = NULL, read_via = NULL"
            " WHERE user_id = ? AND read_via = 'bulk'"
            " AND item_id IN (SELECT value FROM json_each(?))"
            " RETURNING item_id",
            (session.user_id, json.dumps(body.ids)),
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for [item_id] in rows))


@router.post("/items/{item_id}/reading-time", status_code=204)
async def add_reading_time(
    item_id: ItemId,
    body: ReadingTime,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> None:
    """Adds active reading seconds, sent with `sendBeacon` when the user leaves
    the article. The beacon's body must be a Blob typed `application/json`: a
    plain string goes as text/plain, which is not read as JSON."""
    db = request.app.state.db.writer
    with transaction(db):
        _check_item(db, item_id)
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_seconds, read_seconds_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET read_seconds = coalesce(read_seconds, 0) + excluded.read_seconds,"
            " read_seconds_at = excluded.read_seconds_at",
            (session.user_id, item_id, body.seconds, db_time(datetime.now(UTC))),
        )


def _check_item(db: sqlite3.Connection, item_id: int) -> None:
    if db.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
