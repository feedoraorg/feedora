# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import io
import json
import wave
from pathlib import Path

import httpx2
import pytest

from feedora.ai.calls import speak
from feedora.ai.client import SPEECH_TIMEOUT, Client, ProviderError, Target, Usage
from feedora.ai.models import PREVIEW_SENTENCE as SENTENCE
from feedora.ai.speech import preview_path
from feedora.audio.mp3 import SEGMENT_CHARS
from feedora.core.db import transaction

FIXTURES = Path(__file__).parent / "fixtures" / "ai"
MP3 = (FIXTURES / "speech" / "silence.mp3").read_bytes()
BASE_URL = "https://openrouter.ai/api/v1"
PREVIEW = "/api/ai/speech-preview"
TARGET = Target(
    provider_id=1,
    base_url=BASE_URL,
    key="sk-or-0123456789",
    model="elevenlabs/eleven-v3",
    price_in=30.0,
    extra_json={"speed": 1.1, "provider": {"options": {"elevenlabs": {"seed": 1}}}},
)


def audio(request):
    return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})


def speaking(handler, target=TARGET, text="Hello there.", voice="george"):
    async def spoken():
        client = Client(transport=httpx2.MockTransport(handler))
        usage = Usage()
        try:
            return await client.speech(target, text, voice, usage=usage), usage
        except ProviderError as error:
            return error, usage
        finally:
            await client.aclose()

    return asyncio.run(spoken())


def test_one_speech_request_with_the_extra_json_after_the_fields():
    seen = []

    def handler(request):
        seen.append(request)
        return audio(request)

    mp3, usage = speaking(handler)
    [request] = seen
    assert (request.method, str(request.url)) == ("POST", f"{BASE_URL}/audio/speech")
    assert request.headers["Authorization"] == "Bearer sk-or-0123456789"
    assert json.loads(request.content) == {
        "model": "elevenlabs/eleven-v3",
        "input": "Hello there.",
        "voice": "george",
        "response_format": "mp3",
        "speed": 1.1,
        "provider": {"options": {"elevenlabs": {"seed": 1}}},
    }
    assert mp3 == MP3
    # 12 characters at $30 per 1M.
    assert (usage.accepted, usage.tokens_in, usage.tokens_out) == (True, 12, 0)
    assert usage.cost == pytest.approx(12 * 30 / 1_000_000)
    assert usage.model == "elevenlabs/eleven-v3"


def test_a_local_server_gets_no_key_and_an_unpriced_call_has_no_cost():
    seen = []

    def handler(request):
        seen.append(request)
        return audio(request)

    local = Target(
        provider_id=2, base_url="http://kokoro:8880/v1", key=None, model="kokoro"
    )
    _, usage = speaking(handler, local, voice="af_bella")
    assert "Authorization" not in seen[0].headers
    assert (usage.tokens_in, usage.cost) == (12, None)


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, b"{}", "ai_bad_key"),
        (
            402,
            (FIXTURES / "errors" / "openrouter-credits.json").read_bytes(),
            "ai_spending_limit",
        ),
        (
            400,
            (FIXTURES / "speech" / "openrouter-unknown-voice.json").read_bytes(),
            "ai_refused",
        ),
        (404, b'{"error": {"message": "Model not found"}}', "ai_unknown_model"),
        (503, b"", "ai_unreachable"),
    ],
)
def test_refusals_raise_the_usual_errors_and_bill_nothing(status, body, code):
    error, usage = speaking(lambda request: httpx2.Response(status, content=body))
    assert isinstance(error, ProviderError)
    assert error.code == code
    assert usage == Usage()


def test_a_429_pauses_the_provider():
    error, _ = speaking(
        lambda request: httpx2.Response(429, headers={"Retry-After": "30"})
    )
    assert isinstance(error, ProviderError)
    assert (error.code, error.retry_after) == ("ai_rate_limited", 30)


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, json={"audio": "base64"}),
        httpx2.Response(200, text="hello", headers={"Content-Type": "text/plain"}),
        httpx2.Response(200, content=b"", headers={"Content-Type": "audio/mpeg"}),
    ],
)
def test_an_answer_that_isnt_audio_is_a_bad_response_still_billed(answer):
    error, usage = speaking(lambda request: answer)
    assert isinstance(error, ProviderError)
    assert error.code == "ai_bad_response"
    assert (usage.accepted, usage.tokens_in) == (True, 12)


