# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json

import httpx2
from articles import add_item, add_source, set_text

from feedora.ai.client import Client
from feedora.core.db import transaction

TEXT = "Le parlement a voté la loi mardi.\n\nElle entre en vigueur en 2027."
TLDR = "Le parlement a voté la loi.\nElle change tout."
POINTS = ["Vote mardi", "En vigueur en 2027", "Recours possible"]
OUTPUT = TLDR + "\n\n" + "".join(f"- {point}\n" for point in POINTS)


def chunks(text, usage=None, size=7):
    """A provider's stream of `text`, in pieces of `size` characters."""
    lines = [
        {"choices": [{"delta": {"content": text[i : i + size]}}]}
        for i in range(0, len(text), size)
    ]
    if usage:
        lines.append({"choices": [], "usage": usage})
    body = "".join(f"data: {json.dumps(line)}\n\n" for line in lines)
    return (body + "data: [DONE]\n\n").encode()


def answering(text=OUTPUT, usage=None, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(
            200,
            content=chunks(text, usage),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler


def set_up(
    app, handler, *, price_in=None, price_out=None, instructions="", max_tokens=None
):
    """A provider and a text model on it, and an article with its text."""
    db = app.state.db.writer
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, price_in, price_out,"
            " extra_instructions, max_input_tokens)"
            " VALUES ('text', ?, 'gpt-4.1-mini', ?, ?, ?, ?)",
            (provider_id, price_in, price_out, instructions, max_tokens),
        )
    item = add_item(db, add_source(db), 1, title="La loi")
    set_text(db, item, TEXT)
    return item


def events(body: bytes) -> list[tuple[str, dict]]:
    found = []
    for block in body.decode().split("\n\n"):
        if not block:
            continue
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        found.append((fields["event"], json.loads(fields["data"])))
    return found


async def summarize(
    app, headers, item_id, *, leave_after=None, stall=False, asked=None
):
    """POSTs the summary request, with `asked` as its JSON body, and reads its
    events; with `leave_after`, the client disconnects once that many body
    chunks have come, and with `stall` while that last send is still waiting,
    as a slow phone's would."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": f"/api/items/{item_id}/summary",
        "raw_path": f"/api/items/{item_id}/summary".encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"feedora.example.com"),
            *((k.encode(), v.encode()) for k, v in headers.items()),
            *([(b"content-type", b"application/json")] if asked else []),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8080),
    }
    sent, left = [], asyncio.Event()
    requested = False

    async def receive():
        nonlocal requested
        if requested:
            await left.wait()
            return {"type": "http.disconnect"}
        requested = True
        content = json.dumps(asked).encode() if asked else b""
        return {"type": "http.request", "body": content, "more_body": False}

    async def send(message):
        sent.append(message)
        if leave_after is None:
            return
        # Counted only here: a long answer comes in thousands of chunks.
        if sum(1 for m in sent if m.get("body")) >= leave_after:
            left.set()
            if stall:
                await asyncio.Future()

    await app(scope, receive, send)
    start, *rest = sent
    body = b"".join(message.get("body", b"") for message in rest)
    content_type = dict(start["headers"]).get(b"content-type", b"").decode()
    if content_type.startswith("text/event-stream"):
        return start["status"], events(body)
    return start["status"], json.loads(body)


def stored(db):
    return db.execute(
        "SELECT item_id, kind, lang, text, model, prompt_hash, text_hash, shortened"
        " FROM summaries"
    ).fetchall()


def usage_rows(db):
    return db.execute("SELECT task, item_id, tokens_in, tokens_out FROM llm_usage")


def test_a_summary_streams_and_is_stored(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        item = set_up(
            app,
            answering(usage={"prompt_tokens": 900, "completion_tokens": 60}, seen=sent),
            price_in=1.0,
            price_out=2.0,
        )
        status, answer = await summarize(app, headers, item)
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return (
            item,
            status,
            answer,
            json.loads(reply.body),
            stored(db),
            usage_rows(db).fetchall(),
        )

    item, status, answer, article, rows, usage = run(body)
    assert status == 200
    deltas = [data["text"] for event, data in answer if event == "delta"]
    assert "".join(deltas) == OUTPUT
    event, done = answer[-1]
    assert event == "done"
    assert (done["tokens_in"], done["tokens_out"]) == (900, 60)
    assert done["cost"] == (900 * 1.0 + 60 * 2.0) / 1_000_000
    summary = {
        "tldr": TLDR,
        "points": POINTS,
        "lang": "en",
        "model": "gpt-4.1-mini",
        "other_language": False,
        "detail": "short",
        "other_detail": False,
        "text_changed": False,
        "shortened": False,
    }
    assert {k: done["summary"][k] for k in summary} == summary
    assert {k: article["summary"][k] for k in summary} == summary
    # What the call used, for the card's note.
    used = (960, (900 * 1.0 + 60 * 2.0) / 1_000_000)
    assert (done["summary"]["tokens"], done["summary"]["cost"]) == used
    assert (article["summary"]["tokens"], article["summary"]["cost"]) == used
    assert done["summary"]["created_at"] == article["summary"]["created_at"]
    [(item_id, kind, lang, text, model, prompt_hash, text_hash, shortened)] = rows
    assert (item_id, kind, lang, model, shortened) == (
        item,
        "article",
        "en",
        "gpt-4.1-mini",
        0,
    )
    assert text == OUTPUT.strip()
    assert len(prompt_hash) == 12 and len(text_hash) == 12
    assert usage == [("summary", item, 900, 60)]
    # One user message with the article in it.
    [request] = sent
    [message] = request["messages"]
    assert message["role"] == "user" and "Elle entre en vigueur" in message["content"]


def test_an_odd_shape_is_kept_whole_as_the_tldr(app, run):
    odd = "Résumé : la loi passe.\n- un point\nEt une conclusion."

    async def body(db, headers):
        item = set_up(app, answering(odd))
        _, answer = await summarize(app, headers, item)
        return answer[-1], stored(db)

    (event, done), [row] = run(body)
    assert event == "done"
    assert done["summary"]["tldr"] == odd
    assert done["summary"]["points"] == []
    assert row[3] == odd


def test_inline_reasoning_is_not_stored(app, run):
    thought = "<think>\nThe reader wants a summary.\n</think>\n\n"

    async def body(db, headers):
        item = set_up(app, answering(thought + OUTPUT))
        _, answer = await summarize(app, headers, item)
        return answer[-1], stored(db)

    (event, done), [row] = run(body)
    assert event == "done"
    assert done["summary"]["tldr"] == TLDR
    assert row[3] == OUTPUT.strip()


def test_regenerate_replaces_the_summary(app, run):
    async def body(db, headers):
        item = set_up(app, answering())
        await summarize(app, headers, item)
        app.state.ai_client = Client(
            transport=httpx2.MockTransport(answering("Un autre résumé."))
        )
        await summarize(app, headers, item)
        return stored(db)

    [row] = run(body)
    assert row[3] == "Un autre résumé."


def test_leaving_stores_nothing_and_records_the_usage(app, run):
    closed = asyncio.Event()

    async def endless():
        try:
            while True:
                yield b'data: {"choices":[{"delta":{"content":"Mot "}}]}\n\n'
                await asyncio.sleep(0.01)
        finally:
            closed.set()

    def handler(request):
        return httpx2.Response(
            200, content=endless(), headers={"Content-Type": "text/event-stream"}
        )

    async def body(db, headers):
        item = set_up(app, handler)
        await summarize(app, headers, item, leave_after=2)
        await asyncio.wait_for(closed.wait(), 1)
        # The stream's cleanup has run once the response returned.
        return stored(db), usage_rows(db).fetchall()

    rows, usage = run(body)
    assert rows == []
    [(task, _, tokens_in, tokens_out)] = usage
    assert task == "summary" and tokens_in > 0 and tokens_out > 0


def test_leaving_during_a_send_closes_the_upstream_call(app, run):
    closed = asyncio.Event()

    async def endless():
        try:
            while True:
                yield b'data: {"choices":[{"delta":{"content":"Mot "}}]}\n\n'
                await asyncio.sleep(0.01)
        finally:
            closed.set()

    def handler(request):
        return httpx2.Response(
            200, content=endless(), headers={"Content-Type": "text/event-stream"}
        )

    async def body(db, headers):
        item = set_up(app, handler)
        await summarize(app, headers, item, leave_after=1, stall=True)
        # Recorded by the time the response returns, not by garbage collection.
        usage = usage_rows(db).fetchall()
        await asyncio.wait_for(closed.wait(), 1)
        return stored(db), usage

    rows, usage = run(body)
    assert rows == []
    assert len(usage) == 1


def test_an_empty_answer_is_an_error_and_keeps_the_summary(app, run):
    async def body(db, headers):
        item = set_up(app, answering())
        await summarize(app, headers, item)
        app.state.ai_client = Client(transport=httpx2.MockTransport(answering("  ")))
        _, answer = await summarize(app, headers, item)
        return answer, stored(db)

    answer, [row] = run(body)
    assert answer[-1][0] == "error"
    assert answer[-1][1]["code"] == "ai_bad_response"
    assert row[3] == OUTPUT.strip()


def test_a_spending_limit_comes_as_an_error_event(app, run):
    def refused(request):
        return httpx2.Response(402, json={"error": {"message": "Insufficient credits"}})

    async def body(db, headers):
        item = set_up(app, refused)
        status, answer = await summarize(app, headers, item)
        return status, answer, stored(db), usage_rows(db).fetchall()

    status, answer, rows, usage = run(body)
    assert status == 200
    [(event, error)] = answer
    assert event == "error"
    assert error["code"] == "ai_spending_limit"
    # The provider's own words, for the reader to see why.
    assert error["said"] == "Insufficient credits"
    assert rows == [] and usage == []


def test_an_answer_cut_short_keeps_the_earlier_summary(app, run):
    cut = chunks(OUTPUT[:20])[: -len(b"data: [DONE]\n\n")]

    async def body(db, headers):
        item = set_up(app, answering())
        await summarize(app, headers, item)
        app.state.ai_client = Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(
                    200, content=cut, headers={"Content-Type": "text/event-stream"}
                )
            )
        )
        _, answer = await summarize(app, headers, item)
        return answer, stored(db)

    answer, [row] = run(body)
    assert answer[-1] == (
        "error",
        {"code": "ai_incomplete", "detail": "It cut its answer short: try again."},
    )
    assert row[3] == OUTPUT.strip()


def test_no_text_provider_is_not_configured(app, run):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        status, problem = await summarize(app, headers, item)
        state = db.execute("SELECT ai_action_at FROM item_state").fetchall()
        return status, problem, state

    status, problem, state = run(body)
    assert (status, problem["code"]) == (409, "ai_not_configured")
    assert state == []


def test_a_missing_article_is_not_found(app, run):
    async def body(db, headers):
        set_up(app, answering())
        return await summarize(app, headers, 999)

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_a_key_that_no_longer_decrypts_needs_entering_again(app, run):
    async def body(db, headers):
        item = set_up(app, answering())
        with transaction(db):
            db.execute("UPDATE providers SET api_key_enc = x'00'")
        return await summarize(app, headers, item)

    status, problem = run(body)
    assert (status, problem["code"]) == (409, "provider_needs_key")


def test_each_call_marks_an_ai_action(app, run):
    async def body(db, headers):
        item = set_up(app, answering())
        await summarize(app, headers, item)
        return db.execute(
            "SELECT item_id, ai_action_at IS NOT NULL FROM item_state"
        ).fetchall(), item

    state, item = run(body)
    assert state == [(item, 1)]


def test_the_flags_follow_the_language_and_the_text(app, run, asgi_get):
    async def body(db, headers):
        item = set_up(app, answering())
        await summarize(app, headers, item)
        set_text(db, item, TEXT + "\n\nMise à jour.")
        reply = await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=json.dumps(
                {"ai_output_language": {"tag": "de", "name": "German"}}
            ).encode(),
        )
        assert reply.status == 200, reply.body
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return json.loads(reply.body)["summary"]

    summary = run(body)
    assert summary["other_language"] is True
    assert summary["text_changed"] is True


def test_the_detail_level_sets_the_length_asked_and_flags_older_summaries(
    app, run, asgi_get
):
    seen = []

    async def body(db, headers):
        item = set_up(app, answering(seen=seen))
        await summarize(app, headers, item)
        reply = await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=json.dumps({"summary_detail": "long"}).encode(),
        )
        assert reply.status == 200, reply.body
        before = json.loads((await asgi_get(app, f"/api/items/{item}", headers)).body)
        # Nothing is written again until Regenerate, which uses the new level.
        regenerated = await summarize(app, headers, item)
        after = json.loads((await asgi_get(app, f"/api/items/{item}", headers)).body)
        return before["summary"], regenerated, after["summary"]

    before, (status, answer), after = run(body)
    assert (before["detail"], before["other_detail"]) == ("short", True)
    assert len(seen) == 2
    short, long = (sent["messages"][0]["content"] for sent in seen)
    assert "TL;DR of one sentence" in short and "5 to 8 key points" not in short
    assert "5 to 8 key points" in long
    assert status == 200
    assert answer[-1][1]["summary"]["detail"] == "long"
    assert (after["detail"], after["other_detail"]) == ("long", False)


def test_a_long_article_is_flagged_shortened(app, run):
    async def body(db, headers):
        item = set_up(app, answering())
        set_text(db, item, "Mot " * 40_000)
        _, answer = await summarize(app, headers, item)
        return answer[-1][1]["summary"]["shortened"], stored(db)[0][7]

    assert run(body) == (True, 1)


def test_the_extra_instructions_and_language_reach_the_prompt(app, run):
    sent = []

    async def body(db, headers):
        item = set_up(app, answering(seen=sent), instructions="Sois bref.")
        await summarize(app, headers, item)

    run(body)
    [request] = sent
    content = request["messages"][0]["content"]
    assert "Sois bref." in content and "English (en)" in content


def test_an_article_without_a_summary_has_none(app, run, asgi_get):
    async def body(db, headers):
        item = set_up(app, answering())
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return json.loads(reply.body)

    assert run(body)["summary"] is None


def test_the_summary_names_the_model_that_answered(app, run):
    # A router or a local server may answer with another model than the one
    # asked for: the summary and its usage name the one that wrote it.
    line = {
        "model": "google/gemma-4-12b-qat",
        "choices": [{"delta": {"content": OUTPUT}}],
    }
    body = f"data: {json.dumps(line)}\n\ndata: [DONE]\n\n".encode()

    def handler(request):
        return httpx2.Response(
            200, content=body, headers={"Content-Type": "text/event-stream"}
        )

    async def body_(db, headers):
        item = set_up(app, handler)
        _, answer = await summarize(app, headers, item)
        models = db.execute("SELECT model FROM llm_usage").fetchall()
        return answer, stored(db), models

    answer, [row], models = run(body_)
    assert answer[-1][1]["summary"]["model"] == "google/gemma-4-12b-qat"
    assert row[4] == "google/gemma-4-12b-qat"
    assert models == [("google/gemma-4-12b-qat",)]


def test_a_prompt_over_the_context_in_the_stream_is_named_and_not_billed(app, run):
    # Recorded: LM Studio refuses it inside a 200 stream.
    body = (
        b"event: error\n"
        b'data: {"error":{"message":"request (12016 tokens) exceeds the available'
        b' context size (8192 tokens), try increasing it"}}\n\n'
    )

    def handler(request):
        return httpx2.Response(
            200, content=body, headers={"Content-Type": "text/event-stream"}
        )

    async def body_(db, headers):
        item = set_up(app, handler, price_in=1.0, price_out=1.0)
        _, answer = await summarize(app, headers, item)
        return answer, usage_rows(db).fetchall()

    answer, usage = run(body_)
    assert answer[-1][1]["code"] == "ai_too_long"
    assert usage == []


def test_a_big_article_asks_first_then_runs_when_confirmed(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        item = set_up(
            app,
            answering(
                usage={"prompt_tokens": 120_000, "completion_tokens": 60}, seen=sent
            ),
            max_tokens=200_000,
        )
        # About 400 KB, 133k tokens: over the limit.
        set_text(db, item, "Mot " * 100_000)
        asked = await summarize(app, headers, item)
        before = (stored(db), usage_rows(db).fetchall(), list(sent))
        ran = await summarize(app, headers, item, asked={"confirmed": True})
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return asked, before, ran, json.loads(reply.body)

    asked, before, ran, article = run(body)
    status, [(event, size)] = asked
    assert (status, event, size["cost"]) == (200, "confirm", None)
    assert size["tokens"] > 50_000
    # Nothing was called or stored before the reader agreed.
    assert before == ([], [], [])
    assert ran[0] == 200 and ran[1][-1][0] == "done"
    assert len(sent) == 1
    assert article["summary"]["tokens"] == 120_060
    assert article["summary"]["cost"] is None


def test_only_the_input_s_size_decides_whatever_the_prices(app, run):
    async def body(db, headers):
        # A short article at $100 per million tokens runs at once.
        item = set_up(
            app, answering(), price_in=100.0, price_out=100.0, max_tokens=200_000
        )
        expensive_small = await summarize(app, headers, item)
        # About 80 KB, 27k tokens, at $0.10 per million: it doesn't ask either.
        with transaction(db):
            db.execute("UPDATE ai_models SET price_in = 0.1, price_out = 0.5")
        set_text(db, item, "Mot " * 20_000)
        cheap_mid = await summarize(app, headers, item)
        # About 200 KB, 67k tokens: over 50,000, however cheap.
        set_text(db, item, "Mot " * 50_000)
        cheap_big = await summarize(app, headers, item)
        return expensive_small, cheap_mid, cheap_big

    expensive_small, cheap_mid, cheap_big = run(body)
    assert expensive_small[1][-1][0] == "done"
    assert cheap_mid[1][-1][0] == "done"
    [(event, size)] = cheap_big[1]
    assert event == "confirm"
    # The prompt alone, priced at the input price: no output is counted.
    assert 50_000 < size["tokens"] < 70_000
    assert size["cost"] == size["tokens"] * 0.1 / 1e6


def test_the_summary_shows_what_its_own_call_used(app, run, asgi_get):
    async def body(db, headers):
        item = set_up(
            app, answering(usage={"prompt_tokens": 900, "completion_tokens": 60})
        )
        await summarize(app, headers, item)
        app.state.ai_client = Client(
            transport=httpx2.MockTransport(
                answering(usage={"prompt_tokens": 500, "completion_tokens": 20})
            )
        )
        await summarize(app, headers, item)
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return json.loads(reply.body)["summary"]["tokens"]

    # The latest call, which wrote the stored summary, not the first.
    assert run(body) == 520


def test_the_size_is_what_summarize_would_send_without_a_call(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        item = set_up(app, answering(seen=sent), price_in=0.5, max_tokens=200_000)
        set_text(db, item, "Mot " * 20_000)
        size = await asgi_get(app, f"/api/items/{item}/summary/size", headers)
        set_text(db, item, "Mot " * 50_000)
        asked = await summarize(app, headers, item)
        return json.loads(size.body), asked

    size, asked = run(body)
    # The prompt alone, at the input price, as the confirmation counts it.
    assert 20_000 < size["tokens"] < 30_000
    assert size["cost"] == size["tokens"] * 0.5 / 1e6
    [(event, bigger)] = asked[1]
    assert event == "confirm" and bigger["tokens"] > size["tokens"]
    assert sent == []


def test_the_size_says_what_summarize_would_lack(app, run, asgi_get):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        none = await asgi_get(app, f"/api/items/{item}/summary/size", headers)
        missing = await asgi_get(app, "/api/items/999/summary/size", headers)
        return none, missing

    none, missing = run(body)
    assert (none.status, json.loads(none.body)["code"]) == (409, "ai_not_configured")
    assert (missing.status, json.loads(missing.body)["code"]) == (404, "not_found")
