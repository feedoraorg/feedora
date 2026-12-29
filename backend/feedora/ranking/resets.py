# SPDX-License-Identifier: AGPL-3.0-only

"""Resets of the ranking signals (architecture §10.4), in Settings > Data.

"Reset learned preferences" moves `implicit_since`, a per-user row of
`settings` absent until the first reset, and clears `learned_seconds`: AI
actions and reading time recorded before it no longer count, and no signal is
deleted. "Erase ranking signals" clears every 👍/👎, reading time and AI-action
mark of the user, and what was learned from them, with no undo.
"""

import json
import sqlite3
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, snapshot, transaction
from feedora.core.stored import store, stored_json

router = APIRouter(prefix="/settings")

IMPLICIT_KEY = "implicit_since"


def implicit_since(db: sqlite3.Connection, user_id: int) -> str | None:
    """The time of the user's last reset, None before one."""
    since = stored_json(db, IMPLICIT_KEY, user_id)
    return json.loads(since) if since else None


def set_implicit_since(db: sqlite3.Connection, user_id: int, now: datetime) -> None:
    """Earlier reading time and AI actions no longer count, in the caller's
    transaction."""
    store(db, IMPLICIT_KEY, db_time(now), user_id)
    db.execute(
        "UPDATE item_state SET learned_seconds = NULL"
        " WHERE user_id = ? AND learned_seconds IS NOT NULL",
        (user_id,),
    )


@router.post("/reset-preferences", status_code=204)
async def reset_preferences(request: Request, session: SignedIn) -> None:
    """Ignore the reading time and AI actions recorded so far; 👍/👎 stay."""
    db = request.app.state.db.writer
    with transaction(db):
        set_implicit_since(db, session.user_id, datetime.now(UTC))
    request.app.state.retrain.now(session.user_id)


class RankingSignals(BaseModel):
    """How many articles have each kind of signal."""

    feedback: int
    reading: int
    ai_actions: int


@router.get("/ranking-signals")
async def count_signals(request: Request, session: SignedIn) -> RankingSignals:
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
async def erase_signals(request: Request, session: SignedIn) -> None:
    """Clear every 👍/👎, reading time and AI-action mark of the user, with the
    model and scores learned from them. Read and starred state stay."""
    db = request.app.state.db.writer
    with transaction(db):
        db.execute(
            "UPDATE item_state SET feedback = NULL, feedback_at = NULL,"
            " read_seconds = NULL, read_seconds_at = NULL, ai_action_at = NULL,"
            " learned_seconds = NULL WHERE user_id = ?",
            (session.user_id,),
        )
        for table in ("ranking_models", "item_scores"):
            db.execute(f"DELETE FROM {table} WHERE user_id = ?", (session.user_id,))
    request.app.state.retrain.now(session.user_id)
