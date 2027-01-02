# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import functools
import json
import sqlite3
from typing import Any

import httpx2
import pytest

from feedora import app as app_module
from feedora.browser import webdriver
from feedora.browser.sign_in import SignIns
from feedora.browser.webdriver import Availability, Browser, BrowserError
from feedora.core.config import ConfigError, load_config
from feedora.core.db import transaction
from feedora.core.settings import store_time_zone

PUBLIC_URL = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}


class FakeDriver:
    """A chromedriver answering the commands Feedora sends."""

    def __init__(self) -> None:
        self.ready = True
        self.down = False
        self.requests: list[tuple[str, str, dict | None]] = []
        self.sessions: set[str] = set()
        self.page = "<html><body><p>Read</p></body></html>"
        # Pages by address, each a list of what it shows at each read (the
        # last one stays); `page` for any other address.
        self.pages: dict[str, list[str]] = {}
        self.current = "about:blank"
        self.redirects: dict[str, str] = {}
        # Addresses Chromium can't load, with its reason (net::ERR_…).
        self.failing: dict[str, str] = {}
        # The session's windows, oldest first, and the current one.
        self.windows = ["w1"]
        self.window = "w1"
        # DevTools answers by command (a value, a function of the driver, or
        # a refusal as a Response); {} for any other.
        self.cdp: dict[str, object] = {}
        # What a page shows once scrolled to its end, as `pages`.
        self.scrolled: dict[str, list[str]] = {}
        # Pages that move to another address by script after so many reads.
        self.moves: dict[str, tuple[int, str]] = {}
        # What the network log gives at each read, as (request, address, body):
        # an address alone when its answer hasn't come whole yet.
        self.network: list[list[tuple[str, str, str | None]]] = []
        self._answers: dict[str, str] = {}
        self._reads = 0
        self._next = 0

    def new_session(self) -> dict:
        """The capabilities of the first session asked."""
        body = next(b for m, p, b in self.requests if p == "/session")
        assert body is not None
        return body["capabilities"]["alwaysMatch"]

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("refused", request=request)
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.requests.append((request.method, path, body))
        if path == "/status":
            return _value({"ready": self.ready, "message": ""})
        if request.method == "POST" and path == "/session":
            self._next += 1
            session = f"s{self._next}"
            self.sessions.add(session)
            return _value({"sessionId": session, "capabilities": {}})
        session = path.split("/")[2]
        if session not in self.sessions:
            return httpx2.Response(
                404, json={"value": {"error": "invalid session id", "message": ""}}
            )
        rest = path.removeprefix(f"/session/{session}")
        if request.method == "DELETE" and rest == "":
            self.sessions.discard(session)
            return _value(None)
        if rest == "/url" and request.method == "POST":
            assert body is not None
            if body["url"] in self.failing:
                said = self.failing[body["url"]]
                message = f"unknown error: {said}\n  (Session info: chrome=156)"
                return httpx2.Response(
                    500, json={"value": {"error": "unknown error", "message": message}}
                )
            self.current = self.redirects.get(body["url"], body["url"])
            self._reads = 0
            return _value(None)
        if rest == "/url":
            return _value(self.current)
        if rest == "/source":
            shown = self.pages.get(self.current)
            self._reads += 1
            if self.current in self.moves:
                after, target = self.moves[self.current]
                if self._reads >= after:
                    self.current, self._reads = target, 0
            if not shown:
                return _value(self.page)
            return _value(shown.pop(0) if len(shown) > 1 else shown[0])
        if rest == "/execute/sync":
            assert body is not None
            if "scrollTo" in body["script"] and self.current in self.scrolled:
                self.pages[self.current] = self.scrolled.pop(self.current)
            return _value(None)
        if rest == "/se/log":
            return _value(self._log(self.network.pop(0) if self.network else []))
        if rest == "/goog/cdp/execute":
            assert body is not None
            if body["cmd"] == "Network.getResponseBody":
                return _value({"body": self._answers[body["params"]["requestId"]]})
            if self.window not in self.windows:
                return httpx2.Response(
                    404, json={"value": {"error": "no such window", "message": ""}}
                )
            answer = self.cdp.get(body["cmd"], {})
            answer = answer(self) if callable(answer) else answer
            # A refusal, as chromedriver answers it.
            if isinstance(answer, httpx2.Response):
                return answer
            return _value(answer)
        if rest == "/window" and request.method == "POST":
            assert body is not None
            self.window = body["handle"]
            return _value(None)
        if rest == "/window/handles":
            return _value(self.windows)
        return httpx2.Response(404, json={"value": {"error": "unknown command"}})

    def _log(self, answers: list[tuple[str, str, str | None]]) -> list[dict]:
        events = []
        for request, address, body in answers:
            received = {
                "requestId": request,
                "type": "Fetch",
                "response": {"url": address, "status": 200},
            }
            events.append({"method": "Network.responseReceived", "params": received})
            if body is not None:
                self._answers[request] = body
                events.append(
                    {
                        "method": "Network.loadingFinished",
                        "params": {"requestId": request},
                    }
                )
        return [{"message": json.dumps({"message": event})} for event in events]


