# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest

from feedora.ai.client import Client, ProviderError, retry_after
from feedora.ai.model_list import ModelInfo
from feedora.core.db import transaction
from feedora.core.secrets import Secrets

FIXTURES = Path(__file__).parent / "fixtures" / "ai" / "models"
BASE = "/api/providers"
KEY = "sk-live-0123456789abcdef"


def recorded(name: str) -> bytes:
    return (FIXTURES / f"{name}.json").read_bytes()


def listing(handler, base_url: str = "https://ai.example/v1"):
    async def models():
        client = Client(transport=httpx2.MockTransport(handler))
        try:
            return await client.models(base_url, KEY)
        finally:
            await client.aclose()

    return asyncio.run(models())


def answering(body: bytes, status: int = 200, headers=None):
    def handler(request):
        return httpx2.Response(status, content=body, headers=headers)

    return handler


def refused(handler) -> ProviderError:
    with pytest.raises(ProviderError) as error:
        listing(handler)
    return error.value


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "openai",
            [
                ModelInfo("gpt-4.1"),
                ModelInfo("gpt-4.1-mini"),
                ModelInfo("text-embedding-3-small"),
            ],
        ),
        (
            "openrouter",
            [
                # A speech model: its price is per character, its voices
                # listed once each.
                ModelInfo(
                    "elevenlabs/eleven-v4",
                    price_in=80.0,
                    price_out=0.0,
                    outputs=("speech",),
                    voices=("george", "sarah", "adam"),
                ),
                # Variable prices (-1) are unknown; free models cost 0.
                ModelInfo(
                    "mistralai/mistral-small-3.2-24b-instruct:free", 131072, 0.0, 0.0
                ),
                ModelInfo("openai/gpt-4.1-mini", 1047576, 0.4, 1.6, outputs=("text",)),
                ModelInfo("openrouter/auto", 2000000),
            ],
        ),
        (
            "gemini",
            [ModelInfo("models/gemini-2.5-flash"), ModelInfo("models/gemini-2.5-pro")],
        ),
        (
            "anthropic",
            [
                ModelInfo("claude-haiku-4-5-20251001", 200000),
                ModelInfo("claude-sonnet-4-5-20250929"),
            ],
        ),
        ("ollama", [ModelInfo("mistral-small3.2:latest"), ModelInfo("qwen3:8b")]),
        (
            "lmstudio",
            [
                ModelInfo("qwen/qwen3-8b"),
                ModelInfo("text-embedding-nomic-embed-text-v1.5"),
            ],
        ),
    ],
)
def test_each_provider_s_model_list_is_read(name, expected):
    assert listing(answering(recorded(name))) == expected


def test_the_request_carries_the_key_and_follows_no_redirect():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(
            302, headers={"Location": "http://169.254.169.254/latest/"}
        )

    error = refused(handler)
    assert error.code == "ai_bad_response"
    [request] = requests
    assert str(request.url) == "https://ai.example/v1/models"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["User-Agent"].startswith("Feedora/")


def test_no_key_sends_no_authorization():
    requests = []

    async def models():
        def handler(request):
            requests.append(request)
            return httpx2.Response(200, content=recorded("ollama"))

        client = Client(transport=httpx2.MockTransport(handler))
        try:
            return await client.models("http://192.168.1.20:11434/v1", None)
        finally:
            await client.aclose()

    assert len(asyncio.run(models())) == 2
    assert "Authorization" not in requests[0].headers


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "ai_bad_key"),
        (403, "ai_bad_key"),
        (429, "ai_rate_limited"),
        (500, "ai_unreachable"),
        (503, "ai_unreachable"),
        (404, "ai_bad_response"),
        (400, "ai_bad_response"),
    ],
)
def test_statuses_map_to_error_classes(status, code):
    error = refused(answering(b'{"error": {"message": "no"}}', status))
    assert (error.status, error.code) == (502, code)


