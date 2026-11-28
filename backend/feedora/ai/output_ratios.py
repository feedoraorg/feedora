"""The output tokens a model takes for each word the app plans for its
answer, learned per provider, model and task from its last answer (the
`output_ratios` table, architecture §12, Estimate), so an estimate counts the
answer, a reasoning model's thinking included."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from feedora.ai.client import Usage
from feedora.ai.models import ModelSetting
from feedora.core.db import db_time

FIRST_RATIO = 4.0
"""Until an answer is reported: about 1.3 tokens a word, three times over
for a reasoning model's thinking."""

RATIOS = (1.0, 10.0)
"""The bounds of a learned ratio: an odd usage figure never makes an answer
look free, nor many times its size."""


@dataclass(frozen=True)
class Answer:
    """An estimated answer: its tokens and their cost, None when the output
    price is unknown."""

    tokens: int
    cost: float | None


def ratio(db: sqlite3.Connection, setting: ModelSetting, task: str) -> float:
    row = db.execute(
        "SELECT ratio FROM output_ratios WHERE provider_id = ? AND model = ?"
        " AND task = ?",
        (setting.provider_id, setting.model, task),
    ).fetchone()
    return FIRST_RATIO if row is None else row[0]


def expected(
    db: sqlite3.Connection, setting: ModelSetting, task: str, words: int
) -> Answer:
    """The answer to `words` planned words, at the setting's output price."""
    tokens = round(words * ratio(db, setting, task))
    price = setting.price_out
    return Answer(tokens, None if price is None else tokens * price / 1e6)


def learn(
    db: sqlite3.Connection, setting: ModelSetting, task: str, words: int, usage: Usage
) -> None:
    """Stores the ratio of an answer whose output tokens the provider
    reported; nothing for a provider deleted meanwhile."""
    if not usage.reported or usage.tokens_out <= 0 or words <= 0:
        return
    if setting.provider_id is None or setting.model is None:
        return
    low, high = RATIOS
    value = min(max(usage.tokens_out / words, low), high)
    db.execute(
        "INSERT INTO output_ratios (provider_id, model, task, ratio, updated_at)"
        " SELECT id, ?, ?, ?, ? FROM providers WHERE id = ?"
        " ON CONFLICT (provider_id, model, task) DO UPDATE"
        " SET ratio = excluded.ratio, updated_at = excluded.updated_at",
        (setting.model, task, value, db_time(datetime.now(UTC)), setting.provider_id),
    )
