# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/topics/suggestions`, on recorded provider answers and a stub
embedder."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from articles import add_item, add_source, hide
from test_digests import set_up_model
from test_summaries import chunks
from test_topics_api import Stub, unit

from feedora.ai.client import Client
from feedora.core.db import db_time, transaction
from feedora.embeddings.vectors import store, to_blob
from feedora.topics import suggestion_routes
from feedora.topics.suggestion_routes import PENDING_KEPT
from feedora.topics.suggestions import DISMISSED_KEPT

pytestmark = pytest.mark.usefixtures("uncentered")


@pytest.fixture(autouse=True)
def no_last_call():
    suggestion_routes._calls.clear()


@pytest.fixture
def send(app, asgi_get):
    async def send(headers, method, path, body=None):
        reply = await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return send


@pytest.fixture
def suggest(send):
    async def suggest(headers):
        """Suggest topics, as the dialog does: the call starts, runs in the
        background, then `GET` says how it went. Answers as one request
        would: 200 and the new suggestions, or the problem's status and
        body."""
        status, problem = await send(headers, "POST", PATH)
        if status != 202:
            return status, problem
        [started] = suggestion_routes._calls.values()
        if started.task is not None:
            await started.task
        _, listed = await send(headers, "GET", PATH)
        call = listed["call"]
        assert call["running"] is False
        if call["error"] is not None:
            assert started.error is not None
            return started.error.status, call["error"]
        return 200, listed["suggestions"][: call["found"]]

    return suggest


NOW = datetime.now(UTC)
PATH = "/api/topics/suggestions"
USAGE = {"prompt_tokens": 900, "completion_tokens": 100}


def answer(*topics, raw=None):
    """A provider answering the topics as JSON, or `raw`; the requests it got
    in `sent`."""
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        text = raw if raw is not None else json.dumps({"topics": list(topics)})
        return httpx2.Response(
            200,
            content=chunks(text, USAGE),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler, sent


def topic(name, belongs=(1, 2, 3), excluded=()):
    return {
        "name": name,
        "description": f"Sur {name}.",
        "keywords": name.lower(),
        "belongs": list(belongs),
        "not": list(excluded),
    }


def news(db, n=4):
    source = add_source(db, "Le Monde")
    return [
        add_item(db, source, i, seen=NOW - timedelta(hours=i), title=f"Titre {i}")
        for i in range(1, n + 1)
    ]


def add_topic(db, name, proto=None):
    with transaction(db):
        [topic_id] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, ?, '', '', 0.15, ?) RETURNING id",
            (name, None if proto is None else to_blob(proto)),
        ).fetchone()
    return topic_id


def add_suggestion(db, name, status="pending", hours=1):
    with transaction(db):
        db.execute(
            "INSERT INTO topic_suggestions (user_id, name, description, keywords,"
            " examples_json, status, automatic, created_at)"
            " VALUES (1, ?, '', '', '[]', ?, 0, ?)",
            (name, status, db_time(NOW - timedelta(hours=hours))),
        )


def stored(db, status="pending"):
    return [
        name
        for [name] in db.execute(
            "SELECT name FROM topic_suggestions WHERE status = ?"
            " ORDER BY created_at DESC, id",
            (status,),
        )
    ]


def test_a_call_stores_and_answers_the_usable_suggestions(app, run, send, suggest):
    handler, sent = answer(
        topic("Climat"),  # a topic's name
        topic("Économie", belongs=(4, 3), excluded=(2, 9)),
        topic("Rugby", belongs=(9,)),  # no headline
    )

    async def body(db, headers):
        ids = news(db)
        add_topic(db, "climat")
        set_up_model(app, handler, price_in=1.0)
        with transaction(db):
            db.execute("UPDATE ai_models SET price_out = 2.0")
        status, found = await suggest(headers)
        _, listed = await send(headers, "GET", PATH)
        usage = db.execute(
            "SELECT task, item_id, automatic, tokens_in FROM llm_usage"
        ).fetchall()
        return ids, status, found, listed, usage

    ids, status, found, listed, usage = run(body)
    assert status == 200
    [suggestion] = found
    assert (suggestion["name"], suggestion["keywords"]) == ("Économie", "économie")
    # Headlines are numbered newest first: 4 is the oldest.
    assert suggestion["examples"] == [
        {"item_id": ids[3], "title": "Titre 4", "belongs": True},
        {"item_id": ids[2], "title": "Titre 3", "belongs": True},
        {"item_id": ids[1], "title": "Titre 2", "belongs": False},
    ]
    # Without the embedding model, no checks.
    assert (suggestion["tagged"], suggestion["similar_to"]) == (None, None)
    assert suggestion["automatic"] is False
    assert listed["suggestions"] == found
    assert listed["uncovered"] == 4
    assert listed["last_call"]["tokens"] == 1_000
    assert listed["last_call"]["cost"] == pytest.approx((900 + 200) / 1e6)
    assert usage == [("topic_suggestions", None, 0, 900)]
    [request] = sent
    prompt = request["messages"][0]["content"]
    assert "1. [Le Monde] Titre 1\n" in prompt and "- climat" in prompt


