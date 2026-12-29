# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from articles import add_item, add_source
from test_summaries import chunks

from feedora.ai.client import Client
from feedora.ai.limits import Priority, ProviderLimits
from feedora.ai.models import read_target
from feedora.audio import job
from feedora.audio.files import audio_dir
from feedora.audio.formats import from_pcm, join
from feedora.audio.lengths import learn_length, written_share
from feedora.audio.pace import learn_pace
from feedora.auth.accounts import create_account
from feedora.core.db import db_time, transaction

MP3 = (
    Path(__file__).parent / "fixtures" / "ai" / "speech" / "silence.mp3"
).read_bytes()
DIGEST = "Une journée chargée.\n\n## La loi\nVotée mardi. [Le Monde](feedora:item/1)"
# A greeting of 3,599 characters and a section of 599, within its words: two
# speech calls.
SCRIPT = " ".join(["mot"] * 900) + "\n\n" + " ".join(["mot"] * 150)


def sectioned(script):
    """The script as the answer of the digest's one section call: its first
    paragraph the greeting, the others section 1."""
    first, _, rest = script.partition("\n\n")
    return f"0: {first}\n\n1: {rest}" if rest else script


class Provider:
    """The text and speech models' provider: the script as the section
    call's answer, the fixture MP3 for each speech call, unless `speak`
    answers otherwise."""

    def __init__(self, script=SCRIPT, speak=None):
        self.script = script
        self.speak = speak
        self.spoken: list[str] = []

    def __call__(self, request):
        if request.url.path.endswith("/chat/completions"):
            return httpx2.Response(
                200,
                content=chunks(sectioned(self.script), size=500),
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
            "INSERT INTO digests (user_id, lang, text, model, created_at)"
            " VALUES (?, 'en', ?, 'gpt-4.1-mini', ?) RETURNING id",
            (user_id, text, db_time(datetime.now(UTC))),
        ).fetchone()
        db.execute(
            "INSERT INTO digest_episodes (digest_id, number, kind)"
            " VALUES (?, 1, 'whole')",
            (digest_id,),
        )
    return digest_id


async def call(app, asgi_get, headers, path, method="GET", **more):
    reply = await asgi_get(app, path, {**headers, **more}, method=method)
    return reply


async def made(db, digest_id):
    """The digest's audio status once its job is done."""
    for _ in range(500):
        [status] = db.execute(
            "SELECT status FROM digest_episodes WHERE digest_id = ?", (digest_id,)
        ).fetchone()
        if status != "making":
            return status
        await asyncio.sleep(0.01)
    raise AssertionError("The audio job didn't end")


def files_of(app, digest_id):
    """The files of the digest's first episode, whichever job made them."""
    return list(audio_dir(app.state.config.data_dir).glob(f"{digest_id}-1-*"))


def usage_rows(db):
    return db.execute("SELECT task, tokens_in FROM llm_usage ORDER BY id").fetchall()


def test_an_audio_digest_is_scripted_spoken_in_segments_and_served(app, run, asgi_get):
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        started = await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        whole = await call(app, asgi_get, headers, f"{path}/episodes/1/audio")
        part = await call(
            app, asgi_get, headers, f"{path}/episodes/1/audio", range="bytes=0-99"
        )
        return started, status, digest, whole, part, usage_rows(db)

    started, status, digest, whole, part, rows = run(body)
    assert started.status == 202
    assert json.loads(started.body)["status"] == "making"
    assert status == "ready"
    # The script in two calls, joined into one file.
    assert provider.spoken == SCRIPT.split("\n\n")
    audio = digest["episodes"][0]
    assert audio["script"] == SCRIPT
    assert (audio["status"], audio["file"], audio["error"]) == ("ready", True, None)
    # The fixture's 3 frames of 1,152 samples at 44.1 kHz, twice.
    assert audio["seconds"] == pytest.approx(6 * 1_152 / 44_100)
    assert (whole.status, whole.body) == (200, join([MP3, MP3]))
    assert whole.headers["content-type"] == "audio/mpeg"
    assert (part.status, part.body) == (206, whole.body[:100])
    # One script call, its missing sign-off asked once more, then a speech
    # row per segment, counting characters.
    assert rows == [
        ("audio_sections", rows[0][1]),
        ("audio_frame", rows[1][1]),
        ("speech", 3_599),
        ("speech", 599),
    ]


def test_cancel_stops_after_the_current_call_and_keeps_only_the_script(
    app, run, asgi_get
):
    progress = []

    def cancelling(request):
        db = app.state.db.writer
        progress.append(db.execute("SELECT progress FROM digest_episodes").fetchone())
        with transaction(db):
            db.execute("UPDATE digest_episodes SET status = 'cancelled'")
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    provider = Provider(speak=cancelling)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        status = await made(db, digest_id)
        row = db.execute(
            "SELECT script, audio_file FROM digest_episodes WHERE digest_id = ?",
            (digest_id,),
        ).fetchone()
        files = files_of(app, digest_id)
        return status, row, files, usage_rows(db)

    status, row, files, rows = run(body)
    assert status == "cancelled"
    assert len(provider.spoken) == 1
    # The script done, the first of two segments being spoken.
    assert progress == [(1 / 3,)]
    # The script is kept for the next start; no partial file.
    assert (row, files) == ((SCRIPT, None), [])
    # What was spent is in the usage.
    assert [task for task, _ in rows] == ["audio_sections", "audio_frame", "speech"]