def test_a_rate_limit_carries_its_retry_time():
    error = refused(answering(b"", 429, {"Retry-After": "30"}))
    assert error.retry_after == 30
    assert error.headers == {"Retry-After": "30"}
    assert "30 s" in error.detail


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("30", 30),
        ("0", None),
        ("soon", None),
        ("", None),
        ("9" * 12, None),
        ("Tue, 10 Nov 2026 20:01:00 GMT", 60),
        ("Tue, 10 Nov 2026 19:59:00 GMT", None),
        ("999999999", 24 * 3600),
    ],
)
def test_retry_after_reads_delays_and_dates(value, seconds):
    now = datetime(2026, 11, 10, 20, 0, tzinfo=UTC)
    assert retry_after({"Retry-After": value}, now) == seconds


@pytest.mark.parametrize(
    "error",
    [
        httpx2.ConnectError("Connection refused"),
        httpx2.ConnectTimeout("timed out"),
        httpx2.ReadTimeout("timed out"),
        httpx2.RemoteProtocolError("closed"),
    ],
)
def test_network_failures_and_timeouts_are_unreachable(error):
    def handler(request):
        raise error

    assert refused(handler).code == "ai_unreachable"


@pytest.mark.parametrize(
    "body",
    [b"<html>login</html>", b'{"models": []}', b'"text"', b"[1, 2]"],
)
def test_odd_answers(body):
    if body == b"[1, 2]":
        # A bare list of no models is still a list.
        assert listing(answering(body)) == []
        return
    assert refused(answering(body)).code == "ai_bad_response"


def test_entries_without_a_usable_id_are_skipped_and_ids_kept_once():
    body = json.dumps(
        {
            "data": [
                {"id": " b "},
                {"id": "b", "context_length": 8192},
                {"id": ""},
                {"id": 7},
                {"name": "no id"},
                "a",
                {"id": "x" * 501},
                {"id": "a", "context_length": True, "pricing": {"prompt": "nan"}},
                # OpenRouter's Batch API variant answers later: never offered.
                {"id": "a:batch"},
                {"id": "openai/gpt-5-nano:BATCH"},
            ]
        }
    ).encode()
    assert listing(answering(body)) == [ModelInfo("a"), ModelInfo("b")]


def test_the_key_is_never_in_an_error(caplog):
    def handler(request):
        raise httpx2.ConnectError(f"refused with {request.headers['Authorization']}")

    error = refused(handler)
    assert KEY not in error.detail
    assert KEY not in caplog.text


# Through the API.


def provider(db, secrets=None, key=KEY, base_url="https://ai.example/v1"):
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url, api_key_enc) VALUES ('A', ?, ?)"
            " RETURNING id",
            (base_url, secrets.encrypt(key) if secrets and key else None),
        ).fetchone()
    return provider_id


async def send(app, asgi_get, headers, method, path):
    reply = await asgi_get(app, path, headers, method=method)
    return reply.status, json.loads(reply.body), reply.headers


def use_transport(app, handler):
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))


def test_testing_a_provider_keeps_its_model_list(run, app, asgi_get):
    seen = []

    def handler(request):
        seen.append(request.headers.get("Authorization"))
        return httpx2.Response(200, content=recorded("openrouter"))

    async def body(db, headers):
        use_transport(app, handler)
        provider_id = provider(db, app.state.secrets)
        before = await send(
            app, asgi_get, headers, "GET", f"{BASE}/{provider_id}/models"
        )
        tested = await send(
            app, asgi_get, headers, "POST", f"{BASE}/{provider_id}/test"
        )
        after = await send(
            app, asgi_get, headers, "GET", f"{BASE}/{provider_id}/models"
        )
        return before, tested, after

    before, tested, after = run(body)
    assert before[:2] == (200, {"fetched_at": None, "models": []})
    assert tested[:2] == (200, {"models": 4})
    status, models, _ = after
    assert status == 200
    assert datetime.fromisoformat(models["fetched_at"]).tzinfo is not None
    assert models["models"][0] == {
        "id": "elevenlabs/eleven-v4",
        "context_length": None,
        "price_in": 80.0,
        "price_out": 0.0,
        "outputs": ["speech"],
        "voices": ["george", "sarah", "adam"],
        "reasoning": False,
    }
    assert models["models"][2] == {
        "id": "openai/gpt-4.1-mini",
        "context_length": 1047576,
        "price_in": 0.4,
        "price_out": 1.6,
        "outputs": ["text"],
        "voices": [],
        "reasoning": False,
    }
    assert seen == [f"Bearer {KEY}"]


