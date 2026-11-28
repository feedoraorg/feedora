import pytest

from feedora.ai.client import Usage, summed
from feedora.ai.models import ModelSetting
from feedora.ai.price_factors import factor, learn_factor
from feedora.core.db import transaction


def setting(provider_id, price_in=1.0, price_out=2.0):
    return ModelSetting(
        provider_id=provider_id,
        model="m",
        max_input_tokens=32_000,
        price_in=price_in,
        price_out=price_out,
        extra_instructions="",
        extra_json=None,
        voice=None,
        routing="balanced",
    )


def billed(cost, reported=True):
    usage = Usage(tokens_in=1_000_000, tokens_out=1_000_000, reported=True)
    usage.cost, usage.cost_reported = cost, reported
    return usage


def test_a_price_factor_is_learned_per_model_from_reported_costs(run):
    async def body(db, headers):
        with transaction(db):
            [provider] = db.execute(
                "INSERT INTO providers (name, base_url)"
                " VALUES ('A', 'https://ai.example/v1') RETURNING id"
            ).fetchone()
        model = setting(provider)
        first = factor(db, model)
        # A cost from the stored prices, not the provider's: nothing.
        learn_factor(db, model, billed(9.0, reported=False))
        unreported = factor(db, model)
        # Listed at 1 + 2 = 3 dollars, billed 5.7.
        learn_factor(db, model, billed(5.7))
        learned = factor(db, model)
        learn_factor(db, model, billed(300.0))
        high = factor(db, model)
        learn_factor(db, model, billed(0.1))
        low = factor(db, model)
        # A cost of 0, billed elsewhere: nothing learned.
        learn_factor(db, model, billed(0.0))
        free = factor(db, model)
        # Without both prices there is nothing to compare with.
        learn_factor(db, setting(provider, price_out=None), billed(5.7))
        unpriced = factor(db, model)
        # A provider deleted meanwhile: nothing to store.
        learn_factor(db, setting(provider + 1), billed(5.7))
        [rows] = db.execute("SELECT count(*) FROM price_factors").fetchone()
        return first, unreported, learned, high, low, free, unpriced, rows

    first, unreported, learned, high, low, free, unpriced, rows = run(body)
    assert first == unreported == 1.0
    assert learned == pytest.approx(1.9)
    assert (high, low, free, unpriced, rows) == (5.0, 0.5, 0.5, 0.5, 1)


def test_calls_count_as_reported_only_when_every_one_is():
    assert summed([billed(1.0), billed(2.0)]).cost_reported
    assert not summed([billed(1.0), billed(2.0, reported=False)]).cost_reported
