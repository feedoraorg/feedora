import json

import pytest

from feedora.ai.models import DEFAULT_MAX_INPUT_TOKENS, read_model
from feedora.core.db import transaction

BASE = "/api/ai/models"

UNSET = {
    "provider_id": None,
    "model": None,
    "max_input_tokens": 32_000,
    "price_in": None,
    "price_out": None,
    "extra_instructions": "",
    "extra_json": None,
    "voice": None,
}


async def send(app, asgi_get, headers, method, path, body=None):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


def provider(db, models=None) -> int:
    """A provider, with `models` as its cached model list (None: never tested)."""
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url, models_json) VALUES (?, ?, ?)"
            " RETURNING id",
            (
                "OpenRouter",
                "https://openrouter.ai/api/v1",
                None if models is None else json.dumps(models),
            ),
        ).fetchone()
    return provider_id


def listed(model_id, context_length=None):
    return {
        "id": model_id,
        "context_length": context_length,
        "price_in": None,
        "price_out": None,
    }


def test_unset_models_have_no_provider_and_the_default_limit(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET", BASE)

    assert run(body) == (200, {"text": UNSET, "chat": UNSET, "speech": UNSET})
    assert DEFAULT_MAX_INPUT_TOKENS == 32_000


def test_a_model_setting_is_stored_and_read_back(run, app, asgi_get):
    setting = {
        "model": "  mistralai/mistral-small  ",
        "max_input_tokens": 100_000,
        "price_in": 0.1,
        "price_out": 0.3,
        "extra_instructions": "Write plainly.",
        "extra_json": {"temperature": 0.2, "provider": {"sort": "price"}},
    }

    async def body(db, headers):
        provider_id = provider(db)
        saved = await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {**setting, "provider_id": provider_id},
        )
        _, read = await send(app, asgi_get, headers, "GET", BASE)
        return provider_id, saved, read

    provider_id, saved, read = run(body)
    expected = {
        **setting,
        "provider_id": provider_id,
        "model": "mistralai/mistral-small",
        "voice": None,
    }
    assert saved == (200, expected)
    assert read == {"text": expected, "chat": UNSET, "speech": UNSET}


@pytest.mark.parametrize(
    ("models", "limit"),
    [
        # The cached model list's context length.
        ([listed("a/other", 8_000), listed("a/model", 200_000)], 200_000),
        # Listed without one, not listed, or never tested: the default.
        ([listed("a/model")], 32_000),
        ([listed("a/other", 8_000)], 32_000),
        # A small model's real limit, even under what can be typed in.
        ([listed("a/model", 2_048)], 2_048),
        (None, 32_000),
    ],
)
def test_a_missing_limit_is_prefilled_from_the_model_list(
    run, app, asgi_get, models, limit
):
    async def body(db, headers):
        provider_id = provider(db, models)
        return await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {"provider_id": provider_id, "model": "a/model"},
        )

    status, setting = run(body)
    assert (status, setting["max_input_tokens"]) == (200, limit)


def test_a_given_limit_wins_over_the_model_list(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db, [listed("a/model", 200_000)])
        return await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {
                "provider_id": provider_id,
                "model": "a/model",
                "max_input_tokens": 50_000,
            },
        )

    status, setting = run(body)
    assert (status, setting["max_input_tokens"]) == (200, 50_000)


def test_a_malformed_model_list_gives_the_default_limit(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        with transaction(db):
            db.execute(
                "UPDATE providers SET models_json = ? WHERE id = ?",
                ('[{"id": "a/model", "context_length": "lots"}, 3]', provider_id),
            )
        return await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {"provider_id": provider_id, "model": "a/model"},
        )

    status, setting = run(body)
    assert (status, setting["max_input_tokens"]) == (200, 32_000)


@pytest.mark.parametrize(
    "change",
    [
        {"extra_json": []},
        {"extra_json": "{}"},
        {"extra_json": 1},
        {"extra_json": {"model": "other"}},
        {"extra_json": {"messages": []}},
        {"extra_json": {"stream": False}},
        {"extra_json": {"x": "y" * 10_000}},
        {"extra_json": {"temperature": float("nan")}},
        {"extra_json": {"temperature": float("inf")}},
        {"model": None},
        {"model": "   "},
        {"model": "m" * 201},
        {"max_input_tokens": 0},
        {"max_input_tokens": 3_999},
        {"max_input_tokens": 1.5},
        {"price_in": -1},
        {"price_out": "free"},
        {"price_in": True},
        {"provider_id": True},
        {"extra_instructions": "x" * 4_001},
        {"voice": "alloy"},
    ],
)
def test_invalid_settings_are_refused(run, app, asgi_get, change):
    async def body(db, headers):
        provider_id = provider(db)
        refused = await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {"provider_id": provider_id, "model": "a/model", **change},
        )
        _, read = await send(app, asgi_get, headers, "GET", BASE)
        return refused, read

    (status, problem), read = run(body)
    assert (status, problem["code"]) == (422, "validation_error")
    assert read["text"] == UNSET