def test_a_list_kept_before_output_kinds_reads_them_as_unknown(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db, app.state.secrets)
        with transaction(db):
            db.execute(
                "UPDATE providers SET models_json = ?, models_fetched_at = ?"
                " WHERE id = ?",
                (
                    '[{"id":"tts-1","context_length":null,'
                    '"price_in":null,"price_out":null}]',
                    "2026-11-20 10:00:00",
                    provider_id,
                ),
            )
        return await send(app, asgi_get, headers, "GET", f"{BASE}/{provider_id}/models")

    status, models, _ = run(body)
    assert status == 200
    assert models["models"] == [
        {
            "id": "tts-1",
            "context_length": None,
            "price_in": None,
            "price_out": None,
            "outputs": None,
            "voices": [],
            # Not listed then: read as not reasoning.
            "reasoning": False,
        }
    ]


def test_a_failed_test_keeps_the_previous_list_and_answers_the_error(
    run, app, asgi_get
):
    answers = [
        httpx2.Response(200, content=recorded("openai")),
        httpx2.Response(401, content=b'{"error": "bad key"}'),
        httpx2.Response(429, headers={"Retry-After": "12"}),
    ]

    async def body(db, headers):
        use_transport(app, lambda request: answers.pop(0))
        path = f"{BASE}/{provider(db, app.state.secrets)}"
        await send(app, asgi_get, headers, "POST", f"{path}/test")
        bad_key = await send(app, asgi_get, headers, "POST", f"{path}/test")
        limited = await send(app, asgi_get, headers, "POST", f"{path}/test")
        _, models, _ = await send(app, asgi_get, headers, "GET", f"{path}/models")
        return bad_key, limited, models

    (key_status, key_problem, _), (rate_status, rate_problem, rate_headers), models = (
        run(body)
    )
    assert (key_status, key_problem["code"]) == (502, "ai_bad_key")
    assert (rate_status, rate_problem["code"]) == (502, "ai_rate_limited")
    assert rate_headers["Retry-After"] == "12"
    assert len(models["models"]) == 3


def test_a_provider_without_a_key_is_tested_without_one(run, app, asgi_get):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(200, content=recorded("lmstudio"))

    async def body(db, headers):
        use_transport(app, handler)
        provider_id = provider(db, key=None, base_url="http://10.0.0.5:1234/v1")
        return await send(app, asgi_get, headers, "POST", f"{BASE}/{provider_id}/test")

    assert run(body)[:2] == (200, {"models": 2})
    assert str(seen[0].url) == "http://10.0.0.5:1234/v1/models"
    assert "Authorization" not in seen[0].headers


def test_a_key_that_no_longer_decrypts_is_not_sent(run, app, asgi_get):
    seen = []

    async def body(db, headers):
        use_transport(app, lambda request: seen.append(request))
        old = Secrets(b"the old secret, at least 32 chars")
        provider_id = provider(db, old)
        return await send(app, asgi_get, headers, "POST", f"{BASE}/{provider_id}/test")

    status, problem, _ = run(body)
    assert (status, problem["code"]) == (409, "provider_needs_key")
    assert seen == []


def test_a_new_address_during_the_test_keeps_nothing(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db, app.state.secrets)

        def handler(request):
            # The address changes while the provider answers.
            db.execute("UPDATE providers SET base_url = 'https://other.example/v1'")
            return httpx2.Response(200, content=recorded("openai"))

        use_transport(app, handler)
        tested = await send(
            app, asgi_get, headers, "POST", f"{BASE}/{provider_id}/test"
        )
        stored = db.execute("SELECT models_json FROM providers").fetchone()[0]
        return tested, stored

    (status, problem, _), stored = run(body)
    assert (status, problem["code"]) == (409, "provider_changed")
    assert stored is None