def test_the_call_runs_on_in_the_background(app, run, send, monkeypatch):
    # A proxy or a sleeping phone may drop the request: the call doesn't
    # depend on it.
    go_on = asyncio.Event()

    async def slow(state, user_id, automatic, priority):
        await go_on.wait()
        return [7, 8]

    monkeypatch.setattr(suggestion_routes, "_suggest", slow)

    async def body(db, headers):
        news(db)
        set_up_model(app, answer()[0])
        started = await send(headers, "POST", PATH)
        _, running = await send(headers, "GET", PATH)
        busy = await send(headers, "POST", PATH)
        go_on.set()
        [call] = suggestion_routes._calls.values()
        assert call.task is not None
        await call.task
        _, done = await send(headers, "GET", PATH)
        return started, running["call"], busy, done["call"]

    started, running, busy, done = run(body)
    assert started == (202, {"running": True, "found": None, "error": None})
    assert running == {"running": True, "found": None, "error": None}
    assert busy[0] == 409 and busy[1]["code"] == "topic_suggestions_busy"
    assert done == {"running": False, "found": 2, "error": None}


def test_a_call_that_fails_says_why_until_the_next(app, run, send, monkeypatch):
    async def broken(state, user_id, automatic, priority):
        raise RuntimeError("bug")

    monkeypatch.setattr(suggestion_routes, "_suggest", broken)

    async def body(db, headers):
        news(db)
        set_up_model(app, answer()[0])
        await send(headers, "POST", PATH)
        [call] = suggestion_routes._calls.values()
        assert call.task is not None
        await call.task
        _, listed = await send(headers, "GET", PATH)
        return listed["call"]

    assert run(body) == {
        "running": False,
        "found": None,
        "error": {
            "code": "internal_error",
            "detail": "The server failed to handle this request.",
            "said": None,
        },
    }


def test_the_prompt_sends_the_taken_names(app, run, send, suggest):
    handler, sent = answer()

    async def body(db, headers):
        news(db, 1)
        add_suggestion(db, "Santé")
        add_suggestion(db, "Budget", "dismissed")
        set_up_model(app, handler)
        return await suggest(headers)

    assert run(body) == (200, [])
    prompt = sent[0]["messages"][0]["content"]
    assert "Names already suggested: Santé; Budget" in prompt


def test_without_an_uncovered_story_or_a_text_model_there_is_no_call(
    app, run, send, suggest
):
    handler, sent = answer(topic("Climat"))

    async def body(db, headers):
        no_model = await suggest(headers)
        set_up_model(app, handler)
        none = await suggest(headers)
        _, listed = await send(headers, "GET", PATH)
        return no_model, none, listed

    no_model, none, listed = run(body)
    assert no_model[0] == 409 and no_model[1]["code"] == "ai_not_configured"
    assert none[0] == 409 and none[1]["code"] == "topic_suggestions_none_uncovered"
    assert listed == {
        "suggestions": [],
        "uncovered": 0,
        "last_call": None,
        "call": {"running": False, "found": None, "error": None},
    }
    assert sent == []


def test_an_unusable_answer_stores_nothing_but_its_usage(app, run, send, suggest):
    handler, _ = answer(raw="Je ne sais pas.")

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        reply = await suggest(headers)
        calls = db.execute("SELECT count(*) FROM llm_usage").fetchone()
        return reply, stored(db), calls

    (status, problem), names, calls = run(body)
    assert status == 502 and problem["code"] == "topic_suggestions_unusable"
    assert names == [] and calls == (1,)


def test_one_call_at_a_time(app, run, send, suggest, monkeypatch):
    monkeypatch.setattr(suggestion_routes, "_running", {1})
    handler, sent = answer(topic("Climat"))

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        return await suggest(headers)

    status, problem = run(body)
    assert status == 409 and problem["code"] == "topic_suggestions_busy"
    assert sent == []


def test_a_failed_call_lets_the_next_one_run(app, run, send, suggest):
    def refusing(request):
        return httpx2.Response(500, json={"error": {"message": "down"}})

    async def body(db, headers):
        news(db)
        set_up_model(app, refusing)
        first = await suggest(headers)
        handler, _ = answer(topic("Climat"))
        app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
        second = await suggest(headers)
        return first, second

    first, second = run(body)
    assert first[0] == 502
    assert second[0] == 200 and [s["name"] for s in second[1]] == ["Climat"]


