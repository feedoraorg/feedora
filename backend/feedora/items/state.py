# SPDX-License-Identifier: AGPL-3.0-only

"""A user's state actions on articles: read, star, pick, 👍/👎, Mark all as read
and its Undo, Clear picks, and reading time.

The state is one `item_state` row per user and article, written only when it
changes: no row means unread, unstarred, unpicked and no feedback.
"""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    model_validator,
)

from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.core.limits import LARGE_BODY_BYTES
from feedora.core.problems import Problem
from feedora.core.settings import read_settings
from feedora.core.times import RequestTime
from feedora.items.listing import (
    View,
    check_view,
    decode_key,
    view_definition,
    view_sql,
)
from feedora.items.reader import Feedback
from feedora.items.storage import check_item

router = APIRouter()
# A longer stay sends several beacons: the timer pauses after 60 s without input.
MAX_READING_SECONDS = 24 * 60 * 60
# No state is older than the app: a time an Undo gives back is after this.
EARLIEST = datetime(2020, 1, 1, tzinfo=UTC)
# Marking an article read again keeps the first time but takes the stronger
# `read_via`: an opened article is a ranking signal, and an article marked read by
# hand stays read when Mark all as read is undone.
_READ_VIA_STRENGTH = {"bulk": 0, "cluster": 0, "manual": 1, "open": 2}


def _since_the_app(value: datetime) -> datetime:
    if value < EARLIEST:
        raise ValueError("a time before Feedora")
    return value


StateTime = Annotated[RequestTime, AfterValidator(_since_the_app)]


class StateChange(BaseModel):
    """The fields to change; the others stay as they are."""

    model_config = ConfigDict(extra="forbid")

    # Strict: "yes" or 1 is no answer to a yes-or-no field.
    read: StrictBool | None = None
    # How it was read, with `read: true`. `open` is for the reader opening it,
    # `bulk` for Mark all as read done offline, which reads this article alone.
    read_via: Literal["open", "manual", "bulk"] = "manual"
    starred: StrictBool | None = None
    # Picked for the next digest: no ranking signal.
    picked: StrictBool | None = None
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
    picked: bool
    # When it was picked, which Cancel in Pick articles… sends back.
    picked_at: AwareDatetime | None = None
    feedback: Feedback | None
    # The story's other articles the change marked read, or unread with
    # `read: false`, ascending.
    story_changed: list[int] = []


class MarkRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: View
    # The source of the source view, the saved search of the saved view, the
    # topic of the topic view.
    id: RowId | None = None
    # The `newest` marker of the list as the user loaded it, in either
    # direction: articles that arrived since stay unread.
    up_to: Annotated[str, Field(max_length=200)]
    # The list's `definition`, for a saved search or a topic: edited since, it
    # holds articles the user hasn't seen, and nothing is marked.
    definition: Annotated[str | None, Field(max_length=64)] = None


