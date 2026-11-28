"""How much more (or less) a model's calls cost than its stored prices say,
learned per provider and model from the last digest or audio script whose
provider reported its cost (the `price_factors` table, architecture §12,
Estimate): a router can send a call to a provider dearer than the one price
it lists."""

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
        "SELECT factor FROM price_factors WHERE provider_id = ? AND model = ?",
        (setting.provider_id, setting.model),
    ).fetchone()
    return 1.0 if row is None else row[0]


def learn_factor(db: sqlite3.Connection, setting: ModelSetting, usage: Usage) -> None:
    """Stores the factor of calls whose provider reported their cost, when
    both prices are set; nothing for a provider deleted meanwhile, nor for a
    cost of 0, which a provider reports for calls billed elsewhere (a key of
    the user's own on OpenRouter)."""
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
    low, high = FACTORS
    value = min(max(usage.cost / listed, low), high)
    db.execute(
        "INSERT INTO price_factors (provider_id, model, factor, updated_at)"
        " SELECT id, ?, ?, ? FROM providers WHERE id = ?"
        " ON CONFLICT (provider_id, model) DO UPDATE"
        " SET factor = excluded.factor, updated_at = excluded.updated_at",
        (setting.model, value, db_time(datetime.now(UTC)), setting.provider_id),
    )
