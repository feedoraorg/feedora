# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import contextlib
import json
from datetime import timedelta

import httpx2
import pytest
from articles import NOW, add_item, add_source, hide, set_text
from test_summaries import TEXT, chunks

from feedora.ai.client import Client
from feedora.core.db import transaction

SSE = {"Content-Type": "text/event-stream"}


class Provider:
    """Answers each call with the next of `answers`, and keeps the requests."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request):
        self.requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            content=chunks(self.answers.pop(0), {"prompt_tokens": 500}),
            headers=SSE,
        )


def set_up(app, handler, *, text_model="text-model", chat_model=None, limit=None):
    db = app.state.db.writer
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, max_input_tokens)"
            " VALUES ('text', ?, ?, ?)",
            (provider_id, text_model, limit),
        )
        if chat_model:
            db.execute(
                "INSERT INTO ai_models (kind, provider_id, model, max_input_tokens)"
                " VALUES ('chat', ?, ?, ?)",
                (provider_id, chat_model, limit),
            )
    item = add_item(db, add_source(db), 1, title="La loi")
    set_text(db, item, TEXT)
    return item


async def post(app, headers, item_id, body, *, leave_after=None):
    """POSTs to the chat; with `leave_after`, the client disconnects once that
    many body chunks have come. Returns the status and the events, or the
    problem."""
    path = f"/api/items/{item_id}/chat"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"feedora.example.com"),
            (b"content-type", b"application/json"),
            *((k.encode(), v.encode()) for k, v in headers.items()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8080),
    }
    sent, left, requested = [], asyncio.Event(), False

    async def receive():
        nonlocal requested
        if requested:
            await left.wait()
            return {"type": "http.disconnect"}
        requested = True
        return {
            "type": "http.request",
            "body": json.dumps(body).encode(),
            "more_body": False,
        }

    async def send(message):
        sent.append(message)
        if leave_after is None:
            return
        # Counted only here: a long answer comes in thousands of chunks.
        if sum(1 for m in sent if m.get("body")) >= leave_after:
            left.set()

    await app(scope, receive, send)
    start, *rest = sent
    data = b"".join(message.get("body", b"") for message in rest)
    if (
        dict(start["headers"])
        .get(b"content-type", b"")
        .startswith(b"text/event-stream")
    ):
        found = []
        for block in data.decode().split("\n\n"):
            if block:
                fields = dict(line.split(": ", 1) for line in block.splitlines())
                found.append((fields["event"], json.loads(fields["data"])))
        return start["status"], found
    return start["status"], json.loads(data)


def turn(index, question):
    """The turn an edit or a regeneration replaces."""
    return {"replaces": {"index": index, "question": question}}


async def ask(app, headers, item_id, question):
    status, answer = await post(
        app, headers, item_id, {"action": "ask", "question": question}
    )
    assert status == 200, answer
    return answer


async def conversation(app, asgi_get, headers, item_id):
    reply = await asgi_get(app, f"/api/items/{item_id}/chat", headers)
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def turns(chat):
    return [(m["role"], m["content"]) for m in chat["messages"]]


def test_three_turns_are_stored_and_sent(app, run, asgi_get):
    provider = Provider("Mardi.", "En 2027.", "Oui.")

    async def body(db, headers):
        item = set_up(app, provider)
        await ask(app, headers, item, "Quand ?")
        await ask(app, headers, item, "Et la loi ?")
        answer = await ask(app, headers, item, "Vraiment ?")
        return answer, await conversation(app, asgi_get, headers, item)

    answer, chat = run(body)
    assert "".join(d["text"] for e, d in answer if e == "delta") == "Oui."
    event, done = answer[-1]
    assert event == "done"
    assert done["index"] == 5
    assert done["message"]["content"] == "Oui."
    assert done["message"]["status"] == "done"
    assert done["message"]["model"] == "text-model"
    # Each answer keeps the language it was asked in.
    assert [m["lang"] for m in chat["messages"]] == [None, "en"] * 3
    assert turns(chat) == [
        ("user", "Quand ?"),
        ("assistant", "Mardi."),
        ("user", "Et la loi ?"),
        ("assistant", "En 2027."),
        ("user", "Vraiment ?"),
        ("assistant", "Oui."),
    ]
    assert chat["text_changed"] is False
    # The instructions and the article first, then the whole conversation.
    last = provider.requests[-1]["messages"]
    assert last[0]["role"] == "system"
    assert "Elle entre en vigueur" in last[0]["content"]
    assert [(m["role"], m["content"]) for m in last[1:]] == turns(chat)[:-1]


def test_inline_reasoning_is_left_out_of_the_answer(app, run, asgi_get):
    provider = Provider("<think>Short question.</think>Mardi.")

    async def body(db, headers):
        item = set_up(app, provider)
        answer = await ask(app, headers, item, "Quand ?")
        return answer[-1], await conversation(app, asgi_get, headers, item)

    (event, done), chat = run(body)
    assert event == "done"
    assert done["message"]["content"] == "Mardi."
    assert turns(chat) == [("user", "Quand ?"), ("assistant", "Mardi.")]


def test_the_chat_model_is_used_when_set(app, run):
    provider = Provider("Oui.")

    async def body(db, headers):
        item = set_up(app, provider, chat_model="chat-model")
        return await ask(app, headers, item, "Quand ?")

    answer = run(body)
    assert provider.requests[0]["model"] == "chat-model"
    assert answer[-1][1]["message"]["model"] == "chat-model"


def test_the_summary_is_part_of_the_context(app, run):
    provider = Provider("Oui.")

    async def body(db, headers):
        item = set_up(app, provider)
        with transaction(db):
            db.execute(
                "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
                " shortened, created_at) VALUES (?, 'article', 'en', 'Le TL;DR.',"
                " 'm', 'h', 0, '2026-11-10T10:00:00Z')",
                (item,),
            )
        await ask(app, headers, item, "Quand ?")

    run(body)
    assert "Le TL;DR." in provider.requests[0]["messages"][0]["content"]


def test_the_storys_other_articles_follow_the_article(app, run):
    """Closest first (first seen first without vectors), with their sources;
    hidden ones and ones without a text are left out."""
    provider = Provider("Oui.")

    async def body(db, headers):
        item = set_up(app, provider)
        other = add_source(db, "Other")
        early = add_item(db, other, 10, seen=NOW - timedelta(hours=2), title="Tôt")
        late = add_item(db, other, 11, seen=NOW - timedelta(hours=1), title="Tard")
        hidden = add_item(db, other, 12, title="Caché")
        textless = add_item(db, other, 13, title="Sans texte")
        set_text(db, early, "Le texte tôt.")
        set_text(db, late, "Le texte tard.")
        set_text(db, hidden, "Le texte caché.")
        hide(db, hidden)
        alone = add_item(db, other, 14, title="Seul")
        set_text(db, alone, "Le texte seul.")
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?, ?, ?, ?)",
            (item, item, early, late, hidden, textless),
        )
        await ask(app, headers, item, "Quand ?")

    run(body)
    system = provider.requests[0]["messages"][0]["content"]
    assert "<story>\n# Tôt\nFrom Other\n\nLe texte tôt.\n</story>" in system
    assert system.index("Elle entre en vigueur") < system.index("Le texte tôt.")
    assert system.index("Le texte tôt.") < system.index("Le texte tard.")
    assert "Caché" not in system
    assert "Sans texte" not in system
    assert "Seul" not in system


def test_stop_keeps_the_partial_answer(app, run, asgi_get):
    closed = asyncio.Event()

    async def endless():
        try:
            while True:
                yield b'data: {"choices":[{"delta":{"content":"Mot "}}]}\n\n'
                await asyncio.sleep(0.01)
        finally:
            closed.set()

    def handler(request):
        return httpx2.Response(200, content=endless(), headers=SSE)

    async def body(db, headers):
        item = set_up(app, handler)
        await post(
            app, headers, item, {"action": "ask", "question": "Q"}, leave_after=3
        )
        await asyncio.wait_for(closed.wait(), 1)
        usage = db.execute("SELECT task, item_id FROM llm_usage").fetchall()
        return item, await conversation(app, asgi_get, headers, item), usage

    item, chat, usage = run(body)
    [question, answer] = chat["messages"]
    assert question["content"] == "Q"
    assert answer["status"] == "stopped"
    assert answer["content"].startswith("Mot ")
    assert usage == [("chat", item)]


def test_regenerate_replaces_only_the_last_answer(app, run, asgi_get):
    provider = Provider("A1", "A2", "A2 bis")

    async def body(db, headers):
        item = set_up(app, provider)
        await ask(app, headers, item, "Q1")
        await ask(app, headers, item, "Q2")
        status, _ = await post(
            app, headers, item, {"action": "regenerate", **turn(2, "Q2")}
        )
        assert status == 200
        return await conversation(app, asgi_get, headers, item)

    chat = run(body)
    assert turns(chat) == [
        ("user", "Q1"),
        ("assistant", "A1"),
        ("user", "Q2"),
        ("assistant", "A2 bis"),
    ]
    sent = provider.requests[-1]["messages"][1:]
    assert [m["content"] for m in sent] == ["Q1", "A1", "Q2"]


def test_edit_replaces_the_last_question_and_its_answer(app, run, asgi_get):
    provider = Provider("A1", "A2", "A2 new")

    async def body(db, headers):
        item = set_up(app, provider)
        await ask(app, headers, item, "Q1")
        await ask(app, headers, item, "Q2")
        status, _ = await post(
            app,
            headers,
            item,
            {"action": "edit", "question": "Q2 new", **turn(2, "Q2")},
        )
        assert status == 200
        return await conversation(app, asgi_get, headers, item)

    chat = run(body)
    assert turns(chat) == [
        ("user", "Q1"),
        ("assistant", "A1"),
        ("user", "Q2 new"),
        ("assistant", "A2 new"),
    ]


@pytest.mark.parametrize("change", [{"action": "edit", "question": "Q1 new"}, None])
def test_another_tab_s_newer_turn_is_never_replaced(app, run, asgi_get, change):
    provider = Provider("A1", "A2")
    asked = change or {"action": "regenerate"}

    async def body(db, headers):
        item = set_up(app, provider)
        await ask(app, headers, item, "Q1")
        # The page still shows Q1 last.
        await ask(app, headers, item, "Q2")
        stale = await post(app, headers, item, {**asked, **turn(0, "Q1")})
        # As many turns, but another question in the last one.
        other = await post(app, headers, item, {**asked, **turn(2, "Q1")})
        return stale, other, await conversation(app, asgi_get, headers, item)

    *refused, chat = run(body)
    assert [(status, problem["code"]) for status, problem in refused] == [
        (409, "chat_changed")
    ] * 2
    assert turns(chat) == [
        ("user", "Q1"),
        ("assistant", "A1"),
        ("user", "Q2"),
        ("assistant", "A2"),
    ]
    # Refused before a call.
    assert len(provider.requests) == 2


def test_regenerate_or_edit_needs_an_answer(app, run):
    async def body(db, headers):
        item = set_up(app, Provider())
        regenerate = await post(
            app, headers, item, {"action": "regenerate", **turn(0, "Q")}
        )
        edit = await post(
            app, headers, item, {"action": "edit", "question": "Q", **turn(0, "Q")}
        )
        return regenerate, edit

    (status, problem), (edit_status, edit_problem) = run(body)
    assert (status, problem["code"]) == (409, "chat_empty")
    assert (edit_status, edit_problem["code"]) == (409, "chat_empty")


def test_an_error_stores_nothing(app, run, asgi_get):
    def refused(request):
        return httpx2.Response(402, json={"error": {"message": "No credit"}})

    async def body(db, headers):
        item = set_up(app, refused)
        status, answer = await post(
            app, headers, item, {"action": "ask", "question": "Q"}
        )
        return status, answer, await conversation(app, asgi_get, headers, item)

    status, answer, chat = run(body)
    assert status == 200
    assert answer == [
        (
            "error",
            {
                "code": "ai_spending_limit",
                "detail": answer[0][1]["detail"],
                "said": "No credit",
            },
        )
    ]
    assert chat["messages"] == []


def test_the_oldest_turns_are_dropped_with_a_note(app, run, asgi_get):
    long = "x" * 6_000
    provider = Provider(long, long, "Court.")

    async def body(db, headers):
        item = set_up(app, provider, limit=6_000)
        await ask(app, headers, item, "Q1")
        await ask(app, headers, item, "Q2")
        answer = await ask(app, headers, item, "Q3")
        return answer[-1][1], await conversation(app, asgi_get, headers, item)

    done, chat = run(body)
    sent = [m["content"] for m in provider.requests[-1]["messages"][1:]]
    assert sent[-1] == "Q3"
    assert "Q1" not in sent
    assert done["message"]["trimmed"] is True
    assert chat["messages"][-1]["trimmed"] is True
    # The early answers stay stored in full.
    assert len(chat["messages"]) == 6
    assert chat["messages"][1]["trimmed"] is False


def test_a_changed_text_is_flagged_and_used(app, run, asgi_get):
    provider = Provider("A1", "A2")

    async def body(db, headers):
        item = set_up(app, provider)
        await ask(app, headers, item, "Q1")
        set_text(db, item, TEXT + "\n\nMise à jour importante.")
        before = await conversation(app, asgi_get, headers, item)
        await ask(app, headers, item, "Q2")
        return before

    before = run(body)
    assert before["text_changed"] is True
    assert "Mise à jour importante." in provider.requests[-1]["messages"][0]["content"]


def test_clear_deletes_the_conversation(app, run, asgi_get):
    async def body(db, headers):
        item = set_up(app, Provider("A1"))
        await ask(app, headers, item, "Q1")
        reply = await asgi_get(app, f"/api/items/{item}/chat", headers, method="DELETE")
        return reply.status, await conversation(app, asgi_get, headers, item)

    status, chat = run(body)
    assert status == 204
    assert chat == {"messages": [], "text_changed": False}


def test_each_question_marks_an_ai_action(app, run):
    async def body(db, headers):
        item = set_up(app, Provider("A1"))
        await ask(app, headers, item, "Q1")
        return db.execute(
            "SELECT ai_action_at IS NOT NULL FROM item_state WHERE item_id = ?",
            (item,),
        ).fetchone()

    assert run(body) == (1,)


def test_a_missing_article_is_not_found(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, Provider())
        reply = await asgi_get(app, "/api/items/999/chat", headers)
        status, problem = await post(
            app, headers, 999, {"action": "ask", "question": "Q"}
        )
        return reply.status, status, problem["code"]

    assert run(body) == (404, 404, "not_found")


def test_a_question_is_needed_to_ask(app, run):
    async def body(db, headers):
        item = set_up(app, Provider())
        return await post(app, headers, item, {"action": "ask", "question": " "})

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def held_answer(held_call=1):
    """A provider whose answer to call `held_call` waits for `release`; the
    others come at once."""
    release = asyncio.Event()

    async def held():
        yield b'data: {"choices":[{"delta":{"content":"Lent."}}]}\n\n'
        await release.wait()
        yield b"data: [DONE]\n\n"

    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == held_call:
            return httpx2.Response(200, content=held(), headers=SSE)
        return httpx2.Response(200, content=chunks("Vite."), headers=SSE)

    return handler, calls, release


def test_an_answer_never_overwrites_a_cleared_conversation(app, run, asgi_get):
    handler, calls, release = held_answer(held_call=2)

    async def body(db, headers):
        item = set_up(app, handler)
        await ask(app, headers, item, "Q0")
        slow = asyncio.create_task(ask(app, headers, item, "Q1"))
        while len(calls) < 2:
            await asyncio.sleep(0.01)
        # Clear, as another tab would, while Q1 is being answered.
        with transaction(db):
            db.execute("DELETE FROM chats")
        release.set()
        return await slow, await conversation(app, asgi_get, headers, item)

    slow, chat = run(body)
    assert slow[-1] == (
        "error",
        {"code": "chat_changed", "detail": slow[-1][1]["detail"]},
    )
    assert turns(chat) == []


def test_a_second_question_waits_for_the_first_answer(app, run, asgi_get):
    handler, calls, release = held_answer()

    async def body(db, headers):
        item = set_up(app, handler)
        slow = asyncio.create_task(ask(app, headers, item, "Q1"))
        while not calls:
            await asyncio.sleep(0.01)
        busy = await post(app, headers, item, {"action": "ask", "question": "Q2"})
        release.set()
        await slow
        after = await ask(app, headers, item, "Q3")
        return busy, after, len(calls), await conversation(app, asgi_get, headers, item)

    (status, problem), after, sent, chat = run(body)
    assert status == 409
    assert problem["code"] == "chat_busy"
    # Q2 never reached the provider; Q3, asked after the answer, did.
    assert sent == 2
    assert after[-1][0] == "done"
    assert turns(chat) == [
        ("user", "Q1"),
        ("assistant", "Lent."),
        ("user", "Q3"),
        ("assistant", "Vite."),
    ]


def test_a_stop_before_any_text_stores_nothing(app, run, asgi_get):
    async def silent():
        yield b": waiting\n\n"
        while True:
            await asyncio.sleep(0.01)
            yield b": waiting\n\n"

    def handler(request):
        return httpx2.Response(200, content=silent(), headers=SSE)

    async def body(db, headers):
        item = set_up(app, handler)
        task = asyncio.create_task(
            post(app, headers, item, {"action": "ask", "question": "Q"})
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return await conversation(app, asgi_get, headers, item)

    assert run(body)["messages"] == []


def test_a_question_too_long_for_the_limit_is_refused(app, run):
    async def body(db, headers):
        item = set_up(app, Provider(), limit=4_000)
        return await post(
            app, headers, item, {"action": "ask", "question": "mot " * 1_900}
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (409, "ai_limit_too_small")


def _question(text, **fields):
    return {"action": "ask", "question": text, **fields}


def test_a_long_request_asks_once_per_conversation(app, run, asgi_get):
    provider = Provider("Mardi.", "En 2027.", "Demain.")

    async def body(db, headers):
        item = set_up(app, provider, limit=400_000)
        db.execute("UPDATE ai_models SET price_in = 2")
        set_text(db, item, "Le texte de la loi. " * 9_000)
        _, asked = await post(app, headers, item, _question("Quand ?"))
        unsent = len(provider.requests)
        stored = await conversation(app, asgi_get, headers, item)
        _, first = await post(app, headers, item, _question("Quand ?", confirmed=True))
        # Agreed to: neither a new question nor another answer asks again.
        second = await ask(app, headers, item, "Et la loi ?")
        _, third = await post(
            app, headers, item, {"action": "regenerate", **turn(2, "Et la loi ?")}
        )
        return asked, unsent, stored, [first[-1], second[-1], third[-1]]

    asked, unsent, stored, answers = run(body)
    [(event, size)] = asked
    assert event == "confirm"
    assert size["tokens"] > 50_000
    assert size["cost"] == size["tokens"] * 2 / 1e6
    assert unsent == 0
    assert stored["messages"] == []
    assert [event for event, _ in answers] == ["done"] * 3


def test_a_conversation_that_grows_long_asks_when_it_does(app, run):
    provider = Provider("x" * 160_000, "Oui.")

    async def body(db, headers):
        item = set_up(app, provider, limit=400_000)
        first = await ask(app, headers, item, "Quand ?")
        second = await ask(app, headers, item, "Et la loi ?")
        # Not agreed to yet: it still asks.
        third = await ask(app, headers, item, "Et la loi ?")
        return [answer[-1][0] for answer in (first, second, third)]

    assert run(body) == ["done", "confirm", "confirm"]


def test_an_article_that_grew_since_the_last_answer_asks(app, run):
    provider = Provider("Mardi.", "Demain.", "Oui.")

    async def body(db, headers):
        item = set_up(app, provider, limit=400_000)
        first = await ask(app, headers, item, "Quand ?")
        set_text(db, item, "Le texte de la loi. " * 9_000)
        second = await ask(app, headers, item, "Et la loi ?")
        _, third = await post(
            app, headers, item, _question("Et la loi ?", confirmed=True)
        )
        fourth = await ask(app, headers, item, "Et demain ?")
        return [answer[-1][0] for answer in (first, second, third, fourth)]

    assert run(body) == ["done", "confirm", "done", "done"]
