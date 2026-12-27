# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from articles import add_item, add_source

from feedora.ai.calls import call
from feedora.ai.client import Client, ProviderError, Target, Usage
from feedora.ai.tasks.articles import SUMMARY
from feedora.core.db import transaction

FIXTURES = Path(__file__).parent / "fixtures" / "ai"
MESSAGES = [{"role": "user", "content": "x" * 300}]


def recorded(path: str) -> bytes:
    return (FIXTURES / path).read_bytes()


def sse(name):
    return lambda request: httpx2.Response(
        200,
        content=recorded(f"streams/{name}.txt"),
        headers={"Content-Type": "text/event-stream"},
    )


def provider(db) -> int:
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
    return provider_id


def rows(db):
    return db.execute(
        "SELECT task, provider_id, model, item_id, tokens_in, tokens_out, cost"
        " FROM llm_usage ORDER BY id"
    ).fetchall()


async def run_call(db, handler, target, *, item_id=None, stop_after=None):
    client = Client(transport=httpx2.MockTransport(handler))
    usage, deltas = Usage(), []
    try:
        async with aclosing(
            call(client, db, SUMMARY, target, MESSAGES, item_id=item_id, usage=usage)
        ) as stream:
            async for delta in stream:
                deltas.append(delta)
                if stop_after is not None and len(deltas) >= stop_after:
                    break
    finally:
        await client.aclose()
    return deltas, usage


def test_a_finished_call_writes_one_row(run):
    async def body(db, headers):
        source = add_source(db)
        item = add_item(db, source, 1)
        target = Target(provider(db), "https://ai.example/v1", None, "gpt-4.1-mini")
        priced = replace(target, price_in=0.4, price_out=1.6)
        await run_call(db, sse("openai"), target, item_id=item)
        await run_call(db, sse("openrouter"), target)
        await run_call(db, sse("openai"), priced)
        return target.provider_id, item, rows(db)

    provider_id, item, written = run(body)
    assert written[0] == ("summary", provider_id, "gpt-4.1-mini", item, 812, 5, None)
    # The provider's own cost, then tokens times the setting's prices.
    assert written[1][-1] == pytest.approx(0.0003328)
    assert written[2][-1] == pytest.approx((812 * 0.4 + 5 * 1.6) / 1_000_000)
    assert len(written) == 3


def test_a_call_counts_when_its_article_or_provider_is_deleted_meanwhile(run):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        target = Target(provider(db), "https://ai.example/v1", None, "m")

        def handler(request):
            with transaction(db):
                db.execute("DELETE FROM items")
                db.execute("DELETE FROM providers")
            return sse("openai")(request)

        await run_call(db, handler, target, item_id=item)
        return rows(db)

    assert run(body) == [("summary", None, "gpt-4.1-mini", None, 812, 5, None)]


def test_a_stopped_call_records_what_it_used(run):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        deltas, _ = await run_call(db, sse("openai"), target, stop_after=1)
        return deltas, rows(db)

    deltas, [row] = run(body)
    assert deltas == ["Le mod"]
    # Estimated at 4 bytes a token: the usage chunk never came.
    assert row[4:] == (75, 2, None)


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(401, json={"error": "bad key"}),
        httpx2.Response(500),
        httpx2.Response(402, content=recorded("errors/openrouter-credits.json")),
    ],
)
def test_a_failed_call_writes_none(run, answer):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        with pytest.raises(ProviderError):
            await run_call(db, lambda request: answer, target)
        return rows(db)

    assert run(body) == []


