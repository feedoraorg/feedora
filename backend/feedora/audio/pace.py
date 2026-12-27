# SPDX-License-Identifier: AGPL-3.0-only

"""A voice's speaking pace, learned from the audio digests it reads
(architecture §12, Pace), so an audio digest's estimated length fits that
voice."""

import sqlite3
from datetime import UTC, datetime

from feedora.ai.client import Target
from feedora.core.db import db_time

FIRST_PACE = 120
"""Words a minute until a voice's own pace is learned."""

PACES = (80.0, 200.0)
"""The bounds of a learned pace: an odd file never makes an estimate far too
short or too long."""


def pace(db: sqlite3.Connection, target: Target, voice: str) -> float:
    row = db.execute(
        "SELECT words_per_minute FROM speech_paces"
        " WHERE base_url = ? AND model = ? AND voice = ?",
        (target.base_url, target.model, voice),
    ).fetchone()
    return FIRST_PACE if row is None else row[0]


def learn_pace(
    db: sqlite3.Connection,
    target: Target,
    voice: str,
    words: int,
    seconds: float | None,
) -> None:
    """Stores the pace of a script read in `seconds`; nothing without a
    length."""
    if not seconds or seconds <= 0 or words <= 0:
        return
    low, high = PACES
    value = min(max(words / seconds * 60, low), high)
    db.execute(
        "INSERT INTO speech_paces (base_url, model, voice, words_per_minute,"
        " updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (base_url, model, voice)"
        " DO UPDATE SET words_per_minute = excluded.words_per_minute,"
        " updated_at = excluded.updated_at",
        (target.base_url, target.model, voice, value, db_time(datetime.now(UTC))),
    )
