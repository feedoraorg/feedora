import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from test_summaries import chunks

from feedora.ai.client import Client
from feedora.ai.limits import ProviderLimits
from feedora.audio import job
from feedora.audio.formats import join
from feedora.audio.job import audio_path
from feedora.auth.accounts import create_account
from feedora.core.db import db_time, transaction

MP3 = (
    Path(__file__).parent / "fixtures" / "ai" / "speech" / "silence.mp3"
).read_bytes()
DIGEST = "Une journée chargée.\n\n## La loi\nVotée mardi. [Le Monde](feedora:item/1)"
# Two paragraphs of 2,999 characters: two speech calls.
SCRIPT = "\n\n".join(" ".join(["mot"] * 750) for _ in range(2))


class Provider:
    """The text and speech models' provider: the script as the chat answer,
    the fixture MP3 for each speech call, unless `speak` answers otherwise."""

    def __init__(self, script=SCRIPT, speak=None):
        self.script = script
        self.speak = speak
        self.spoken: list[str] = []

    def __call__(self, request):
        if request.url.path.endswith("/chat/completions"):
            return httpx2.Response(
                200,
                content=chunks(self.script, size=500),
                headers={"Content-Type": "text/event-stream"},
            )
        self.spoken.append(json.loads(request.content)["input"])
        if self.speak is not None:
            return self.speak(request)
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})


def set_up(app, provider, *, voice="alloy", prices=True):
    db = app.state.db.writer
    app.state.ai_client = Client(transport=httpx2.MockTransport(provider))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, price_in, price_out,"
            " extra_instructions) VALUES ('text', ?, 'gpt-4.1-mini', ?, ?, '')",
            (provider_id, 0.4 if prices else None, 1.6 if prices else None),
        )
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, voice, price_in)"
            " VALUES ('speech', ?, 'tts-1', ?, 15.0)",
            (provider_id, voice),
        )


def add_digest(db, user_id=1, text=DIGEST):
    with transaction(db):
        [digest_id] = db.execute(
            "INSERT INTO digests (user_id, days, lang, text, model, created_at)"
            " VALUES (?, 1, 'en', ?, 'gpt-4.1-mini', ?) RETURNING id",
            (user_id, text, db_time(datetime.now(UTC))),
        ).fetchone()
    return digest_id


async def call(app, asgi_get, headers, path, method="GET", **more):
    reply = await asgi_get(app, path, {**headers, **more}, method=method)
    return reply


async def made(db, digest_id):
    """The digest's audio status once its job is done."""
    for _ in range(500):
        [status] = db.execute(
            "SELECT audio_status FROM digests WHERE id = ?", (digest_id,)
        ).fetchone()
        if status != "making":
            return status
        await asyncio.sleep(0.01)
    raise AssertionError("The audio job didn't end")


def usage_rows(db):
    return db.execute("SELECT task, tokens_in FROM llm_usage ORDER BY id").fetchall()