@pytest.mark.parametrize(
    ("status", "fixture"),
    [
        (402, "openrouter-credits.json"),
        (429, "openai-insufficient-quota.json"),
    ],
)
def test_spending_limits_are_permanent_and_never_pause(run, status, fixture):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(
            status,
            content=recorded(f"errors/{fixture}"),
            headers={"Content-Type": "application/json", "Retry-After": "60"},
        )

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        client = Client(transport=httpx2.MockTransport(handler))
        errors = []
        for _ in range(2):
            with pytest.raises(ProviderError) as error:
                async with aclosing(
                    call(client, db, SUMMARY, target, MESSAGES, usage=Usage())
                ) as stream:
                    async for _ in stream:
                        pass
            errors.append(error.value)
        paused = client.limits.paused_for(target.provider_id)
        await client.aclose()
        return errors, paused

    errors, paused = run(body)
    assert [(e.code, e.retry_after) for e in errors] == [
        ("ai_spending_limit", None)
    ] * 2
    assert "spending limit" in errors[0].detail
    # Not a rate limit: both calls reached the provider, which isn't paused.
    assert len(calls) == 2
    assert paused is None
    # OpenRouter says why: the output it would set aside.
    if status == 402:
        assert errors[0].said.startswith("This request requires more credits")


def test_a_refusal_for_credit_passes_on_only_the_message_on_one_line(run):
    long = "Needs\n" + "credit " * 100
    answer = {"error": {"message": long, "code": 402}, "request": {"prompt": "x"}}

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(402, json=answer)
            )
        )
        with pytest.raises(ProviderError) as error:
            async with aclosing(
                call(client, db, SUMMARY, target, MESSAGES, usage=Usage())
            ) as stream:
                async for _ in stream:
                    pass
        await client.aclose()
        return error.value.said

    said = run(body)
    assert said.startswith("Needs credit credit") and len(said) == 300


def test_an_ordinary_429_still_pauses(run):
    def handler(request):
        return httpx2.Response(
            429,
            content=recorded("errors/openai-rate-limit.json"),
            headers={"Content-Type": "application/json", "Retry-After": "20"},
        )

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        with pytest.raises(ProviderError) as error:
            await run_call(db, handler, target)
        return error.value

    assert run(body).code == "ai_rate_limited"


def test_a_spending_limit_on_test_connection(tmp_path):
    async def models():
        client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(
                    402, content=recorded("errors/openrouter-credits.json")
                )
            )
        )
        try:
            await client.models("https://ai.example/v1", "sk-1")
        finally:
            await client.aclose()

    with pytest.raises(ProviderError) as error:
        asyncio.run(models())
    assert error.value.code == "ai_spending_limit"


def test_usage_rows_outlive_their_provider_and_article(run):
    async def body(db, headers):
        source = add_source(db)
        item = add_item(db, source, 1)
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        await run_call(db, sse("openai"), target, item_id=item)
        with transaction(db):
            db.execute("DELETE FROM providers")
            db.execute("DELETE FROM items")
        return rows(db)

    [row] = run(body)
    assert (row[1], row[3]) == (None, None)


def test_a_call_failing_mid_stream_records_what_it_used(run):
    # The provider took the call and wrote: it bills it.
    body_bytes = (
        b'data: {"choices":[{"delta":{"content":"Le"}}]}\n\n'
        b'data: {"error":{"message":"upstream failed"}}\n\n'
    )

    def handler(request):
        return httpx2.Response(
            200, content=body_bytes, headers={"Content-Type": "text/event-stream"}
        )

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        with pytest.raises(ProviderError):
            await run_call(db, handler, target)
        return rows(db)

    [row] = run(body)
    assert row[4:] == (75, 1, None)


def test_cancelled_calls_write_a_row_only_once_accepted(run):
    async def endless():
        yield b'data: {"choices":[{"delta":{"content":"Le "}}]}\n\n'
        while True:
            await asyncio.sleep(0.01)
            yield b": still here\n\n"

    def handler(request):
        return httpx2.Response(
            200, content=endless(), headers={"Content-Type": "text/event-stream"}
        )

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        client = Client(transport=httpx2.MockTransport(handler))

        async def consume():
            async with aclosing(
                call(client, db, SUMMARY, target, MESSAGES, usage=Usage())
            ) as stream:
                async for _ in stream:
                    pass

        # Two calls take both slots; the third waits for one.
        tasks = [asyncio.create_task(consume()) for _ in range(3)]
        await asyncio.sleep(0.05)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.aclose()
        return rows(db)

    assert len(run(body)) == 2


