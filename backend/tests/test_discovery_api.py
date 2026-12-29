# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/sources/discover`, on a stub site and recorded provider answers."""

import asyncio
import json
import sqlite3
from datetime import UTC, datetime

import httpx2
import pytest
import test_discovery_api
from test_digests import set_up_model
from test_discovery import GOOD, PAGE, card
from test_summaries import chunks
from trafilatura.utils import load_html

from feedora.ai.tasks.discovery import FEED_DISCOVERY
from feedora.core.db import transaction
from feedora.core.http import Fetcher
from feedora.sources import discovery_routes
from feedora.sources.discovery import checked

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
    async def discover(
        headers, url=URL, confirmed=False, again=None, source=None, via_browser=None
    ):
        """Analyzes a page as the dialog does: the analysis starts, runs in
        the background, then `GET` says what it found."""
        asked = {"url": url} if again is None else {"proposal_id": again}
        if source is not None:
            asked["source_id"] = source
        if via_browser is not None:
            asked["via_browser"] = via_browser
        status, started = await send(headers, "POST", {**asked, "confirmed": confirmed})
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
    assert before == {"proposal": None, "sent_to": None}
    assert (status, proposal["status"], proposal["error"]) == (200, "ready", None)
    assert proposal["url"] == URL
    result = proposal["result"]
    assert (result["url"], result["as_browser"]) == (URL, True)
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


def test_a_page_of_a_site_turned_off_is_not_analyzed(app, run, discover, reddit_off):
    async def body(db, headers):
        return await discover(headers, url="https://www.reddit.com/r/name")

    status, problem = run(body)

    assert (status, problem["code"]) == (422, "site_turned_off")


def test_a_page_that_redirects_to_a_site_turned_off_is_not_analyzed(
    app, run, discover, reddit_off
):
    subreddit = "https://www.reddit.com/r/name"
    handler, sent = model(answer(GOOD))
    pages = {
        URL: httpx2.Response(302, headers={"location": subreddit}),
        subreddit: httpx2.Response(200, content=PAGE, headers=HTML),
    }

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, pages)

    assert proposal["status"] == "failed"
    assert proposal["error"]["code"] == "site_turned_off"
    assert sent == []


def test_a_list_says_how_many_headlines_fell_back_to_an_address(app, run, discover):
    handler, _ = model(answer(GOOD))
    page = PAGE.replace(card(2), card(2, title=False)).replace(
        card(5), card(5, title=False)
    )

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, {URL: httpx2.Response(200, content=page, headers=HTML)})
    [feed] = proposal["result"]["feeds"]
    assert (feed["count"], feed["untitled"]) == (6, 2)
    assert feed["headlines"][1]["title"] == "news.example.com/a/2"


def test_the_model_gets_the_address_with_its_query_values_hidden(app, run, discover):
    handler, sent = model(answer(GOOD))
    address = f"{URL}?sid=0123456789abcdef0123&page=2"
    page = httpx2.Response(200, content=PAGE, headers=HTML)

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers, address)

    run(body, {address: page})
    [request] = sent
    assert f"Address: {URL}?sid=***&page=2" in request["messages"][0]["content"]
    assert "0123456789abcdef0123" not in request["messages"][0]["content"]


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


# A list loaded in parts: its first 3 posts in the feed, the rest in a batch.
BATCHED = PAGE.replace(
    "<main>" + "".join(card(n) for n in range(1, 7)) + "</main>",
    "<main><div class='feed'>"
    + "".join(card(n) for n in range(1, 4))
    + "<div class='batch'>"
    + "".join(card(n) for n in range(4, 13))
    + "</div></div></main>",
)
FIRST_PART = {**GOOD, "item": "//div[@class='feed']/article"}


