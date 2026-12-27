# SPDX-License-Identifier: AGPL-3.0-only

"""A script model's written share: the words its scripts say for each word
planned, learned from the running totals of its scripts written as planned
(the `script_lengths` table, architecture §12, Estimate), so an audio
digest's length and speech cost follow what the model writes: asked for at
most its words, it often writes fewer."""

import sqlite3
from datetime import UTC, datetime

from feedora.ai.models import ModelSetting
from feedora.core.db import db_time

FIRST_SHARE = 1.0
"""Until a script is learned from: every word planned."""

SHARES = (0.3, 1.5)
"""The bounds of a script's share as it is added to the totals: an odd
script never makes the next estimate far too short or too long."""


def written_share(db: sqlite3.Connection, setting: ModelSetting) -> float:
    row = db.execute(
        "SELECT written / planned FROM script_lengths"
        " WHERE provider_id = ? AND model = ?",
        (setting.provider_id, setting.model),
    ).fetchone()
    return FIRST_SHARE if row is None else row[0]


def learn_length(
    db: sqlite3.Connection, setting: ModelSetting, planned: int, written: int
) -> None:
    """Adds a script of `written` spoken words for `planned` planned ones to
    the totals; nothing for a provider deleted meanwhile."""
    if planned <= 0 or written <= 0:
        return
    if setting.provider_id is None or setting.model is None:
        return
    low, high = SHARES
    kept = min(max(written, planned * low), planned * high)
    db.execute(
        "INSERT INTO script_lengths (provider_id, model, written, planned,"
        " updated_at) SELECT id, ?, ?, ?, ? FROM providers WHERE id = ?"
        " ON CONFLICT (provider_id, model) DO UPDATE"
        " SET written = written + excluded.written,"
        " planned = planned + excluded.planned, updated_at = excluded.updated_at",
        (
            setting.model,
            kept,
            planned,
            db_time(datetime.now(UTC)),
            setting.provider_id,
        ),
    )