def _value(value) -> httpx2.Response:
    return httpx2.Response(200, json={"value": value})


async def _public(url: str) -> str:
    return url


def drive(monkeypatch, driver: FakeDriver, url: str, **sign_ins: Any) -> None:
    """The app, once started, drives `driver` at `url`, from its first check to
    its shutdown, and the guard lets any address through. `sign_ins` are more
    options of SignIns."""

    def browser(_, **options: Any) -> Browser:
        transport = httpx2.MockTransport(driver.handler)
        return Browser(url, transport=transport, **options)

    monkeypatch.setattr(app_module, "Browser", browser)
    monkeypatch.setattr(
        app_module, "SignIns", functools.partial(SignIns, check=_public, **sign_ins)
    )


def _browser(driver: FakeDriver) -> Browser:
    return Browser(
        "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
    )


def _stored_session(db) -> str | None:
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?",
        (webdriver.SESSION_KEY,),
    ).fetchone()
    return None if row is None else json.loads(row[0])


def test_absent_until_it_answers_then_unreachable_when_it_stops():
    driver = FakeDriver()
    driver.down = True
    browser = _browser(driver)

    async def run():
        seen = [await browser.check()]
        driver.down = False
        seen.append(await browser.check())
        driver.down = True
        seen.append(await browser.check())
        driver.down = False
        driver.ready = False
        seen.append(await browser.check())
        driver.ready = True
        seen.append(await browser.check())
        await browser.aclose()
        return seen

    assert asyncio.run(run()) == [
        Availability.ABSENT,
        Availability.READY,
        Availability.UNREACHABLE,
        Availability.UNREACHABLE,
        Availability.READY,
    ]


def test_a_session_opens_on_the_profile_and_ends(run):
    driver = FakeDriver()
    browser = _browser(driver)

    async def body(db, headers):
        async with browser.session(db) as session:
            stored = _stored_session(db)
            await session.navigate("https://example.com/")
            page = await session.source()
            address = await session.current_url()
        await browser.aclose()
        return stored, page, address, _stored_session(db)

    stored, page, address, after = run(body)
    assert stored == "s1"
    assert "<p>Read</p>" in page
    assert address == "https://example.com/"
    assert after is None
    assert driver.sessions == set()
    options = driver.new_session()
    chrome = options["goog:chromeOptions"]
    assert "--user-data-dir=/profile" in chrome["args"]
    # A window on the screen, never headless.
    assert not any(arg.startswith("--headless") for arg in chrome["args"])
    assert "--window-size=1280,800" in chrome["args"]
    # No automation bar, and `navigator.webdriver` false.
    assert "--disable-blink-features=AutomationControlled" in chrome["args"]
    assert chrome["excludeSwitches"] == ["enable-automation"]
    # Images off for the session only: never saved in the profile, where the
    # sign-in window would find them blocked.
    assert "--blink-settings=imagesEnabled=false" in chrome["args"]
    assert chrome["prefs"] == {"profile.managed_default_content_settings.images": 1}
    assert options["timeouts"] == {"pageLoad": 30000}
    # A page's `alert()` closes, where it would fail the read.
    assert options["unhandledPromptBehavior"] == "dismiss"


