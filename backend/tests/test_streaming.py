# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest

from feedora.ai import client as client_module
from feedora.ai.client import (
    Client,
    ProviderError,
    Target,
    Usage,
    paused_for,
    paused_model,
)
from feedora.ai.limits import Priority, ProviderLimits

STREAMS = Path(__file__).parent / "fixtures" / "ai" / "streams"
KEY = "sk-live-0123456789abcdef"
TARGET = Target(provider_id=1, base_url="https://ai.example/v1", key=KEY, model="m")
MESSAGES = [
    {"role": "system", "content": "Summarize."},
    {"role": "user", "content": "x" * 300},
]
SSE = {"Content-Type": "text/event-stream"}


def recorded(name: str) -> bytes:
    return (STREAMS / f"{name}.txt").read_bytes()


async def collect(client, target=TARGET, **options):
    usage = Usage()
    deltas = []
    async with aclosing(
        client.stream_chat(
            target,
            MESSAGES,
            usage=usage,
            **options,
        )
    ) as stream:
        async for delta in stream:
            deltas.append(delta)
    return deltas, usage


def streamed(handler, **options):
    async def run():
        client = Client(transport=httpx2.MockTransport(handler))
        try:
            return await collect(client, **options)
        finally:
            await client.aclose()

    return asyncio.run(run())


def answering(body: bytes, status: int = 200, headers=SSE):
    return lambda request: httpx2.Response(status, content=body, headers=headers)


def refused(handler, **options) -> ProviderError:
    with pytest.raises(ProviderError) as error:
        streamed(handler, **options)
    return error.value


def refused_with_usage(handler, target=TARGET) -> tuple[ProviderError, Usage]:
    """The error, and the usage the call holds once it ended."""
    usage = Usage()

    async def run():
        client = Client(transport=httpx2.MockTransport(handler))
        try:
            with pytest.raises(ProviderError) as error:
                async with aclosing(
                    client.stream_chat(target, MESSAGES, usage=usage)
                ) as stream:
                    async for _ in stream:
                        pass
            return error.value
        finally:
            await client.aclose()

    return asyncio.run(run()), usage


@pytest.mark.parametrize("name", ["openai", "openrouter", "gemini", "ollama"])
def test_each_provider_s_stream_is_read(name):
    deltas, _ = streamed(answering(recorded(name)))
    assert "".join(deltas) == "Le modèle répond."
    assert "" not in deltas


def test_reported_usage_and_cost():
    _, openai = streamed(answering(recorded("openai")))
    assert (openai.tokens_in, openai.tokens_out, openai.reported) == (812, 5, True)
    # No price set, none reported: unknown.
    assert openai.cost is None
    _, openrouter = streamed(answering(recorded("openrouter")))
    assert openrouter.cost == pytest.approx(0.0003328)


def test_cost_from_the_setting_s_prices():
    priced = replace(TARGET, price_in=0.4, price_out=1.6)
    _, usage = streamed(answering(recorded("openai")), target=priced)
    assert usage.cost == pytest.approx((812 * 0.4 + 5 * 1.6) / 1_000_000)


def test_missing_usage_is_estimated_from_the_text():
    _, usage = streamed(answering(recorded("ollama")))
    assert usage.reported is False
    # 4 bytes a token, as English or French run.
    assert usage.tokens_in == 3 + 75
    # "Le modèle répond." is 19 bytes, the reasoning before it 18.
    assert usage.tokens_out == 10


def test_chunks_split_anywhere_across_reads():
    body = recorded("openai")

    async def pieces():
        for i in range(0, len(body), 7):
            yield body[i : i + 7]

    deltas, usage = streamed(
        lambda request: httpx2.Response(200, content=pieces(), headers=SSE)
    )
    assert "".join(deltas) == "Le modèle répond."
    assert usage.tokens_in == 812


def test_the_request_body_and_headers():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=recorded("openai"), headers=SSE)

    extra = replace(TARGET, extra_json={"temperature": 0.9, "top_p": 0.5})
    streamed(handler, target=extra)
    [request] = requests
    assert str(request.url) == "https://ai.example/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "m",
        "messages": MESSAGES,
        "stream": True,
        "stream_options": {"include_usage": True},
        # Only what the setting's extra JSON adds.
        "temperature": 0.9,
        "top_p": 0.5,
    }