@pytest.mark.parametrize(
    ("second", "count"), [(answer(GOOD), 12), (answer(FIRST_PART), 3)]
)
def test_a_rule_that_reaches_part_of_a_list_is_repaired(
    app, run, discover, second, count
):
    # Repaired, or, when the repair does no better, kept as it was.
    handler, sent = model(answer(FIRST_PART), second)

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, {URL: httpx2.Response(200, content=BATCHED, headers=HTML)})
    assert [feed["count"] for feed in proposal["result"]["feeds"]] == [count]
    assert len(sent) == 2
    assert "the page holds 12 with the same tag" in sent[1]["messages"][2]["content"]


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
        # A bot wall answers 401 or 403 too (DataDome, G2).
        (httpx2.Response(401, headers=HTML), "source_refused"),
        (httpx2.Response(403, headers=HTML), "source_refused"),
        (
            httpx2.Response(401, headers={**HTML, "WWW-Authenticate": "Basic"}),
            "needs_sign_in",
        ),
        (
            httpx2.Response(
                200,
                content="<html><head><script src='/_fs-ch-x/script.js'></script>"
                "</head><body></body></html>",
                headers=HTML,
            ),
            "source_refused",
        ),
        (
            httpx2.Response(200, headers={**HTML, "cf-mitigated": "challenge"}),
            "source_refused",
        ),
        (
            httpx2.Response(
                200,
                content="<html><body><nav><a href='/'>Home</a></nav>"
                "<form action='/login' method='post'><input name='user'>"
                "<input type='Password' name='pass'><button>Sign in</button>"
                "</form></body></html>",
                headers=HTML,
            ),
            "needs_sign_in",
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


def test_a_redirect_to_a_login_page_fails_before_any_call(app, run, discover):
    """GitHub's login page has a footer of links, which pass the link check."""
    handler, sent = model(answer(GOOD))
    login = "https://news.example.com/login?return_to=%2Flatest"
    footer = "".join(f"<a href='/about/{n}'>About {n}</a>" for n in range(6))
    page = (
        "<html><body><form action='/session'><input type='password'></form>"
        f"<footer>{footer}</footer></body></html>"
    )
    pages = {
        URL: httpx2.Response(302, headers={"Location": login}),
        login: httpx2.Response(200, content=page, headers=HTML),
    }

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, pages)
    assert (proposal["status"], proposal["error"]["code"]) == (
        "failed",
        "needs_sign_in",
    )
    assert sent == []


def test_a_list_beside_a_login_box_is_analyzed(app, run, discover):
    handler, sent = model(answer(GOOD))
    page = PAGE.replace(
        "</nav>", "</nav><form action='/login'><input type='password'></form>"
    )

    async def body(db, headers):
        set_up_model(app, handler)
        return await discover(headers)

    _, proposal = run(body, {URL: httpx2.Response(200, content=page, headers=HTML)})
    assert proposal["status"] == "ready" and len(sent) == 1


DIGITS_AS_LETTERS = str.maketrans("0123456789", "abcdefghij")


def test_a_long_prompt_asks_before_the_call(app, run, discover):
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        with transaction(db):
            db.execute("UPDATE ai_models SET max_input_tokens = 400000")
        asked = await discover(headers)
        calls = len(sent)
        again = asked[1]["id"]
        gone = await discover(headers, again=again + 1)
        return asked, calls, await discover(headers, confirmed=True, again=again), gone

    big = PAGE.replace(
        "</nav>",
        "</nav>"
        + "".join(
            # A class of its own each, without a digit: no two fold.
            f"<p class='{f'{n:04}'.translate(DIGITS_AS_LETTERS)}'>"
            f"<a href='/p/{n}'>{'word ' * 14}{n}</a></p>"
            for n in range(4_000)
        ),
    )
    (_, asked), calls, (_, proposal), (gone, _) = run(
        body, {URL: httpx2.Response(200, content=big, headers=HTML)}
    )
    assert (asked["status"], asked["result"], calls) == ("confirm", None, 0)
    assert asked["confirm"]["tokens"] > 50_000
    assert proposal["status"] == "ready" and len(sent) == 1
    assert gone == 404


def big_page() -> str:
    return PAGE.replace(
        "</nav>",
        "</nav>"
        + "".join(
            f"<p class='{f'{n:04}'.translate(DIGITS_AS_LETTERS)}'>"
            f"<a href='/p/{n}'>{'word ' * 14}{n}</a></p>"
            for n in range(4_000)
        ),
    )