def test_a_visible_session_shows_images(run):
    driver = FakeDriver()
    browser = _browser(driver)

    async def body(db, headers):
        async with browser.session(db, images=True, window=(1280, 800)):
            pass
        await browser.aclose()

    run(body)
    chrome = driver.new_session()["goog:chromeOptions"]
    assert "--headless=new" not in chrome["args"]
    assert "--window-size=1280,800" in chrome["args"]
    assert "--blink-settings=imagesEnabled=false" not in chrome["args"]
    assert chrome["prefs"] == {"profile.managed_default_content_settings.images": 1}


def test_a_session_runs_in_feedoras_time_zone(run):
    driver = FakeDriver()
    zones = iter(["Europe/Paris", "America/New_York"])
    browser = Browser(
        "http://browser:4444",
        transport=httpx2.MockTransport(driver.handler),
        time_zone=lambda _db: next(zones),
    )
    switches = []

    async def body(db, headers):
        for _ in range(2):
            async with browser.session(db):
                pass
        await browser.aclose()

    run(body)
    for _method, path, sent in driver.requests:
        if path == "/session":
            assert sent is not None
            chrome = sent["capabilities"]["alwaysMatch"]["goog:chromeOptions"]
            switches.append(
                [a for a in chrome["args"] if a.startswith("--feedora-time-zone")]
            )
    # Read at each session: a changed setting applies at the next one.
    assert switches == [
        ["--feedora-time-zone=Europe/Paris"],
        ["--feedora-time-zone=America/New_York"],
    ]


def test_the_app_gives_the_browser_its_time_zone_setting(app, run):
    async def body(db, headers):
        zone = app.state.browser._time_zone
        before = zone(db)
        with transaction(db):
            store_time_zone(db, "Europe/Paris")
        return before, zone(db)

    assert run(body) == ("UTC", "Europe/Paris")


def test_one_session_at_a_time(run):
    driver = FakeDriver()
    browser = _browser(driver)
    order = []
    waited = []

    async def use(db, name):
        async with browser.session(db, on_wait=lambda: waited.append(name)):
            order.append(f"{name} open {len(driver.sessions)}")
            await asyncio.sleep(0.01)
        order.append(f"{name} closed")

    async def body(db, headers):
        await asyncio.gather(use(db, "first"), use(db, "second"))
        await browser.aclose()

    run(body)
    assert order == ["first open 1", "first closed", "second open 1", "second closed"]
    assert waited == ["second"]


def test_the_session_ends_when_its_user_fails(run):
    driver = FakeDriver()
    browser = _browser(driver)

    async def body(db, headers):
        with pytest.raises(RuntimeError):
            async with browser.session(db):
                raise RuntimeError("page check failed")
        await browser.aclose()
        return _stored_session(db)

    assert run(body) is None
    assert driver.sessions == set()


def test_a_session_left_by_a_restart_is_ended_when_the_browser_answers(run):
    driver = FakeDriver()
    driver.sessions.add("left")
    browser = _browser(driver)

    async def body(db, headers):
        db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
            (webdriver.SESSION_KEY, json.dumps("left")),
        )
        watch = asyncio.create_task(browser.watch(db))
        while driver.sessions:
            await asyncio.sleep(0.01)
        watch.cancel()
        await browser.aclose()
        return _stored_session(db)

    assert run(body) is None
    assert ("DELETE", "/session/left", None) in driver.requests


def test_a_refused_command_raises(run):
    driver = FakeDriver()
    browser = _browser(driver)

    async def body(db, headers):
        async with browser.session(db) as session:
            driver.sessions.clear()
            with pytest.raises(BrowserError, match="no such session"):
                await session.source()
        await browser.aclose()

    run(body)