def test_an_unknown_provider_or_kind_is_refused(run, app, asgi_get):
    async def body(db, headers):
        unknown = await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {"provider_id": 99, "model": "a/model"},
        )
        other = await send(
            app, asgi_get, headers, "PUT", f"{BASE}/image", {"provider_id": None}
        )
        return unknown, other

    (status, problem), (other_status, _) = run(body)
    assert (status, problem["code"]) == (404, "not_found")
    assert other_status == 422


def test_a_provider_used_by_a_setting_cant_be_deleted(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        for kind in ("text", "chat"):
            await send(
                app,
                asgi_get,
                headers,
                "PUT",
                f"{BASE}/{kind}",
                {"provider_id": provider_id, "model": "a/model"},
            )
        path = f"/api/providers/{provider_id}"
        refused = await send(app, asgi_get, headers, "DELETE", path)
        # Chat back to Same as Text generation, text cleared: deleted.
        for kind in ("chat", "text"):
            await send(
                app, asgi_get, headers, "PUT", f"{BASE}/{kind}", {"provider_id": None}
            )
        deleted = await send(app, asgi_get, headers, "DELETE", path)
        return refused, deleted

    (status, problem), deleted = run(body)
    assert (status, problem["code"]) == (409, "provider_in_use")
    assert problem["detail"] == (
        "Text generation and Chat use this provider: choose another first."
    )
    assert deleted == (204, None)


def test_chat_with_no_provider_runs_on_the_text_setting(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/text",
            {"provider_id": provider_id, "model": "small"},
        )
        same = read_model(db, "chat")
        await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/chat",
            {"provider_id": provider_id, "model": "large"},
        )
        return same, read_model(db, "chat"), read_model(db, "text")

    same, own, text = run(body)
    assert (same.model, own.model, text.model) == ("small", "large", "small")


def test_no_provider_clears_the_other_fields(run, app, asgi_get):
    async def body(db, headers):
        return await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/chat",
            {"model": "large", "price_in": 1, "extra_instructions": "Be brief."},
        )

    assert run(body) == (200, UNSET)


def test_chat_with_its_own_provider_runs_without_text_set_up(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/chat",
            {"provider_id": provider_id, "model": "large"},
        )
        return read_model(db, "chat"), read_model(db, "text")

    chat, text = run(body)
    assert (chat.model, text.model) == ("large", None)


def test_the_speech_setting_keeps_its_voice_and_price_per_character(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        saved = await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/speech",
            {
                "provider_id": provider_id,
                "model": "elevenlabs/eleven-v3",
                "voice": "  george ",
                "price_in": 100,
                "extra_json": {"speed": 1.1},
            },
        )
        return saved, read_model(db, "speech")

    (status, saved), setting = run(body)
    assert status == 200
    assert (saved["model"], saved["voice"], saved["price_in"]) == (
        "elevenlabs/eleven-v3",
        "george",
        100,
    )
    assert saved["extra_json"] == {"speed": 1.1}
    assert setting.voice == "george"


@pytest.mark.parametrize(
    "extra_json", [{"input": "x"}, {"voice": "x"}, {"response_format": "wav"}]
)
def test_speech_extra_json_cant_set_the_request_fields(run, app, asgi_get, extra_json):
    async def body(db, headers):
        return await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/speech",
            {"provider_id": provider(db), "model": "tts-1", "extra_json": extra_json},
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_a_provider_used_by_speech_cant_be_deleted(run, app, asgi_get):
    async def body(db, headers):
        provider_id = provider(db)
        await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"{BASE}/speech",
            {"provider_id": provider_id, "model": "tts-1", "voice": "alloy"},
        )
        return await send(
            app, asgi_get, headers, "DELETE", f"/api/providers/{provider_id}"
        )

    status, problem = run(body)
    assert (status, problem["detail"]) == (
        409,
        "Speech uses this provider: choose another first.",
    )