def test_an_audio_digest_is_scripted_spoken_in_segments_and_served(app, run, asgi_get):
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        started = await call(app, asgi_get, headers, f"{path}/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        whole = await call(app, asgi_get, headers, f"{path}/audio")
        part = await call(app, asgi_get, headers, f"{path}/audio", range="bytes=0-99")
        return started, status, digest, whole, part, usage_rows(db)

    started, status, digest, whole, part, rows = run(body)
    assert started.status == 202
    assert json.loads(started.body)["status"] == "making"
    assert status == "ready"
    # The script in two calls, joined into one file.
    assert provider.spoken == SCRIPT.split("\n\n")
    audio = digest["audio"]
    assert audio["script"] == SCRIPT
    assert (audio["status"], audio["file"], audio["error"]) == ("ready", True, None)
    # The fixture's 3 frames of 1,152 samples at 44.1 kHz, twice.
    assert audio["seconds"] == pytest.approx(6 * 1_152 / 44_100)
    assert (whole.status, whole.body) == (200, join([MP3, MP3]))
    assert whole.headers["content-type"] == "audio/mpeg"
    assert (part.status, part.body) == (206, whole.body[:100])
    # One script call, then a speech row per segment, counting characters.
    assert rows == [("audio_script", rows[0][1]), ("speech", 2_999), ("speech", 2_999)]


def test_cancel_stops_after_the_current_call_and_keeps_only_the_script(
    app, run, asgi_get
):
    progress = []

    def cancelling(request):
        db = app.state.db.writer
        progress.append(db.execute("SELECT audio_progress FROM digests").fetchone())
        with transaction(db):
            db.execute("UPDATE digests SET audio_status = 'cancelled'")
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    provider = Provider(speak=cancelling)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio", "POST")
        status = await made(db, digest_id)
        row = db.execute(
            "SELECT script, audio_file FROM digests WHERE id = ?", (digest_id,)
        ).fetchone()
        file = audio_path(app.state.config.data_dir, digest_id).exists()
        return status, row, file, usage_rows(db)

    status, row, file, rows = run(body)
    assert status == "cancelled"
    assert len(provider.spoken) == 1
    # The script done, the first of two segments being spoken.
    assert progress == [(1 / 3,)]
    # The script is kept for the next start; no partial file.
    assert (row, file) == ((SCRIPT, None), False)
    # What was spent is in the usage.
    assert [task for task, _ in rows] == ["audio_script", "speech"]


def test_the_cancel_route_marks_a_job_being_made(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        # Not started: nothing to cancel.
        path = f"/api/digests/{digest_id}/audio"
        idle = await call(app, asgi_get, headers, f"{path}/cancel", "POST")
        with transaction(db):
            db.execute("UPDATE digests SET audio_status = 'making'")
        cancelled = await call(app, asgi_get, headers, f"{path}/cancel", "POST")
        [status] = db.execute("SELECT audio_status FROM digests").fetchone()
        return idle.status, cancelled.status, status

    assert run(body) == (204, 204, "cancelled")


def test_a_failed_speech_call_fails_the_job_with_its_problem(app, run, asgi_get):
    provider = Provider(speak=lambda request: httpx2.Response(401, json={}))

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        file = await call(app, asgi_get, headers, f"{path}/audio")
        return status, digest["audio"], file.status

    status, audio, file = run(body)
    assert status == "failed"
    assert audio["error"]["code"] == "ai_bad_key"
    assert (audio["script"], audio["file"], file) == (SCRIPT, False, 404)


def test_an_empty_script_fails_the_job(app, run, asgi_get):
    provider = Provider(script="  ")

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio", "POST")
        return await made(db, digest_id)

    assert run(body) == "failed"
    assert provider.spoken == []


def test_starting_needs_both_models_and_a_voice(app, run, asgi_get):
    async def body(db, headers):
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/audio"
        unset = await call(app, asgi_get, headers, path, "POST")
        set_up(app, Provider(), voice=None)
        no_voice = await call(app, asgi_get, headers, path, "POST")
        [status] = db.execute("SELECT audio_status FROM digests").fetchone()
        return unset, no_voice, status

    unset, no_voice, status = run(body)
    assert (unset.status, json.loads(unset.body)["code"]) == (409, "ai_not_configured")
    assert json.loads(no_voice.body)["code"] == "speech_no_voice"
    assert status is None


def test_the_estimate_counts_the_script_call_and_the_speech(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db, text=" ".join(["mot"] * 9_000))
        reply = await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/audio/estimate"
        )
        return json.loads(reply.body)

    estimate = run(body)
    # Capped at 3,000 words, at 150 a minute.
    assert estimate["seconds"] == 20 * 60
    # The script's answer and its speech are capped the same way: a third of
    # the 35,999 characters, not all of them.
    speech = 35_999 / 3 * 15 / 1e6
    assert speech < estimate["cost"] < speech + 0.02


def test_the_estimate_without_a_voice_answers_like_starting(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider(), voice=None)
        digest_id = add_digest(db)
        return await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/audio/estimate"
        )

    reply = run(body)
    assert reply.status == 409
    assert json.loads(reply.body)["code"] == "speech_no_voice"