def test_at_most_20_pending_the_oldest_dismissed(app, run, send, suggest):
    handler, _ = answer(topic("A"), topic("B"), topic("C"))

    async def body(db, headers):
        news(db)
        for n in range(PENDING_KEPT - 1):
            add_suggestion(db, f"Old {n}", hours=n + 1)
        set_up_model(app, handler)
        await suggest(headers)
        return stored(db), stored(db, "dismissed")

    names, dismissed = run(body)
    assert len(names) == PENDING_KEPT
    assert names[:4] == ["A", "B", "C", "Old 0"]
    assert names[-1] == f"Old {PENDING_KEPT - 4}"
    # Pushed out unseen, they aren't suggested again.
    assert sorted(dismissed) == ["Old 17", "Old 18"]


def test_dismiss_keeps_the_name_and_the_last_50(app, run, send, suggest):
    async def body(db, headers):
        for n in range(DISMISSED_KEPT):
            add_suggestion(db, f"D{n}", "dismissed", hours=n + 2)
        add_suggestion(db, "Santé")
        [suggestion_id] = db.execute(
            "SELECT id FROM topic_suggestions WHERE name = 'Santé'"
        ).fetchone()
        status, _ = await send(headers, "DELETE", f"{PATH}/{suggestion_id}")
        missing = await send(headers, "DELETE", f"{PATH}/999")
        _, listed = await send(headers, "GET", PATH)
        return status, missing, listed, stored(db, "dismissed")

    status, missing, listed, dismissed = run(body)
    assert status == 204
    assert missing[0] == 404 and missing[1]["code"] == "not_found"
    assert listed["suggestions"] == []
    assert len(dismissed) == DISMISSED_KEPT
    assert dismissed[0] == "Santé" and f"D{DISMISSED_KEPT - 1}" not in dismissed


def test_another_users_suggestions_are_out_of_reach(app, run, send):
    async def body(db, headers):
        with transaction(db):
            db.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at)"
                " VALUES (2, 'b', 'x', 'user', '2026-11-01T00:00:00Z')"
            )
            db.execute(
                "INSERT INTO topic_suggestions (user_id, name, description,"
                " keywords, examples_json, status, automatic, created_at)"
                " VALUES (2, 'Theirs', '', '', '[]', 'pending', 0, ?)",
                (db_time(NOW),),
            )
        _, listed = await send(headers, "GET", PATH)
        dismissed = await send(headers, "DELETE", f"{PATH}/1")
        return listed, dismissed, stored(db)

    listed, dismissed, names = run(body)
    assert listed["suggestions"] == [] and dismissed[0] == 404
    assert names == ["Theirs"]


def test_an_example_whose_article_is_gone_is_left_out(app, run, send, suggest):
    handler, _ = answer(topic("Climat"))

    async def body(db, headers):
        ids = news(db)
        set_up_model(app, handler)
        await suggest(headers)
        with transaction(db):
            db.execute("DELETE FROM items WHERE id = ?", (ids[0],))
        _, listed = await send(headers, "GET", PATH)
        return ids, listed

    ids, listed = run(body)
    [suggestion] = listed["suggestions"]
    assert [e["item_id"] for e in suggestion["examples"]] == [ids[1], ids[2]]


def test_with_the_model_each_suggestion_gets_its_count_and_near_topic(
    app, run, send, suggest
):
    handler, _ = answer(topic("Climat", belongs=(1, 2)), topic("Rugby", belongs=(3,)))
    stub = Stub({"Climat": unit(1, 0), "Rugby": unit(0, 1)})

    async def body(db, headers):
        ids = news(db)
        vectors = app.state.embeddings.vectors
        # Two recent articles near Climat, one near Rugby, with stored vectors.
        for item_id, vector in zip(
            ids[:3], (unit(1, 0.05), unit(1, 0.1), unit(0.1, 1)), strict=True
        ):
            with transaction(db):
                store(db, item_id, vector)
            vectors.add(item_id, vector)
        weather = add_topic(db, "Météo", proto=unit(1, 0.05))
        app.state.embeddings.embedder = stub
        set_up_model(app, handler)
        _, found = await suggest(headers)
        with transaction(db):
            db.execute("DELETE FROM topics WHERE id = ?", (weather,))
        _, listed = await send(headers, "GET", PATH)
        return weather, found, listed

    weather, found, listed = run(body)
    climate, rugby = found
    # Its definition alone, at the starting threshold, as the preview counts.
    assert climate["tagged"] == 2 and rugby["tagged"] == 1
    assert climate["similar_to"] == {"id": weather, "name": "Météo"}
    assert rugby["similar_to"] is None
    # The topic deleted since, the warning goes.
    assert listed["suggestions"][0]["similar_to"] is None


