# SPDX-License-Identifier: AGPL-3.0-only

"""Sign-in sessions of the signed-in browser (architecture §7.6), on a fake
chromedriver."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from test_browser import FakeDriver
from test_browser_sources import CHROME_ERROR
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
    at `url` and the guard letting any address through."""
    from feedora.browser import sign_in as module

    async def run(body, driver: FakeDriver, url: str):
        async with app.router.lifespan_context(app):
            await app.state.browser.aclose()
            app.state.browser = Browser(
                url, transport=httpx2.MockTransport(driver.handler)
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

    return lambda body, driver, url="http://browser:4444": asyncio.run(
        run(body, driver, url)
    )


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


def test_a_site_chromium_cant_open_is_unreachable_not_the_browser(with_driver):
    driver = FakeDriver()
    driver.failing["https://reddit.com"] = "net::ERR_CERT_DATE_INVALID"

    async def body(send):
        reply = await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        _, current = await send("GET", "/api/browser/sign-in")
        return reply, current

    (status, problem), current = with_driver(body, driver)
    assert (status, problem["code"]) == (502, "source_unreachable")
    assert "ERR_CERT_DATE_INVALID" in problem["said"]
    assert current == {"sign_in": None}
    assert driver.sessions == set()


def test_a_sign_in_onto_chromiums_error_page_is_unreachable(with_driver):
    # An empty response: the navigation succeeds, into Chromium's own page.
    driver = FakeDriver()
    driver.redirects["http://neverssl.com/"] = "chrome-error://chromewebdata/"
    driver.pages["chrome-error://chromewebdata/"] = [CHROME_ERROR]

    async def body(send):
        reply = await send(
            "POST", "/api/browser/sign-in", {"url": "http://neverssl.com/"}
        )
        _, current = await send("GET", "/api/browser/sign-in")
        return reply, current

    (status, problem), current = with_driver(body, driver)
    assert (status, problem["code"]) == (502, "source_unreachable")
    assert problem["said"].endswith("ERR_EMPTY_RESPONSE")
    assert current == {"sign_in": None}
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


def cdp_calls(driver: FakeDriver) -> list[tuple[str, dict]]:
    return [
        (b["cmd"], b["params"])
        for m, p, b in driver.requests
        if p.endswith("/goog/cdp/execute") and b is not None
    ]


def input_calls(driver: FakeDriver) -> list[tuple[str, dict]]:
    return [(c, p) for c, p in cdp_calls(driver) if c.startswith("Input.")]


def test_any_text_is_inserted_and_lines_and_tabs_are_keys(with_driver):
    driver = FakeDriver()

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        driver.requests.clear()
        return await send(
            "POST",
            "/api/browser/sign-in/type",
            {"text": "Żółć 中文 😀\tl\u2019été\r\nok"},
        )

    assert with_driver(body, driver) == (204, None)
    calls = input_calls(driver)
    assert calls[0] == ("Input.insertText", {"text": "Żółć 中文 😀"})
    assert [c[1].get("key") for c in calls[1:3]] == ["Tab", "Tab"]
    assert [c[1]["type"] for c in calls[1:3]] == ["keyDown", "keyUp"]
    assert calls[3] == ("Input.insertText", {"text": "l\u2019été"})
    # One Enter for a CRLF.
    assert [c[1].get("key") for c in calls[4:6]] == ["Enter", "Enter"]
    assert calls[6:] == [("Input.insertText", {"text": "ok"})]


def test_text_goes_in_the_page_while_it_holds_the_focus(with_driver):
    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {"frameTree": {"frame": {"id": "F1"}}},
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": {"result": {"type": "boolean", "value": True}},
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        driver.requests.clear()
        return await send("POST", "/api/browser/sign-in/type", {"text": "a"})

    assert with_driver(body, driver) == (204, None)
    calls = cdp_calls(driver)
    # Asked in Feedora's own world: the page's scripts can't answer for it.
    assert calls[1] == (
        "Page.createIsolatedWorld",
        {"frameId": "F1", "worldName": "feedora"},
    )
    assert calls[2][1]["contextId"] == 7
    assert calls[2][1]["expression"] == "document.hasFocus()"
    assert calls[3:] == [("Input.insertText", {"text": "a"})]


def test_text_for_the_address_bar_is_typed_as_keys_on_the_screen(
    with_driver, monkeypatch
):
    """The person clicked the address bar: the page has lost the focus, and
    DevTools would insert the text into the page, never the bar."""
    from test_browser_screen import FakeX11vnc

    from feedora.browser import screen

    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {"frameTree": {"frame": {"id": "F1"}}},
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": {"result": {"type": "boolean", "value": False}},
    }
    vnc = FakeX11vnc()
    monkeypatch.setattr(screen, "KEY_GAP", 0)

    async def body(send):
        monkeypatch.setattr(screen, "VNC_PORT", await vnc.start())
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        typed = await send("POST", "/api/browser/sign-in/type", {"text": "x.fr\n"})
        await asyncio.sleep(0.05)
        assert vnc.server is not None
        vnc.server.close()
        # The screen can't be reached.
        vnc.server = None
        monkeypatch.setattr(screen, "VNC_PORT", 1)
        unreachable = await send("POST", "/api/browser/sign-in/type", {"text": "a"})
        return typed, unreachable

    # The screen is on the browser's host.
    typed, unreachable = with_driver(body, driver, "http://127.0.0.1:4444")
    assert typed == (204, None)
    assert input_calls(driver) == []
    pressed = [keysym for down, keysym in vnc.keys if down]
    assert pressed == [ord("x"), ord("."), ord("f"), ord("r"), 0xFF0D]
    assert len(vnc.keys) == 2 * len(pressed)
    assert (unreachable[0], unreachable[1]["code"]) == (503, "browser_unreachable")


