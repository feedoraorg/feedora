from feedora.ai.client import Usage
from feedora.ai.models import ModelSetting
from feedora.ai.output_ratios import FIRST_RATIO, expected, learn, ratio
from feedora.core.db import transaction


def setting(provider_id, price_out=None):
    return ModelSetting(
        provider_id=provider_id,
        model="m",
        max_input_tokens=32_000,
        price_in=None,
        price_out=price_out,
        extra_instructions="",
        extra_json=None,
        voice=None,
        routing="balanced",
    )


def reported(tokens_out):
    usage = Usage()
    usage.tokens_out, usage.reported = tokens_out, True
    return usage


def test_a_ratio_is_learned_per_model_and_task_within_bounds(run):
    async def body(db, headers):
        with transaction(db):
            [provider] = db.execute(
                "INSERT INTO providers (name, base_url)"
                " VALUES ('A', 'https://ai.example/v1') RETURNING id"
            ).fetchone()
        model = setting(provider, price_out=10.0)
        first = expected(db, model, "digest", 100)
        learn(db, model, "digest", 100, Usage())  # not reported: nothing
        unreported = ratio(db, model, "digest")
        learn(db, model, "digest", 100, reported(250))
        learned = expected(db, model, "digest", 100)
        other_task = ratio(db, model, "audio_script")
        learn(db, model, "digest", 100, reported(5_000))
        high = ratio(db, model, "digest")
        learn(db, model, "digest", 100, reported(20))
        low = ratio(db, model, "digest")
        unpriced = expected(db, setting(provider), "digest", 100)
        # A provider deleted while the answer was written: nothing to store.
        learn(db, setting(provider + 1), "digest", 100, reported(250))
        return first, unreported, learned, other_task, high, low, unpriced

    first, unreported, learned, other_task, high, low, unpriced = run(body)
    assert (first.tokens, first.cost) == (400, 400 * 10.0 / 1e6)
    assert unreported == FIRST_RATIO
    assert learned.tokens == 250 and other_task == FIRST_RATIO
    assert (high, low) == (10.0, 1.0)
    assert unpriced.cost is None
