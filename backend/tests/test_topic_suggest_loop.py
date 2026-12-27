# SPDX-License-Identifier: AGPL-3.0-only

"""The topic-suggest loop, on recorded provider answers."""

import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from articles import add_item, add_source
from test_digests import set_up_model
from test_summaries import chunks

from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.settings import (
    TOPIC_SUGGEST_JOB,
    SettingsChange,
    save_settings,
)
from feedora.topics import suggest_loop
from feedora.topics.suggest_loop import (
    MAX_RETRY_AFTER_ERROR,
    NEW_STORIES,
    RETRY_AFTER_ERROR,
)

NOW = datetime.now(UTC)
ANSWER = {"topics": [{"name": "Climat", "belongs": [1, 2, 3]}]}


class Provider:
    """Answers each call with the next of `replies` (a status or a JSON
    answer), the last one again once they run out; counts the calls."""

    def __init__(self, *replies):
        self.replies = list(replies) or [ANSWER]
        self.calls = 0

    def __call__(self, request):
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        if isinstance(reply, int):
            return httpx2.Response(reply, json={"error": {"message": "no"}})
        return httpx2.Response(
            200,
            content=chunks(json.dumps(reply), {"prompt_tokens": 9}),
            headers={"Content-Type": "text/event-stream"},
        )


def stories(db, n, days=0.0, start=0):
    source = add_source(db, f"S{start}")
    for i in range(n):
        seen = NOW - timedelta(days=days, minutes=i)
        add_item(db, source, start + i, seen=seen, title=f"Titre {start + i}")


def turn_on(db, on=True):
    save_settings(db, 1, SettingsChange(topic_suggestions_auto=on))


def called_at(db, days, automatic=False):
    """A topic suggestions call `days` ago."""
    [provider] = db.execute("SELECT id FROM providers").fetchone()
    with transaction(db):
        db.execute(
            "INSERT INTO llm_usage (task, provider_id, model, tokens_in,"
            " tokens_out, created_at, automatic)"
            " VALUES ('topic_suggestions', ?, 'm', 1, 1, ?, ?)",
            (provider, db_time(NOW - timedelta(days=days)), automatic),
        )


def automatic_calls(db):
    return db.execute(
        "SELECT count(*) FROM llm_usage WHERE task = 'topic_suggestions' AND automatic"
    ).fetchone()[0]


def test_one_call_once_30_new_stories_have_no_topic(app, run):
    provider = Provider()

    async def body(db, _):
        set_up_model(app, provider)
        stories(db, NEW_STORIES)
        loop = app.state.topic_suggest
        # Off by default.
        await loop.run_pass()
        off = provider.calls
        turn_on(db)
        await loop.run_pass()
        stored = db.execute("SELECT name, automatic FROM topic_suggestions").fetchall()
        # The call just made holds the next for a week.
        await loop.run_pass()
        return off, provider.calls, stored, automatic_calls(db)

    off, calls, stored, automatic = run(body)
    assert (off, calls) == (0, 1)
    assert stored == [("Climat", 1)] and automatic == 1


def test_fewer_than_30_new_uncovered_stories_make_no_call(app, run):
    provider = Provider()

    async def body(db, _):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES - 1)
        # Older stories don't count: they were there at the last call.
        stories(db, 20, days=9, start=100)
        called_at(db, 8)
        await app.state.topic_suggest.run_pass()
        return provider.calls

    assert run(body) == 0


def test_any_call_in_the_last_7_days_holds_it(app, run):
    provider = Provider()

    async def body(db, _):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES + 10)
        # A manual call resets the clock as an automatic one does.
        called_at(db, 6)
        await app.state.topic_suggest.run_pass()
        held = provider.calls
        with transaction(db):
            db.execute("DELETE FROM llm_usage")
        called_at(db, 7.01, automatic=True)
        await app.state.topic_suggest.run_pass()
        return held, provider.calls

    assert run(body) == (0, 1)


def test_without_a_text_model_there_is_no_call(app, run):
    async def body(db, _):
        turn_on(db)
        stories(db, NEW_STORIES)
        return await app.state.topic_suggest.run_pass()

    assert run(body).next_check is None