def test_no_key_sends_no_authorization():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=recorded("ollama"), headers=SSE)

    streamed(handler, target=replace(TARGET, key=None))
    assert "Authorization" not in requests[0].headers


def test_quirks_are_tolerated():
    body = (
        b"event: message\n"
        b'data:{"choices":[{"delta":{"content":"A"}}]}\n\n'
        b"data: not json\n\n"
        b'data: {"choices":[{"delta":{"content":null}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"B"}}],'
        b'"usage":{"prompt_tokens":true,"completion_tokens":1}}\n\n'
        b'data: {"choices":"none"}\n\n'
        b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
    )
    # No [DONE]: the stream just ends, after its finish reason.
    deltas, usage = streamed(answering(body))
    assert deltas == ["A", "B"]
    assert usage.reported is False


@pytest.mark.parametrize(
    "body",
    [
        # The text of the damaged event is missing: "not", say.
        b'data: {"choices":[{"delta":{"content":"Budget "}}]}\n\n'
        b'data: {"choices":[{"delta":{"con\n\n'
        b'data: {"choices":[{"delta":{"content":"approved."}}]}\n\n'
        b"data: [DONE]\n\n",
        b'data: {"choices":[{"delta":{"content":"Half"}}]}\n\n'
        b'data: {"choices":[{"delta":{},"finish_reason":"error"}]}\n\n'
        b"data: [DONE]\n\n",
    ],
)
def test_a_damaged_or_failed_answer_is_incomplete(body):
    error, usage = refused_with_usage(answering(body))
    assert error.code == "ai_incomplete"
    # The provider took it: it is billed.
    assert usage.accepted


@pytest.mark.parametrize("kind", ["text/event-stream", "application/json"])
@pytest.mark.parametrize(
    ("given", "code"),
    [
        (401, "ai_bad_key"),
        (402, "ai_spending_limit"),
        (429, "ai_rate_limited"),
        ("429", "ai_rate_limited"),
        (503, "ai_unreachable"),
        (418, "ai_bad_response"),
        ("server_error", "ai_bad_response"),
    ],
)
def test_an_error_in_a_200_answer_is_read_as_its_status(kind, given, code):
    body = json.dumps({"error": {"message": "No.", "code": given}}).encode()
    if kind == "text/event-stream":
        body = b"data: " + body + b"\n\n"
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(200, content=body, headers={"Content-Type": kind})

    async def run():
        client = Client(transport=httpx2.MockTransport(handler))
        usage, codes = Usage(), []
        for _ in range(2):
            with pytest.raises(ProviderError) as error:
                async with aclosing(
                    client.stream_chat(TARGET, MESSAGES, usage=usage)
                ) as stream:
                    async for _ in stream:
                        pass
            codes.append(error.value.code)
        await client.aclose()
        return codes, usage

    codes, usage = asyncio.run(run())
    assert codes == [code, code]
    assert not usage.accepted
    # A rate limit pauses the provider: the second call never goes out.
    assert len(calls) == (1 if code == "ai_rate_limited" else 2)


def test_a_cost_or_a_count_sent_alone_is_kept():
    body = (
        b'data: {"choices":[{"delta":{"content":"Yes."},"finish_reason":"stop"}],'
        b'"usage":{"prompt_tokens":901,"cost":0.027}}\n\n'
    )
    _, usage = streamed(answering(body))
    assert (usage.tokens_in, usage.tokens_out) == (901, 1)
    assert (usage.cost, usage.cost_reported, usage.reported) == (0.027, True, False)


def test_reasoning_counts_in_the_estimated_output():
    chunk = {"reasoning": "a" * 400, "reasoning_content": "a" * 400}
    body = (
        b"data: " + json.dumps({"choices": [{"delta": chunk}]}).encode() + b"\n\n"
        b'data: {"choices":[{"delta":{"content":"Yes."},"finish_reason":"stop"}]}\n\n'
    )
    deltas, usage = streamed(answering(body))
    assert deltas == ["Yes."]
    assert usage.tokens_out == 101