class MarkUnread(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # As Mark all as read returned them.
    ids: list[RowId]
    read_at: StateTime


class MarkedItems(BaseModel):
    # Ascending.
    ids: list[int]


class MarkedRead(MarkedItems):
    # When it marked them: its Undo gives it back, to touch nothing else.
    read_at: AwareDatetime


class Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: RowId
    # As Clear picks returned it.
    picked_at: StateTime


class Picks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Ascending by id.
    picks: list[Pick]


class PickingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: RowId
    # As the picking view left it: changed since, it stays.
    picked: StrictBool
    # The pick time its tick was answered with: picked again since, it stays.
    left_at: StateTime | None = None
    # When it was picked before; null for not picked.
    picked_at: StateTime | None


class PickingUndo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[PickingChange]


class ReadingTime(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Active seconds in the reader since the last report.
    seconds: Annotated[int, Field(ge=1, le=MAX_READING_SECONDS)]


@router.put("/items/{item_id}/state")
async def change_state(
    item_id: RowId,
    body: StateChange,
    request: Request,
    session: SignedIn,
) -> ItemState:
    """Mark read or unread, star or unstar, pick or unpick, give or take back
    👍/👎. Returns the
    state after the change."""
    db = request.app.state.db.writer
    with transaction(db):
        state = apply_change(db, session.user_id, item_id, body, datetime.now(UTC))
    if "feedback" in body.model_fields_set:
        request.app.state.retrain.soon(session.user_id)
    return state


def apply_change(
    db: sqlite3.Connection,
    user_id: int,
    item_id: int,
    change: StateChange,
    now: datetime,
    keep_since: str | None = None,
) -> ItemState:
    """Applies the change in the caller's transaction. Times record when a state
    began: reading an article again or starring it twice keeps the first time.
    `keep_since`: a mark made after this stored time stays, for a change made
    offline that arrives after it."""
    given = change.model_fields_set
    at = db_time(now)

    def kept(time: str | None) -> bool:
        return keep_since is not None and time is not None and time > keep_since

    check_item(db, item_id)
    row = db.execute(
        "SELECT read_at, read_via, starred_at, feedback, feedback_at, picked_at"
        " FROM item_state WHERE user_id = ? AND item_id = ?",
        (user_id, item_id),
    ).fetchone()
    before = row or (None,) * 6
    read_at, read_via, starred_at, feedback, feedback_at, picked_at = before
    if "feedback" in given and change.feedback != feedback and not kept(feedback_at):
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
    elif change.read is False and not kept(read_at):
        read_at = read_via = None
    if change.starred is True:
        starred_at = starred_at or at
    elif change.starred is False and not kept(starred_at):
        starred_at = None
    if change.picked is True:
        picked_at = picked_at or at
    elif change.picked is False and not kept(picked_at):
        picked_at = None
    after = (read_at, read_via, starred_at, feedback, feedback_at, picked_at)
    if after != before:
        _write_state(db, user_id, item_id, after)
    # A row stands for its story: opening, marking read or 👎 reads it
    # all. Opened again, it leaves its story as the user left it.
    story_changed: list[int] = []
    if change.read is True and change.read_via == "open":
        if before[1] != "open":
            story_changed = _read_story(db, user_id, item_id, at)
    elif (
        read_via == "manual"
        and change.read_via != "bulk"
        and (change.read is True or before[0] is None)
    ):
        story_changed = _read_story(db, user_id, item_id, at)
    # Marked unread, an article read in its own right gives its story back.
    elif read_at is None and before[1] in ("open", "manual"):
        story_changed = _unread_story(db, user_id, item_id)
    return ItemState(
        read=read_at is not None,
        starred=starred_at is not None,
        picked=picked_at is not None,
        picked_at=picked_at,
        feedback=feedback,
        story_changed=sorted(story_changed),
    )


def _write_state(
    db: sqlite3.Connection, user_id: int, item_id: int, state: tuple
) -> None:
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at,"
        " feedback, feedback_at, picked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (user_id, item_id) DO UPDATE SET read_at = excluded.read_at,"
        " read_via = excluded.read_via, starred_at = excluded.starred_at,"
        " feedback = excluded.feedback, feedback_at = excluded.feedback_at,"
        " picked_at = excluded.picked_at",
        (user_id, item_id, *state),
    )


def _read_story(
    db: sqlite3.Connection, user_id: int, item_id: int, at: str
) -> list[int]:
    """Reading an article reads its whole story: its other visible articles
    are marked read, `cluster`, unless read in a stronger way. Read by Mark all
    as read, they turn `cluster` too, so its Undo leaves the story read.
    Returns the articles it marked read."""
    rows = db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
        " SELECT :user, m.id, :at, 'cluster' FROM items i"
        " JOIN items m ON m.cluster_id = i.cluster_id AND m.id != i.id"
        " WHERE i.id = :item AND m.hidden_at IS NULL"
        " ON CONFLICT (user_id, item_id) DO UPDATE"
        " SET read_at = coalesce(read_at, excluded.read_at),"
        " read_via = excluded.read_via"
        " WHERE read_at IS NULL OR read_via = 'bulk'"
        " RETURNING item_id",
        {"user": user_id, "item": item_id, "at": at},
    ).fetchall()
    return [item for [item] in rows]