def test_deleting_a_digest_deletes_its_audio(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        await made(db, digest_id)
        file = audio_path(app.state.config.data_dir, digest_id)
        kept = file.exists()
        await call(app, asgi_get, headers, path, "DELETE")
        return kept, file.exists()

    assert run(body) == (True, False)


def test_another_user_s_digest_has_no_audio_routes(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        other = create_account(db, "Other", "x", "user", datetime.now(UTC))
        digest_id = add_digest(db, user_id=other)
        path = f"/api/digests/{digest_id}/audio"
        replies = [
            await call(app, asgi_get, headers, f"{path}/estimate"),
            await call(app, asgi_get, headers, path, "POST"),
            await call(app, asgi_get, headers, f"{path}/cancel", "POST"),
            await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio"),
        ]
        return [reply.status for reply in replies]

    assert run(body) == [404, 404, 404, 404]


def test_a_job_started_again_mid_call_gives_way_to_the_new_one(app, run, asgi_get):
    restarted = []

    def restarting(request):
        if not restarted:
            # Cancelled, then started again, while this call ran.
            restarted.append(True)
            db = app.state.db.writer
            with transaction(db):
                db.execute("UPDATE digests SET audio_job = audio_job + 1")
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    provider = Provider(speak=restarting)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio", "POST")
        status = await made(db, digest_id)
        file = audio_path(app.state.config.data_dir, digest_id).read_bytes()
        return status, file, usage_rows(db)

    status, file, rows = run(body)
    assert status == "ready"
    # The first job stopped after its call; the new one spoke its script again
    # and made the whole file.
    assert len(provider.spoken) == 3
    assert file == join([MP3, MP3])
    assert [task for task, _ in rows].count("audio_script") == 1


def test_creating_again_keeps_the_script_and_speaks_it_without_a_new_one(
    app, run, asgi_get
):
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        first = await made(db, digest_id)
        provider.speak = lambda request: httpx2.Response(401, json={})
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        second = await made(db, digest_id)
        failed = json.loads((await call(app, asgi_get, headers, path)).body)
        file = audio_path(app.state.config.data_dir, digest_id).exists()
        provider.speak = None
        estimate = await call(app, asgi_get, headers, f"{path}/audio/estimate")
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        third = await made(db, digest_id)
        return (first, second, third), failed["audio"], file, estimate, usage_rows(db)

    statuses, failed, file, estimate, rows = run(body)
    assert statuses == ("ready", "failed", "ready")
    # A failed new audio drops the old file but keeps the transcript.
    assert (failed["file"], failed["script"], failed["seconds"], file) == (
        False,
        SCRIPT,
        None,
        False,
    )
    # Only the first start wrote a script; the others spoke it.
    assert [task for task, _ in rows].count("audio_script") == 1
    # With a script: its length and its speech alone.
    assert json.loads(estimate.body) == {
        "seconds": 1_500 / 150 * 60,
        "cost": len(SCRIPT) * 15 / 1e6,
    }


class Clock:
    """The audio job's sleep and the provider limits' clock, without waiting."""

    def __init__(self, app, monkeypatch, on_sleep=None):
        self.now = 1_000.0
        self.slept = 0.0
        self.on_sleep = on_sleep
        app.state.ai_client.limits = ProviderLimits(clock=lambda: self.now)
        monkeypatch.setattr(job, "_now", lambda: self.now)
        monkeypatch.setattr(job, "_sleep", self.sleep)

    async def sleep(self, seconds):
        self.now += seconds
        self.slept += seconds
        if self.on_sleep:
            self.on_sleep()


def refusing(times, status=429, headers=None):
    """Answers `status` the first `times` speech calls, then the MP3."""
    calls = []

    def speak(request):
        calls.append(request)
        if len(calls) <= times:
            return httpx2.Response(status, json={}, headers=headers or {})
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    return speak


@pytest.mark.parametrize(
    ("status", "headers", "waited"),
    [(429, {"Retry-After": "7"}, 7), (429, None, 5), (503, None, 5)],
)
def test_a_rate_limit_or_server_error_is_waited_out_and_tried_again(
    app, run, asgi_get, monkeypatch, status, headers, waited
):
    provider = Provider(speak=refusing(1, status, headers))

    async def body(db, headers_):
        set_up(app, provider)
        clock = Clock(app, monkeypatch)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers_, f"/api/digests/{digest_id}/audio", "POST")
        return await made(db, digest_id), clock.slept

    status_, slept = run(body)
    assert status_ == "ready"
    # The refused call, then both segments.
    assert len(provider.spoken) == 3
    assert slept == waited


def test_a_fourth_refusal_fails_the_job_with_it(app, run, asgi_get, monkeypatch):
    provider = Provider(speak=refusing(4))

    async def body(db, headers):
        set_up(app, provider)
        Clock(app, monkeypatch)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        return status, digest["audio"]

    status, audio = run(body)
    assert status == "failed"
    assert audio["error"]["code"] == "ai_rate_limited"
    assert len(provider.spoken) == 4
    # The script stays for the next start.
    assert audio["script"] == SCRIPT


def test_cancel_during_the_wait_stops_the_job(app, run, asgi_get, monkeypatch):
    provider = Provider(speak=refusing(1))

    def cancel():
        db = app.state.db.writer
        with transaction(db):
            db.execute("UPDATE digests SET audio_status = 'cancelled'")

    async def body(db, headers):
        set_up(app, provider)
        Clock(app, monkeypatch, on_sleep=cancel)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio", "POST")
        return await made(db, digest_id)

    assert run(body) == "cancelled"
    assert len(provider.spoken) == 1


def test_another_refusal_fails_at_once(app, run, asgi_get, monkeypatch):
    provider = Provider(speak=refusing(2, 400))

    async def body(db, headers):
        set_up(app, provider)
        clock = Clock(app, monkeypatch)
        digest_id = add_digest(db)
        await call(app, asgi_get, headers, f"/api/digests/{digest_id}/audio", "POST")
        return await made(db, digest_id), clock.slept

    assert run(body) == ("failed", 0)
    # Asked once more for PCM, as a model refusing MP3 would be, then no more.
    assert len(provider.spoken) == 2


def test_a_pcm_only_speech_model_makes_a_wav_digest(app, run, asgi_get):
    pcm = bytes(4_800)

    def speak(request):
        if json.loads(request.content)["response_format"] != "pcm":
            return httpx2.Response(400, json={"error": {"message": "Bad format"}})
        return httpx2.Response(200, content=pcm, headers={"Content-Type": "audio/pcm"})

    async def body(db, headers):
        set_up(app, Provider(speak=speak))
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        file = await call(app, asgi_get, headers, f"{path}/audio")
        [name] = db.execute(
            "SELECT audio_file FROM digests WHERE id = ?", (digest_id,)
        ).fetchone()
        await call(app, asgi_get, headers, path, "DELETE")
        left = list(job.audio_dir(app.state.config.data_dir).glob(f"{digest_id}.*"))
        return digest_id, status, digest, file, name, left

    digest_id, status, digest, file, name, left = run(body)
    assert status == "ready"
    assert name == f"{digest_id}.wav"
    # Two segments of 0.1 s each, under one header.
    assert digest["audio"]["seconds"] == pytest.approx(0.2)
    assert file.status == 200
    assert file.headers["content-type"] == "audio/wav"
    assert file.body[:4] == b"RIFF"
    assert len(file.body) == 44 + 2 * len(pcm)
    assert left == []
