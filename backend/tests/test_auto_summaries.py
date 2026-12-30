# SPDX-License-Identifier: AGPL-3.0-only

"""Automatic summaries on recorded provider responses: which articles, in what
order, and when the loop pauses."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import articles
import httpx2
import pytest
from articles import add_item, hide, set_state, set_text

from feedora.ai.auto_summaries import MIN_CHARS, AutoSummaryLoop
from feedora.ai.client import Client, ProviderError
from feedora.ai.limits import Priority
from feedora.core.db import db_time, transaction
from feedora.core.jobs import ExplainedError
from feedora.core.settings import SettingsChange, save_settings

FIXTURES = Path(__file__).parent / "fixtures" / "ai"
LONG = "Une phrase sur la loi votée mardi au parlement. " * 40
SHORT = "Trop court pour un résumé. " * 10


def recorded(path):
    return (FIXTURES / path).read_bytes()


def answering(requests=None, status=200, body=None, headers=None):
    """The provider: the recorded OpenAI stream, or `status` with `body`."""

    def handler(request):
        if requests is not None:
            requests.append(json.loads(request.content))
        if status != 200:
            return httpx2.Response(status, content=body or b"{}", headers=headers)
        return httpx2.Response(
            200,
            content=recorded("streams/openai.txt"),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler


def set_up(app, db, handler):
    """A provider and a text model on it."""
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model)"
            " VALUES ('text', ?, 'gpt-4.1-mini')",
            (provider_id,),
        )
    return AutoSummaryLoop(app.state)


def add_source(db, on=True):
    """A source with Summarize new articles automatically `on`."""
    source_id = articles.add_source(db)
    db.execute("UPDATE sources SET auto_summaries = ? WHERE id = ?", (on, source_id))
    return source_id


def article(db, source, n, score=0.9, text=LONG, days=0, published=None):
    item_id = add_item(
        db,
        source,
        n,
        seen=datetime.now(UTC) - timedelta(days=days, minutes=n),
        published=published,
    )
    set_text(db, item_id, text)
    if score is not None:
        db.execute(
            "INSERT INTO item_scores VALUES (1, ?, ?, ?, 0, 0)", (item_id, score, score)
        )
    return item_id


def summarized(db):
    """The articles summarized, in order, by their usage rows."""
    return [
        item_id
        for [item_id] in db.execute(
            "SELECT item_id FROM llm_usage WHERE task = 'summary' ORDER BY id"
        )
    ]


async def until_idle(loop):
    for _ in range(20):
        done = await loop.run_pass()
        if done.next_check != 0:
            return done
    raise AssertionError("never idle")


def test_the_eligible_articles_best_first_one_per_story(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        source = add_source(db)
        best = article(db, source, 1, 0.9)
        good = article(db, source, 2, 0.8)
        # A story: its score is its best member's, its summary the longer one's.
        lead = article(db, source, 3, 0.85, text=LONG)
        longer = article(db, source, 4, 0.7, text=LONG * 2)
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?)", (lead, lead, longer)
        )
        # Written in another output language: it counts too.
        french = article(db, source, 5, 0.6)
        db.execute(
            "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
            " text_hash, shortened, created_at) VALUES (?, 'article', 'fr',"
            " 'Résumé', 'm', 'h', NULL, 0, '2026-11-01T10:00:00Z')",
            (french,),
        )
        read = article(db, source, 6, 0.95)
        set_state(db, read, read_at=datetime.now(UTC))
        # No top-25% floor: a low score and none go last.
        low = article(db, source, 7, 0.4)
        unscored = article(db, source, 8, None)
        article(db, source, 9, 0.9, text=SHORT)
        english = article(db, source, 10, 0.9)
        db.execute(
            # Written at another detail level: it still counts, nothing is
            # summarized again for a new level.
            "INSERT INTO summaries (item_id, kind, lang, detail, text, model,"
            " prompt_hash, text_hash, shortened, created_at) VALUES (?, 'article',"
            " 'en', 'long', 'Summary', 'm', 'h', NULL, 0, '2026-11-01T10:00:00Z')",
            (english,),
        )
        article(db, source, 11, 0.99, days=8)
        # Arrived now, but published 8 days ago: a new feed's back catalog.
        article(db, source, 13, 0.99, published=datetime.now(UTC) - timedelta(days=8))
        hide(db, article(db, source, 12, 0.99))
        # A source with the switch off: left out, unless a source with it on
        # brought the article too.
        off = add_source(db, on=False)
        article(db, off, 14, 0.99)
        both = article(db, off, 15, 0.7)
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " SELECT ?, ?, 'both', first_seen_at FROM items WHERE id = ?",
            (both, source, both),
        )
        first = await loop.run_pass()
        skipped = loop.skipped
        await until_idle(loop)
        actions = db.execute(
            "SELECT count(*) FROM item_state WHERE ai_action_at IS NOT NULL"
        ).fetchone()
        expected = (best, longer, good, both, low, unscored)
        return expected, first, skipped, summarized(db), actions

    expected, first, skipped, done, [actions] = run(body)
    assert done == list(expected)
    assert first.backlog == 5
    assert skipped == {
        "failed": 0,
        "read": 1,
        "summarized": 2,
        "same_story": 1,
        "too_short": 1,
        "too_long": 0,
    }
    # Never a ranking signal.
    assert actions == 0


def test_the_summaries_are_stored_in_the_output_language(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        item = article(db, add_source(db), 1)
        await until_idle(loop)
        row = db.execute(
            "SELECT lang, text, model FROM summaries WHERE item_id = ?", (item,)
        ).fetchone()
        usage = db.execute(
            "SELECT task, item_id, tokens_in > 0 FROM llm_usage"
        ).fetchall()
        return item, requests, row, usage

    item, requests, (lang, text, model), usage = run(body)
    assert len(requests) == 1
    assert "English (en)" in requests[0]["messages"][0]["content"]
    assert (lang, model) == ("en", "gpt-4.1-mini")
    assert text
    assert usage == [("summary", item, 1)]


@pytest.mark.parametrize("state", ["off", "no model"])
def test_nothing_runs_off_or_without_a_text_model(run, app, state):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        if state == "no model":
            db.execute("DELETE FROM ai_models")
        article(db, add_source(db, on=state != "off"), 1)
        done = await loop.run_pass()
        return requests, done

    requests, done = run(body)
    assert requests == []
    assert done.next_check is None


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (402, recorded("errors/openrouter-credits.json"), "ai_spending_limit"),
        (401, b'{"error": {"message": "Invalid key"}}', "ai_bad_key"),
    ],
)
def test_a_permanent_error_pauses_until_the_model_changes(run, app, status, body, code):
    async def run_body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests, status, body))
        source = add_source(db)
        article(db, source, 1)
        article(db, source, 2)
        paused = await loop.run_pass()
        again = await loop.run_pass()
        calls = len(requests)
        reason = loop.paused.code if loop.paused else None
        db.execute("UPDATE ai_models SET model = 'gpt-4.1'")
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        await until_idle(loop)
        return paused, again, calls, reason, loop.paused, summarized(db)

    paused, again, calls, named, after, done = run(run_body)
    assert named == code
    assert (paused.next_check, again.next_check) == (None, None)
    # One call, then none until the model changed.
    assert calls == 1
    assert after is None
    assert len(done) == 2


def test_a_rate_limit_waits_for_the_provider(run, app):
    async def body(db, headers):
        loop = set_up(
            app,
            db,
            answering(status=429, body=b"{}", headers={"Retry-After": "30"}),
        )
        article(db, add_source(db), 1)
        return await loop.run_pass(), loop.paused

    done, paused = run(body)
    assert (done.next_check, done.backlog, paused) == (30, 1, None)


def test_an_unusable_answer_leaves_the_article_out(run, app):
    async def body(db, headers):
        empty = httpx2.Response(
            200,
            content=b'data: {"choices": [{"delta": {"content": ""},'
            b' "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n',
            headers={"Content-Type": "text/event-stream"},
        )
        loop = set_up(app, db, lambda request: empty)
        source = add_source(db)
        first = article(db, source, 1, 0.9)
        second = article(db, source, 2, 0.8)
        await loop.run_pass()
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        await until_idle(loop)
        return first, second, summarized(db), loop.paused

    first, second, done, paused = run(body)
    # Its call was paid for; the next article went on.
    assert done == [first, second]
    assert paused is None


def test_a_server_error_fails_the_pass(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering(status=503))
        article(db, add_source(db), 1)
        with pytest.raises(ProviderError) as failed:
            await loop.run_pass()
        return failed.value.code, loop.paused

    assert run(body) == ("ai_unreachable", None)


def test_a_wake_doesnt_cut_the_wait_after_a_failure(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests, status=503))
        article(db, add_source(db), 1)
        with pytest.raises(ProviderError):
            await loop.run_pass()
        woken = await loop.run_pass()
        calls = len(requests)
        # Resume ends the wait, and so does another model.
        loop.resume()
        with pytest.raises(ProviderError):
            await loop.run_pass()
        db.execute("UPDATE ai_models SET model = 'gpt-4.1'")
        with pytest.raises(ProviderError):
            await loop.run_pass()
        return woken, calls, len(requests)

    woken, calls, after = run(body)
    assert 50 < woken.next_check <= 60
    assert (woken.backlog, woken.ran) == (1, False)
    assert (calls, after) == (1, 3)


def too_long(requests=None):
    body = b'{"error": {"message": "maximum context length is 8192 tokens"}}'
    return answering(requests, status=400, body=body)


def test_a_prompt_too_long_for_the_model_leaves_only_its_article_out(run, app):
    async def body(db, headers):
        loop = set_up(app, db, too_long())
        source = add_source(db)
        article(db, source, 1, 0.9)
        second = article(db, source, 2, 0.8)
        await loop.run_pass()
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        await until_idle(loop)
        return second, summarized(db), loop.paused, loop.skipped["failed"]

    second, done, paused, failed = run(body)
    assert (done, paused, failed) == ([second], None, 1)


def test_three_prompts_too_long_in_a_row_pause(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, too_long(requests))
        source = add_source(db)
        for n in range(1, 6):
            article(db, source, n)
        await until_idle(loop)
        return len(requests), loop.paused.code if loop.paused else None

    assert run(body) == (3, "ai_too_long")


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE sources SET auto_summaries = 0",
        "UPDATE items SET text_hash = 'other'",
        "UPDATE ai_models SET model = 'gpt-4.1'",
        "INSERT INTO item_state (user_id, item_id, read_at)"
        " VALUES (1, 1, '2026-12-01T00:00:00Z')",
        "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
        " shortened, created_at)"
        " VALUES (1, 'article', 'en', 'S', 'm', 'h', 0, '2026-12-01T00:00:00Z')",
        None,
    ],
)
def test_a_summary_no_longer_wanted_once_its_turn_comes_isnt_sent(run, app, change):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        assert article(db, add_source(db), 1) == 1
        limits = app.state.ai_client.limits
        async with limits.slot(1, Priority.USER), limits.slot(1, Priority.USER):
            waiting = asyncio.create_task(loop.run_pass())
            await asyncio.sleep(0)
            if change:
                db.execute(change)
        done = await waiting
        return len(requests), done.next_check, len(summarized(db))

    sent = 0 if change else 1
    assert run(body) == (sent, 0, sent)


def test_a_summary_asked_for_meanwhile_stays(run, app):
    async def body(db, headers):
        answer = answering()

        def handler(request):
            # Stored while the automatic one is being written.
            db.execute(
                "INSERT INTO summaries (item_id, kind, lang, detail, text, model,"
                " prompt_hash, shortened, created_at)"
                " VALUES (1, 'article', 'en', 'long', 'Asked for', 'm', 'h', 0,"
                " '2026-12-01T00:00:00Z')"
            )
            return answer(request)

        loop = set_up(app, db, handler)
        assert article(db, add_source(db), 1) == 1
        await until_idle(loop)
        stored = db.execute("SELECT text, detail FROM summaries").fetchall()
        # Paid all the same.
        return stored, summarized(db)

    assert run(body) == ([("Asked for", "long")], [1])


def test_a_call_that_cant_be_counted_makes_the_loop_wait(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        source = add_source(db)
        for n in range(1, 4):
            article(db, source, n)
        db.execute(
            "CREATE TEMP TRIGGER uncounted BEFORE INSERT ON llm_usage"
            " BEGIN SELECT RAISE(ABORT, 'no'); END"
        )
        with pytest.raises(ExplainedError):
            await loop.run_pass()
        woken = await loop.run_pass()
        [stored] = db.execute("SELECT count(*) FROM summaries").fetchone()
        return len(requests), woken.next_check, stored

    calls, wait, stored = run(body)
    # The summary paid for is kept.
    assert (calls, stored) == (1, 1)
    assert wait > 50


@pytest.mark.parametrize(
    ("change", "wakes"),
    [
        ({"automatic_summaries_per_day": 50}, ["auto-summary"]),
        # Nothing summarized is due again in another language.
        ({"ai_output_language": "interface"}, []),
        ({"automatic_language": "fr"}, []),
    ],
)
def test_a_new_daily_limit_wakes_the_loop(run, app, asgi_get, change, wakes):
    async def body(db, headers):
        woken = []
        app.state.jobs.wake = woken.append
        reply = await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=json.dumps(change).encode(),
        )
        return reply.status, woken

    assert run(body) == (200, wakes)


def test_a_new_language_summarizes_only_new_articles(run, app):
    """Opening Feedora in a browser of another language paid for the whole week's
    summaries again."""

    async def body(db, headers):
        loop = set_up(app, db, answering())
        source = add_source(db)
        article(db, source, 1)
        await until_idle(loop)
        save_settings(db, 1, SettingsChange(automatic_language="fr"))
        article(db, source, 2)
        await until_idle(loop)
        return db.execute(
            "SELECT item_id, lang FROM summaries ORDER BY item_id"
        ).fetchall()

    assert run(body) == [(1, "en"), (2, "fr")]


def test_the_rules_hold_at_their_edges(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        source = add_source(db)
        just_long = article(db, source, 2, 0.9, text="x" * MIN_CHARS)
        article(db, source, 3, 0.9, text="x" * (MIN_CHARS - 1))
        # A story another member of which has its summary.
        done = article(db, source, 4, 0.9)
        sibling = article(db, source, 5, 0.9)
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?)", (done, done, sibling)
        )
        db.execute(
            "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
            " text_hash, shortened, created_at) VALUES (?, 'article', 'en',"
            " 'Summary', 'm', 'h', NULL, 0, '2026-11-01T10:00:00Z')",
            (done,),
        )
        found = loop._eligible()
        return just_long, found, loop.skipped

    just_long, found, skipped = run(body)
    assert found == [(1, just_long)]
    assert skipped == {
        "failed": 0,
        "read": 0,
        "summarized": 2,
        "same_story": 0,
        "too_short": 1,
        "too_long": 0,
    }


def test_an_article_too_long_to_send_unasked_is_left_out(run, app):
    """Over the size Summarize asks about first. The next one goes on, and a
    shorter text or a lower limit lets it in."""

    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        db.execute("UPDATE ai_models SET max_input_tokens = 400000")
        source = add_source(db)
        big = article(db, source, 1, 0.9, text=LONG * 100)
        small = article(db, source, 2, 0.8)
        await until_idle(loop)
        first = summarized(db), loop.skipped["too_long"], len(requests)
        set_text(db, big, LONG)
        await until_idle(loop)
        return big, small, first, summarized(db), loop.skipped["too_long"]

    big, small, first, done, skipped = run(body)
    assert first == ([small], 1, 1)
    assert done == [small, big]
    assert skipped == 0


def test_a_lower_limit_lets_a_long_article_in_shortened(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        db.execute("UPDATE ai_models SET max_input_tokens = 400000")
        big = article(db, add_source(db), 1, text=LONG * 100)
        await until_idle(loop)
        before = summarized(db)
        db.execute("UPDATE ai_models SET max_input_tokens = 32000")
        await until_idle(loop)
        return big, before, summarized(db)

    big, before, after = run(body)
    assert (before, after) == ([], [big])


def test_an_answer_cut_short_leaves_the_article_out(run, app):
    async def body(db, headers):
        cut = httpx2.Response(
            200,
            content=b'data: {"choices": [{"delta": {"content": "Le d"},'
            b' "finish_reason": "length"}]}\n\ndata: [DONE]\n\n',
            headers={"Content-Type": "text/event-stream"},
        )
        loop = set_up(app, db, lambda request: cut)
        item = article(db, add_source(db), 1)
        first = await loop.run_pass()
        again = await loop.run_pass()
        stored = db.execute("SELECT count(*) FROM summaries").fetchone()
        return item, first, again, stored, summarized(db)

    item, first, again, [stored], done = run(body)
    assert (first.next_check, again.next_check) == (0, None)
    # Paid once, never again.
    assert (stored, done) == (0, [item])


def test_a_model_setting_change_wakes_the_loop(run, app, asgi_get):
    async def body(db, headers):
        set_up(app, db, answering())
        woken = []
        app.state.jobs.wake = woken.append
        reply = await asgi_get(
            app,
            "/api/ai/models/text",
            {**headers, "content-type": "application/json"},
            method="PUT",
            content=json.dumps({"provider_id": 1, "model": "gpt-4.1"}).encode(),
        )
        return reply.status, woken

    assert run(body) == (200, ["auto-summary"])


def cutting():
    """Every answer cut short."""
    return lambda request: httpx2.Response(
        200,
        content=b'data: {"choices": [{"delta": {"content": "Le d"},'
        b' "finish_reason": "length"}]}\n\ndata: [DONE]\n\n',
        headers={"Content-Type": "text/event-stream"},
    )


def test_three_unusable_answers_in_a_row_pause_until_the_model_changes(run, app):
    async def body(db, headers):
        loop = set_up(app, db, cutting())
        source = add_source(db)
        items = [article(db, source, n, 0.9 - n / 100) for n in range(1, 6)]
        await until_idle(loop)
        calls = summarized(db)
        paused = loop.paused.code if loop.paused else None
        skipped = loop.skipped["failed"]
        db.execute("UPDATE ai_models SET extra_json = '{}'")
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        await until_idle(loop)
        return items, calls, paused, skipped, loop.paused, summarized(db)

    items, calls, paused, skipped, after, done = run(body)
    # Three paid calls, not five.
    assert calls == items[:3]
    assert paused == "ai_unusable_answers"
    assert skipped == 3
    # The new setting tries the failed articles again.
    assert after is None
    assert sorted(done[3:]) == sorted(items)


def test_a_stored_summary_resets_the_count_of_unusable_answers(run, app):
    async def body(db, headers):
        answers = iter(["cut", "cut", "good", "cut", "cut", "good"])

        def handler(request):
            if next(answers) == "cut":
                return cutting()(request)
            return answering()(request)

        loop = set_up(app, db, handler)
        source = add_source(db)
        for n in range(1, 7):
            article(db, source, n, 0.9 - n / 100)
        await until_idle(loop)
        return loop.paused, len(summarized(db)), loop.skipped["failed"]

    assert run(body) == (None, 6, 4)


def test_a_setting_change_tries_the_failed_articles_again(run, app):
    async def body(db, headers):
        loop = set_up(app, db, cutting())
        source = add_source(db)
        first = article(db, source, 1, 0.9)
        second = article(db, source, 2, 0.8)
        await loop.run_pass()
        await loop.run_pass()
        # Two cut answers: not paused, both left out.
        before = (loop.paused, loop.skipped["failed"])
        db.execute("UPDATE ai_models SET extra_json = '{}'")
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        await until_idle(loop)
        return first, second, before, summarized(db)

    first, second, before, done = run(body)
    assert before == (None, 2)
    assert done == [first, second, first, second]


# The daily limit

DAILY_LIMIT = 50  # The default.


def used(db, ago, automatic=True, task="summary"):
    """A call `ago` back, automatic or asked for."""
    db.execute(
        "INSERT INTO llm_usage (task, model, tokens_in, tokens_out, created_at,"
        " automatic) VALUES (?, 'm', 1, 1, ?, ?)",
        (task, db_time(datetime.now(UTC) - ago), automatic),
    )


def test_an_automatic_call_is_recorded_as_one(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        article(db, add_source(db), 1)
        await until_idle(loop)
        return db.execute("SELECT automatic FROM llm_usage").fetchall()

    assert run(body) == [(1,)]


def test_the_daily_limit_waits_for_the_oldest_call_to_age_out(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        article(db, add_source(db), 1)
        # The oldest of the last DAILY_LIMIT went 23 hours ago.
        used(db, timedelta(hours=23))
        for minutes in range(DAILY_LIMIT - 1):
            used(db, timedelta(minutes=minutes))
        # Older than a day, or asked for: they don't count.
        used(db, timedelta(hours=25))
        used(db, timedelta(minutes=1), automatic=False)
        # Another automatic task has its own rules.
        used(db, timedelta(minutes=1), task="topic_suggestions")
        done = await loop.run_pass()
        return requests, done, loop.limited_until

    requests, done, until = run(body)
    assert requests == []
    assert done.backlog == 1
    assert 3500 < done.next_check <= 3600
    assert timedelta(minutes=59) < until - datetime.now(UTC) <= timedelta(hours=1)


def test_under_the_daily_limit_the_calls_go_on(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        article(db, add_source(db), 1)
        for minutes in range(DAILY_LIMIT - 1):
            used(db, timedelta(minutes=minutes))
        await until_idle(loop)
        return loop.limited_until, len(summarized(db))

    # The one call left today.
    assert run(body) == (None, DAILY_LIMIT)


def test_calls_older_than_a_day_leave_the_daily_limit(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        article(db, add_source(db), 1)
        for minutes in range(DAILY_LIMIT - 1):
            used(db, timedelta(minutes=minutes))
        for hours in (25, 30):
            used(db, timedelta(hours=hours))
        await until_idle(loop)
        return loop.limited_until, len(summarized(db))

    assert run(body) == (None, DAILY_LIMIT + 2)


def test_the_daily_limit_shows_only_while_the_loop_would_call(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        article(db, add_source(db), 1)
        for minutes in range(DAILY_LIMIT):
            used(db, timedelta(minutes=minutes))
        await loop.run_pass()
        limited = loop.limited_until is not None
        # The text model removed meanwhile.
        db.execute("DELETE FROM ai_models")
        await loop.run_pass()
        return limited, loop.limited_until

    assert run(body) == (True, None)


def test_resume_ends_a_pause(run, app, asgi_get):
    async def body(db, headers):
        loop = set_up(app, db, answering(status=402, body=b"{}"))
        app.state.auto_summaries = loop
        woken = []
        app.state.jobs.wake = woken.append
        article(db, add_source(db), 1)
        await loop.run_pass()
        paused = loop.paused is not None
        # Credit topped up, then Resume on the System page.
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering()))
        reply = await asgi_get(
            app, "/api/system/auto-summaries/resume", headers, method="POST"
        )
        await until_idle(loop)
        return paused, reply.status, woken, loop.paused, len(summarized(db))

    assert run(body) == (True, 204, ["auto-summary"], None, 1)


@pytest.mark.parametrize(("on", "woken"), [(True, ["auto-summary"]), (False, [])])
def test_turning_a_source_on_wakes_the_loop(run, app, asgi_get, on, woken):
    async def body(db, headers):
        app.state.jobs.wake = (calls := []).append
        source = add_source(db, on=not on)
        reply = await asgi_get(
            app,
            f"/api/sources/{source}",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=json.dumps({"auto_summaries": on}).encode(),
        )
        stored = db.execute(
            "SELECT auto_summaries FROM sources WHERE id = ?", (source,)
        ).fetchone()
        return reply.status, json.loads(reply.body)["auto_summaries"], stored, calls

    assert run(body) == (200, on, (int(on),), woken)


def test_the_daily_limit_is_the_setting(run, app):
    async def body(db, headers):
        requests = []
        loop = set_up(app, db, answering(requests))
        db.execute(
            "INSERT INTO settings (user_id, key, value_json)"
            " VALUES (NULL, 'automatic_summaries_per_day', '5')"
        )
        article(db, add_source(db), 1)
        for minutes in range(5):
            used(db, timedelta(minutes=minutes))
        limited = await loop.run_pass()
        db.execute(
            "UPDATE settings SET value_json = '10'"
            " WHERE key = 'automatic_summaries_per_day'"
        )
        await until_idle(loop)
        return limited.next_check > 3600, requests

    held, requests = run(body)
    assert held
    assert len(requests) == 1


def test_no_daily_limit_lets_every_call_go(run, app):
    async def body(db, headers):
        loop = set_up(app, db, answering())
        db.execute(
            "INSERT INTO settings (user_id, key, value_json)"
            " VALUES (NULL, 'automatic_summaries_per_day', '0')"
        )
        article(db, add_source(db), 1)
        for minutes in range(100):
            used(db, timedelta(minutes=minutes))
        await until_idle(loop)
        return loop.limited_until, len(summarized(db))

    assert run(body) == (None, 101)