def _unread_story(db: sqlite3.Connection, user_id: int, item_id: int) -> list[int]:
    """The other visible articles of the story read only because of it turn
    unread, unless another one is still read in its own right: the story was
    read through it too. Returns the articles it marked unread."""
    members = (
        "SELECT m.id FROM items i JOIN items m"
        " ON m.cluster_id = i.cluster_id AND m.id != i.id"
        " WHERE i.id = :item AND m.hidden_at IS NULL"
    )
    if db.execute(
        "SELECT 1 FROM item_state WHERE user_id = :user"
        f" AND read_via IN ('open', 'manual') AND item_id IN ({members})",
        {"user": user_id, "item": item_id},
    ).fetchone():
        return []
    rows = db.execute(
        "UPDATE item_state SET read_at = NULL, read_via = NULL"
        f" WHERE user_id = :user AND read_via = 'cluster' AND item_id IN ({members})"
        " RETURNING item_id",
        {"user": user_id, "item": item_id},
    ).fetchall()
    return [item for [item] in rows]


@router.post("/items/mark-read")
async def mark_read(
    body: MarkRead,
    request: Request,
    session: SignedIn,
) -> MarkedRead:
    """Mark all as read: every unread article of the view that arrived up to
    the `up_to` marker. Returns the ids it marked and when, for Undo."""
    now = datetime.now(UTC).replace(microsecond=0)
    db = request.app.state.db.writer
    scope = check_view(db, session.user_id, body.view, body.id)
    if body.definition not in (None, view_definition(db, scope)):
        raise Problem(
            409,
            "view_changed",
            "This list was edited since it was loaded. Refresh it first.",
        )
    seen_at, last = decode_key(body.up_to, "up_to")
    _, _, join, where = view_sql(body.view, scope, unread=False)
    params = {
        "user": session.user_id,
        **scope.bound(),
        "seen_at": seen_at,
        "last": last,
        "at": db_time(now),
    }
    # Only fixed fragments are joined into the SQL; values are bound.
    with transaction(db):
        where = [
            *where,
            "s.read_at IS NULL",
            "(i.first_seen_at, i.id) <= (:seen_at, :last)",
        ]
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
    return MarkedRead(ids=sorted(item_id for [item_id] in rows), read_at=now)


@router.post("/items/mark-unread", max_body_size=LARGE_BODY_BYTES)
async def mark_unread(
    body: MarkUnread,
    request: Request,
    session: SignedIn,
) -> MarkedItems:
    """Undo of Mark all as read: the given articles become unread again, unless
    read since in another way, such as opened, or marked by another Mark all
    as read. Returns the ids it changed."""
    db = request.app.state.db.writer
    with transaction(db):
        rows = db.execute(
            "UPDATE item_state SET read_at = NULL, read_via = NULL"
            " WHERE user_id = ? AND read_via = 'bulk' AND read_at = ?"
            " AND item_id IN (SELECT value FROM json_each(?))"
            " RETURNING item_id",
            (session.user_id, db_time(body.read_at), json.dumps(body.ids)),
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for [item_id] in rows))


@router.post("/items/clear-picks")
async def clear_picks(
    request: Request,
    session: SignedIn,
) -> Picks:
    """Clear picks: Picked is emptied. Returns each article it unpicked with
    its pick time, for Undo."""
    db = request.app.state.db.writer
    with transaction(db):
        # RETURNING gives the new values: the times are read first.
        rows = db.execute(
            "SELECT item_id, picked_at FROM item_state"
            " WHERE user_id = ? AND picked_at IS NOT NULL",
            (session.user_id,),
        ).fetchall()
        db.execute(
            "UPDATE item_state SET picked_at = NULL"
            " WHERE user_id = ? AND picked_at IS NOT NULL",
            (session.user_id,),
        )
    return Picks(picks=[Pick(id=i, picked_at=at) for i, at in sorted(rows)])


@router.get("/picks")
async def get_picks(
    request: Request,
    session: SignedIn,
) -> Picks:
    """The articles picked, each with its pick time: how Pick articles…
    found them, which its Cancel puts back (undo_picking)."""
    rows = request.app.state.db.reader.execute(
        "SELECT item_id, picked_at FROM item_state"
        " WHERE user_id = ? AND picked_at IS NOT NULL ORDER BY item_id",
        (session.user_id,),
    )
    return Picks(picks=[Pick(id=i, picked_at=at) for i, at in rows])