def ratio(db) -> list[tuple[str, float]]:
    return db.execute("SELECT model, ratio FROM discovery_ratios").fetchall()


def test_a_models_billed_tokens_scale_the_size_it_asks_about(app, run, discover):
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        with transaction(db):
            db.execute("UPDATE ai_models SET max_input_tokens = 400000")
        # A model billed more than the estimate: twice it, at most.
        with transaction(db):
            db.execute(
                "INSERT INTO discovery_ratios VALUES"
                " ((SELECT id FROM providers), (SELECT model FROM ai_models"
                " WHERE kind = 'text'), 5.0, '2026-11-26T00:00:00Z')"
            )
        _, scaled = await discover(headers)
        with transaction(db):
            db.execute("DELETE FROM discovery_ratios")
        _, plain = await discover(headers)
        return plain, scaled

    plain, scaled = run(
        body, {URL: httpx2.Response(200, content=big_page(), headers=HTML)}
    )
    assert plain["status"] == scaled["status"] == "confirm"
    assert scaled["confirm"]["tokens"] == plain["confirm"]["tokens"] * 5
    assert sent == []


@pytest.mark.parametrize(("billed", "learned"), [(1, 0.1), (10_000_000, 2.0)])
def test_an_analysis_learns_its_models_ratio_within_bounds(
    app, run, discover, monkeypatch, billed, learned
):
    monkeypatch.setitem(USAGE, "prompt_tokens", billed)
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, found = await discover(headers)
        return found, ratio(db)

    found, stored = run(body)
    assert found["status"] == "ready" and len(sent) == 1
    assert stored == [(sent[0]["model"], learned)]


def test_no_ratio_is_learned_without_reported_usage(app, run, discover, monkeypatch):
    monkeypatch.setattr(test_discovery_api, "USAGE", {})
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, found = await discover(headers)
        return found, ratio(db)

    found, stored = run(body)
    assert (found["status"], len(sent), stored) == ("ready", 1, [])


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
    assert latest == {"proposal": None, "sent_to": None}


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