def test_a_server_that_doesnt_stream_still_answers():
    body = json.dumps(
        {
            "choices": [{"message": {"role": "assistant", "content": "Whole."}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        }
    ).encode()
    deltas, usage = streamed(
        answering(body, headers={"Content-Type": "application/json"})
    )
    assert deltas == ["Whole."]
    assert (usage.tokens_in, usage.tokens_out) == (10, 2)


def test_an_error_in_the_stream_stops_it_without_its_text():
    body = (
        b'data: {"choices":[{"delta":{"content":"Le"}}]}\n\n'
        b'data: {"error":{"message":"upstream failed for sk-secret","code":502}}\n\n'
    )
    error, usage = refused_with_usage(answering(body))
    assert error.code == "ai_bad_response"
    assert "sk-secret" not in error.detail
    # The answer had started: the call is billed.
    assert usage.accepted and usage.tokens_out == 1


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (
            404,
            b'{"error":{"message":"The model `m` does not exist",'
            b'"code":"model_not_found"}}',
        ),
        (404, b'{"error":{"message":"model \\"m\\" not found, try pulling it first"}}'),
        (400, b'{"error":{"message":"m is not a valid model ID","code":400}}'),
        (
            404,
            b'[{"error":{"code":404,'
            b'"message":"models/m is not found for API version v1main"}}]',
        ),
        (
            404,
            b'{"type":"error","error":{"type":"not_found_error","message":"model: m"}}',
        ),
    ],
)
def test_an_unknown_model_is_named(status, body):
    error = refused(answering(body, status, {"Content-Type": "application/json"}))
    assert error.code == "ai_unknown_model"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (404, "ai_bad_response"),
        (401, "ai_bad_key"),
        (500, "ai_unreachable"),
    ],
)
def test_other_errors_keep_their_class(status, code):
    assert refused(answering(b'{"error":"nope"}', status)).code == code


def test_a_429_pauses_the_provider():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(429, headers={"Retry-After": "30"})

    async def run():
        client = Client(transport=httpx2.MockTransport(handler))
        errors = []
        for _ in range(2):
            try:
                await collect(client)
            except ProviderError as error:
                errors.append(error)
        await client.aclose()
        return errors

    first, second = asyncio.run(run())
    assert (first.code, first.retry_after) == ("ai_rate_limited", 30)
    # Refused without asking the provider again.
    assert second.code == "ai_rate_limited"
    assert 1 <= second.retry_after <= 30
    assert len(calls) == 1


def test_the_pause_backs_off_without_retry_after_until_a_call_succeeds():
    now = [0.0]
    limits = ProviderLimits(clock=lambda: now[0])
    pauses = []
    for _ in range(4):
        pauses.append(limits.rate_limited(1, None))
        now[0] += pauses[-1]
    assert pauses == [5, 10, 20, 40]
    # A 429 for a call already out during the pause doesn't step it further.
    limits.rate_limited(1, None)
    assert limits.rate_limited(1, None) == 80
    assert limits.rate_limited(1, None) == 80
    assert limits.paused_for(2) is None
    now[0] += 81
    assert limits.paused_for(1) is None
    limits.succeeded(1)
    assert limits.rate_limited(1, None) == 5
    now[0] += 5
    assert limits.rate_limited(1, 3) == 3


def test_a_later_answer_never_shortens_a_pause():
    now = [0.0]
    limits = ProviderLimits(clock=lambda: now[0])
    # Two calls were out: their 429s come in either order.
    assert limits.rate_limited(1, 60) == 60
    assert limits.rate_limited(1, 5) == 60
    assert limits.paused_for(1) == 60
    assert limits.rate_limited(2, 5) == 5
    assert limits.rate_limited(2, 60) == 60
    # A model's own pause is apart from another's and the provider's.
    assert limits.rate_limited(1, 5, "small") == 5
    assert limits.paused_for(1, "large") is None
    # Rounded up: the pause is over once the seconds given have passed.
    now[0] = 55.6
    assert limits.paused_for(1) == 5
    now[0] = 60.0
    assert limits.paused_for(1) is None


def test_stopping_cancels_the_upstream_request_and_keeps_the_usage_so_far():
    closed = asyncio.Event()

    async def endless():
        try:
            yield b'data: {"choices":[{"delta":{"content":"Le "}}]}\n\n'
            while True:
                await asyncio.sleep(0.01)
                yield b'data: {"choices":[{"delta":{"content":"mot "}}]}\n\n'
        finally:
            closed.set()

    async def run():
        client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(200, content=endless(), headers=SSE)
            )
        )
        usage = Usage()
        async with aclosing(
            client.stream_chat(TARGET, MESSAGES, usage=usage)
        ) as stream:
            async for delta in stream:
                if delta == "mot ":
                    break
        await asyncio.wait_for(closed.wait(), 1)
        # A slot is free again.
        async with (
            client.limits.slot(1, Priority.USER),
            client.limits.slot(1, Priority.USER),
        ):
            pass
        await client.aclose()
        return usage

    usage = asyncio.run(run())
    assert usage.reported is False
    assert usage.tokens_out == 2  # "Le mot " is 7 bytes
    assert usage.tokens_in == 78


