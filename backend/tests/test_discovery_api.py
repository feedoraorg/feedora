"""`/api/sources/discover`, on a stub site and recorded provider answers."""

import asyncio
import json
import sqlite3

import httpx2
import pytest
from test_digests import set_up_model
from test_discovery import GOOD, PAGE
from test_summaries import chunks

from feedora.core.db import transaction
from feedora.core.http import Fetcher
from feedora.sources import discovery_routes

PATH = "/api/sources/discover"
URL = "https://news.example.com/latest"
HTML = {"Content-Type": "text/html; charset=utf-8"}
USAGE = {"prompt_tokens": 900, "completion_tokens": 100}
ARTICLE = (
    "<html><head><title>Article</title></head><body><article><h1>Article</h1>"
    + "".join(
        f"<p>Point {n}: the council voted on the new budget after a long debate.</p>"
        for n in range(20)
    )
    + "</article></body></html>"
)


ELSEWHERE = PAGE.replace("href='/a/", "href='https://elsewhere.example.org/a/")
steps: list[str] = []
"""The step each analysis under way was at, when the model was called."""


def answer(*feeds, other=()):
    return json.dumps({"feeds": list(feeds), "other_listings": list(other)})


def model(*answers, status=200):
    """A provider giving each of `answers` in turn; what it got in `sent`."""
    sent = []
    steps.clear()

    def handler(request):
        sent.append(json.loads(request.content))
        steps.extend(run.step for run in discovery_routes._running.values())
        if status != 200:
            return httpx2.Response(status, json={"error": {"message": "No."}})
        text = answers[min(len(sent), len(answers)) - 1]
        return httpx2.Response(
            200,
            content=chunks(text, USAGE),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler, sent


@pytest.fixture(autouse=True)
def nothing_running():
    discovery_routes._running.clear()


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, whose fetcher gets `pages` (by
    address; any article gets ARTICLE)."""

    def run(body, pages=None, handler=None):
        site = {URL: httpx2.Response(200, content=PAGE, headers=HTML)}
        site.update(pages or {})

        def reply(request: httpx2.Request) -> httpx2.Response:
            address = str(request.url)
            if address in site:
                return site[address]
            if "/a/" in address:
                return httpx2.Response(200, content=ARTICLE, headers=HTML)
            return httpx2.Response(404, headers=HTML)

        async def started():
            async with app.router.lifespan_context(app):
                await app.state.fetcher.aclose()
                app.state.fetcher = Fetcher(
                    transport=httpx2.MockTransport(handler or reply)
                )
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def send(app, asgi_get):
    async def send(headers, method, body=None):
        reply = await asgi_get(
            app,
            PATH,
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return send


@pytest.fixture
def discover(send):
    async def discover(headers, url=URL, confirmed=False):
        """Analyzes a page as the dialog does: the analysis starts, runs in
        the background, then `GET` says what it found."""
        status, started = await send(
            headers, "POST", {"url": url, "confirmed": confirmed}
        )
        if status != 202:
            return status, started
        assert started["status"] == "running"
        [run] = discovery_routes._running.values()
        assert run.task is not None
        await run.task
        _, latest = await send(headers, "GET")
        return 200, latest["proposal"]

    return discover


def test_an_analysis_proposes_what_its_rules_find_on_the_page(app, run, send, discover):
    handler, sent = model(answer(GOOD, other=[2]))

    async def body(db, headers):
        _, before = await send(headers, "GET")
        set_up_model(app, handler, price_in=1.0)
        status, proposal = await discover(headers, "news.example.com/latest")
        usage = db.execute("SELECT task, tokens_in FROM llm_usage").fetchall()
        return before, status, proposal, usage

    before, status, proposal, usage = run(body)
    assert before == {"proposal": None}
    assert (status, proposal["status"], proposal["error"]) == (200, "ready", None)
    assert proposal["url"] == URL
    result = proposal["result"]
    assert (result["url"], result["as_browser"]) == (URL, False)
    [feed] = result["feeds"]
    assert (feed["name"], feed["count"]) == ("Example News", 6)
    assert feed["rules"] == {k: v for k, v in GOOD.items() if k in RULES and v}
    assert (feed["fields"], feed["has_next"]) == (["date"], True)
    assert [h["title"] for h in feed["headlines"]] == [
        f"Article {n}" for n in range(1, 6)
    ]
    assert feed["headlines"][0]["published_at"] == "2026-11-01T00:00:00Z"
    assert [(s["title"], s["content"]) for s in feed["samples"]] == [
        ("Article 1", "page"),
        ("Article 2", "page"),
    ]
    assert feed["samples"][0]["length"] > 500
    assert result["other"] == ["https://news.example.com/blog"]
    assert (result["tokens"], result["model"]) == (1_000, "gpt-4.1-mini")
    assert len(result["prompt_hash"]) > 8
    assert usage == [("feed_discovery", 900)]
    # The model got the page's outline, not the page.
    [request] = sent
    assert "<outline>" in request["messages"][0]["content"]
    assert "<article" not in request["messages"][0]["content"]


RULES = ("item", "link", "title", "date", "author", "summary", "next")


def test_lists_that_all_fail_get_one_repair_call(app, run, discover):
    bad = {**GOOD, "item": "//div[@class='post']"}
    handler, sent = model(answer(bad), answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body)
    assert [feed["count"] for feed in proposal["result"]["feeds"]] == [6]
    assert proposal["result"]["tokens"] == 2_000
    assert [len(request["messages"]) for request in sent] == [1, 3]
    assert "List 1: `item` matched 0 elements" in sent[1]["messages"][2]["content"]


def test_a_second_failure_is_the_last_and_proposes_nothing(app, run, discover):
    handler, sent = model(answer({**GOOD, "item": "//div[@class='post']"}))

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body)
    assert (proposal["status"], proposal["result"]["feeds"]) == ("ready", [])
    assert len(sent) == 2


def test_a_page_without_a_list_is_ready_with_none_after_one_call(app, run, discover):
    handler, sent = model(answer(other=[2]))

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body)
    assert proposal["result"]["feeds"] == []
    assert proposal["result"]["other"] == ["https://news.example.com/blog"]
    assert len(sent) == 1


@pytest.mark.parametrize(
    ("answers", "status", "code"),
    [
        (("I can't help with that.",), 200, "feed_discovery_unusable"),
        ((answer(GOOD),), 500, "ai_unreachable"),
    ],
)
def test_a_failed_call_is_the_proposals_error(
    app, run, discover, answers, status, code
):
    handler, _ = model(*answers, status=status)

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body)
    assert (proposal["status"], proposal["result"]) == ("failed", None)
    assert proposal["error"]["code"] == code


@pytest.mark.parametrize(
    ("page", "code"),
    [
        (httpx2.Response(503, headers=HTML), "source_unreachable"),
        (
            httpx2.Response(
                200, content=b"%PDF-1.7", headers={"Content-Type": "application/pdf"}
            ),
            "not_a_page",
        ),
        (
            httpx2.Response(
                200,
                content="<html><body><div id='root'></div></body></html>",
                headers=HTML,
            ),
            "page_needs_browser",
        ),
    ],
)
def test_a_page_that_cant_be_read_fails_before_any_call(app, run, discover, page, code):
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, {URL: page})
    assert (proposal["status"], proposal["error"]["code"]) == ("failed", code)
    assert sent == []


def test_a_long_prompt_asks_before_the_call(app, run, discover):
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        with transaction(db):
            db.execute("UPDATE ai_models SET max_input_tokens = 400000")
        asked = await discover(headers)
        calls = len(sent)
        return asked, calls, await discover(headers, confirmed=True)

    big = PAGE.replace(
        "</nav>",
        "</nav>"
        + "".join(
            f"<p class='c{n}'><a href='/p/{n}'>{'word ' * 14}{n}</a></p>"
            for n in range(4_000)
        ),
    )
    (_, asked), calls, (_, proposal) = run(
        body, {URL: httpx2.Response(200, content=big, headers=HTML)}
    )
    assert (asked["status"], asked["result"], calls) == ("confirm", None, 0)
    assert asked["confirm"]["tokens"] > 50_000
    assert proposal["status"] == "ready" and len(sent) == 1


@pytest.mark.parametrize(
    "url", ["ftp://news.example.com/", "mailto:a@example.com", "http://", " "]
)
def test_an_address_that_is_no_web_page_is_refused(app, run, send, url):
    async def body(db, headers):
        set_up_model(app, model(answer(GOOD))[0])
        return await send(headers, "POST", {"url": url})

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "unsupported_url")


def test_without_a_model_nothing_starts(run, send):
    async def body(db, headers):
        status, problem = await send(headers, "POST", {"url": URL})
        return status, problem, await send(headers, "GET")

    status, problem, (_, latest) = run(body)
    assert (status, problem["code"]) == (409, "ai_not_configured")
    assert latest == {"proposal": None}


def test_one_analysis_at_a_time_and_a_new_one_replaces_the_last(
    app, run, send, discover
):
    handler, _ = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, first = await send(headers, "POST", {"url": URL})
        busy = await send(headers, "POST", {"url": URL})
        _, running = await send(headers, "GET")
        [run] = discovery_routes._running.values()
        assert run.task is not None
        await run.task
        _, second = await discover(headers)
        rows = db.execute("SELECT id, status FROM feed_proposals").fetchall()
        return first, busy, running, second, rows

    first, (status, problem), running, second, rows = run(body)
    assert (status, problem["code"]) == (409, "feed_discovery_busy")
    assert running["proposal"]["step"] == "fetching" and steps == ["analyzing"] * 2
    assert (first["status"], rows) == ("running", [(second["id"], "ready")])


def test_a_proposal_replaced_while_it_ran_keeps_nothing(app, run, send):
    handler, _ = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        await send(headers, "POST", {"url": URL})
        [run] = discovery_routes._running.values()
        with transaction(db):
            db.execute("UPDATE feed_proposals SET status = 'failed'")
        assert run.task is not None
        await run.task
        return db.execute("SELECT status, result_json FROM feed_proposals").fetchone()

    assert run(body) == ("failed", None)


def test_an_analysis_cut_short_says_so(app, run, send):
    handler, _ = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        await send(headers, "POST", {"url": URL})
        [run] = discovery_routes._running.values()
        assert run.task is not None
        await asyncio.sleep(0)  # under way
        run.task.cancel()
        await asyncio.gather(run.task, return_exceptions=True)
        _, latest = await send(headers, "GET")
        return latest["proposal"], dict(discovery_routes._running)

    proposal, running = run(body)
    assert (proposal["status"], proposal["error"]["code"]) == (
        "failed",
        "feed_discovery_interrupted",
    )
    assert running == {}


def test_a_bug_in_an_analysis_fails_it_without_its_words(
    app, run, discover, monkeypatch
):
    async def broken(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(discovery_routes, "analyze", broken)

    async def body(db, headers):
        set_up_model(app, model(answer(GOOD))[0])
        return await discover(headers)

    _, proposal = run(body)
    assert proposal["error"]["code"] == "internal_error"
    assert "secret" not in json.dumps(proposal)


def test_a_password_or_a_key_in_an_address_is_kept_but_not_shown(app, run, discover):
    handler, sent = model(answer(GOOD, other=[2]))
    secret = "https://bob:hunter2@news.example.com/latest?token=SEKRET"

    async def body(db, headers):
        set_up_model(app, handler)
        _, proposal = await discover(headers, secret)
        return proposal, db.execute("SELECT url FROM feed_proposals").fetchone()

    def reply(request):
        if request.url.path == "/latest":
            return httpx2.Response(200, content=PAGE, headers=HTML)
        return httpx2.Response(200, content=ARTICLE, headers=HTML)

    proposal, stored = run(body, handler=reply)
    assert proposal["status"] == "ready"
    shown = json.dumps(proposal) + json.dumps(sent)
    assert "hunter2" not in shown and "SEKRET" not in shown
    # Kept to fetch the page again when a feed of it is added.
    assert stored == (secret,)


def test_samples_are_read_as_the_extract_loop_would(app, run, discover):
    seen: dict[str, str] = {}

    def as_seen(request):
        seen[request.url.host] = request.headers["user-agent"]
        if request.url.host == "news.example.com":
            if request.headers["user-agent"].startswith("Mozilla"):
                return httpx2.Response(200, content=ELSEWHERE, headers=HTML)
            return httpx2.Response(403, headers=HTML)
        return httpx2.Response(404, headers=HTML)

    async def body(db, headers):
        set_up_model(app, model(answer(GOOD))[0])
        return await discover(headers)

    _, proposal = run(body, handler=as_seen)
    assert proposal["result"]["as_browser"] is True
    [feed] = proposal["result"]["feeds"]
    # A page that isn't there gives no text, and fails nothing.
    assert [(s["content"], s["length"]) for s in feed["samples"]] == [
        ("none", None)
    ] * 2
    # Another site first sees Feedora's own name.
    assert seen["news.example.com"].startswith("Mozilla")
    assert not seen["elsewhere.example.org"].startswith("Mozilla")


def test_a_proposal_goes_with_its_source_and_has_a_known_status(run):
    async def body(db, headers):
        with transaction(db):
            [source] = db.execute(
                "INSERT INTO sources (kind, url, title, created_at)"
                " VALUES ('web', ?, 'News', '2026-11-01T10:00:00Z') RETURNING id",
                (URL,),
            ).fetchone()
            db.execute(
                "INSERT INTO feed_proposals (user_id, url, source_id, status,"
                " created_at) VALUES (1, ?, ?, 'ready', '2026-11-01T10:00:00Z')",
                (URL, source),
            )
        with pytest.raises(sqlite3.IntegrityError), transaction(db):
            db.execute("UPDATE feed_proposals SET status = 'done'")
        with transaction(db):
            db.execute("DELETE FROM sources WHERE id = ?", (source,))
        return db.execute("SELECT count(*) FROM feed_proposals").fetchone()

    assert run(body) == (0,)