def focused_in(*windows: str) -> dict:
    """DevTools answers where the pages of `windows` hold the focus."""
    return {
        "Page.getFrameTree": {"frameTree": {"frame": {"id": "F1"}}},
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": lambda driver: {
            "result": {"type": "boolean", "value": driver.window in windows}
        },
    }


def test_text_goes_in_a_page_that_cant_be_asked(with_driver):
    """A page loading meanwhile, or with a dialog open, counts as holding the
    focus, as before."""
    driver = FakeDriver()
    driver.cdp = {
        **focused_in(),
        "Runtime.evaluate": httpx2.Response(
            500,
            json={"value": {"error": "unknown error", "message": "no context"}},
        ),
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        return await send("POST", "/api/browser/sign-in/type", {"text": "a"})

    assert with_driver(body, driver) == (204, None)
    assert input_calls(driver) == [("Input.insertText", {"text": "a"})]


def test_text_never_goes_as_keys_into_another_windows_page(with_driver):
    """A popup is the newest window, but its opener's page holds the focus:
    the text goes into the popup's page, as before, never as keys typed into
    the opener's field."""
    driver = FakeDriver()
    driver.cdp = focused_in("w1")

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        driver.windows = ["w1", "w2"]
        typed = await send("POST", "/api/browser/sign-in/type", {"text": "a"})
        return typed, driver.window

    assert with_driver(body, driver) == ((204, None), "w2")
    inserted = [
        (m, p)
        for m, p, b in driver.requests
        if b and b.get("cmd") == "Input.insertText"
    ]
    assert len(inserted) == 1


def test_keys_for_the_bar_have_a_size_and_one_text_goes_at_a_time(
    with_driver, monkeypatch
):
    from test_browser_screen import FakeX11vnc

    from feedora.browser import screen
    from feedora.browser import sign_in as module

    driver = FakeDriver()
    driver.cdp = focused_in()
    vnc = FakeX11vnc()
    monkeypatch.setattr(screen, "KEY_GAP", 0.01)

    async def body(send):
        monkeypatch.setattr(screen, "VNC_PORT", await vnc.start())
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        too_long = await send(
            "POST", "/api/browser/sign-in/type", {"text": "a" * (module.MAX_KEYS + 1)}
        )
        first = asyncio.create_task(
            send("POST", "/api/browser/sign-in/type", {"text": "abcdefghij"})
        )
        await asyncio.sleep(0.05)
        second = await send("POST", "/api/browser/sign-in/type", {"text": "x"})
        # Done while keys are typed: they stop, and the session ends after.
        await send("POST", "/api/browser/sign-in/done")
        assert first.done()
        await first
        await asyncio.wait_for(vnc.left.wait(), 5)
        assert vnc.server is not None
        vnc.server.close()
        return too_long, second

    too_long, second = with_driver(body, driver, "http://127.0.0.1:4444")
    assert (too_long[0], too_long[1]["code"]) == (422, "too_long_for_bar")
    assert (second[0], second[1]["code"]) == (409, "typing")
    pressed = [keysym for down, keysym in vnc.keys if down]
    assert 0 < len(pressed) < 10 and chr(pressed[0]) == "a"
    # Every key pressed was released.
    assert len(vnc.keys) == 2 * len(pressed)


def test_text_goes_to_the_newest_window(with_driver):
    driver = FakeDriver()

    def close_popup(driver: FakeDriver) -> dict:
        driver.windows.remove("w2")
        return {}

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        # A sign-in popup opened on top.
        driver.windows = ["w1", "w2"]
        to_popup = await send("POST", "/api/browser/sign-in/type", {"text": "a"})
        in_popup = driver.window
        # It closed: back to the window Feedora opened.
        driver.windows = ["w1"]
        to_main = await send("POST", "/api/browser/sign-in/type", {"text": "b"})
        in_main = driver.window
        # It closes while the text goes in.
        driver.windows = ["w1", "w2"]
        driver.cdp = {"Input.insertText": close_popup}
        closing = await send("POST", "/api/browser/sign-in/type", {"text": "cd\nef"})
        return to_popup, in_popup, to_main, in_main, closing

    to_popup, in_popup, to_main, in_main, closing = with_driver(body, driver)
    assert (to_popup, in_popup) == ((204, None), "w2")
    assert (to_main, in_main) == ((204, None), "w1")
    assert (closing[0], closing[1]["code"]) == (409, "window_closed")


def test_the_windows_clipboard_is_read_for_its_origin_only(with_driver):
    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {
            "frameTree": {"frame": {"id": "F1", "securityOrigin": "https://reddit.com"}}
        },
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": {
            "result": {"type": "string", "value": "l\u2019œuvre 中文 😀"}
        },
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        driver.requests.clear()
        return await send("GET", "/api/browser/sign-in/copied")

    assert with_driver(body, driver) == (200, {"text": "l\u2019œuvre 中文 😀"})
    calls = dict(cdp_calls(driver))
    assert [cmd for cmd, _ in cdp_calls(driver)] == [
        "Page.getFrameTree",
        "Input.dispatchKeyEvent",
        "Input.dispatchKeyEvent",
        "Browser.grantPermissions",
        "Page.createIsolatedWorld",
        "Runtime.evaluate",
        "Browser.resetPermissions",
    ]
    assert calls["Browser.grantPermissions"] == {
        "permissions": ["clipboardReadWrite"],
        "origin": "https://reddit.com",
    }
    # The selection copied first, as Ctrl+C does, so a phone can copy too.
    copy = [p for c, p in cdp_calls(driver) if c == "Input.dispatchKeyEvent"]
    assert copy[0]["type"] == "rawKeyDown" and copy[0]["commands"] == ["copy"]
    assert copy[0]["modifiers"] == 2 and copy[1]["type"] == "keyUp"
    # In Feedora's own world: the page's scripts can't replace readText.
    assert calls["Page.createIsolatedWorld"]["frameId"] == "F1"
    assert calls["Runtime.evaluate"]["contextId"] == 7
    assert calls["Runtime.evaluate"]["expression"] == "navigator.clipboard.readText()"