def test_user_calls_go_ahead_of_background_work():
    async def run():
        limits = ProviderLimits()
        order = []
        release = asyncio.Event()

        async def call(name, priority):
            async with limits.slot(1, priority):
                order.append(name)
                await release.wait()

        running = [
            asyncio.create_task(call("first", Priority.BACKGROUND)),
            asyncio.create_task(call("second", Priority.BACKGROUND)),
        ]
        await asyncio.sleep(0)
        waiting = [
            asyncio.create_task(call("background", Priority.BACKGROUND)),
            asyncio.create_task(call("user", Priority.USER)),
        ]
        await asyncio.sleep(0)
        assert order == ["first", "second"]
        release.set()
        await asyncio.gather(*running, *waiting)
        return order

    assert asyncio.run(run()) == ["first", "second", "user", "background"]


def test_a_cancelled_waiter_gives_up_its_place():
    async def run():
        limits = ProviderLimits()
        hold = asyncio.Event()

        async def holder():
            async with limits.slot(1, Priority.USER):
                await hold.wait()

        holders = [asyncio.create_task(holder()) for _ in range(2)]
        await asyncio.sleep(0)

        async def waiter():
            async with limits.slot(1, Priority.USER):
                pass

        cancelled = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        cancelled.cancel()
        hold.set()
        await asyncio.gather(*holders)
        # Both slots are free: two at once still get in.
        async with limits.slot(1, Priority.USER), limits.slot(1, Priority.USER):
            pass
        return cancelled.cancelled()

    assert asyncio.run(run()) is True


def test_other_providers_have_their_own_slots():
    async def run():
        limits = ProviderLimits()
        async with (
            limits.slot(1, Priority.USER),
            limits.slot(1, Priority.USER),
            asyncio.timeout(1),
            limits.slot(2, Priority.USER),
        ):
            return True

    assert asyncio.run(run())


def test_no_first_token_in_time_is_unreachable(monkeypatch):
    monkeypatch.setattr(client_module, "FIRST_TOKEN_TIMEOUT", 0.05)

    async def silent():
        # Comments don't count as a first token.
        while True:
            yield b": PROCESSING\n\n"
            await asyncio.sleep(0.01)

    error = refused(lambda request: httpx2.Response(200, content=silent(), headers=SSE))
    assert (error.code, error.detail) == ("ai_unreachable", "It didn't answer in time.")


def test_comments_hold_a_silent_stream_only_so_long(monkeypatch):
    monkeypatch.setattr(client_module, "IDLE_TIMEOUT", 0.05)
    monkeypatch.setattr(client_module, "SILENT_TIMEOUT", 0.15)
    sent = []

    async def alive():
        yield b'data: {"choices":[{"delta":{"content":""}}]}\n\n'
        while True:
            await asyncio.sleep(0.01)
            sent.append(1)
            yield b": PROCESSING\n\n"

    error = refused(lambda request: httpx2.Response(200, content=alive(), headers=SSE))
    assert error.code == "ai_unreachable"
    # Past the idle limit, which the comments extend.
    assert len(sent) > 5


def test_an_idle_stream_is_unreachable(monkeypatch):
    monkeypatch.setattr(client_module, "IDLE_TIMEOUT", 0.05)

    async def stalls():
        yield b'data: {"choices":[{"delta":{"content":"Le"}}]}\n\n'
        await asyncio.sleep(1)
        yield b"data: [DONE]\n\n"

    error = refused(lambda request: httpx2.Response(200, content=stalls(), headers=SSE))
    assert error.code == "ai_unreachable"


