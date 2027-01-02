# SPDX-License-Identifier: AGPL-3.0-only

"""`POST /api/offline/changes`: the changes of article state a device made, sent
when it reaches Feedora again.

A device sends a change until it gets the answer, so one may arrive twice. Each
has an id of its own, and the ids applied are kept: sent again, a change does
nothing, whatever another device did in between.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.items.state import (
    MAX_READING_SECONDS,
    ItemState,
    StateChange,
    add_seconds,
    apply_change,
)

router = APIRouter()

MAX_CHANGES = 200
# A device that stayed away longer may have a change applied twice.
KEEP_APPLIED = timedelta(days=90)
# The times of a device's changes come from how long ago it says it made them,
# so they are late by the time each took to arrive. A mark this much newer than
# a change was made on another device.
MARGIN = timedelta(minutes=1)
# Ten years: no wrong clock makes a time that can't be computed.
MAX_SECONDS_AGO = 10 * 365 * 24 * 60 * 60


class OfflineChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Made by the device, one per change.
    id: UUID
    item_id: RowId
    # The article's `first_seen_at`: another one may have this id since, in a
    # database restored from an older copy.
    first_seen_at: Annotated[str, Field(max_length=40)]
    # How long ago it was made: the device's clock may be wrong.
    seconds_ago: Annotated[int, Field(ge=0, le=MAX_SECONDS_AGO)]
    state: StateChange | None = None
    # Active seconds in the reader.
    reading_seconds: Annotated[int, Field(ge=1, le=MAX_READING_SECONDS)] | None = None


class OfflineChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # In the order they were made.
    changes: Annotated[list[OfflineChange], Field(max_length=MAX_CHANGES)]


class AppliedChanges(BaseModel):
    """Each change's article as it is now, in the order of the changes; null for
    an article that isn't there any more."""

    states: list[ItemState | None]


@router.post("/offline/changes")
async def apply_offline_changes(
    body: OfflineChanges, request: Request, session: SignedIn
) -> AppliedChanges:
    """Applies the changes in order, each at the time it was made, all of them
    or, on an error, none."""
    db = request.app.state.db.writer
    now = datetime.now(UTC)
    states = []
    teaches = False
    with transaction(db):
        for change in body.changes:
            state, taught = _apply(db, session.user_id, change, now)
            states.append(state)
            teaches = teaches or taught
    if teaches:
        request.app.state.retrain.soon(session.user_id)
    return AppliedChanges(states=states)


def _apply(
    db: sqlite3.Connection, user_id: int, change: OfflineChange, now: datetime
) -> tuple[ItemState | None, bool]:
    """The article's state after the change, and whether it teaches the ranking."""
    found = db.execute(
        "SELECT 1 FROM items WHERE id = ? AND first_seen_at = ?",
        (change.item_id, change.first_seen_at),
    ).fetchone()
    if found is None:
        return None, False
    new = db.execute(
        "INSERT INTO applied_changes (user_id, id, applied_at) VALUES (?, ?, ?)"
        " ON CONFLICT DO NOTHING",
        (user_id, str(change.id), db_time(now)),
    ).rowcount
    state, teaches = StateChange(), False
    made = now
    if new:
        arrived = datetime.fromisoformat(change.first_seen_at)
        made = max(now - timedelta(seconds=change.seconds_ago), min(arrived, now))
        if change.reading_seconds is not None:
            teaches = add_seconds(
                db, user_id, change.item_id, change.reading_seconds, made
            )
        if change.state is not None:
            state = change.state
            teaches = teaches or "feedback" in state.model_fields_set
    # Without a change to make, it reads the state.
    after = apply_change(
        db, user_id, change.item_id, state, made, keep_since=db_time(made + MARGIN)
    )
    return after, teaches


def forget_applied(db: sqlite3.Connection, now: datetime) -> None:
    db.execute(
        "DELETE FROM applied_changes WHERE applied_at < ?",
        (db_time(now - KEEP_APPLIED),),
    )