@pytest.fixture
def act(app, asgi_get):
    async def act(headers, method, path, body=None):
        reply = await asgi_get(
            app,
            f"{PATH}/{path}",
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return act


def first_feed(proposal: dict) -> str:
    """The `id` of a ready proposal's first feed."""
    return proposal["result"]["feeds"][0]["id"]


def test_a_proposed_feed_is_added_as_a_web_source_due_at_once(
    app, run, send, discover, act
):
    handler, _ = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, proposal = await discover(headers)
        added = await act(
            headers,
            "POST",
            f"{proposal['id']}/add",
            {"feed": first_feed(proposal), "name": " My\nnews "},
        )
        row = db.execute(
            "SELECT s.kind, s.url, s.title, s.next_fetch_at IS NOT NULL, r.pattern,"
            " r.model, r.baseline_items, r.rules_json FROM sources s"
            " JOIN source_rules r ON r.source_id = s.id"
        ).fetchone()
        _, latest = await send(headers, "GET")
        # The same list again is no second source, and says so by the name
        # the user gave it.
        db.execute("UPDATE sources SET custom_title = 'Renamed'")
        _, again = await discover(headers)
        known = again["result"]["feeds"][0]["source"]
        twice = await act(
            headers,
            "POST",
            f"{again['id']}/add",
            {"feed": first_feed(again), "name": "Again"},
        )
        return added, row, latest, known, twice

    (status, source), row, latest, known, (twice, problem) = run(body)
    assert (status, source["kind"], source["title"]) == (201, "web", "My news")
    assert row[:7] == (
        "web",
        URL,
        "My news",
        1,
        GOOD["pattern"],
        "gpt-4.1-mini",
        6,
    )
    assert json.loads(row[7])["item"] == GOOD["item"]
    assert latest == {
        "proposal": None,
        "sent_to": {"provider": "A", "model": "gpt-4.1-mini"},
    }
    assert known == {"id": source["id"], "title": "Renamed"}
    assert (twice, problem["code"]) == (409, "source_exists")


ASIDE = {**GOOD, "item": "//aside//li", "link": "./a", "date": None, "next": None}
MOVED = "https://news.example.com/news"


def test_a_source_analyzed_again_gets_new_rules_and_keeps_the_rest(
    app, run, send, discover, act
):
    handler, _ = model(answer(GOOD), answer(ASIDE), answer(ASIDE))

    async def body(db, headers):
        set_up_model(app, handler)
        _, first = await discover(headers)
        _, source = await act(
            headers,
            "POST",
            f"{first['id']}/add",
            {"feed": first_feed(first), "name": "My news"},
        )
        db.execute(
            "UPDATE sources SET status = 'gone', etag = 'v1', error_count = 4,"
            " error_since = '2026-11-01T10:00:00Z', last_error = 'Gone',"
            " next_fetch_at = NULL"
        )
        db.execute(
            "UPDATE source_rules SET empty_fetches = 5, low_fetches = 5,"
            " empty_since = '2026-11-01T10:00:00Z',"
            " broken_since = '2026-11-01T10:00:00Z'"
        )
        # Its own page, whatever address comes with a proposal run again.
        _, again = await discover(headers, "", source=source["id"])
        status, replaced = await act(
            headers, "POST", f"{again['id']}/add", {"feed": first_feed(again)}
        )
        stored = db.execute(
            "SELECT s.id, s.url, s.title, s.status, s.etag, s.error_count,"
            " s.error_since, s.last_error, s.next_fetch_at IS NOT NULL,"
            " r.baseline_items, r.empty_fetches, r.empty_since, r.broken_since,"
            " r.low_fetches, r.rules_json FROM sources s"
            " JOIN source_rules r ON r.source_id = s.id"
        ).fetchall()
        _, latest = await send(headers, "GET")
        # At a new address, agreed to as a retry is: the source stays the one.
        _, started = await send(
            headers, "POST", {"url": MOVED, "source_id": source["id"]}
        )
        [under_way] = discovery_routes._running.values()
        assert under_way.task is not None
        await under_way.task
        _, moved = await discover(headers, again=started["id"])
        await act(headers, "POST", f"{moved['id']}/add", {"feed": first_feed(moved)})
        urls = db.execute("SELECT id, url FROM sources").fetchall()
        return source, again, status, replaced, stored, latest, moved, urls

    pages = {MOVED: httpx2.Response(200, content=PAGE, headers=HTML)}
    source, again, status, replaced, stored, latest, moved, urls = run(body, pages)
    assert (again["source_id"], again["url"]) == (source["id"], URL)
    assert (status, replaced["id"], replaced["title"]) == (201, source["id"], "My news")
    [row] = stored
    assert row[:14] == (
        source["id"], URL, "My news", "active", None, 0, None, None, 1,
        6, 0, None, None, 0,
    )  # fmt: skip
    assert json.loads(row[14])["item"] == ASIDE["item"]
    assert latest["proposal"] is None
    assert moved["source_id"] == source["id"]
    assert urls == [(source["id"], MOVED)]


def test_a_list_written_with_other_rules_is_still_the_same_source(
    app, run, send, discover, act
):
    """A model rewrites the same rule from one run to the next: the list is
    the one its articles are."""
    reworded = {
        **GOOD,
        "item": '//article[contains(concat(" ", normalize-space(@class), " "),'
        ' " post ")]',
        "link": "./h2/a",
    }
    handler, _ = model(answer(GOOD), answer(reworded))

    async def body(db, headers):
        set_up_model(app, handler)
        _, first = await discover(headers)
        _, source = await act(
            headers,
            "POST",
            f"{first['id']}/add",
            {"feed": first_feed(first), "name": "News"},
        )
        _, again = await discover(headers)
        twice = await act(
            headers,
            "POST",
            f"{again['id']}/add",
            {"feed": first_feed(again), "name": "Again"},
        )
        # A source that is gone no longer counts.
        db.execute("DELETE FROM sources")
        _, latest = await send(headers, "GET")
        return source, again, twice, latest

    source, again, (status, problem), latest = run(body)
    [feed] = again["result"]["feeds"]
    assert feed["rules"]["item"] == reworded["item"]
    assert feed["source"] == {"id": source["id"], "title": "News"}
    assert (status, problem["code"]) == (409, "source_exists")
    assert latest["proposal"]["result"]["feeds"][0]["source"] is None


def test_only_a_web_source_is_analyzed_again_and_never_into_another(
    app, run, send, discover, act
):
    handler, _ = model(answer(GOOD), answer(ASIDE), answer(GOOD))
    # The aside lists other articles than the main list.
    page = PAGE.replace("<li><a href='/a/", "<li><a href='/b/")

    async def body(db, headers):
        set_up_model(app, handler)
        with transaction(db):
            [feed] = db.execute(
                "INSERT INTO sources (kind, url, title, created_at) VALUES"
                " ('rss', 'https://a.example.com/feed', 'A', '2026-11-01T10:00:00Z')"
                " RETURNING id"
            ).fetchone()
        no_page = await send(headers, "POST", {"source_id": feed})
        hidden = "https://***@news.example.com/latest"
        unknown = await send(headers, "POST", {"url": URL, "source_id": 999})
        ids = []
        for _ in range(2):
            _, proposal = await discover(headers)
            _, source = await act(
                headers,
                "POST",
                f"{proposal['id']}/add",
                {"feed": first_feed(proposal), "name": "News"},
            )
            ids.append(source["id"])
        # The second source would read the first one's list.
        _, again = await discover(headers, "", source=ids[1])
        same = await act(
            headers, "POST", f"{again['id']}/add", {"feed": first_feed(again)}
        )
        # An address as shown, its password hidden, would lose the password.
        masked = await send(headers, "POST", {"url": hidden, "source_id": ids[1]})
        return no_page, unknown, same, masked

    pages = {URL: httpx2.Response(200, content=page, headers=HTML)}
    no_page, unknown, (status, problem), masked = run(body, pages)
    assert (masked[0], masked[1]["code"]) == (422, "masked_url")
    assert (no_page[0], no_page[1]["code"]) == (404, "not_found")
    assert (unknown[0], unknown[1]["code"]) == (404, "not_found")
    assert (status, problem["code"]) == (409, "source_exists")


def test_a_proposal_ends_with_its_last_feed(app, run, send, discover, act):
    sidebar = {**GOOD, "name": "Sidebar", "item": "//aside//li", "link": "./a"}
    # The sidebar lists other articles than the main list.
    other = PAGE.replace("<li><a href='/a/", "<li><a href='/b/")
    handler, _ = model(answer(GOOD, sidebar))

    async def body(db, headers):
        set_up_model(app, handler)
        _, proposal = await discover(headers)
        number = proposal["id"]
        names = [feed["name"] for feed in proposal["result"]["feeds"]]
        main, side = (feed["id"] for feed in proposal["result"]["feeds"])
        none = await act(headers, "DELETE", f"{number}?feed=0")
        added = await act(headers, "POST", f"{number}/add", {"feed": main, "name": "A"})
        _, left = await send(headers, "GET")
        # A stale click on the list added, now that the other is first.
        again = await act(headers, "POST", f"{number}/add", {"feed": main, "name": "A"})
        dismissed = await act(headers, "DELETE", f"{number}?feed={side}")
        _, after = await send(headers, "GET")
        return names, none[0], added[0], left["proposal"], again, dismissed[0], after

    names, none, added, left, (again, problem), dismissed, after = run(
        body, {URL: httpx2.Response(200, content=other, headers=HTML)}
    )
    assert names == ["Example News", "Sidebar"]
    assert (none, added, again, dismissed) == (404, 201, 404, 204)
    assert problem["code"] == "not_found"
    assert [feed["name"] for feed in left["result"]["feeds"]] == ["Sidebar"]
    assert after["proposal"] is None


def test_only_a_feed_of_a_ready_proposal_can_be_added(app, run, discover, act):
    handler, _ = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, proposal = await discover(headers)
        number, feed = proposal["id"], first_feed(proposal)
        no_feed = await act(
            headers, "POST", f"{number}/add", {"feed": "1", "name": "A"}
        )
        other = await act(
            headers, "POST", f"{number + 1}/add", {"feed": feed, "name": "A"}
        )
        blank = await act(
            headers, "POST", f"{number}/add", {"feed": feed, "name": " \n"}
        )
        with transaction(db):
            db.execute("UPDATE feed_proposals SET status = 'failed'")
        failed = await act(
            headers, "POST", f"{number}/add", {"feed": feed, "name": "A"}
        )
        return (
            no_feed,
            other,
            blank,
            failed,
            db.execute("SELECT count(*) FROM sources WHERE kind = 'web'").fetchone(),
        )

    no_feed, other, blank, failed, sources = run(body)
    assert [reply[0] for reply in (no_feed, other, blank, failed)] == [
        404,
        404,
        422,
        404,
    ]
    assert blank[1]["code"] == "invalid_name"
    assert sources == (0,)


def test_a_dismissed_proposal_is_gone_and_its_analysis_stopped(
    app, run, send, discover, act
):
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        _, first = await send(headers, "POST", {"url": URL})
        [stopped] = discovery_routes._running.values()
        status, _ = await act(headers, "DELETE", str(first["id"]))
        # Another may start at once, and the stopped one leaves it alone.
        await send(headers, "POST", {"url": URL})
        assert stopped.task is not None
        await asyncio.gather(stopped.task, return_exceptions=True)
        [run] = discovery_routes._running.values()
        assert run.task is not None
        await run.task
        _, latest = await send(headers, "GET")
        await act(headers, "DELETE", str(latest["proposal"]["id"]))
        _, after = await send(headers, "GET")
        return status, stopped.task.cancelled(), latest, after

    status, cancelled, latest, after = run(body)
    assert (status, cancelled) == (204, True)
    assert latest["proposal"]["status"] == "ready" and len(sent) == 1
    assert after["proposal"] is None


def test_an_analysis_a_restart_cut_has_failed(app, run):
    async def before(db, headers):
        with transaction(db):
            db.execute(
                "INSERT INTO feed_proposals (user_id, url, status, created_at)"
                " VALUES (1, ?, 'running', '2026-11-01T10:00:00Z')",
                (URL,),
            )

    async def restarted():
        async with app.router.lifespan_context(app):
            return app.state.db.writer.execute(
                "SELECT status, error_json FROM feed_proposals"
            ).fetchone()

    run(before)
    status, error = asyncio.run(restarted())
    assert (status, json.loads(error)["code"]) == (
        "failed",
        "feed_discovery_interrupted",
    )


def test_proposals_are_kept_a_day(run):
    now = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)

    async def body(db, headers):
        with transaction(db):
            for at in ("2026-11-01T10:00:00Z", "2026-11-01T10:00:01Z"):
                db.execute(
                    "INSERT INTO feed_proposals (user_id, url, status, created_at)"
                    " VALUES (1, ?, 'ready', ?)",
                    (URL, at),
                )
        deleted = discovery_routes.purge_proposals(db, now)
        return deleted, db.execute("SELECT created_at FROM feed_proposals").fetchall()

    assert run(body) == (1, [("2026-11-01T10:00:01Z",)])


def test_beside_a_whole_list_one_reaching_part_of_its_own_is_kept():
    aside = {**GOOD, "name": "Most read", "item": "//aside//li", "link": "./a"}
    # The box's own articles, not the list's.
    page = load_html(BATCHED.replace("<li><a href='/a/", "<li><a href='/b/"))
    assert page is not None
    found = checked(FEED_DISCOVERY.parse(answer(FIRST_PART, aside)), page, URL, ())
    # No repair call: both are proposed, the aside's plain `li` unchecked.
    assert [len(feed.listing.entries) for feed in found.feeds] == [3, 6]


def test_look_alikes_outside_the_list_are_not_its_rest():
    # Six posts, then twenty more of the same kind in a box below the list.
    more = "".join(card(n) for n in range(10, 30))
    page = load_html(PAGE.replace("</main>", f"</main><section>{more}</section>"))
    assert page is not None
    found = checked(
        FEED_DISCOVERY.parse(answer({**GOOD, "item": "//main/article"})),
        page,
        URL,
        (),
    )
    assert [len(feed.listing.entries) for feed in found.feeds] == [6]
    assert found.short == ()