def test_a_segment_over_its_time_is_unreachable(monkeypatch):
    monkeypatch.setattr("feedora.ai.client.SPEECH_TIMEOUT", 0.05)

    async def slow(request):
        await asyncio.sleep(1)
        return audio(request)

    error, _ = speaking(slow)
    assert isinstance(error, ProviderError)
    assert error.code == "ai_unreachable"


def test_a_slow_voice_s_segment_has_five_minutes():
    # Kokoro took 119 s for 3,728 characters: cut at 120 s, it was sent
    # again and billed twice.
    # A whole segment at that pace still fits.
    assert SEGMENT_CHARS / 3_728 * 119 < SPEECH_TIMEOUT


def test_speak_writes_one_usage_row_per_accepted_call(run):
    async def body(db, headers):
        provider_id = _provider(db)
        target = Target(
            provider_id=provider_id,
            base_url=BASE_URL,
            key=None,
            model="tts-1",
            price_in=15.0,
        )
        client = Client(transport=httpx2.MockTransport(audio))
        refusing = Client(
            transport=httpx2.MockTransport(lambda r: httpx2.Response(401))
        )
        try:
            await speak(client, db, target, "x" * 1_000, "alloy")
            with pytest.raises(ProviderError):
                await speak(refusing, db, target, "x" * 1_000, "alloy")
        finally:
            await client.aclose()
            await refusing.aclose()
        return db.execute(
            "SELECT task, provider_id, model, item_id, tokens_in, tokens_out, cost"
            " FROM llm_usage"
        ).fetchall()

    assert run(body) == [("speech", 1, "tts-1", None, 1_000, 0, 0.015)]


def test_the_preview_sentence_costs_at_most_150_characters():
    assert len(SENTENCE) <= 150


def test_the_preview_is_spoken_once_then_replayed(run, app, asgi_get):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return audio(request)

    async def body(db, headers):
        app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
        _speech_setting(db, voice="george")
        await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=b'{"ai_output_language": {"tag": "fr", "name": "French"}}',
        )
        first = await asgi_get(app, PREVIEW, headers, method="POST")
        second = await asgi_get(app, PREVIEW, headers, method="POST")
        rows = db.execute("SELECT task, tokens_in FROM llm_usage").fetchall()
        return first, second, rows

    first, second, rows = run(body)
    assert (first.status, first.body) == (200, MP3)
    assert first.headers["content-type"] == "audio/mpeg"
    assert (second.status, second.body) == (200, MP3)
    # In English, whatever the output language.
    assert [call["input"] for call in calls] == [SENTENCE]
    assert calls[0]["voice"] == "george"
    assert rows == [("speech", len(SENTENCE))]
    path = preview_path(app.state.config.data_dir, BASE_URL, "tts-1", "george")
    assert path.read_bytes() == MP3
    assert list(path.parent.iterdir()) == [path]


def test_another_voice_gets_its_own_preview(run, app, asgi_get):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content)["voice"])
        return audio(request)

    async def body(db, headers):
        app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
        for voice in ("george", "sarah", "george"):
            _speech_setting(db, voice=voice)
            reply = await asgi_get(app, PREVIEW, headers, method="POST")
            assert reply.status == 200

    run(body)
    assert calls == ["george", "sarah"]


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx2.Response(401), "ai_bad_key"),
        # No MP3 in it: kept, it would play nothing from then on.
        (
            httpx2.Response(
                200, content=b"broken", headers={"Content-Type": "audio/mpeg"}
            ),
            "ai_bad_response",
        ),
    ],
)
def test_a_failed_preview_stores_nothing(run, app, asgi_get, answer, code):
    async def body(db, headers):
        app.state.ai_client = Client(transport=httpx2.MockTransport(lambda r: answer))
        _speech_setting(db, voice="george")
        reply = await asgi_get(app, PREVIEW, headers, method="POST")
        return reply, app.state.config.data_dir / "audio"

    reply, audio_dir = run(body)
    assert (reply.status, json.loads(reply.body)["code"]) == (502, code)
    assert not audio_dir.exists()