def test_unknown_providers_are_not_found(run, app, asgi_get):
    async def body(db, headers):
        return [
            await send(app, asgi_get, headers, method, f"{BASE}/7/{path}")
            for method, path in [("POST", "test"), ("GET", "models")]
        ]

    assert [(s, p["code"]) for s, p, _ in run(body)] == [(404, "not_found")] * 2


def test_the_routes_need_a_session_and_feedora_s_origin(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db, app.state.secrets)
        path = f"{BASE}/{provider_id}"
        return [
            await send(
                app, asgi_get, {"origin": headers["origin"]}, "GET", f"{path}/models"
            ),
            await send(
                app, asgi_get, {"cookie": headers["cookie"]}, "POST", f"{path}/test"
            ),
        ]

    assert [(s, p["code"]) for s, p, _ in run(body)] == [
        (401, "not_signed_in"),
        (403, "origin_refused"),
    ]


def test_anthropic_s_pages_are_followed():
    pages = [
        {"data": [{"id": "claude-b"}], "has_more": True, "last_id": "claude-b"},
        {"data": [{"id": "claude-a"}], "has_more": False, "last_id": "claude-a"},
    ]
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx2.Response(200, json=pages[len(urls) - 1])

    assert listing(handler) == [ModelInfo("claude-a"), ModelInfo("claude-b")]
    assert urls == [
        "https://ai.example/v1/models",
        "https://ai.example/v1/models?limit=1000&after_id=claude-b",
    ]


def test_pages_stop_at_the_page_cap():
    calls = []

    def handler(request):
        calls.append(request)
        n = len(calls)
        return httpx2.Response(
            200, json={"data": [{"id": f"m{n}"}], "has_more": True, "last_id": f"m{n}"}
        )

    assert len(listing(handler)) == 10
    assert len(calls) == 10


@pytest.mark.parametrize(
    "body",
    [b"[" * 100_000, b" " * (8 * 1024 * 1024 + 1)],
)
def test_deeply_nested_or_oversized_answers_are_bad_responses(body):
    assert refused(answering(body)).code == "ai_bad_response"


def test_a_credit_refusal_is_a_spending_limit():
    error = refused(answering(b'{"error": "insufficient credits"}', 402))
    assert error.code == "ai_spending_limit"


def test_the_key_is_never_in_a_problem_body(run, app, asgi_get):
    async def body(db, headers):
        def handler(request):
            raise httpx2.ConnectError(request.headers["Authorization"])

        use_transport(app, handler)
        provider_id = provider(db, app.state.secrets)
        reply = await asgi_get(
            app, f"{BASE}/{provider_id}/test", headers, method="POST"
        )
        return reply.status, reply.body

    status, raw = run(body)
    assert status == 502
    assert KEY.encode() not in raw


def test_anthropic_s_native_model_list_gets_its_version_header():
    # Recorded behaviour: Anthropic's `/v1/models` is its native API, outside
    # the OpenAI-compatible layer, and refuses a request without a version.
    def handler(request):
        if request.headers.get("anthropic-version") != "2023-06-01":
            return httpx2.Response(
                400,
                json={
                    "type": "error",
                    "error": {
                        "type": "invalid_request_error",
                        "message": "anthropic-version: header is required",
                    },
                },
            )
        return httpx2.Response(200, content=recorded("anthropic"))

    assert [model.id for model in listing(handler, "https://api.anthropic.com/v1")] == [
        "claude-haiku-4-5-20251001",
        "claude-sonnet-4-5-20250929",
    ]


def test_other_providers_get_no_anthropic_version():
    # Recorded behaviour: OpenRouter answers only its `anthropic/` models to a
    # list request that carries `anthropic-version`.
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=recorded("openrouter"))

    listing(handler, "https://openrouter.ai/api/v1")
    assert not any("anthropic-version" in request.headers for request in requests)