def test_a_used_usage_is_refused(run):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        _, usage = await run_call(db, sse("openai"), target)
        client = Client(transport=httpx2.MockTransport(sse("openai")))
        with pytest.raises(ValueError):
            async with aclosing(
                call(client, db, SUMMARY, target, MESSAGES, usage=usage)
            ) as stream:
                async for _ in stream:
                    pass
        await client.aclose()
        return rows(db)

    assert len(run(body)) == 1


def test_a_failed_record_doesnt_break_the_answer(run, caplog):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        with transaction(db):
            db.execute("DROP TABLE llm_usage")
        deltas, _ = await run_call(db, sse("openai"), target)
        return deltas

    assert "".join(run(body)) == "Le modèle répond."
    assert "AI usage not recorded" in caplog.text


def test_a_429_whose_body_fails_still_pauses(run):
    async def broken():
        yield b'{"error":'
        raise httpx2.ReadError("reset")

    def handler(request):
        return httpx2.Response(429, content=broken(), headers={"Retry-After": "9"})

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        client = Client(transport=httpx2.MockTransport(handler))
        with pytest.raises(ProviderError) as error:
            async with aclosing(
                call(client, db, SUMMARY, target, MESSAGES, usage=Usage())
            ) as stream:
                async for _ in stream:
                    pass
        paused = client.limits.paused_for(target.provider_id)
        await client.aclose()
        return error.value.code, paused

    assert run(body) == ("ai_rate_limited", 9)


def test_a_402_whose_body_fails_is_still_a_spending_limit(run):
    async def broken():
        yield b'{"error":'
        raise httpx2.ReadError("reset")

    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(402, content=broken())
            )
        )
        with pytest.raises(ProviderError) as error:
            async with aclosing(
                call(client, db, SUMMARY, target, MESSAGES, usage=Usage())
            ) as stream:
                async for _ in stream:
                    pass
        await client.aclose()
        return error.value.code, error.value.said

    assert run(body) == ("ai_spending_limit", None)


def streaming(*chunks):
    """Answers those chunks, then the end of the stream."""
    content = b"".join(b"data: %s\n\n" % chunk for chunk in (*chunks, b"[DONE]"))
    return lambda request: httpx2.Response(
        200, content=content, headers={"Content-Type": "text/event-stream"}
    )


def test_a_character_cut_between_two_chunks_is_whole(run):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        deltas, usage = await run_call(
            db,
            streaming(
                b'{"choices":[{"delta":{"content":"Hi \\ud83d"}}]}',
                b'{"choices":[{"delta":{"content":"\\ude00 all \\ud83d. \\udc00"}}]}',
                b'{"model":"m\\ud83d","choices":[{"delta":{"content":"\\ud83d"}}]}',
            ),
            target,
        )
        return deltas, usage.model, rows(db)

    deltas, model, written = run(body)
    # The half that never gets its other one is left out at the end, and shown
    # as a character that can't be read elsewhere.
    assert "".join(deltas) == "Hi 😀 all \ufffd. \ufffd"
    assert model == "m\ufffd" and len(written) == 1


@pytest.mark.parametrize(
    "usage",
    [
        b'{"prompt_tokens":1' + b"0" * 30 + b',"completion_tokens":1}',
        b'{"prompt_tokens":75,"completion_tokens":1,"cost":1e999}',
        b'{"prompt_tokens":75,"completion_tokens":1,"cost":1' + b"0" * 400 + b"}",
    ],
)
def test_a_usage_no_call_can_have_is_estimated(run, usage):
    async def body(db, headers):
        target = Target(provider(db), "https://ai.example/v1", None, "m")
        await run_call(
            db,
            streaming(
                b'{"choices":[{"delta":{"content":"Le"}}]}',
                b'{"choices":[],"usage":%s}' % usage,
            ),
            target,
        )
        return rows(db)

    [row] = run(body)
    assert row[4:] == (75, 1, None)