@pytest.mark.parametrize(
    ("voice", "set_up", "code"),
    [(None, True, "speech_no_voice"), ("alloy", False, "speech_not_configured")],
)
def test_a_preview_needs_speech_set_up_with_a_voice(
    run, app, asgi_get, voice, set_up, code
):
    async def body(db, headers):
        if set_up:
            _speech_setting(db, voice=voice)
        return await asgi_get(app, PREVIEW, headers, method="POST")

    reply = run(body)
    assert (reply.status, json.loads(reply.body)["code"]) == (409, code)


def _provider(db) -> int:
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('OpenRouter', ?)"
            " RETURNING id",
            (BASE_URL,),
        ).fetchone()
    return provider_id


def _speech_setting(db, voice):
    provider_id = db.execute("SELECT id FROM providers").fetchone()
    provider_id = provider_id[0] if provider_id else _provider(db)
    with transaction(db):
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, voice)"
            " VALUES ('speech', ?, 'tts-1', ?)"
            " ON CONFLICT (kind) DO UPDATE SET voice = excluded.voice",
            (provider_id, voice),
        )


# A tenth of a second of 24 kHz 16-bit mono silence, as Gemini TTS answers.
PCM = bytes(4_800)
GEMINI = Target(
    provider_id=1,
    base_url=BASE_URL,
    key="sk-or-0123456789",
    model="google/gemini-3.8-flash-lite-tts",
)


def pcm_only(request):
    """A model that returns only PCM and refuses MP3, as OpenRouter's Gemini
    TTS does."""
    if json.loads(request.content)["response_format"] != "pcm":
        return httpx2.Response(
            400, json={"error": {"code": 400, "message": "Unsupported format"}}
        )
    return httpx2.Response(200, content=PCM, headers={"Content-Type": "audio/pcm"})


def read_wav(data):
    with wave.open(io.BytesIO(data)) as wav:
        params = (wav.getnchannels(), wav.getsampwidth(), wav.getframerate())
        return params, wav.readframes(wav.getnframes())


def test_a_model_refusing_mp3_is_asked_for_pcm_and_remembered():
    asked = []

    def handler(request):
        asked.append(json.loads(request.content)["response_format"])
        return pcm_only(request)

    async def spoken():
        client = Client(transport=httpx2.MockTransport(handler))
        try:
            first = await client.speech(GEMINI, "Hi.", "Kore", usage=Usage())
            usage = Usage()
            second = await client.speech(GEMINI, "Hi.", "Kore", usage=usage)
            return first, second, usage
        finally:
            await client.aclose()

    first, second, usage = asyncio.run(spoken())
    # Refused once, then asked for PCM straight away.
    assert asked == ["mp3", "pcm", "pcm"]
    assert read_wav(first) == ((1, 2, 24_000), PCM)
    assert second == first
    assert (usage.accepted, usage.tokens_in) == (True, 3)


def test_a_pcm_answer_is_wav_at_the_rate_its_type_gives():
    answer = httpx2.Response(
        200, content=PCM, headers={"Content-Type": "audio/pcm; rate=16000"}
    )
    wav_bytes, _ = speaking(lambda request: answer)
    assert read_wav(wav_bytes) == ((1, 2, 16_000), PCM)


def test_a_refusal_of_pcm_too_answers_the_first_refusal():
    asked = []

    def handler(request):
        asked.append(json.loads(request.content)["response_format"])
        return httpx2.Response(
            400,
            content=(
                FIXTURES / "speech" / "openrouter-unknown-voice.json"
            ).read_bytes(),
        )

    error, usage = speaking(handler)
    assert isinstance(error, ProviderError)
    assert error.code == "ai_refused"
    assert asked == ["mp3", "pcm"]
    assert usage == Usage()


def test_the_preview_of_a_pcm_only_model_is_kept_and_served_as_wav(run, app, asgi_get):
    async def body(db, headers):
        app.state.ai_client = Client(transport=httpx2.MockTransport(pcm_only))
        _speech_setting(db, voice="Kore")
        first = await asgi_get(app, PREVIEW, headers, method="POST")
        second = await asgi_get(app, PREVIEW, headers, method="POST")
        return first, second

    first, second = run(body)
    assert first.status == 200
    assert first.headers["content-type"] == "audio/wav"
    assert read_wav(first.body)[1] == PCM
    assert (second.status, second.body) == (200, first.body)
    path = preview_path(app.state.config.data_dir, BASE_URL, "tts-1", "Kore", ".wav")
    assert path.read_bytes() == first.body
