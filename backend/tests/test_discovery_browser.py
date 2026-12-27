# SPDX-License-Identifier: AGPL-3.0-only

"""Analyze with the browser (architecture §11.9, Through the browser): the
page is read through the signed-in browser, here a fake chromedriver."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from test_browser import FakeDriver
from test_digests import set_up_model
from test_discovery import GOOD, PAGE
from test_discovery_api import (  # noqa: F401 (fixtures)
    URL,
    act,
    answer,
    discover,
    first_feed,
    model,
    run,
    send,
)

from feedora.browser import pages
from feedora.browser.webdriver import Availability, Browser
from feedora.core import http
from feedora.core.db import db_time
from feedora.sources import discovery_routes

LOGIN = (
    "<html><body><form><input name='user'><input type='password' name='p'>"
    "</form></body></html>"
)


@pytest.fixture(autouse=True)
def public(monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(http, "_resolve", resolve)
    monkeypatch.setattr(pages, "SETTLE", 0.0)
    monkeypatch.setattr(pages, "POLL_INTERVAL", 0.0)
    # A page whose links never settle is read as it is at once.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 0.0)


def with_browser(app, driver: FakeDriver, ready: bool = True) -> None:
    app.state.browser = Browser(
        "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
    )
    if ready:
        app.state.browser.availability = Availability.READY


def nothing_fetched(fetched: list[str]):
    def site(request):
        fetched.append(str(request.url))
        return httpx2.Response(404)

    return site


def test_a_page_is_analyzed_through_the_browser_and_added_as_such(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
    act,  # noqa: F811
):
    handler, _ = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [PAGE]
    fetched: list[str] = []

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        _, proposal = await discover(headers, via_browser=True)
        added = await act(
            headers,
            "POST",
            f"{proposal['id']}/add",
            {"feed": first_feed(proposal), "name": "News"},
        )
        row = db.execute(
            "SELECT s.text_from, r.via_browser FROM sources s"
            " JOIN source_rules r ON r.source_id = s.id"
        ).fetchone()
        return proposal, added[0], row

    proposal, added, row = run(body, handler=nothing_fetched(fetched))
    assert (proposal["status"], proposal["via_browser"]) == ("ready", True)
    assert proposal["result"]["via_browser"] is True
    [feed] = proposal["result"]["feeds"]
    assert feed["count"] == 6
    # No article's page is fetched: their text is the list's.
    assert feed["samples"] == []
    assert fetched == []
    assert driver.sessions == set()
    assert (added, row) == (201, ("feed", 1))


def test_without_the_browser_nothing_starts(app, run, send):  # noqa: F811
    handler, sent = model(answer(GOOD))

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, FakeDriver(), ready=False)
        return await send(headers, "POST", {"url": URL, "via_browser": True})

    status, problem = run(body)
    assert (status, problem["code"]) == (503, "browser_unreachable")
    assert sent == []


def test_an_analysis_says_it_waits_for_the_browser(
    app,
    run,  # noqa: F811
    send,  # noqa: F811
):
    handler, _ = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [PAGE]

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        browser = app.state.browser
        # A sign-in holds the browser.
        await browser.lock.acquire()
        status, _ = await send(headers, "POST", {"url": URL, "via_browser": True})
        steps = []
        while not steps or steps[-1] != "waiting":
            await asyncio.sleep(0.01)
            _, latest = await send(headers, "GET")
            steps.append(latest["proposal"]["step"])
        browser.lock.release()
        [running] = discovery_routes._running.values()
        assert running.task is not None
        await running.task
        _, latest = await send(headers, "GET")
        return status, steps[-1], latest["proposal"]["status"]

    assert run(body) == (202, "waiting", "ready")


def test_a_sign_in_page_in_the_browser_needs_a_sign_in_again(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
):
    handler, sent = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [LOGIN]

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        return await discover(headers, via_browser=True)

    _, proposal = run(body)
    assert proposal["error"]["code"] == "needs_sign_in"
    assert "signed-in browser" in proposal["error"]["detail"]
    assert sent == []


# Reddit's answer to a browser it blocks (headless Chrome, for one).
BLOCKED = (
    "<html><body><h1>whoa there, pardner!</h1><p>You\u2019ve been blocked by"
    " network security.</p><p>If you think you've been blocked by mistake,"
    " <a href='https://support.example.com/ticket'>file a ticket below</a>.</p>"
    "</body></html>"
)


def test_a_page_that_says_the_browser_is_blocked_is_refused(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
):
    handler, sent = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [BLOCKED]

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        return await discover(headers, via_browser=True)

    _, proposal = run(body)
    assert proposal["error"]["code"] == "source_refused"
    assert sent == []


def test_a_source_read_through_the_browser_is_analyzed_again_through_it(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
    act,  # noqa: F811
):
    handler, _ = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [PAGE]

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        _, first = await discover(headers, via_browser=True)
        status, source = await act(
            headers,
            "POST",
            f"{first['id']}/add",
            {"feed": first_feed(first), "name": "News"},
        )
        _, again = await discover(headers, source=source["id"])
        # Try again keeps the browser too.
        _, retried = await discover(headers, again=again["id"])
        return status, again, retried

    status, again, retried = run(body, handler=nothing_fetched([]))
    assert status == 201
    assert (again["via_browser"], again["result"]["via_browser"]) == (True, True)
    assert retried["via_browser"] is True


def test_a_browser_source_added_on_a_paused_site_waits_for_its_pause(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
    act,  # noqa: F811
):
    handler, _ = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [PAGE]
    until = "2999-01-01T00:00:00Z"

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        # Another page of the same site, paused after a bot check.
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at, next_fetch_at)"
            " VALUES ('web', 'https://news.example.com/world', 'World',"
            " '2026-11-01T00:00:00Z', ?)",
            (until,),
        )
        db.execute(
            "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
            " prompt_hash, created_at, baseline_items, via_browser, paused_until)"
            " VALUES (last_insert_rowid(), '{}', 'p', 'm', 'h',"
            " '2026-11-01T00:00:00Z', 3, 1, ?)",
            (until,),
        )
        _, proposal = await discover(headers, via_browser=True)
        _, source = await act(
            headers,
            "POST",
            f"{proposal['id']}/add",
            {"feed": first_feed(proposal), "name": "News"},
        )
        return db.execute(
            "SELECT s.next_fetch_at, r.paused_until FROM sources s"
            " JOIN source_rules r ON r.source_id = s.id WHERE s.id = ?",
            (source["id"],),
        ).fetchone()

    assert run(body, handler=nothing_fetched([])) == (until, until)


def test_analyzed_again_a_browser_source_waits_an_hour_after_its_fetch(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
    act,  # noqa: F811
):
    handler, _ = model(answer(GOOD))
    driver = FakeDriver()
    driver.pages[URL] = [PAGE]

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        _, first = await discover(headers, via_browser=True)
        _, source = await act(
            headers,
            "POST",
            f"{first['id']}/add",
            {"feed": first_feed(first), "name": "News"},
        )
        # Fetched just now, by the loop or as here.
        db.execute(
            "UPDATE sources SET last_fetch_at = ? WHERE id = ?",
            (db_time(datetime.now(UTC)), source["id"]),
        )
        _, again = await discover(headers, source=source["id"])
        await act(headers, "POST", f"{again['id']}/add", {"feed": first_feed(again)})
        [next_at] = db.execute(
            "SELECT next_fetch_at FROM sources WHERE id = ?", (source["id"],)
        ).fetchone()
        return next_at

    next_at = datetime.fromisoformat(run(body, handler=nothing_fetched([])))
    assert next_at > datetime.now(UTC) + timedelta(minutes=55)


def test_a_browser_that_stops_answering_is_unreachable(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
):
    handler, sent = model(answer(GOOD))
    driver = FakeDriver()
    driver.down = True

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        return await discover(headers, via_browser=True)

    _, proposal = run(body)
    assert proposal["error"]["code"] == "browser_unreachable"
    assert sent == []


def test_a_page_that_ends_on_a_private_address_is_never_read(
    app,
    run,  # noqa: F811
    discover,  # noqa: F811
    monkeypatch,
):
    handler, sent = model(answer(GOOD))
    driver = FakeDriver()
    driver.redirects[URL] = "http://192.168.1.1/"
    driver.pages["http://192.168.1.1/"] = [PAGE]

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(http, "_resolve", resolve)

    async def body(db, headers):
        set_up_model(app, handler)
        with_browser(app, driver)
        return await discover(headers, via_browser=True)

    _, proposal = run(body)
    assert proposal["error"]["code"] == "source_unreachable"
    assert sent == []
    assert driver.sessions == set()