def test_openrouter_s_key_is_checked_before_its_public_list():
    # Recorded behaviour: OpenRouter's `/models` answers any key, or none, while
    # `/key` refuses a wrong one.
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/v1/key":
            if request.headers.get("Authorization") != f"Bearer {KEY}":
                return httpx2.Response(401, json={"error": {"message": "No auth"}})
            return httpx2.Response(200, json={"data": {"label": "sk-or-v1-0a1"}})
        return httpx2.Response(200, content=recorded("openrouter"))

    assert listing(handler, "https://openrouter.ai/api/v1")
    assert [request.url.path for request in requests] == [
        "/api/v1/key",
        "/api/v1/models",
    ]
    assert requests[0].headers["Authorization"] == f"Bearer {KEY}"

    async def wrong_key():
        client = Client(transport=httpx2.MockTransport(handler))
        try:
            return await client.models("https://openrouter.ai/api/v1", "sk-or-wrong")
        finally:
            await client.aclose()

    requests.clear()
    with pytest.raises(ProviderError) as error:
        asyncio.run(wrong_key())
    assert error.value.code == "ai_bad_key"
    assert [request.url.path for request in requests] == ["/api/v1/key"]


def test_other_hosts_have_no_key_check():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=recorded("openai"))

    listing(handler)
    assert [request.url.path for request in requests] == ["/v1/models"]


def test_openrouter_is_asked_for_its_speech_models_too():
    # Recorded behaviour: OpenRouter's `/models` lists only text models unless
    # asked for other output kinds.
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(200, content=recorded("openrouter"))

    listing(handler, "https://openrouter.ai/api/v1")
    assert requests[-1].url.query == b"output_modalities=text,speech"

    requests.clear()
    listing(handler)
    assert not requests[-1].url.params


@pytest.mark.parametrize(
    ("entry", "outputs", "voices"),
    [
        (
            {"architecture": {"output_modalities": ["Text", " ", "text"]}},
            ("text",),
            (),
        ),
        ({"architecture": {"output_modalities": "speech"}}, None, ()),
        ({"architecture": None, "supported_voices": None}, None, ()),
        ({"supported_voices": ["v"] * 3 + [f"v{n}" for n in range(300)]}, None, None),
        ({"supported_voices": ["x" * 101, " nova "]}, None, ("nova",)),
    ],
)
def test_odd_output_kinds_and_voices_are_tolerated(entry, outputs, voices):
    (model,) = listing(answering(json.dumps({"data": [{"id": "m", **entry}]}).encode()))
    assert model.outputs == outputs
    if voices is None:
        assert len(model.voices) == 200 and model.voices[0] == "v"
    else:
        assert model.voices == voices


@pytest.mark.parametrize(
    ("parameters", "reasoning"),
    [
        (["max_tokens", "Reasoning", "include_reasoning"], True),
        (["max_tokens", "temperature"], False),
        (None, False),
        ("reasoning", False),
    ],
)
def test_a_model_listed_as_reasoning_is_kept_so(parameters, reasoning):
    entry = {"id": "m", "supported_parameters": parameters}
    (model,) = listing(answering(json.dumps({"data": [entry]}).encode()))
    assert model.reasoning is reasoning


@pytest.mark.parametrize(
    ("reasoning", "thinks"),
    [
        # Gemini 2.5 Flash-Lite and Claude Haiku think only when asked.
        ({"mandatory": False, "default_enabled": False}, False),
        ({"mandatory": False, "default_enabled": True}, True),
        ({"mandatory": False}, True),
        ({"mandatory": True, "default_enabled": False}, True),
        (None, True),
        ("off", True),
    ],
)
def test_a_reasoning_model_off_by_default_is_read_as_not_thinking(reasoning, thinks):
    entry = {"id": "m", "supported_parameters": ["reasoning"], "reasoning": reasoning}
    (model,) = listing(answering(json.dumps({"data": [entry]}).encode()))
    assert model.reasoning is thinks


def test_values_no_model_has_are_unknown():
    body = json.dumps(
        {
            "data": [
                {
                    "id": "a\ud83d",
                    "context_length": 10**40,
                    "pricing": {"prompt": 10**400, "completion": "1e305"},
                    "supported_voices": ["v\ud83d"],
                }
            ]
        }
    ).encode()

    [model] = listing(answering(body))

    # Half a character, which no answer or database can hold, is replaced.
    assert model == ModelInfo("a\ufffd", voices=("v\ufffd",))