def test_a_clipboard_that_cant_be_read_says_so_and_takes_the_permission_back(
    with_driver,
):
    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {
            "frameTree": {"frame": {"id": "F1", "securityOrigin": "https://x.com"}}
        },
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": {
            "result": {"type": "object"},
            "exceptionDetails": {"text": "NotAllowedError"},
        },
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "x.com"})
        return await send("GET", "/api/browser/sign-in/copied")

    status, problem = with_driver(body, driver)
    assert (status, problem["code"]) == (502, "copy_failed")
    assert cdp_calls(driver)[-1] == ("Browser.resetPermissions", {})


@pytest.mark.parametrize("text", ["", "a" * 10_001])
def test_typed_text_has_a_size(with_driver, text):
    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        return await send("POST", "/api/browser/sign-in/type", {"text": text})

    status, _ = with_driver(body, FakeDriver())
    assert status == 422


def test_without_a_sign_in_nothing_is_typed_or_read(with_driver):
    driver = FakeDriver()

    async def body(send):
        typed = await send("POST", "/api/browser/sign-in/type", {"text": "a"})
        copied = await send("GET", "/api/browser/sign-in/copied")
        return typed, copied

    typed, copied = with_driver(body, driver)
    assert (typed[0], typed[1]["code"]) == (409, "no_sign_in")
    assert (copied[0], copied[1]["code"]) == (409, "no_sign_in")
    assert cdp_calls(driver) == []