def test_the_cancel_route_marks_a_job_being_made(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        # Not started: nothing to cancel.
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        idle = await call(app, asgi_get, headers, f"{path}/cancel", "POST")
        with transaction(db):
            db.execute("UPDATE digest_episodes SET status = 'making'")
        cancelled = await call(app, asgi_get, headers, f"{path}/cancel", "POST")
        [status] = db.execute("SELECT status FROM digest_episodes").fetchone()
        return idle.status, cancelled.status, status

    assert run(body) == (204, 204, "cancelled")


def test_a_failed_speech_call_fails_the_job_with_its_problem(app, run, asgi_get):
    provider = Provider(speak=lambda request: httpx2.Response(401, json={}))

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        file = await call(app, asgi_get, headers, f"{path}/episodes/1/audio")
        return status, digest["episodes"][0], file.status

    status, audio, file = run(body)
    assert status == "failed"
    assert audio["error"]["code"] == "ai_bad_key"
    assert (audio["script"], audio["file"], file) == (SCRIPT, False, 404)


def test_nothing_is_spoken_when_nothing_can_be_saved(app, run):
    """Tried again each minute, the job of a full disk would pay for speech
    that is lost each time."""
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        add_digest(db)
        with transaction(db):
            db.execute("UPDATE digest_episodes SET status = 'making', job = 1")
        db.execute(
            "CREATE TEMP TRIGGER full BEFORE UPDATE ON digest_episodes"
            " BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END"
        )
        with pytest.raises(sqlite3.Error, match="full"):
            await job.AudioLoop(app.state).run_pass()
        return usage_rows(db)

    assert run(body) == provider.spoken == []


def test_a_section_the_model_never_says_reads_the_digest_s_text(app, run, asgi_get):
    provider = Provider(script="  ")

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        status = await made(db, digest_id)
        return status, [task for task, _ in usage_rows(db)]

    status, rows = run(body)
    # Asked once more, then read as the digest wrote it, its opening the
    # greeting.
    assert status == "ready" and rows.count("audio_sections") == 2
    assert provider.spoken == ["Une journée chargée.\n\nVotée mardi."]


def test_a_digest_with_nothing_to_say_fails_the_job(app, run, asgi_get):
    provider = Provider(script="  ")

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db, text="[Le Monde](feedora:item/1)")
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        return await made(db, digest_id)

    assert run(body) == "failed"
    assert provider.spoken == []


def test_starting_needs_both_models_and_a_voice(app, run, asgi_get):
    async def body(db, headers):
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        unset = await call(app, asgi_get, headers, path, "POST")
        set_up(app, Provider(), voice=None)
        no_voice = await call(app, asgi_get, headers, path, "POST")
        [status] = db.execute("SELECT status FROM digest_episodes").fetchone()
        return unset, no_voice, status

    unset, no_voice, status = run(body)
    assert (unset.status, json.loads(unset.body)["code"]) == (409, "ai_not_configured")
    assert json.loads(no_voice.body)["code"] == "speech_no_voice"
    assert status is None


