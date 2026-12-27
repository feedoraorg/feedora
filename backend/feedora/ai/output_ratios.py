# SPDX-License-Identifier: AGPL-3.0-only

"""The output tokens a model takes for each word the app plans for its
answer, learned per provider, model and task from the running totals of its
answers' output tokens and planned words (the `output_ratios` table,
architecture §12, Estimate), so an estimate counts the answer, a reasoning
model's thinking included, and one small answer doesn't swing it."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from feedora.ai.client import Usage
from feedora.ai.models import ModelSetting, reasons
from feedora.core.db import db_time

FIRST_RATIO = 4.0
"""Until the model's first answer is reported: about 1.3 tokens a word, three times over
for a reasoning model's thinking."""

FIRST_RATIO_REASONING = 8.0
"""The same for a model its provider lists as reasoning: at 4, the first
answers of GLM 5.3 Flash, GPT-5 nano and Qwen 3.7 Flash took 2 to 4 times the
tokens planned. OpenRouter lists it too where thinking is off by default
(Haiku 5.5, GPT-5 mini: about twice the cost), so the model's own answers to
another task come first."""

RATIOS = (1.0, 10.0)
"""The bounds of an answer's ratio as it is added to the totals: an odd usage
figure never makes an answer look free, nor many times its size."""


@dataclass(frozen=True)
class Answer:
    """An estimated answer: its tokens and their cost, None when the output
    price is unknown."""

    tokens: int
    cost: float | None


def ratio(db: sqlite3.Connection, setting: ModelSetting, task: str) -> float:
    """The model's ratio for the task; until it has one, its ratio over its
    other tasks' answers together, since a model thinks about as much for one
    task as for another; with no answer yet, the first ratio its provider's
    listing suggests."""
    row = db.execute(
        "SELECT tokens / words FROM output_ratios WHERE provider_id = ? AND model = ?"
        " AND task = ?",
        (setting.provider_id, setting.model, task),
    ).fetchone()
    if row is not None:
        return row[0]
    [other] = db.execute(
        "SELECT sum(tokens) / sum(words) FROM output_ratios"
        " WHERE provider_id = ? AND model = ?",
        (setting.provider_id, setting.model),
    ).fetchone()
    if other is not None:
        return other
    return FIRST_RATIO_REASONING if reasons(db, setting) else FIRST_RATIO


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
    """Adds an answer whose output tokens the provider reported to the
    totals; nothing for a provider deleted meanwhile."""
    if not usage.reported or usage.tokens_out <= 0 or words <= 0:
        return
    if setting.provider_id is None or setting.model is None:
        return
    low, high = RATIOS
    tokens = min(max(usage.tokens_out, words * low), words * high)
    db.execute(
        "INSERT INTO output_ratios (provider_id, model, task, tokens, words,"
        " updated_at) SELECT id, ?, ?, ?, ?, ? FROM providers WHERE id = ?"
        " ON CONFLICT (provider_id, model, task) DO UPDATE"
        " SET tokens = tokens + excluded.tokens, words = words + excluded.words,"
        " updated_at = excluded.updated_at",
        (
            setting.model,
            task,
            tokens,
            words,
            db_time(datetime.now(UTC)),
            setting.provider_id,
        ),
    )
