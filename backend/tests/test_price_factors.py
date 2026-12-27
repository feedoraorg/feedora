# SPDX-License-Identifier: AGPL-3.0-only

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


def _provider(db):
    with transaction(db):
        [provider] = db.execute(
            "INSERT INTO providers (name, base_url)"
            " VALUES ('A', 'https://ai.example/v1') RETURNING id"
        ).fetchone()
    return provider


def test_a_price_factor_is_the_ratio_of_running_totals(run):
    async def body(db, headers):
        model = setting(_provider(db))
        first = factor(db, model)
        # A cost from the stored prices, not the provider's: nothing.
        learn_factor(db, model, billed(9.0, reported=False))
        unreported = factor(db, model)
        # Listed at 1 + 2 = 3 dollars, billed 5.7.
        learn_factor(db, model, billed(5.7))
        learned = factor(db, model)
        # Then a batch billed at the listed price: the totals settle between,
        # 8.7 over 6, instead of the last batch's 1.
        learn_factor(db, model, billed(3.0))
        settled = factor(db, model)
        # A cost of 0, billed elsewhere: nothing added.
        learn_factor(db, model, billed(0.0))
        free = factor(db, model)
        # Without both prices there is nothing to compare with.
        learn_factor(db, setting(model.provider_id, price_out=None), billed(5.7))
        unpriced = factor(db, model)
        # A provider deleted meanwhile: nothing to store.
        learn_factor(db, setting(model.provider_id + 1), billed(5.7))
        [rows] = db.execute("SELECT count(*) FROM price_factors").fetchone()
        return first, unreported, learned, settled, free, unpriced, rows

    first, unreported, learned, settled, free, unpriced, rows = run(body)
    assert first == unreported == 1.0
    assert learned == pytest.approx(1.9)
    assert settled == free == unpriced == pytest.approx(8.7 / 6)
    assert rows == 1


def test_a_price_factor_is_kept_within_its_bounds(run):
    async def body(db, headers):
        dear, cheap = setting(_provider(db)), setting(_provider(db))
        learn_factor(db, dear, billed(300.0))
        learn_factor(db, cheap, billed(0.1))
        return factor(db, dear), factor(db, cheap)

    assert run(body) == (5.0, 0.5)


def test_one_absurd_bill_does_not_hold_the_factor_at_its_top(run):
    async def body(db, headers):
        model = setting(_provider(db))
        # Listed at 3 dollars, billed 100 times that: it adds 5 times, 15.
        learn_factor(db, model, billed(300.0))
        learn_factor(db, model, billed(3.0))
        learn_factor(db, model, billed(3.0))
        return factor(db, model)

    assert run(body) == pytest.approx(21 / 9)


def test_calls_count_as_reported_only_when_every_one_is():
    assert summed([billed(1.0), billed(2.0)]).cost_reported
    assert not summed([billed(1.0), billed(2.0, reported=False)]).cost_reported