def test_a_permanent_error_pauses_it_until_the_model_changes(app, run):
    provider = Provider(401, ANSWER)

    async def body(db, _):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES)
        loop = app.state.topic_suggest
        await loop.run_pass()
        paused = loop.paused
        await loop.run_pass()
        held = provider.calls
        with transaction(db):
            db.execute("UPDATE ai_models SET model = 'other' WHERE kind = 'text'")
        await loop.run_pass()
        return paused, held, provider.calls, loop.paused

    paused, held, calls, after = run(body)
    assert paused is not None and paused.code == "ai_bad_key"
    assert (held, calls) == (1, 2) and after is None


def test_switching_it_off_and_on_ends_a_pause(app, run, sign_in, asgi_get):
    provider = Provider(401, ANSWER)

    async def body(db, headers):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES)
        loop = app.state.topic_suggest
        await loop.run_pass()
        woken = []
        app.state.jobs.wake = woken.append
        for on in (False, True):
            await asgi_get(
                app,
                "/api/settings",
                {**headers, "content-type": "application/json"},
                method="PATCH",
                content=json.dumps({"topic_suggestions_auto": on}).encode(),
            )
        return loop.paused, woken

    paused, woken = run(body)
    # Switched on, it checks at once.
    assert paused is None and TOPIC_SUGGEST_JOB in woken


@pytest.mark.parametrize("reply", [500, {"topics": "none"}])
def test_a_temporary_error_or_unusable_answer_fails_the_pass(app, run, reply):
    async def body(db, _):
        set_up_model(app, Provider(reply))
        turn_on(db)
        stories(db, NEW_STORIES)
        with pytest.raises(Problem):
            await app.state.topic_suggest.run_pass()
        return app.state.topic_suggest.paused

    assert run(body) is None


def test_a_failed_pass_waits_an_hour_doubling_up_to_a_day(app, run):
    async def body(db, _):
        jobs = app.state.jobs.jobs
        [job] = [job for job in jobs if job.name == TOPIC_SUGGEST_JOB]
        return [job._failed(Problem(502, "x", "x")) for _ in range(7)]

    hour = RETRY_AFTER_ERROR
    assert (
        run(body)
        == [hour, 2 * hour, 4 * hour, 8 * hour, 16 * hour] + [MAX_RETRY_AFTER_ERROR] * 2
    )
    assert (RETRY_AFTER_ERROR, MAX_RETRY_AFTER_ERROR) == (3_600, 86_400)


def test_a_fetch_cycle_doesnt_cut_the_wait_after_a_failure_short(app, run, monkeypatch):
    provider = Provider(500, 500, ANSWER)

    async def body(db, _):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES)
        loop = app.state.topic_suggest
        with pytest.raises(Problem):
            await loop.run_pass()
        # Woken by the next fetch cycle, within the hour.
        held = await loop.run_pass()
        calls = provider.calls
        later = datetime.now(UTC) + timedelta(seconds=RETRY_AFTER_ERROR + 1)
        monkeypatch.setattr(suggest_loop, "_now", lambda: later)
        with pytest.raises(Problem):
            await loop.run_pass()
        # The second failure waits two hours.
        later += timedelta(seconds=RETRY_AFTER_ERROR + 1)
        monkeypatch.setattr(suggest_loop, "_now", lambda: later)
        second = await loop.run_pass()
        return held, calls, second, provider.calls

    held, calls, second, after = run(body)
    assert (held.ran, calls) == (False, 1)
    assert 0 < held.next_check <= RETRY_AFTER_ERROR
    assert not second.ran and after == 2


def test_the_system_page_shows_its_pause(app, run, asgi_get):
    provider = Provider(401)

    async def body(db, headers):
        set_up_model(app, provider)
        turn_on(db)
        stories(db, NEW_STORIES)
        await app.state.topic_suggest.run_pass()
        reply = await asgi_get(app, "/api/system", headers)
        return json.loads(reply.body)

    overview = run(body)
    assert overview["topic_suggestions"]["paused"]["code"] == "ai_bad_key"
    assert TOPIC_SUGGEST_JOB in [loop["name"] for loop in overview["loops"]]