def test_the_estimate_counts_the_top_of_the_digest_and_its_speech(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        sections = "\n\n".join(
            f"## Titre {n}\n[Le Monde](feedora:item/{n})\n\nTexte." for n in range(10)
        )
        briefs = "\n".join(
            f"- Phrase {n}. [·](feedora:item/{100 + n})" for n in range(300)
        )
        big = add_digest(db, text=f"{sections}\n\n{briefs}")
        small = add_digest(db)
        path = "/api/digests/{}/episodes/1/audio/estimate"
        return [
            json.loads((await call(app, asgi_get, headers, path.format(d))).body)
            for d in (big, small)
        ]

    big, small = run(body)
    # 10 sections at 90 words and the frame make 1,000 written words; the
    # round-up the app reads adds the other 300 stories' 600, at 120 a minute.
    assert big["seconds"] == 1_600 / 120 * 60
    # The answer at 4 tokens a word and 1.6 a million, the whole speech at 6
    # characters a word and 15 a million, and the prompts on top.
    least = 1_000 * 4 * 1.6 / 1e6 + 1_600 * 6 * 15 / 1e6
    assert least < big["cost"] < least + 0.01
    # One Medium section and the frame: 190 words.
    assert small["seconds"] == 190 / 120 * 60


def test_the_estimate_prices_the_script_at_the_learned_factor(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio/estimate"
        before = json.loads((await call(app, asgi_get, headers, path)).body)
        with transaction(db):
            db.execute(
                "INSERT INTO price_factors (provider_id, model, reported_cost,"
                " listed_cost, updated_at) SELECT provider_id, model, 2.0, 1.0,"
                " '2026-11-28T00:00:00.000Z'"
                " FROM ai_models WHERE kind = 'text'"
            )
        after = json.loads((await call(app, asgi_get, headers, path)).body)
        return before["cost"], after["cost"]

    before, after = run(body)
    # Only the script's calls cost twice as much, not the speech.
    speech = 190 * 6 * 15 / 1e6
    assert after - speech == pytest.approx(2 * (before - speech))


def test_the_estimate_reads_at_the_voice_learned_pace(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        target, _ = read_target(db, app.state.secrets, "speech")
        with transaction(db):
            learn_pace(db, target, "alloy", 1_500, 600.0)  # 150 words a minute
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio/estimate"
        return json.loads((await call(app, asgi_get, headers, path)).body)

    # One Medium section and the frame, 190 words, at 150 a minute.
    assert run(body)["seconds"] == 190 / 150 * 60


def test_the_estimate_says_the_words_the_script_model_writes(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        _, setting = read_target(db, app.state.secrets, "text")
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio/estimate"
        before = json.loads((await call(app, asgi_get, headers, path)).body)
        with transaction(db):
            learn_length(db, setting, 1_000, 500)
            learn_length(db, setting, 1_000, 700)
        after = json.loads((await call(app, asgi_get, headers, path)).body)
        return before, after

    before, after = run(body)
    # Its scripts said 1,200 of 2,000 planned words: 0.6 of 190.
    assert after["seconds"] == pytest.approx(190 * 0.6 / 120 * 60)
    # The speech costs 0.6 of its words; the script's answer is still priced
    # on the planned words.
    speech = 190 * 6 * 15 / 1e6
    assert after["cost"] == pytest.approx(before["cost"] - 0.4 * speech)


@pytest.mark.parametrize(("written", "share"), [(10, 0.3), (5_000, 1.5)])
def test_one_odd_script_moves_the_written_share_within_bounds(app, run, written, share):
    async def body(db, headers):
        set_up(app, Provider())
        _, setting = read_target(db, app.state.secrets, "text")
        with transaction(db):
            learn_length(db, setting, 1_000, written)
        return written_share(db, setting)

    assert run(body) == pytest.approx(share)


def test_a_script_written_as_planned_teaches_its_written_share(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, narrator([]))
        digest_id = add_digest(db, text=a_digest(2, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        return db.execute("SELECT written, planned FROM script_lengths").fetchall()

    # The frame and two Medium sections plan 280 words; the model's few,
    # without the round-up the app reads, count as 0.3 of them, the least one
    # script adds.
    assert run(body) == [(pytest.approx(0.3 * 280), 280)]


def test_the_estimate_without_a_voice_answers_like_starting(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider(), voice=None)
        digest_id = add_digest(db)
        return await call(
            app,
            asgi_get,
            headers,
            f"/api/digests/{digest_id}/episodes/1/audio/estimate",
        )

    reply = run(body)
    assert reply.status == 409
    assert json.loads(reply.body)["code"] == "speech_no_voice"


def test_deleting_a_digest_deletes_its_audio(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        await made(db, digest_id)
        before = files_of(app, digest_id)
        await call(app, asgi_get, headers, path, "DELETE")
        return before, files_of(app, digest_id)

    before, after = run(body)
    assert len(before) == 1 and after == []


def test_another_user_s_digest_has_no_audio_routes(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        other = create_account(db, "Other", "x", "user", datetime.now(UTC))
        digest_id = add_digest(db, user_id=other)
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        replies = [
            await call(app, asgi_get, headers, f"{path}/estimate"),
            await call(app, asgi_get, headers, path, "POST"),
            await call(app, asgi_get, headers, f"{path}/cancel", "POST"),
            await call(
                app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio"
            ),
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
                db.execute("UPDATE digest_episodes SET job = job + 1")
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    provider = Provider(speak=restarting)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        status = await made(db, digest_id)
        [file] = files_of(app, digest_id)
        return status, file, usage_rows(db)

    status, file, rows = run(body)
    assert status == "ready"
    # The first job stopped after its call; the new one spoke its script again
    # and made the whole file.
    assert len(provider.spoken) == 3
    assert file.read_bytes() == join([MP3, MP3])
    assert [task for task, _ in rows].count("audio_sections") == 1


def test_creating_again_keeps_the_script_and_speaks_it_without_a_new_one(
    app, run, asgi_get
):
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        first = await made(db, digest_id)
        provider.speak = lambda request: httpx2.Response(401, json={})
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        second = await made(db, digest_id)
        failed = json.loads((await call(app, asgi_get, headers, path)).body)
        files = files_of(app, digest_id)
        provider.speak = None
        estimate = await call(
            app, asgi_get, headers, f"{path}/episodes/1/audio/estimate"
        )
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        third = await made(db, digest_id)
        return (
            (first, second, third),
            failed["episodes"][0],
            files,
            estimate,
            usage_rows(db),
        )

    statuses, failed, files, estimate, rows = run(body)
    assert statuses == ("ready", "failed", "ready")
    # A failed new audio drops the old file but keeps the transcript.
    assert (failed["file"], failed["script"], failed["seconds"], files) == (
        False,
        SCRIPT,
        None,
        [],
    )
    # Only the first start wrote a script; the others spoke it.
    assert [task for task, _ in rows].count("audio_sections") == 1
    # With a script: its length and its speech alone, at the voice's pace
    # learned from the first file (its fixture's few frames: the top bound).
    assert json.loads(estimate.body) == {
        "seconds": 1_050 / 200 * 60,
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
        await call(
            app,
            asgi_get,
            headers_,
            f"/api/digests/{digest_id}/episodes/1/audio",
            "POST",
        )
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
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        return status, digest["episodes"][0]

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
            db.execute("UPDATE digest_episodes SET status = 'cancelled'")

    async def body(db, headers):
        set_up(app, provider)
        Clock(app, monkeypatch, on_sleep=cancel)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        return await made(db, digest_id)

    assert run(body) == "cancelled"
    assert len(provider.spoken) == 1


class Cut(httpx2.AsyncByteStream):
    """An answer whose connection is lost after 100 bytes."""

    async def __aiter__(self):
        yield MP3[:100]
        raise httpx2.ReadError("interrupted")


def _cut(request):
    return httpx2.Response(200, stream=Cut(), headers={"Content-Type": "audio/mpeg"})


def _raising(error):
    def speak(request):
        raise error

    return speak


@pytest.mark.parametrize(
    ("speak", "sent", "billed"),
    [
        (_cut, 1, 1),
        # Lost before an answer: taken or not, nobody knows.
        (_raising(httpx2.ReadError("lost")), 1, 0),
        (_raising(httpx2.ReadTimeout("late")), 1, 0),
        # Never sent: tried again.
        (_raising(httpx2.ConnectError("refused")), 4, 0),
    ],
)
def test_speech_that_may_be_billed_is_not_sent_again(
    app, run, asgi_get, monkeypatch, speak, sent, billed
):
    provider = Provider(speak=speak)

    async def body(db, headers):
        set_up(app, provider)
        Clock(app, monkeypatch)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        return await made(db, digest_id), usage_rows(db)

    status, rows = run(body)
    assert status == "failed"
    assert len(provider.spoken) == sent
    assert [task for task, _ in rows].count("speech") == billed


@pytest.mark.parametrize("change", [None, "voice"])
def test_a_retry_speaks_only_the_segments_left(app, run, asgi_get, change):
    first, second = SCRIPT.split("\n\n")
    failing = [True]

    def speak(request):
        if failing and json.loads(request.content)["input"] == second:
            failing.clear()
            return httpx2.Response(402, json={})
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    provider = Provider(speak=speak)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        await call(app, asgi_get, headers, path, "POST")
        failed = await made(db, digest_id)
        if change:
            db.execute("UPDATE ai_models SET voice = 'nova' WHERE kind = 'speech'")
        await call(app, asgi_get, headers, path, "POST")
        status = await made(db, digest_id)
        return failed, status, (await call(app, asgi_get, headers, path)).body

    failed, status, audio = run(body)
    assert (failed, status) == ("failed", "ready")
    # Another voice says it all again.
    again = [first, second] if change else [second]
    assert provider.spoken == [first, second, *again]
    assert audio == join([MP3, MP3])


def test_a_job_cancelled_while_its_call_waits_sends_nothing(app, run, asgi_get):
    provider = Provider()

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        db.execute("UPDATE digest_episodes SET script = ?", (SCRIPT,))
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        limits = app.state.ai_client.limits
        async with limits.slot(1, Priority.USER), limits.slot(1, Priority.USER):
            await call(app, asgi_get, headers, path, "POST")
            waiting = limits._slots[1]._waiting[Priority.USER]
            while not waiting:
                await asyncio.sleep(0)
            await call(app, asgi_get, headers, f"{path}/cancel", "POST")
        # Its place comes, then goes to the next call.
        async with limits.slot(1, Priority.BACKGROUND):
            pass
        while waiting:
            await asyncio.sleep(0)
        return await made(db, digest_id), usage_rows(db)

    assert run(body) == ("cancelled", [])
    assert provider.spoken == []


def test_another_refusal_fails_at_once(app, run, asgi_get, monkeypatch):
    provider = Provider(speak=refusing(2, 400))

    async def body(db, headers):
        set_up(app, provider)
        clock = Clock(app, monkeypatch)
        digest_id = add_digest(db)
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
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
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        file = await call(app, asgi_get, headers, f"{path}/episodes/1/audio")
        [name] = db.execute(
            "SELECT audio_file FROM digest_episodes WHERE digest_id = ?", (digest_id,)
        ).fetchone()
        await call(app, asgi_get, headers, path, "DELETE")
        left = files_of(app, digest_id)
        return digest_id, status, digest, file, name, left

    digest_id, status, digest, file, name, left = run(body)
    assert status == "ready"
    assert re.fullmatch(rf"{digest_id}-1-\d+\.wav", name)
    # Two segments of 0.1 s each, under one header.
    assert digest["episodes"][0]["seconds"] == pytest.approx(0.2)
    assert file.status == 200
    assert file.headers["content-type"] == "audio/wav"
    assert file.body[:4] == b"RIFF"
    assert len(file.body) == 44 + 2 * len(pcm)
    assert left == []


def test_audio_that_cant_be_read_fails_with_its_reason(app, run, asgi_get):
    broken = from_pcm(bytes(100))[:20]
    provider = Provider(
        speak=lambda request: httpx2.Response(
            200, content=broken, headers={"Content-Type": "audio/wav"}
        )
    )

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}"
        await call(app, asgi_get, headers, f"{path}/episodes/1/audio", "POST")
        status = await made(db, digest_id)
        digest = json.loads((await call(app, asgi_get, headers, path)).body)
        return status, digest["episodes"][0]["error"]

    status, error = run(body)
    assert (status, error["code"]) == ("failed", "ai_bad_response")
    # Found before the second segment is paid for.
    assert len(provider.spoken) == 1


def narrator(seen, skip=(), cost=None, pasted=()):
    """A model that answers each section call by its numbers, leaving out the
    numbers in `skip` the first time they are asked, and pasting a whole
    article for those in `pasted`, and the frame call."""

    def closing(content):
        lines = ["En bref. [more]"] if '"[more]"' in content else []
        lines += ["Au fond. [takeaway]"] if '"[takeaway]"' in content else []
        lines += ["À suivre. [watch]"] if '"[watch]"' in content else []
        lines += ["Passons. [next]"] if '"[next]"' in content else []
        return lines + (["Bonne nuit. [end]"] if '"[end]"' in content else [])

    def answer(content):
        _, tag, items = content.rpartition("<items>")
        items = items if tag else ""
        asked = re.findall(r"^Number: (\d+)$", content, re.MULTILINE)
        asked += re.findall(r"^(\d+): ", items, re.MULTILINE)
        numbers = [int(n) for n in asked]
        fresh = [n for n in numbers if n not in skip or seen.count(n)]
        seen.extend(numbers)
        if "narrator says about it" in content:
            parts = ["0: Bonjour, voici le journal."] if "part 0" in content else []
            parts += [
                f"{n}: " + ("Un mot. " * 400 if n in pasted else f"Section {n} dite.")
                for n in fresh
            ]
            return "\n\n".join(parts + closing(content))
        if "between which the app reads" in content:
            parts = ["0: Bonjour, voici le journal."] if "part 0" in content else []
            return "\n\n".join([*parts, *closing(content)])
        if "opening of a news podcast" in content:
            themes = re.findall(r"^Name: (.+)$", content, re.MULTILINE)
            lines = [f"{n}: Puis {name}." for n, name in enumerate(themes, 1)]
            others = re.search(r"write part (\d+): one line", content)
            lines += [f"{others[1]}: Et le reste."] if others else []
            return "\n\n".join(["0: Bonjour, voici le journal.", *lines])
        raise AssertionError(content)

    def handler(request):
        if request.url.path.endswith("/chat/completions"):
            content = json.loads(request.content)["messages"][0]["content"]
            usage = {"prompt_tokens": 500, "completion_tokens": 400}
            if cost is not None:
                usage["cost"] = cost
            return httpx2.Response(
                200,
                content=chunks(answer(content), usage),
                headers={"Content-Type": "text/event-stream"},
            )
        return httpx2.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"})

    return handler


def a_digest(sections, briefs):
    parts = ["Ce qui ressort."]
    parts += [
        f"## Titre {n}\n[Le Monde](feedora:item/{n})\n\nTexte {n}."
        for n in range(1, sections + 1)
    ]
    parts.append(
        "\n".join(
            f"- Phrase {n}. [·](feedora:item/{n})" for n in range(101, 101 + briefs)
        )
    )
    return "\n\n".join(parts)


def test_a_script_is_said_in_order_each_section_once(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        set_up(app, narrator(seen, skip=(2,)))
        digest_id = add_digest(db, text=a_digest(2, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        ratios = db.execute("SELECT count(*) FROM output_ratios").fetchone()
        return script, [task for task, _ in usage_rows(db)], ratios

    script, rows, ratios = run(body)
    assert script.split("\n\n") == [
        "Bonjour, voici le journal.",
        "Section 1 dite.",
        "Section 2 dite.",
        "En bref.",
        "Phrase 101.",
        "Phrase 102.",
        "Phrase 103.",
        "Bonne nuit.",
    ]
    # Section 2 was asked once more; nothing learned from that.
    assert rows.count("audio_sections") == 2
    assert "audio_frame" not in rows
    assert ratios == (0,)


def test_a_part_far_over_its_words_reads_the_digest_s_text(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        set_up(app, narrator(seen, pasted=(2,)))
        digest_id = add_digest(db, text=a_digest(2, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        lengths = db.execute("SELECT count(*) FROM script_lengths").fetchone()
        return script, [task for task, _ in usage_rows(db)], lengths

    script, rows, lengths = run(body)
    # 800 words for a part of 90, over 3 times: asked once more, then the
    # digest's own text.
    assert script.split("\n\n")[1:3] == ["Section 1 dite.", "Texte 2."]
    assert rows.count("audio_sections") == 2
    assert lengths == (0,)


def test_a_script_teaches_the_estimate_its_price_factor(app, run, asgi_get):
    async def body(db, headers):
        # Each call billed twice its tokens at the stored 0.4 and 1.6.
        set_up(app, narrator([], cost=2 * (500 * 0.4 + 400 * 1.6) / 1e6))
        digest_id = add_digest(db, text=a_digest(2, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        return db.execute(
            "SELECT reported_cost / listed_cost FROM price_factors"
        ).fetchall()

    assert run(body) == [(pytest.approx(2.0),)]


def test_an_answer_without_its_closing_lines_is_not_learned_from(app, run, asgi_get):
    def provider(request):
        if request.url.path.endswith("/chat/completions"):
            usage = {"prompt_tokens": 500, "completion_tokens": 400}
            answer = "0: Bonjour, voici le journal.\n\n1: Section 1 dite.\n\n"
            return httpx2.Response(
                200,
                content=chunks(answer + "2: Section 2 dite.", usage),
                headers={"Content-Type": "text/event-stream"},
            )
        return narrator([])(request)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db, text=a_digest(2, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        ratios = db.execute("SELECT count(*) FROM output_ratios").fetchone()
        return script, ratios

    script, ratios = run(body)
    # No lead-in or sign-off came: the round-up is still read.
    assert script.split("\n\n")[2:] == [
        "Section 2 dite.",
        "Phrase 101.",
        "Phrase 102.",
        "Phrase 103.",
    ]
    assert ratios == (0,)


def test_closing_lines_left_unwritten_are_asked_once_more(app, run, asgi_get):
    asked = []

    def provider(request):
        if request.url.path.endswith("/chat/completions"):
            content = json.loads(request.content)["messages"][0]["content"]
            if "between which the app reads" in content:
                asked.append(content)
                return narrator([])(request)
            usage = {"prompt_tokens": 500, "completion_tokens": 400}
            answer = "0: Bonjour, voici le journal.\n\n1: Section 1 dite."
            return httpx2.Response(
                200,
                content=chunks(answer, usage),
                headers={"Content-Type": "text/event-stream"},
            )
        return narrator([])(request)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db, text=a_digest(1, 2))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        return script

    script = run(body)
    # One frame call asks for the lead-in and the sign-off, not a greeting.
    [frame] = asked
    assert '"[more]"' in frame and '"[end]"' in frame and "part 0" not in frame
    assert script.split("\n\n") == [
        "Bonjour, voici le journal.",
        "Section 1 dite.",
        "En bref.",
        "Phrase 101.",
        "Phrase 102.",
        "Bonne nuit.",
    ]


def test_a_big_digest_says_its_ten_best_sections_then_a_round_up_of_the_rest(
    app, run, asgi_get
):
    async def body(db, headers):
        set_up(app, narrator([]))
        digest_id = add_digest(db, text=a_digest(40, 60))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        ratios = db.execute("SELECT task, tokens / words FROM output_ratios").fetchall()
        return script, [task for task, _ in usage_rows(db)], ratios

    script, rows, ratios = run(body)
    paragraphs = script.split("\n\n")
    assert paragraphs[1] == "Section 1 dite." and paragraphs[10] == "Section 10 dite."
    # The 30 other sections by their first sentence, then the 60 briefs.
    assert paragraphs[11] == "En bref."
    assert paragraphs[12:42] == [f"Texte {n}." for n in range(11, 41)]
    assert paragraphs[42:102] == [f"Phrase {n}." for n in range(101, 161)]
    assert paragraphs[102:] == ["Bonne nuit."]
    assert [r for r in rows if r != "speech"] == ["audio_sections"] * 2
    # Each call answered as planned: the ratio is learned for the script.
    [(task, ratio)] = ratios
    assert task == "audio_script" and 1 <= ratio <= 10


def test_the_script_s_sections_name_their_site_from_the_database(app, run, asgi_get):
    sent = []

    def provider(request):
        if request.url.path.endswith("/chat/completions"):
            sent.append(json.loads(request.content)["messages"][0]["content"])
        return narrator([])(request)

    async def body(db, headers):
        source = add_source(db, "International | Le Monde diplomatique")
        add_item(db, source, 1)
        # A name the user gave is said as it is.
        named = add_source(db, "Feed - Local", custom_title="Mon journal - local")
        add_item(db, named, 2)
        set_up(app, provider)
        digest_id = add_digest(db, text=a_digest(2, 0))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)

        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        return script

    script = run(body)
    assert "Source: Le Monde diplomatique\n" in sent[0]
    assert "Source: Mon journal - local\n" in sent[0]
    assert "feedora:" not in sent[0]
    # No brief follows: the section call signs off.
    assert script.split("\n\n") == [
        "Bonjour, voici le journal.",
        "Section 1 dite.",
        "Section 2 dite.",
        "Bonne nuit.",
    ]


def test_a_failed_script_call_fails_the_job_and_speaks_nothing(app, run, asgi_get):
    spoken = []

    def provider(request):
        if request.url.path.endswith("/chat/completions"):
            content = json.loads(request.content)["messages"][0]["content"]
            if "just before these" in content:
                return httpx2.Response(500, json={"error": {"message": "down"}})
        else:
            spoken.append(request)
        return narrator([])(request)

    async def body(db, headers):
        set_up(app, provider)
        digest_id = add_digest(db, text=a_digest(6, 3))
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        return await made(db, digest_id)

    assert run(body) == "failed"
    assert spoken == []


def test_an_audio_from_before_episodes_is_episode_1_s_until_made_again(
    app, run, asgi_get
):
    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        other = add_digest(db)
        folder = audio_dir(app.state.config.data_dir)
        folder.mkdir(exist_ok=True)
        # Named after the digest alone, as before episodes.
        (folder / f"{digest_id}.mp3").write_bytes(MP3)
        (folder / f"{other}-1.mp3").write_bytes(MP3)
        with transaction(db):
            db.execute(
                "UPDATE digest_episodes SET status = 'ready', script = 'Bonjour.',"
                " audio_file = ?, seconds = 1 WHERE digest_id = ?",
                (f"{digest_id}.mp3", digest_id),
            )
            db.execute(
                "UPDATE digest_episodes SET status = 'ready', audio_file = ?"
                " WHERE digest_id = ?",
                (f"{other}-1.mp3", other),
            )
        path = f"/api/digests/{digest_id}/episodes"
        served = await call(app, asgi_get, headers, f"{path}/1/audio")
        missing = await call(app, asgi_get, headers, f"{path}/2/audio/estimate")
        await call(app, asgi_get, headers, f"{path}/1/audio", "POST")
        await made(db, digest_id)
        names = sorted(p.name for p in folder.glob("*.mp3"))
        deleted = await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}", "DELETE"
        )
        left = sorted(p.name for p in folder.glob("*.mp3"))
        return digest_id, other, served, missing, names, deleted, left

    digest_id, other, served, missing, names, deleted, left = run(body)
    assert served.status == 200 and served.body == MP3
    assert missing.status == 404
    # Made again under its episode's name; the old file went.
    [mine] = [name for name in names if name != f"{other}-1.mp3"]
    assert re.fullmatch(rf"{digest_id}-1-\d+\.mp3", mine)
    # Deleting the digest deletes its episodes' files only.
    assert deleted.status == 204 and left == [f"{other}-1.mp3"]


def test_a_restored_digest_never_plays_a_later_one_s_audio(app, run, asgi_get):
    """A copy of the database has no audio: the folder holds what was made
    since under the same digest id and episode number."""

    async def body(db, headers):
        set_up(app, Provider())
        digest_id = add_digest(db)
        path = f"/api/digests/{digest_id}/episodes/1/audio"
        await call(app, asgi_get, headers, path, "POST")
        await made(db, digest_id)
        copied = db.execute("SELECT audio_file FROM digest_episodes").fetchone()
        await call(app, asgi_get, headers, path, "POST")
        await made(db, digest_id)
        remade = await call(app, asgi_get, headers, path)
        with transaction(db):
            db.execute("UPDATE digest_episodes SET audio_file = ?", copied)
        restored = await call(app, asgi_get, headers, path)
        return remade.status, restored.status

    assert run(body) == (200, 404)


async def all_made(db, digest_id):
    for _ in range(1_000):
        statuses = db.execute(
            "SELECT number, status FROM digest_episodes WHERE digest_id = ?"
            " ORDER BY number",
            (digest_id,),
        ).fetchall()
        if all(status not in ("making", "queued") for _, status in statuses):
            return statuses
        await asyncio.sleep(0.01)
    raise AssertionError("The audio jobs didn't end")


def a_themed_digest(db):
    """Sections 1-4 and briefs 101-103; Budget holds 1, 3 and 101, Climat 2
    and 4, the rest no theme; four episodes."""
    source = add_source(db, "Le Monde")
    ids = {n: add_item(db, source, n) for n in (1, 2, 3, 4, 101, 102, 103)}
    text = a_digest(4, 3)
    for n, item_id in ids.items():
        text = text.replace(f"feedora:item/{n})", f"feedora:item/{item_id} )")
    digest_id = add_digest(db, text=text.replace(" )", ")"))
    themes = {ids[n]: theme for n, theme in {1: 1, 3: 1, 101: 1, 2: 2, 4: 2}.items()}
    with transaction(db):
        db.execute("DELETE FROM digest_episodes WHERE digest_id = ?", (digest_id,))
        db.executemany(
            "INSERT INTO digest_items (digest_id, item_id, position, rank, theme)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (digest_id, ids[n], at, at + 1, themes.get(ids[n]))
                for at, n in enumerate((1, 3, 101, 2, 4, 102, 103))
            ],
        )
        db.executemany(
            "INSERT INTO digest_themes (digest_id, number, name) VALUES (?, ?, ?)",
            [(digest_id, 1, "Budget"), (digest_id, 2, "Climat")],
        )
        db.executemany(
            "INSERT INTO digest_episodes (digest_id, number, kind, theme)"
            " VALUES (?, ?, ?, ?)",
            [
                (digest_id, 1, "overview", None),
                (digest_id, 2, "theme", 1),
                (digest_id, 3, "theme", 2),
                (digest_id, 4, "other", None),
            ],
        )
    return digest_id


def test_create_all_makes_a_themed_digest_s_episodes_in_order(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, narrator([]))
        digest_id = a_themed_digest(db)
        path = f"/api/digests/{digest_id}"
        estimate = await call(app, asgi_get, headers, f"{path}/audio/estimate")
        one = await call(app, asgi_get, headers, f"{path}/episodes/2/audio/estimate")
        started = await call(app, asgi_get, headers, f"{path}/audio", "POST")
        statuses = await all_made(db, digest_id)
        scripts = [
            script
            for (script,) in db.execute(
                "SELECT script FROM digest_episodes ORDER BY number"
            )
        ]
        made_at = [
            row[0]
            for row in db.execute(
                "SELECT created_at FROM digest_episodes ORDER BY number"
            )
        ]
        return (
            json.loads(estimate.body),
            json.loads(one.body),
            json.loads(started.body),
            statuses,
            scripts,
            made_at,
        )

    estimate, one, started, statuses, scripts, made_at = run(body)
    # Create all costs every episode's.
    assert estimate["seconds"] > one["seconds"] > 0
    assert estimate["cost"] > one["cost"] > 0
    assert [e["status"] for e in started] == ["queued"] * 4
    assert statuses == [(n, "ready") for n in range(1, 5)]
    assert made_at == sorted(made_at)
    overview, budget, climat, other = (s.split("\n\n") for s in scripts)
    assert overview == [
        "Bonjour, voici le journal.",
        "Puis Budget.",
        "Puis Climat.",
        "Et le reste.",
    ]
    # A theme opens on its hook, says its sections, rounds up its brief, sums
    # up and hands over.
    assert budget == [
        "Bonjour, voici le journal.",
        "Section 1 dite.",
        "Section 2 dite.",
        "En bref.",
        "Phrase 101.",
        "Au fond.",
        "Passons.",
    ]
    assert climat[-2:] == ["Au fond.", "Passons."]
    # The other stories: their round-up, then the sign-off.
    assert other == ["En bref.", "Phrase 102.", "Phrase 103.", "Bonne nuit."]


def test_cancel_takes_a_queued_episode_out_of_the_queue(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, narrator([]))
        digest_id = a_themed_digest(db)
        path = f"/api/digests/{digest_id}"
        with transaction(db):
            db.execute(
                "UPDATE digest_episodes SET status = 'queued', job = 1"
                " WHERE digest_id = ?",
                (digest_id,),
            )
        await call(app, asgi_get, headers, f"{path}/episodes/3/audio/cancel", "POST")
        return db.execute(
            "SELECT number, status FROM digest_episodes ORDER BY number"
        ).fetchall()

    assert run(body) == [(1, "queued"), (2, "queued"), (3, "cancelled"), (4, "queued")]


def test_a_deep_dive_is_told_oldest_first_and_closes_on_what_to_watch(
    app, run, asgi_get
):
    sent = []

    def provider(request):
        if request.url.path.endswith("/chat/completions"):
            sent.append(json.loads(request.content)["messages"][0]["content"])
        return narrator([])(request)

    async def body(db, headers):
        source = add_source(db, "Le Monde")
        published = ["2026-11-20T08:00:00+00:00", "2026-10-02T08:00:00+00:00"]
        ids = [
            add_item(
                db,
                source,
                n,
                # Seen after both dates, which are then the articles' own.
                seen=datetime.fromisoformat("2026-11-21T08:00:00+00:00"),
                published=datetime.fromisoformat(at),
            )
            for n, at in enumerate(published, 1)
        ]
        text = a_digest(2, 0)
        for n, item_id in enumerate(ids, 1):
            text = text.replace(f"feedora:item/{n})", f"feedora:item/{item_id} )")
        set_up(app, provider)
        digest_id = add_digest(db, text=text.replace(" )", ")"))
        with transaction(db):
            db.execute("UPDATE digests SET deep = 1 WHERE id = ?", (digest_id,))
            db.executemany(
                "INSERT INTO digest_items (digest_id, item_id, position, rank)"
                " VALUES (?, ?, ?, ?)",
                [(digest_id, item_id, at, at + 1) for at, item_id in enumerate(ids)],
            )
        await call(
            app, asgi_get, headers, f"/api/digests/{digest_id}/episodes/1/audio", "POST"
        )
        await made(db, digest_id)
        [script] = db.execute("SELECT script FROM digest_episodes").fetchone()
        return script

    script = run(body)
    assert "from 2026-10-02 to 2026-11-20" in sent[0]
    # Titre 2 is the older story: it comes first.
    assert sent[0].index("Titre 2") < sent[0].index("Titre 1")
    assert script.split("\n\n") == [
        "Bonjour, voici le journal.",
        "Section 1 dite.",
        "Section 2 dite.",
        "À suivre.",
        "Bonne nuit.",
    ]