@pytest.mark.parametrize(
    "error", [httpx2.ConnectTimeout("timed out"), httpx2.ConnectError("refused")]
)
def test_connect_failures_are_unreachable(error):
    def handler(request):
        raise error

    assert refused(handler).code == "ai_unreachable"


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (
            400,
            b'{"error":{"message":"Unsupported parameter: \'max_tokens\' is not '
            b"supported with this model. Use 'max_completion_tokens' instead.\","
            b'"type":"invalid_request_error","code":"unsupported_parameter"}}',
            "ai_refused",
        ),
        (
            400,
            b'{"error":{"message":"\'temperature\' does not support 0.3 with this '
            b'model.","type":"invalid_request_error","code":"unsupported_value"}}',
            "ai_refused",
        ),
        (
            400,
            b'{"type":"error","error":{"type":"invalid_request_error",'
            b'"message":"max_tokens: Field required"}}',
            "ai_refused",
        ),
        (422, b'{"detail":[{"msg":"Extra inputs are not permitted"}]}', "ai_refused"),
        (
            400,
            b'{"error":{"message":"This model\'s maximum context length is 128000 '
            b'tokens.","type":"invalid_request_error","code":"context_length_exceeded"}}',
            "ai_too_long",
        ),
        (
            400,
            b'{"type":"error","error":{"type":"invalid_request_error",'
            b'"message":"prompt is too long: 210000 tokens > 200000 maximum"}}',
            "ai_too_long",
        ),
        (
            400,
            b'{"error":"The number of tokens to keep from the initial prompt is '
            b'greater than the context length."}',
            "ai_too_long",
        ),
        (413, b"Request Entity Too Large", "ai_too_long"),
        (404, b'{"error":"Not Found"}', "ai_bad_response"),
        (
            404,
            b"<html><body>404: no route /v1/models/chat</body></html>",
            "ai_bad_response",
        ),
    ],
)
def test_other_refusals_are_not_an_unknown_model(status, body, code):
    # The request reached the model: none of them blames the base URL, but a 404.
    error = refused(answering(body, status))
    assert error.code == code
    assert ("base URL" in error.detail) == (status == 404)


@pytest.mark.parametrize(
    "ending",
    [
        b'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n',
        b'data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}\n\n',
        # Neither a finish reason nor [DONE]: the stream just ends.
        b"",
    ],
)
def test_an_answer_cut_short_is_incomplete(ending):
    body = (
        b'data: {"choices":[{"delta":{"content":"Le parlement a"}}]}\n\n'
        + ending
        + b'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":3}}\n\n'
        + (b"data: [DONE]\n\n" if ending else b"")
    )
    usage = Usage()

    async def run():
        client = Client(transport=httpx2.MockTransport(answering(body)))
        try:
            async with aclosing(
                client.stream_chat(TARGET, MESSAGES, usage=usage)
            ) as stream:
                async for _ in stream:
                    pass
        finally:
            await client.aclose()

    with pytest.raises(ProviderError) as error:
        asyncio.run(run())
    assert error.value.code == "ai_incomplete"
    # The provider bills it: its usage, reported after the finish reason, is kept.
    assert (usage.tokens_in, usage.tokens_out) == (9, 3)


def test_done_alone_or_a_finish_reason_alone_ends_an_answer():
    text = b'data: {"choices":[{"delta":{"content":"A"}}]}\n\n'
    assert streamed(answering(text + b"data: [DONE]\n\n"))[0] == ["A"]
    stop = b'data: {"choices":[{"delta":{},"finish_reason":"end_turn"}]}\n\n'
    assert streamed(answering(text + stop))[0] == ["A"]


def test_a_whole_answer_cut_short_is_incomplete():
    body = json.dumps(
        {"choices": [{"message": {"content": "Le"}, "finish_reason": "length"}]}
    ).encode()
    error = refused(answering(body, headers={"Content-Type": "application/json"}))
    assert error.code == "ai_incomplete"


def test_queued_calls_dont_go_out_after_a_429():
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0.01)
        return httpx2.Response(429)

    async def run():
        client = Client(transport=httpx2.MockTransport(handler))
        results = await asyncio.gather(
            *(collect(client, priority=Priority.BACKGROUND) for _ in range(6)),
            return_exceptions=True,
        )
        await client.aclose()
        return results, client.limits.paused_for(1)

    results, paused = asyncio.run(run())
    assert {error.code for error in results} == {"ai_rate_limited"}
    # The two calls in flight; the four queued behind them were refused.
    assert len(calls) == 2
    assert paused == 5


def test_no_answer_at_all_is_unreachable(monkeypatch):
    monkeypatch.setattr(client_module, "FIRST_TOKEN_TIMEOUT", 0.05)

    async def handler(request):
        await asyncio.sleep(1)
        return httpx2.Response(200, content=recorded("openai"), headers=SSE)

    assert refused(handler).code == "ai_unreachable"


