"""Resets of the ranking signals (architecture §10.4), in Settings > Danger
zone.

"Reset learned preferences" moves `implicit_since`, a per-user row of
`settings` absent until the first reset: reading time and AI actions recorded
before it no longer count, and nothing is deleted. "Erase ranking signals"
clears every 👍/👎, reading time and AI-action mark of the user, with no undo.
"""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, snapshot, transaction

router = APIRouter(prefix="/settings")

IMPLICIT_KEY = "implicit_since"


def implicit_since(db: sqlite3.Connection, user_id: int) -> str | None:
    """The time of the user's last reset, None before one."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id = ? AND key = ?",
        (user_id, IMPLICIT_KEY),
    ).fetchone()
    return json.loads(row[0]) if row else None


def set_implicit_since(db: sqlite3.Connection, user_id: int, now: datetime) -> None:
    """Earlier reading time and AI actions no longer count, in the caller's
    transaction."""
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)"
        " ON CONFLICT (ifnull(user_id, 0), key)"
        " DO UPDATE SET value_json = excluded.value_json",
        (user_id, IMPLICIT_KEY, json.dumps(db_time(now))),
    )


@router.post("/reset-preferences", status_code=204)
async def reset_preferences(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> None:
    """Ignore the reading time and AI actions recorded so far; 👍/👎 stay."""
    db = request.app.state.db.writer
    with transaction(db):
        set_implicit_since(db, session.user_id, datetime.now(UTC))
    request.app.state.retrain.soon(session.user_id)


class RankingSignals(BaseModel):
    """How many articles have each kind of signal."""

    feedback: int
    reading: int
    ai_actions: int


@router.get("/ranking-signals")
async def count_signals(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> RankingSignals:
    """What Erase ranking signals would clear, for its confirmation."""
    db = request.app.state.db.reader
    with snapshot(db):
        feedback, reading, ai_actions = db.execute(
            "SELECT count(feedback), count(nullif(read_seconds, 0)),"
            " count(ai_action_at) FROM item_state WHERE user_id = ?",
            (session.user_id,),
        ).fetchone()
    return RankingSignals(feedback=feedback, reading=reading, ai_actions=ai_actions)


@router.delete("/ranking-signals", status_code=204)
async def erase_signals(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> None:
    """Clear every 👍/👎, reading time and AI-action mark of the user. Read and
    starred state stay."""
    db = request.app.state.db.writer
    with transaction(db):
        db.execute(
            "UPDATE item_state SET feedback = NULL, feedback_at = NULL,"
            " read_seconds = NULL, read_seconds_at = NULL, ai_action_at = NULL"
            " WHERE user_id = ?",
            (session.user_id,),
        )
    request.app.state.retrain.soon(session.user_id)
