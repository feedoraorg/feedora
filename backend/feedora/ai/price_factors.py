# SPDX-License-Identifier: AGPL-3.0-only

"""How much more (or less) a model's calls cost than its stored prices say,
learned per provider and model from the digests and audio scripts whose
provider reported their cost: the ratio of the running totals of what was
billed and of the same tokens at the stored prices (the `price_factors`
table, architecture §12, Estimate). A router can send a call to a provider
dearer than the one price it lists."""

import sqlite3
from datetime import UTC, datetime

from feedora.ai.client import Usage
from feedora.ai.models import ModelSetting
from feedora.core.db import db_time

FACTORS = (0.5, 5.0)
"""The bounds of a learned factor: an odd cost figure never makes an estimate
look free, nor many times too dear."""


def factor(db: sqlite3.Connection, setting: ModelSetting) -> float:
    """1 until a cost is learned."""
    row = db.execute(
        "SELECT reported_cost / listed_cost FROM price_factors"
        " WHERE provider_id = ? AND model = ?",
        (setting.provider_id, setting.model),
    ).fetchone()
    if row is None:
        return 1.0
    low, high = FACTORS
    return min(max(row[0], low), high)


def learn_factor(db: sqlite3.Connection, setting: ModelSetting, usage: Usage) -> None:
    """Adds calls whose provider reported their cost to the totals, when both
    prices are set; nothing for a provider deleted meanwhile, nor for a cost
    of 0, which a provider reports for calls billed elsewhere (a key of the
    user's own on OpenRouter)."""
    if not usage.cost_reported or not usage.cost:
        return
    if setting.provider_id is None or setting.model is None:
        return
    if setting.price_in is None or setting.price_out is None:
        return
    listed = (
        usage.tokens_in * setting.price_in + usage.tokens_out * setting.price_out
    ) / 1e6
    if listed <= 0:
        return
    # One absurd bill adds at most the top of the bound, so it can't hold the
    # factor at 5 for every later batch.
    reported = min(usage.cost, listed * FACTORS[1])
    db.execute(
        "INSERT INTO price_factors (provider_id, model, reported_cost, listed_cost,"
        " updated_at) SELECT id, ?, ?, ?, ? FROM providers WHERE id = ?"
        " ON CONFLICT (provider_id, model) DO UPDATE"
        " SET reported_cost = reported_cost + excluded.reported_cost,"
        " listed_cost = listed_cost + excluded.listed_cost,"
        " updated_at = excluded.updated_at",
        (
            setting.model,
            reported,
            listed,
            db_time(datetime.now(UTC)),
            setting.provider_id,
        ),
    )
