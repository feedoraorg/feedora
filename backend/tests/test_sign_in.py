"""Sign-in sessions of the signed-in browser (architecture §7.6), on a fake
chromedriver."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from test_browser import FakeDriver
from test_web_sources import add_web

from feedora.browser import pages
from feedora.browser import sign_in as sign_in_module
from feedora.browser.pages import read_page
from feedora.browser.sign_in import (
    Busy,
    Ended,
    SignIns,
    due_after_sign_in,
    sign_out_all,
)
from feedora.browser.webdriver import Availability, Browser, BrowserError
from feedora.core.db import db_time, start_database
from feedora.core.http import BlockedAddress

SITE = "https://www.reddit.com/"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


async def counted(page: bytes) -> int:
    """Counts one thing on any page: it is read once it settles."""
    return 1


async def public(url: str) -> str:
    return url


def browser_of(driver: FakeDriver) -> Browser:
    browser = Browser(
        "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
    )
    browser.availability = Availability.READY
    return browser


def add_browser_source(db, url, signed_out=None) -> int:
    source_id = add_web(db, url, next_fetch_at="2999-01-01T00:00:00Z")
    db.execute(
        "UPDATE source_rules SET via_browser = 1, signed_out_since = ?"
        " WHERE source_id = ?",
        (signed_out, source_id),
    )
    return source_id


def opened_urls(driver: FakeDriver) -> list[str]:
    return [
        b["url"]
        for m, p, b in driver.requests
        if m == "POST" and p.endswith("/url") and b is not None
    ]


@pytest.fixture
def db(tmp_path):
    database = start_database(tmp_path)
    yield database.writer
    database.close()


def test_a_sign_in_shows_the_window_until_done(db):
    driver = FakeDriver()
    signed_out = add_browser_source(db, "https://reddit.com/r/selfhosted", db_time(NOW))
    signed_in = add_browser_source(db, "https://www.reddit.com/r/python")
    elsewhere = add_browser_source(db, "https://x.com/home", db_time(NOW))
    ended = []

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(
            browser, db, on_end=lambda: ended.append(1), check=public, now=lambda: NOW
        )
        try:
            opened = await sign_ins.start(SITE)
            during = (
                sign_ins.open is opened,
                set(driver.sessions),
                browser.lock.locked(),
            )
            with pytest.raises(Busy):
                await sign_ins.start(SITE)
            await sign_ins.end()
            return opened, during
        finally:
            await browser.aclose()

    opened, (is_open, sessions, locked) = asyncio.run(run())
    assert opened.expires_at == NOW + timedelta(minutes=15)
    assert (is_open, len(sessions), locked) == (True, 1, True)
    # Visible, with images, at the screen's size.
    options = driver.new_session()["goog:chromeOptions"]
    # Through Debian's launcher, which turns the sandbox off where the
    # container can't give it one.
    assert options["binary"] == "/usr/bin/chromium"
    assert "--headless=new" not in options["args"]
    assert "--window-size=1280,800" in options["args"]
    assert options["prefs"] == {"profile.managed_default_content_settings.images": 1}
    assert not any(arg.startswith("--blink-settings") for arg in options["args"])
    # The window shows no "controlled by automated test software" bar.
    assert options["excludeSwitches"] == ["enable-automation"]
    assert "--disable-blink-features=AutomationControlled" in options["args"]
    assert opened_urls(driver) == [SITE]
    assert driver.sessions == set()
    assert ended == [1]
    # The signed-out sources of that site are due at once, and no other.
    due = dict(db.execute("SELECT id, next_fetch_at FROM sources").fetchall())
    assert due[signed_out] == db_time(NOW)
    assert due[signed_in] == due[elsewhere] == "2999-01-01T00:00:00Z"


def test_a_sign_in_ends_by_itself_at_its_limit(db):
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public, limit=timedelta(seconds=0.05))
        try:
            opened = await sign_ins.start(SITE)
            assert opened.task is not None
            await opened.task
            return sign_ins.open
        finally:
            await browser.aclose()

    assert asyncio.run(run()) is None
    assert driver.sessions == set()


def test_fetches_wait_for_a_sign_in_and_an_analysis_gives_up(db, monkeypatch):
    monkeypatch.setattr(pages, "SETTLE", 0.0)
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public)
        try:
            await sign_ins.start(SITE)
            with pytest.raises(BrowserError) as busy:
                await read_page(browser, db, SITE, counted, check=public, max_wait=0.05)
            waiting = asyncio.create_task(
                read_page(browser, db, SITE, counted, check=public)
            )
            await asyncio.sleep(0.05)
            before = waiting.done()
            await sign_ins.end()
            await waiting
            return busy.value.code, before
        finally:
            await browser.aclose()

    assert asyncio.run(run()) == ("busy", False)
    assert driver.sessions == set()


def test_a_private_address_is_never_opened(db):
    driver = FakeDriver()

    async def blocked(url: str) -> str:
        raise BlockedAddress("private")

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=blocked)
        try:
            with pytest.raises(BlockedAddress):
                await sign_ins.start("http://192.168.1.1/")
            return sign_ins.open
        finally:
            await browser.aclose()

    assert asyncio.run(run()) is None
    assert driver.requests == []


def test_a_browser_that_fails_to_open_leaves_no_sign_in(db):
    driver = FakeDriver()
    driver.down = True
    ended = []

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, on_end=lambda: ended.append(1), check=public)
        try:
            with pytest.raises(BrowserError):
                await sign_ins.start(SITE)
            await asyncio.sleep(0)
            return sign_ins.open, browser.lock.locked()
        finally:
            await browser.aclose()

    assert asyncio.run(run()) == (None, False)
    assert ended == []


def test_shutdown_ends_an_open_sign_in(db):
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public)
        try:
            await sign_ins.start(SITE)
            await sign_ins.close()
            return sign_ins.open
        finally:
            await browser.aclose()

    assert asyncio.run(run()) is None
    assert driver.sessions == set()


def test_sign_out_clears_every_cookie_and_each_sites_storage(db):
    driver = FakeDriver()
    add_browser_source(db, "https://www.reddit.com/r/selfhosted")
    add_browser_source(db, "https://www.reddit.com/r/python")
    add_browser_source(db, "https://x.com/home")
    add_web(db, "https://news.example.com/plain")

    async def run():
        browser = browser_of(driver)
        try:
            await sign_out_all(browser, db)
        finally:
            await browser.aclose()

    asyncio.run(run())
    commands = [
        (b["cmd"], b["params"])
        for m, p, b in driver.requests
        if p.endswith("/goog/cdp/execute") and b is not None
    ]
    assert commands == [
        ("Storage.clearCookies", {}),
        (
            "Storage.clearDataForOrigin",
            {"origin": "https://www.reddit.com", "storageTypes": "all"},
        ),
        (
            "Storage.clearDataForOrigin",
            {"origin": "https://x.com", "storageTypes": "all"},
        ),
    ]
    assert driver.sessions == set()


def test_only_signed_out_sources_of_the_site_are_due(db):
    gone = add_browser_source(db, "https://reddit.com/r/a", db_time(NOW))
    db.execute("UPDATE sources SET status = 'gone' WHERE id = ?", (gone,))
    assert due_after_sign_in(db, "https://reddit.com/", NOW) == 0


# The routes, in the started app.


@pytest.fixture
def with_driver(app, sign_in, asgi_get, monkeypatch):
    """Runs `body(send)` in the started app, its browser a fake chromedriver
    and the guard letting any address through."""
    from feedora.browser import sign_in as module

    async def run(body, driver: FakeDriver):
        async with app.router.lifespan_context(app):
            await app.state.browser.aclose()
            app.state.browser = Browser(
                "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
            )
            app.state.sign_ins = module.SignIns(
                app.state.browser, app.state.db.writer, check=public
            )
            headers = sign_in(app)

            async def send(method, path, body=None):
                reply = await asgi_get(
                    app,
                    path,
                    {**headers, "content-type": "application/json"},
                    method=method,
                    content=json.dumps(body).encode() if body is not None else b"",
                )
                return reply.status, json.loads(reply.body) if reply.body else None

            try:
                return await body(send)
            finally:
                await app.state.sign_ins.close()

    return lambda body, driver: asyncio.run(run(body, driver))


def test_the_routes_open_and_end_a_sign_in(with_driver):
    driver = FakeDriver()

    async def body(send):
        started = await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        _, status = await send("GET", "/api/status")
        _, current = await send("GET", "/api/browser/sign-in")
        again = await send("POST", "/api/browser/sign-in", {"url": "x.com"})
        sign_out = await send("POST", "/api/browser/sign-out-all")
        ended = await send("POST", "/api/browser/sign-in/done")
        _, after = await send("GET", "/api/status")
        _, none = await send("GET", "/api/browser/sign-in")
        return started, status, current, again, sign_out, ended, after, none

    started, status, current, again, sign_out, ended, after, none = with_driver(
        body, driver
    )
    assert started[0] == 201
    assert started[1]["url"] == "https://reddit.com"
    assert status["browser"] == "signing_in"
    assert current["sign_in"]["expires_at"] == started[1]["expires_at"]
    assert (again[0], again[1]["code"]) == (409, "browser_busy")
    assert (sign_out[0], sign_out[1]["code"]) == (409, "browser_busy")
    assert ended == (204, None)
    assert after["browser"] == "ready"
    assert none == {"sign_in": None}
    assert driver.sessions == set()


@pytest.mark.parametrize("url", ["", "ftp://example.com/", "javascript:alert(1)"])
def test_a_sign_in_needs_a_web_address(with_driver, url):
    async def body(send):
        return await send("POST", "/api/browser/sign-in", {"url": url})

    status, problem = with_driver(body, FakeDriver())
    assert (status, problem["code"]) == (422, "unsupported_url")


def test_without_the_browser_no_sign_in_starts(with_driver):
    driver = FakeDriver()
    driver.ready = False

    async def body(send):
        return await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})

    status, problem = with_driver(body, driver)
    assert (status, problem["code"]) == (503, "browser_unreachable")
    assert driver.sessions == set()


def test_two_sign_ins_at_once_open_one_window(db):
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public)
        try:
            results = await asyncio.gather(
                sign_ins.start(SITE), sign_ins.start(SITE), return_exceptions=True
            )
            opened = len(driver.sessions)
            await sign_ins.end()
            return [type(r).__name__ for r in results], opened
        finally:
            await browser.aclose()

    assert asyncio.run(run()) == (["SignIn", "Busy"], 1)
    assert driver.sessions == set()


def test_done_before_the_window_shows_never_shows_it(db):
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public)
        try:
            # A fetch holds the browser.
            await browser.lock.acquire()
            starting = asyncio.create_task(sign_ins.start(SITE))
            await asyncio.sleep(0.01)
            await sign_ins.end()
            browser.lock.release()
            with pytest.raises(Ended):
                await starting
            return sign_ins.open, browser.lock.locked()
        finally:
            await browser.aclose()

    assert asyncio.run(run()) == (None, False)
    assert [p for m, p, b in driver.requests if p == "/session"] == []


def test_a_request_that_goes_away_ends_its_sign_in(db):
    driver = FakeDriver()

    async def run():
        browser = browser_of(driver)
        sign_ins = SignIns(browser, db, check=public)
        try:
            await browser.lock.acquire()
            starting = asyncio.create_task(sign_ins.start(SITE))
            await asyncio.sleep(0.01)
            starting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await starting
            browser.lock.release()
            await asyncio.sleep(0.01)
            return sign_ins.open, browser.lock.locked()
        finally:
            await browser.aclose()

    assert asyncio.run(run()) == (None, False)
    assert driver.sessions == set()
    assert [p for m, p, b in driver.requests if p == "/session"] == []


def test_a_sign_in_keeps_a_sites_pause(db):
    source_id = add_browser_source(db, "https://reddit.com/r/a", db_time(NOW))
    until = db_time(NOW + timedelta(hours=2))
    db.execute(
        "UPDATE source_rules SET paused_until = ? WHERE source_id = ?",
        (until, source_id),
    )
    assert due_after_sign_in(db, "https://reddit.com/", NOW) == 1
    [next_at] = db.execute(
        "SELECT next_fetch_at FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    assert next_at == until


@pytest.mark.parametrize(
    "url, origin",
    [
        ("https://Example.com:443/x", "https://example.com"),
        ("http://example.com:8080/x", "http://example.com:8080"),
        ("https://user:pw@example.com/", "https://example.com"),
        ("ftp://example.com/", None),
    ],
)
def test_an_origin_is_written_as_browsers_write_it(url, origin):
    assert sign_in_module._origin(url) == origin