def test_an_answer_that_is_not_webdriver_raises():
    def handler(request):
        return httpx2.Response(502, text="Bad gateway")

    browser = Browser("http://browser:4444", transport=httpx2.MockTransport(handler))

    async def run():
        with pytest.raises(BrowserError, match="502"):
            await browser.call("GET", "/status")
        await browser.aclose()

    asyncio.run(run())


def test_browser_url_defaults_to_the_compose_service():
    assert load_config(PUBLIC_URL).browser_url == "http://feedora-browser:4444"


def test_browser_url_can_be_changed():
    env = {**PUBLIC_URL, "FEEDORA_BROWSER_URL": " http://localhost:9515/ "}
    assert load_config(env).browser_url == "http://localhost:9515"


@pytest.mark.parametrize("value", ["browser:4444", "ftp://browser", "http://"])
def test_invalid_browser_url(value):
    with pytest.raises(ConfigError, match="FEEDORA_BROWSER_URL"):
        load_config({**PUBLIC_URL, "FEEDORA_BROWSER_URL": value})


def test_a_session_whose_end_failed_is_ended_before_the_next(run):
    driver = FakeDriver()
    browser = _browser(driver)

    async def body(db, headers):
        async with browser.session(db):
            driver.down = True
        stored = _stored_session(db)
        driver.down = False
        async with browser.session(db):
            open_then = set(driver.sessions)
        await browser.aclose()
        return stored, open_then, _stored_session(db)

    stored, open_then, after = run(body)
    assert stored == "s1"
    assert open_then == {"s2"}
    assert after is None
    assert driver.sessions == set()


def test_a_cancelled_user_still_ends_its_session(run):
    driver = FakeDriver()
    browser = _browser(driver)
    opened = asyncio.Event()

    async def use(db):
        async with browser.session(db):
            opened.set()
            await asyncio.sleep(10)

    async def body(db, headers):
        task = asyncio.create_task(use(db))
        await opened.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # The shielded end finishes on its own.
        while driver.sessions:
            await asyncio.sleep(0.01)
        await browser.aclose()
        return _stored_session(db)

    assert run(body) is None


def test_a_command_that_cant_connect_makes_it_unreachable_at_once():
    driver = FakeDriver()
    browser = _browser(driver)

    async def run():
        await browser.check()
        driver.down = True
        with pytest.raises(BrowserError):
            await browser.call("POST", "/session", {})
        seen = browser.availability
        await browser.aclose()
        return seen

    assert asyncio.run(run()) is Availability.UNREACHABLE


def test_an_idle_browser_that_stops_is_seen_unreachable_at_the_next_check(
    run, monkeypatch
):
    driver = FakeDriver()
    browser = _browser(driver)
    monkeypatch.setattr(webdriver, "CHECK_INTERVAL", 0.01)

    async def body(db, headers):
        watch = asyncio.create_task(browser.watch(db))
        while browser.availability is not Availability.READY:
            await asyncio.sleep(0.01)
        # Stopped while nothing uses it.
        driver.down = True
        while browser.availability is not Availability.UNREACHABLE:
            await asyncio.sleep(0.01)
        driver.down = False
        while browser.availability is not Availability.READY:
            await asyncio.sleep(0.01)
        watch.cancel()
        await browser.aclose()

    run(body)


def test_checks_go_on_after_an_unexpected_error(run, monkeypatch, caplog):
    driver = FakeDriver()
    browser = _browser(driver)
    monkeypatch.setattr(webdriver, "CHECK_INTERVAL", 0.01)
    checks = []

    def locked(writer):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(webdriver, "_forget_session", locked)

    async def body(db, headers):
        db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
            (webdriver.SESSION_KEY, json.dumps("gone")),
        )
        watch = asyncio.create_task(browser.watch(db))
        while len([r for r in driver.requests if r[1] == "/status"]) < 3:
            await asyncio.sleep(0.01)
        checks.append(watch.done())
        watch.cancel()
        await browser.aclose()

    run(body)
    assert checks == [False]
    assert "Checking the signed-in browser failed" in caplog.text