def test_dismissing_twice_is_not_found(app, run, send, suggest):
    async def body(db, headers):
        add_suggestion(db, "Santé")
        with transaction(db):
            db.execute("UPDATE topic_suggestions SET tagged = 3")
        path = f"{PATH}/1"
        first, _ = await send(headers, "DELETE", path)
        second, _ = await send(headers, "DELETE", path)
        row = db.execute(
            "SELECT name, examples_json, tagged FROM topic_suggestions"
        ).fetchone()
        return first, second, row

    assert run(body) == (204, 404, ("Santé", "[]", None))


def test_an_unusable_answer_lets_the_next_call_run(app, run, send, suggest):
    answers = iter([{"topics": [{"name": "Rugby", "belongs": [99]}]}, None])

    def handler(request):
        found = next(answers) or {"topics": [topic("Climat")]}
        return httpx2.Response(
            200,
            content=chunks(json.dumps(found), USAGE),
            headers={"Content-Type": "text/event-stream"},
        )

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        first = await suggest(headers)
        second = await suggest(headers)
        return first, second

    first, second = run(body)
    assert first[0] == 502 and first[1]["code"] == "topic_suggestions_unusable"
    assert second[0] == 200 and [s["name"] for s in second[1]] == ["Climat"]


class Failing:
    def embed_batch(self, articles):
        raise RuntimeError("out of memory")


def test_a_failed_embedding_stores_the_suggestions_without_checks(
    app, run, send, suggest
):
    handler, _ = answer(topic("Climat"))

    async def body(db, headers):
        news(db)
        app.state.embeddings.embedder = Failing()
        set_up_model(app, handler)
        return await suggest(headers)

    status, [found] = run(body)
    assert status == 200 and (found["tagged"], found["similar_to"]) == (None, None)


def test_a_topic_saved_meanwhile_under_the_name_wins(
    app, run, send, suggest, monkeypatch
):
    handler, _ = answer(topic("Climat"), topic("Rugby"))

    async def body(db, headers):
        async def saving(function, *args):
            # The user saves a topic while the checks embed.
            add_topic(db, "CLIMAT")
            return function(*args)

        monkeypatch.setattr(suggestion_routes, "on_embedding_thread", saving)
        news(db)
        app.state.embeddings.embedder = Stub(
            {"Climat": unit(1, 0), "Rugby": unit(0, 1)}
        )
        set_up_model(app, handler)
        return await suggest(headers)

    status, found = run(body)
    assert status == 200 and [s["name"] for s in found] == ["Rugby"]


def test_tagged_counts_only_recent_visible_articles(app, run, send, suggest):
    handler, _ = answer(topic("Climat", belongs=(1,)))

    async def body(db, headers):
        [recent] = news(db, 1)
        source = add_source(db, "B")
        old = add_item(db, source, 50, seen=NOW - timedelta(days=31))
        hidden = add_item(db, source, 51, seen=NOW)
        hide(db, hidden)
        vectors = app.state.embeddings.vectors
        for item_id in (recent, old, hidden):
            with transaction(db):
                store(db, item_id, unit(1, 0))
            vectors.add(item_id, unit(1, 0))
        app.state.embeddings.embedder = Stub({"Climat": unit(1, 0)})
        set_up_model(app, handler)
        return await suggest(headers)

    _, [found] = run(body)
    assert found["tagged"] == 1


def test_tagged_counts_what_add_would_tag_with_the_ticked_articles(
    app, run, send, suggest
):
    # The ✓ article pulls the prototype its way: Add tags it and its
    # neighbour, where the definition alone would only reach the neighbour.
    handler, _ = answer(topic("Climat", belongs=(1,), excluded=(2,)))

    async def body(db, headers):
        ids = news(db, 3)
        source = add_source(db, "B")
        old = add_item(db, source, 50, seen=NOW - timedelta(days=31))
        vectors = app.state.embeddings.vectors
        for item_id, vector in zip(
            [*ids, old],
            (unit(0, 1), unit(-1, 0), unit(0.1, 1), unit(0, -1)),
            strict=True,
        ):
            with transaction(db):
                store(db, item_id, vector)
            vectors.add(item_id, vector)
        app.state.embeddings.embedder = Stub({"Climat": unit(1, 0)})
        set_up_model(app, handler)
        return await suggest(headers)

    _, [found] = run(body)
    assert found["tagged"] == 2


def test_an_automatic_call_is_marked_automatic(app, run):
    handler, _ = answer(topic("Climat"))

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        await suggestion_routes.suggest(app.state, 1, automatic=True)
        return (
            db.execute("SELECT automatic FROM topic_suggestions").fetchall(),
            db.execute("SELECT automatic FROM llm_usage").fetchall(),
        )

    assert run(body) == ([(1,)], [(1,)])
