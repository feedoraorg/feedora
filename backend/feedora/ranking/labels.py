# SPDX-License-Identifier: AGPL-3.0-only

"""Ranking labels (architecture §10.4): what each article taught about the
user's taste, as a label (1 liked, 0 not) with a weight, from one query over
their signals.

- 👍 is 1 and 👎 is 0, weight 1.0.
- A user-initiated AI action is 1, weight 0.6.
- Read (≥ 30% of the expected time and ≥ 20 s) is 1, weight 0.5.

The last two count with reading activity on: AI actions after `implicit_since`,
reading time as `learned_seconds`, which a reset clears. A quick look gives no
label: stepping through articles is triage, not a dislike, and 👎 says no.
Explicit beats AI action, which beats reading time; an AI action that doesn't
count leaves the reading time next in line. Each weight halves every year of
the signal's age.
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from feedora.core.settings import read_settings
from feedora.items.reader import expected_seconds
from feedora.items.storage import decompress
from feedora.ranking.resets import implicit_since

HALF_LIFE_DAYS = 365

# The first signal that counts, by precedence, then the read verdict. The
# expected time is computed once, only for articles whose reading time decides.
_LABELS = """
WITH signals AS MATERIALIZED (
    SELECT item_id,
        feedback,
        feedback_at,
        CASE WHEN :activity AND (:implicit IS NULL OR ai_action_at > :implicit)
            THEN ai_action_at END AS ai_action_at,
        CASE WHEN :activity THEN learned_seconds END AS learned_seconds,
        read_seconds_at
    FROM item_state
    WHERE user_id = :user {among}
        AND (feedback IS NOT NULL OR ai_action_at IS NOT NULL OR learned_seconds > 0)
),
reading AS MATERIALIZED (
    SELECT s.item_id, s.learned_seconds, s.read_seconds_at,
        expected_seconds_z(
            (SELECT content_md_z FROM item_texts WHERE item_id = i.id)) AS expected
    FROM signals s JOIN items i ON i.id = s.item_id
    WHERE s.feedback IS NULL AND s.ai_action_at IS NULL
        AND s.learned_seconds >= 20
        -- Without its text, its expected time is unknown.
        AND i.text_removed_at IS NULL
)
SELECT item_id, feedback = 1, 1.0, feedback_at FROM signals
WHERE feedback IS NOT NULL
UNION ALL
SELECT item_id, 1, 0.6, ai_action_at FROM signals
WHERE feedback IS NULL AND ai_action_at IS NOT NULL
UNION ALL
SELECT item_id, 1, 0.5, read_seconds_at FROM reading
WHERE learned_seconds >= 0.3 * expected
"""

_AMONG = "AND item_id IN (SELECT value FROM json_each(:among))"


@dataclass(frozen=True)
class Label:
    item_id: int
    liked: bool
    weight: float


def ranking_labels(
    db: sqlite3.Connection,
    user_id: int,
    now: datetime,
    among: Sequence[int] | None = None,
) -> list[Label]:
    """The user's labels, one per article that taught something, by article;
    only those of the articles `among`, when given: the expected time of each
    read article comes from its whole text."""
    with_expected_seconds(db)
    implicit = implicit_since(db, user_id)
    rows = db.execute(
        _LABELS.format(among="" if among is None else _AMONG) + " ORDER BY item_id",
        {
            "user": user_id,
            "among": json.dumps(among),
            "implicit": implicit,
            "activity": read_settings(db, user_id).use_reading_activity,
        },
    )
    return [
        Label(item_id, bool(liked), weight * _decay(at, now))
        for item_id, liked, weight, at in rows
    ]


def with_expected_seconds(db: sqlite3.Connection) -> sqlite3.Connection:
    """The connection, with `expected_seconds_z(content_md_z)` in its SQL."""
    db.create_function("expected_seconds_z", 1, _expected_seconds_z, deterministic=True)
    return db


def _expected_seconds_z(text_z: bytes | None) -> int:
    """The reader's expected time (`expected_seconds`) of a stored text, 0
    without one."""
    return expected_seconds(decompress(text_z)) if text_z is not None else 0


def _decay(at: str | None, now: datetime) -> float:
    """Halves every year of the signal's age; a signal without a time is new."""
    if at is None:
        return 1.0
    age = now - datetime.fromisoformat(at)
    return 0.5 ** (max(age.total_seconds(), 0) / 86400 / HALF_LIFE_DAYS)
