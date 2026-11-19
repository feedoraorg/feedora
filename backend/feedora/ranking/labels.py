"""Ranking labels (architecture §10.4): what each article taught about the
user's taste, as a label (1 liked, 0 not) with a weight, from one query over
their signals.

- 👍 is 1 and 👎 is 0, weight 1.0.
- A user-initiated AI action is 1, weight 0.6.
- Read (≥ 30% of the expected time and ≥ 20 s) is 1, weight 0.5.
- A bounce (< 10 s and < 30%) is 0, weight 0.3.

The last three count with reading activity on, after `implicit_since`;
reading time only for an article first opened after it.
Explicit beats AI action, which beats reading time; an AI action that doesn't
count leaves the reading time next in line. Each weight halves every year of
the signal's age.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from feedora.core.settings import read_settings
from feedora.items.reader import expected_seconds
from feedora.items.storage import decompress
from feedora.ranking.resets import implicit_since

HALF_LIFE_DAYS = 365

# The first signal that counts, by precedence, then the reading verdicts. The
# expected time is computed once, only for articles whose reading time decides.
_LABELS = """
WITH signals AS MATERIALIZED (
    SELECT item_id,
        feedback,
        feedback_at,
        CASE WHEN :activity AND (:implicit IS NULL OR ai_action_at > :implicit)
            THEN ai_action_at END AS ai_action_at,
        -- Seconds add up over visits: an article opened before the reset
        -- would bring its earlier ones.
        CASE WHEN :activity AND read_seconds > 0 AND (:implicit IS NULL
            OR coalesce(read_at, read_seconds_at) > :implicit)
            THEN read_seconds END AS read_seconds,
        read_seconds_at
    FROM item_state
    WHERE user_id = :user
        AND (feedback IS NOT NULL OR ai_action_at IS NOT NULL OR read_seconds > 0)
),
reading AS MATERIALIZED (
    SELECT s.item_id, s.read_seconds, s.read_seconds_at,
        expected_seconds_z(
            (SELECT content_md_z FROM item_texts WHERE item_id = i.id)) AS expected
    FROM signals s JOIN items i ON i.id = s.item_id
    WHERE s.feedback IS NULL AND s.ai_action_at IS NULL
        AND s.read_seconds IS NOT NULL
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
WHERE read_seconds >= 20 AND read_seconds >= 0.3 * expected
UNION ALL
SELECT item_id, 0, 0.3, read_seconds_at FROM reading
WHERE read_seconds < 10 AND read_seconds < 0.3 * expected
"""


@dataclass(frozen=True)
class Label:
    item_id: int
    liked: bool
    weight: float


def ranking_labels(db: sqlite3.Connection, user_id: int, now: datetime) -> list[Label]:
    """The user's labels, one per article that taught something, by article."""
    with_expected_seconds(db)
    implicit = implicit_since(db, user_id)
    rows = db.execute(
        _LABELS + " ORDER BY item_id",
        {
            "user": user_id,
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