def test_a_slow_error_body_is_unreachable(monkeypatch):
    monkeypatch.setattr(client_module, "FIRST_TOKEN_TIMEOUT", 0.05)

    async def slow():
        await asyncio.sleep(1)
        yield b"{}"

    error = refused(lambda request: httpx2.Response(404, content=slow()))
    assert error.code == "ai_unreachable"


def test_a_long_line_hits_the_cap_as_it_comes(monkeypatch):
    monkeypatch.setattr(client_module, "MAX_STREAM_BYTES", 1000)
    sent = []

    async def no_newline():
        for _ in range(100):
            sent.append(1)
            yield b"x" * 100

    error = refused(
        lambda request: httpx2.Response(200, content=no_newline(), headers=SSE)
    )
    assert error.code == "ai_bad_response"
    assert len(sent) <= 11


def _chunks(*deltas: dict, padding: int = 0) -> bytes:
    """An event stream of these deltas, each chunk padded as OpenRouter's
    are (its id, provider and model on every chunk), then `[DONE]`."""
    lines = [
        json.dumps({"pad": "p" * padding, "choices": [{"delta": delta}]})
        for delta in deltas
    ]
    lines.append(json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}))
    return "".join(f"data: {line}\n\n" for line in lines).encode() + b"data: [DONE]\n\n"


def test_a_long_reasoning_stream_is_capped_by_its_text_not_its_bytes(monkeypatch):
    monkeypatch.setattr(client_module, "MAX_STREAM_TEXT", 1_000)
    # 600 reasoning tokens in chunks of 500 bytes: 300 kB of stream, 600
    # characters of text.
    thinking = [{"reasoning": "x"} for _ in range(600)]
    body = _chunks(*thinking, {"content": "Réponse."}, padding=450)
    assert len(body) > 300_000
    deltas, _ = streamed(answering(body))
    assert "".join(deltas) == "Réponse."
    # Past the text cap, reasoning counted: too large.
    longer = _chunks(*thinking, *thinking, {"content": "Réponse."})
    error = refused(answering(longer))
    assert (error.code, str(error)) == ("ai_bad_response", "Its answer is too large.")
    either = _chunks({"reasoning_content": "y" * 600}, {"content": "z" * 600})
    assert refused(answering(either)).code == "ai_bad_response"


def test_one_line_over_its_cap_is_refused(monkeypatch):
    monkeypatch.setattr(client_module, "MAX_LINE_BYTES", 1_000)
    error = refused(answering(_chunks({"content": "x"}, padding=2_000)))
    assert error.code == "ai_bad_response"
    assert (
        "".join(streamed(answering(_chunks({"content": "x"}, padding=900)))[0]) == "x"
    )


def test_a_page_instead_of_a_stream_is_a_bad_response():
    page = answering(b"<html>Open WebUI</html>", headers={"Content-Type": "text/html"})
    assert refused(page).code == "ai_bad_response"
    error = answering(
        b'{"error":{"message":"no"}}', headers={"Content-Type": "application/json"}
    )
    assert refused(error).code == "ai_bad_response"


def test_crlf_and_cr_line_breaks():
    body = recorded("openai").replace(b"\n", b"\r\n")
    deltas, usage = streamed(answering(body))
    assert "".join(deltas) == "Le modèle répond."
    assert usage.tokens_in == 812
    cr = recorded("gemini").replace(b"\n", b"\r")
    assert "".join(streamed(answering(cr))[0]) == "Le modèle répond."


def test_a_slow_consumer_is_not_timed(monkeypatch):
    monkeypatch.setattr(client_module, "IDLE_TIMEOUT", 0.05)

    async def run():
        client = Client(transport=httpx2.MockTransport(answering(recorded("openai"))))
        usage, deltas = Usage(), []
        async with aclosing(
            client.stream_chat(TARGET, MESSAGES, usage=usage)
        ) as stream:
            async for delta in stream:
                await asyncio.sleep(0.1)
                deltas.append(delta)
        await client.aclose()
        return deltas

    assert "".join(asyncio.run(run())) == "Le modèle répond."