@pytest.mark.parametrize(
    ("origin", "secure"),
    [
        ("http://example.com", False),
        ("http://192.168.1.10:8080", False),
        ("http://localhost:8200", True),
        ("http://127.0.0.1:8200", True),
        ("http://[::1]:8200", True),
    ],
)
def test_a_page_that_isnt_secure_says_its_copy_cant_be_read(
    with_driver, origin, secure
):
    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {
            "frameTree": {"frame": {"id": "F", "securityOrigin": origin}}
        },
        "Page.createIsolatedWorld": {"executionContextId": 7},
        "Runtime.evaluate": {"result": {"type": "string", "value": "code 123"}},
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        return await send("GET", "/api/browser/sign-in/copied")

    status, answer = with_driver(body, driver)
    called = [c for c, _ in cdp_calls(driver)]
    granted = "Browser.grantPermissions" in called
    copied = "Input.dispatchKeyEvent" in called
    if secure:
        assert (status, answer, granted, copied) == (
            200,
            {"text": "code 123"},
            True,
            True,
        )
    else:
        # Nothing is copied that couldn't be read back.
        assert (status, answer["code"], granted, copied) == (
            409,
            "copy_not_secure",
            False,
            False,
        )


@pytest.mark.parametrize("origin", ["null", "://", "chrome-error://chromewebdata"])
def test_a_page_without_an_origin_is_never_granted_the_clipboard(with_driver, origin):
    driver = FakeDriver()
    driver.cdp = {
        "Page.getFrameTree": {
            "frameTree": {"frame": {"id": "F", "securityOrigin": origin}}
        }
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        return await send("GET", "/api/browser/sign-in/copied")

    status, problem = with_driver(body, driver)
    assert (status, problem["code"]) == (502, "copy_failed")
    assert "Browser.grantPermissions" not in [c for c, _ in cdp_calls(driver)]


def test_a_popup_that_closes_after_copying_still_has_the_grant_taken_back(
    with_driver,
):
    driver = FakeDriver()

    def read_and_close(driver: FakeDriver) -> dict:
        driver.windows.remove("w2")
        return {"result": {"type": "string", "value": "code 123"}}

    driver.cdp = {
        "Page.getFrameTree": {
            "frameTree": {"frame": {"id": "F", "securityOrigin": "https://x.com"}}
        },
        "Page.createIsolatedWorld": {"executionContextId": 3},
        "Runtime.evaluate": read_and_close,
    }

    async def body(send):
        await send("POST", "/api/browser/sign-in", {"url": "x.com"})
        driver.windows = ["w1", "w2"]
        return await send("GET", "/api/browser/sign-in/copied")

    assert with_driver(body, driver) == (200, {"text": "code 123"})
    resets = [
        (m, p, b)
        for m, p, b in driver.requests
        if b and b.get("cmd") == "Browser.resetPermissions"
    ]
    # Refused by the closed window, then sent through the other one.
    assert len(resets) == 2
    assert driver.window == "w1"


def _raising(error: Exception):
    async def fail(*args, **kwargs):
        raise error

    return fail


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (Busy(), 409, "browser_busy"),
        (Ended(), 409, "sign_in_ended"),
        (BrowserError("gone"), 503, "browser_unreachable"),
        (BlockedAddress("private"), 502, "source_unreachable"),
    ],
)
def test_a_sign_in_that_fails_to_open_says_why(with_driver, app, error, status, code):
    async def body(send):
        app.state.sign_ins.start = _raising(error)
        reply = await send("POST", "/api/browser/sign-in", {"url": "reddit.com"})
        _, current = await send("GET", "/api/browser/sign-in")
        return reply, current

    (got, problem), current = with_driver(body, FakeDriver())
    assert (got, problem["code"]) == (status, code)
    assert current == {"sign_in": None}


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (BrowserError("refused", code="busy"), 409, "browser_busy"),
        (BrowserError("gone"), 503, "browser_unreachable"),
    ],
)
def test_a_sign_out_the_browser_refuses_says_why(
    with_driver, app, monkeypatch, error, status, code
):
    from feedora.browser import routes

    monkeypatch.setattr(routes, "sign_out_all", _raising(error))

    async def body(send):
        app.state.browser.availability = Availability.READY
        return await send("POST", "/api/browser/sign-out-all")

    got, problem = with_driver(body, FakeDriver())
    assert (got, problem["code"]) == (status, code)


def test_without_the_browser_nothing_is_signed_out(with_driver, app, monkeypatch):
    from feedora.browser import routes

    calls = []
    monkeypatch.setattr(routes, "sign_out_all", lambda *args: calls.append(args))

    async def body(send):
        app.state.browser.availability = Availability.UNREACHABLE
        return await send("POST", "/api/browser/sign-out-all")

    status, problem = with_driver(body, FakeDriver())
    assert (status, problem["code"]) == (503, "browser_unreachable")
    assert calls == []
