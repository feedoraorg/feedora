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
    # Each answer adds at most 10 and at least 1 times its words: 5,000
    # counts as 1,000 and 20 as 100.
    assert (high, low) == ((250 + 1_000) / 200, (250 + 1_000 + 100) / 300)
    assert unpriced.cost is None


def test_the_ratio_is_that_of_running_totals_so_a_small_answer_weighs_little(run):
    async def body(db, headers):
        with transaction(db):
            [provider] = db.execute(
                "INSERT INTO providers (name, base_url)"
                " VALUES ('A', 'https://ai.example/v1') RETURNING id"
            ).fetchone()
        model = setting(provider)
        # A large digest at 2 tokens a word, then a small one whose fixed
        # thinking makes 10 a word.
        learn(db, model, "digest", 3_000, reported(6_000))
        learn(db, model, "digest", 600, reported(6_081))
        after_small = ratio(db, model, "digest")
        # An absurd answer adds at most 10 times its words.
        learn(db, model, "digest", 400, reported(1_000_000))
        return after_small, ratio(db, model, "digest")

    after_small, after_absurd = run(body)
    assert after_small == (6_000 + 6_000) / 3_600
    assert after_absurd == (6_000 + 6_000 + 4_000) / 4_000