def test_cancelling_the_task_frees_the_slot_and_keeps_the_usage():
    async def endless():
        yield b'data: {"choices":[{"delta":{"content":"Le "}}]}\n\n'
        while True:
            await asyncio.sleep(0.01)
            yield b": still here\n\n"

    async def run():
        client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(200, content=endless(), headers=SSE)
            )
        )
        usage = Usage()

        async def consume():
            async with aclosing(
                client.stream_chat(TARGET, MESSAGES, usage=usage)
            ) as stream:
                async for _ in stream:
                    pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        async with (
            asyncio.timeout(1),
            client.limits.slot(1, Priority.USER),
            client.limits.slot(1, Priority.USER),
        ):
            pass
        await client.aclose()
        return usage

    usage = asyncio.run(run())
    assert (usage.tokens_out, usage.reported) == (1, False)


def test_a_refused_call_reports_no_usage():
    priced = replace(TARGET, price_in=1.0, price_out=1.0)
    usage = Usage()

    async def run():
        client = Client(transport=httpx2.MockTransport(answering(b"", 401)))
        with pytest.raises(ProviderError):
            async with aclosing(
                client.stream_chat(priced, MESSAGES, usage=usage)
            ) as stream:
                async for _ in stream:
                    pass
        await client.aclose()

    asyncio.run(run())
    assert usage == Usage()


def test_the_key_is_in_no_error():
    def handler(request):
        raise httpx2.ConnectError(request.headers["Authorization"])

    for failing in (
        handler,
        answering(KEY.encode(), 401),
        answering(KEY.encode(), 500),
    ):
        assert KEY not in refused(failing).detail


def test_an_error_in_the_stream_names_its_class():
    # Recorded: LM Studio answers 200 and sends a prompt over the loaded
    # context as the stream's first event.
    too_long = (
        b"event: error\n"
        b'data: {"error":{"message":"Engine protocol predict request returned 400:'
        b" request (12016 tokens) exceeds the available context size (8192 tokens),"
        b' try increasing it","type":"exceed_context_size_error"}}\n\n'
    )
    error = refused(answering(too_long))
    assert error.code == "ai_too_long"
    assert "12016" not in error.detail
    unknown = b'data: {"error":{"message":"model m not found","code":404}}\n\n'
    assert refused(answering(unknown)).code == "ai_unknown_model"
    whole = answering(
        b'{"error":{"message":"maximum context length is 8192 tokens"}}',
        headers={"Content-Type": "application/json"},
    )
    assert refused(whole).code == "ai_too_long"


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        (b'data: {"error":{"message":"overloaded"}}\n\n', SSE),
        (b'{"error":{"message":"overloaded"}}', {"Content-Type": "application/json"}),
    ],
)
def test_an_error_before_any_chunk_is_a_refusal_that_bills_nothing(body, headers):
    priced = replace(TARGET, price_in=1.0, price_out=1.0)
    error, usage = refused_with_usage(answering(body, headers=headers), priced)
    assert error.code == "ai_bad_response"
    assert usage == Usage()


def test_the_model_that_answered_is_kept():
    # Recorded: LM Studio answers with the loaded model, whatever was asked.
    line = b'data: {"model":"google/gemma-4-12b-qat","choices":[{"delta":%s}]}\n\n'
    body = (
        line % b'{"content":"Oui"}'
        + line % b'{},"finish_reason":"stop"'
        + b"data: [DONE]\n\n"
    )
    _, usage = streamed(answering(body), target=replace(TARGET, model="nope/missing"))
    assert usage.model == "google/gemma-4-12b-qat"


def test_the_model_asked_for_is_kept_when_the_provider_names_none():
    body = b'data: {"choices":[{"delta":{"content":"Oui"}}]}\n\ndata: [DONE]\n\n'
    _, usage = streamed(answering(body))
    assert usage.model == "m"


def test_openrouter_pauses_the_model_that_got_a_429_and_others_the_provider():
    limits = ProviderLimits()
    openrouter = Target(1, "https://openrouter.ai/api/v1", None, "meta/llama-3b")
    other_model = Target(1, "https://openrouter.ai/api/v1", None, "openai/gpt-5")
    elsewhere = Target(2, "https://api.openai.com/v1", None, "gpt-5")
    elsewhere_other = Target(2, "https://api.openai.com/v1", None, "gpt-5-mini")

    limits.rate_limited(1, 30, paused_model(openrouter))
    limits.rate_limited(2, 30, paused_model(elsewhere))

    assert paused_for(limits, openrouter) == 30
    assert paused_for(limits, other_model) is None
    assert paused_for(limits, elsewhere_other) == 30