@router.post("/picks/undo")
async def undo_picking(
    body: PickingUndo,
    request: Request,
    session: SignedIn,
) -> MarkedItems:
    """Cancel in Pick articles…: each article it ticked or unticked is as it
    was before, at its own time (a time ahead of now is now), unless changed
    since elsewhere. Returns those of them that are picked now."""
    db = request.app.state.db.writer
    now = datetime.now(UTC)
    changes = json.dumps(
        [
            (
                c.id,
                c.picked,
                c.picked_at and db_time(min(c.picked_at, now)),
                c.left_at and db_time(c.left_at),
            )
            for c in body.changes
        ]
    )
    with transaction(db):
        db.execute(
            "UPDATE item_state SET picked_at = c.value ->> 2 FROM json_each(?) c"
            " WHERE user_id = ? AND item_id = c.value ->> 0"
            " AND (picked_at IS NOT NULL) = c.value ->> 1"
            " AND picked_at IS coalesce(c.value ->> 3, picked_at)",
            (changes, session.user_id),
        )
        rows = db.execute(
            "SELECT item_id FROM item_state WHERE user_id = ?"
            " AND picked_at IS NOT NULL"
            " AND item_id IN (SELECT value ->> 0 FROM json_each(?))"
            " ORDER BY item_id",
            (session.user_id, changes),
        ).fetchall()
    return MarkedItems(ids=[item_id for [item_id] in rows])


@router.post("/items/restore-picks", max_body_size=LARGE_BODY_BYTES)
async def restore_picks(
    body: Picks,
    request: Request,
    session: SignedIn,
) -> MarkedItems:
    """Undo of Clear picks: each article is picked again at its own time, so
    Picked keeps its order, unless it was picked again meanwhile; a time
    ahead of now is now. Returns the ids picked again."""
    db = request.app.state.db.writer
    now = datetime.now(UTC)
    picks = json.dumps([(p.id, db_time(min(p.picked_at, now))) for p in body.picks])
    with transaction(db):
        rows = db.execute(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " SELECT ?, i.id, p.value ->> 1"
            " FROM json_each(?) p JOIN items i ON i.id = p.value ->> 0"
            # Never empty: without it ON CONFLICT reads as a join's.
            " WHERE true ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET picked_at = excluded.picked_at WHERE picked_at IS NULL"
            " RETURNING item_id",
            (session.user_id, picks),
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for [item_id] in rows))


@router.post("/items/{item_id}/reading-time", status_code=204)
async def add_reading_time(
    item_id: RowId,
    body: ReadingTime,
    request: Request,
    session: SignedIn,
) -> None:
    """Adds active reading seconds, sent with `sendBeacon` when the user leaves
    the article. The beacon's body must be a Blob typed `application/json`: a
    plain string goes as text/plain, which is not read as JSON. With reading
    activity on, they also count as `learned_seconds`, which teach the ranking."""
    db = request.app.state.db.writer
    with transaction(db):
        teaches = add_seconds(
            db, session.user_id, item_id, body.seconds, datetime.now(UTC)
        )
    if teaches:
        request.app.state.retrain.soon(session.user_id)


def add_seconds(
    db: sqlite3.Connection, user_id: int, item_id: int, seconds: int, now: datetime
) -> bool:
    """Adds reading seconds in the caller's transaction. Returns whether they
    teach the ranking."""
    check_item(db, item_id)
    teaches = read_settings(db, user_id).use_reading_activity
    db.execute(
        "INSERT INTO item_state"
        " (user_id, item_id, read_seconds, learned_seconds, read_seconds_at)"
        " VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (user_id, item_id) DO UPDATE"
        " SET read_seconds = coalesce(read_seconds, 0) + excluded.read_seconds,"
        " learned_seconds = CASE WHEN excluded.learned_seconds IS NULL"
        "  THEN learned_seconds"
        "  ELSE coalesce(learned_seconds, 0) + excluded.learned_seconds END,"
        # Seconds read offline may arrive after later ones.
        " read_seconds_at = max("
        "  coalesce(read_seconds_at, ''), excluded.read_seconds_at)",
        (user_id, item_id, seconds, seconds if teaches else None, db_time(now)),
    )
    return teaches
