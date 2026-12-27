# SPDX-License-Identifier: AGPL-3.0-only

"""Sources read through the signed-in browser (architecture §7.6)."""

import asyncio
import json
from datetime import timedelta

import httpx2
import pytest
from starlette.datastructures import State
from test_browser import FakeDriver
from test_fetching import INTERVAL, NOW, Clock, Jitter, Site, World, items, source
from test_login import _problem
from test_web_sources import ORIGIN, PAGE_URL, RULES, add_web, article, page

from feedora.browser import pages, webdriver
from feedora.browser.pages import read_page
from feedora.browser.webdriver import Availability, Browser, BrowserError
from feedora.core.db import db_time, start_database, transaction
from feedora.core.http import BlockedAddress, Unreachable
from feedora.sources import web
from feedora.sources.fetching import FetchLoop, schedule_now
from feedora.sources.site_fixes import SiteFixes

LATER = db_time(NOW + timedelta(days=365))
OTHER_URL = "https://news.example.com/world"
CHALLENGE = (
    b"<html><head><script src='/cdn-cgi/challenge-platform/x.js'></script></head>"
    b"<body><p>Checking your browser</p></body></html>"
)
# Chromium's own page after an empty response, as WebDriver reads it.
CHROME_ERROR = (
    "<html><body><div id='main-message'><h1>This page isn&#8217;t working</h1>"
    "<p>neverssl.com didn&#8217;t send any data.</p>"
    "<div class='error-code' jscontent='errorCode'>ERR_EMPTY_RESPONSE</div>"
    "</div></body></html>"
)
LINKS_ONLY = (
    "<html><body><nav>"
    + "".join(f"<a href='/s/{n}'>Section {n}</a>" for n in range(8))
    + "</nav></body></html>"
)


async def counted(page: bytes) -> int:
    """Counts one thing on any page: it is read once it settles."""
    return 1


async def no_check(url: str) -> str:
    return url


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "POLL_INTERVAL", 0.0)
    monkeypatch.setattr(pages, "SETTLE", 0.0)
    # A page that never shows an article is read as it is at once.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 0.0)
    db = start_database(tmp_path)
    state = State()
    state.db = db
    state.site_fixes = SiteFixes(state)
    state.driver = FakeDriver()
    clock, jitter = Clock(), Jitter()
    loop = FetchLoop(state, lambda: INTERVAL, now=clock, rng=jitter, check=no_check)
    yield World(db.writer, state, clock, jitter, loop)
    db.close()


def run(world: World, ready: bool = True) -> Site:
    """One pass of the fetch loop and one of the browser's, with the browser
    at `world.state.driver` and no site answering a plain fetch."""
    site = Site({})

    async def one():
        world.state.browser = Browser(
            "http://browser:4444",
            transport=httpx2.MockTransport(world.state.driver.handler),
        )
        if ready:
            world.state.browser.availability = Availability.READY
        world.state.fetcher = None
        try:
            await world.loop.run_pass()
            await world.loop.run_browser_pass()
        finally:
            await world.state.browser.aclose()

    asyncio.run(one())
    return site


def add_browser_source(db, url=PAGE_URL, **fields) -> int:
    source_id = add_web(db, url, **fields)
    db.execute(
        "UPDATE source_rules SET via_browser = 1 WHERE source_id = ?", (source_id,)
    )
    db.execute("UPDATE sources SET text_from = 'feed' WHERE id = ?", (source_id,))
    return source_id


def test_a_source_is_read_through_the_browser_at_most_hourly(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = [page(3, 2, 1).decode()]

    run(world)

    assert items(world.db) == [article(1), article(2), article(3)]
    stored = source(world.db, source_id)
    assert stored["error_count"] == 0
    # The 30-minute interval is under the floor: an hour and half the chance.
    assert stored["next_fetch_at"] == db_time(NOW + timedelta(hours=1, minutes=5))
    assert world.state.driver.sessions == set()


def test_the_browser_waits_until_the_rules_find_articles(world, monkeypatch):
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 10.0)
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    empty = "<html><body><main>Loading…</main></body></html>"
    world.state.driver.pages[PAGE_URL] = [empty, empty, page(1).decode()]

    run(world)

    assert items(world.db) == [article(1)]
    # Then as many three times in a row, then three more after the scroll.
    reads = [r for r in world.state.driver.requests if r[1].endswith("/source")]
    assert len(reads) == 8


def test_the_browser_waits_until_the_list_stops_growing(world, monkeypatch):
    # Reddit's first posts come with the page, the rest by script after.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 10.0)
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    first, whole = page(1, 2, 3).decode(), page(*range(1, 28)).decode()
    world.state.driver.pages[PAGE_URL] = [first, first, whole]

    run(world)

    assert len(items(world.db)) == 27


def test_the_page_is_scrolled_to_its_end_once_and_read_again(world, monkeypatch):
    # Signed out, Reddit loads posts 4 to 27 only on a scroll.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 10.0)
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    driver = world.state.driver
    driver.pages[PAGE_URL] = [page(1, 2, 3).decode()]
    driver.scrolled[PAGE_URL] = [page(*range(1, 28)).decode()]

    run(world)

    assert len(items(world.db)) == 27
    scrolls = [r for r in driver.requests if r[1].endswith("/execute/sync")]
    assert len(scrolls) == 1


def test_a_page_that_moves_by_script_is_read_where_it_lands(world, monkeypatch):
    # Reddit's JS challenge leads back to the subreddit a moment later.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 20.0)
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    driver = world.state.driver
    challenge = f"{PAGE_URL}?js_challenge=1"
    driver.redirects[PAGE_URL] = challenge
    driver.pages[challenge] = [page(1).decode()]
    # It holds 3 reads, is scrolled, then moves before it holds again.
    driver.moves[challenge] = (5, PAGE_URL)
    driver.pages[PAGE_URL] = [page(1, 2, 3).decode()]
    driver.scrolled[PAGE_URL] = [page(*range(1, 28)).decode()]

    run(world)

    # The page it landed on is counted from its first read, and scrolled.
    assert len(items(world.db)) == 27


def test_a_page_the_browser_cant_scroll_is_read_as_it_is(tmp_path):
    driver = FakeDriver()
    driver.pages[PAGE_URL] = [page(1, 2).decode()]

    def refuse(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/execute/sync"):
            driver.requests.append(("POST", request.url.path, None))
            return httpx2.Response(
                500, json={"value": {"error": "javascript error", "message": ""}}
            )
        return driver.handler(request)

    async def read():
        db = start_database(tmp_path)
        browser = Browser("http://browser:4444", transport=httpx2.MockTransport(refuse))
        try:
            return await read_page(
                browser, db.writer, PAGE_URL, counted, check=no_check
            )
        finally:
            await browser.aclose()
            db.close()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pages, "POLL_INTERVAL", 0.0)
        patch.setattr(pages, "SETTLE", 0.0)
        fetched = asyncio.run(read())
    assert fetched.body == page(1, 2)


def test_without_the_browser_the_fetch_fails_and_waits_an_hour(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))

    run(world, ready=False)

    stored = source(world.db, source_id)
    assert stored["last_error"] == "The signed-in browser isn't reachable"
    assert stored["next_fetch_at"] == db_time(NOW + timedelta(hours=1, minutes=5))
    assert world.state.driver.requests == []


def test_a_bot_check_leaves_the_site_alone_an_hour_then_two(world):
    checked = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    sibling = add_browser_source(
        world.db, OTHER_URL, next_fetch_at=db_time(NOW + timedelta(minutes=5))
    )
    plain = add_web(world.db, "https://news.example.com/plain", next_fetch_at=LATER)
    world.state.driver.pages[PAGE_URL] = [CHALLENGE.decode()]

    run(world)

    stored = source(world.db, checked)
    assert stored["last_error"] == "The site asked to check for a robot"
    # Its own backoff never comes under the floor and its chance.
    assert stored["next_fetch_at"] == db_time(NOW + timedelta(hours=1, minutes=5))
    assert source(world.db, sibling)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )
    assert source(world.db, plain)["next_fetch_at"] == LATER
    # It counts for nothing toward a changed page.
    assert world.db.execute(
        "SELECT empty_fetches FROM source_rules WHERE source_id = ?", (checked,)
    ).fetchone() == (0,)

    world.state.driver.pages[OTHER_URL] = [page(1).decode()]
    world.clock.now = NOW + timedelta(hours=1, minutes=5)
    run(world)

    # The second in a row: two hours, for the sibling read just before too.
    until = db_time(world.clock.now + timedelta(hours=2))
    assert source(world.db, checked)["next_fetch_at"] == until
    assert source(world.db, sibling)["next_fetch_at"] == until


def test_a_page_without_any_list_is_a_bot_check(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = ["<html><body><p>One moment</p></body></html>"]

    run(world)

    assert source(world.db, source_id)["last_error"].startswith(
        "The site showed no list"
    )


def test_a_page_with_links_but_no_article_is_an_empty_fetch(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = [LINKS_ONLY]

    run(world)

    assert source(world.db, source_id)["error_count"] == 0
    assert world.db.execute(
        "SELECT empty_fetches FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone() == (1,)


def test_fetch_now_brings_a_browser_source_no_earlier_than_an_hour(world):
    last = NOW - timedelta(minutes=10)
    browser = add_browser_source(
        world.db, last_fetch_at=db_time(last), next_fetch_at=db_time(NOW + INTERVAL * 4)
    )
    plain = add_web(
        world.db,
        "https://news.example.com/plain",
        last_fetch_at=db_time(last),
        next_fetch_at=db_time(NOW + INTERVAL),
    )

    assert schedule_now(world.db, NOW) == 2

    assert source(world.db, browser)["next_fetch_at"] == db_time(
        last + timedelta(hours=1)
    )
    assert source(world.db, plain)["next_fetch_at"] == db_time(NOW)


def test_a_longer_interval_applies_but_never_under_the_floor(world):
    browser = add_browser_source(
        world.db,
        last_fetch_at=db_time(NOW),
        next_fetch_at=db_time(NOW + timedelta(hours=1, minutes=5)),
    )
    world.loop._seen = INTERVAL
    world.loop._interval = lambda: timedelta(minutes=45)
    run(world)
    assert source(world.db, browser)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1, minutes=5)
    )

    world.loop._interval = lambda: timedelta(hours=3)
    run(world)
    assert source(world.db, browser)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=3)
    )


def test_a_page_the_browser_ends_on_a_private_address_is_refused(tmp_path):
    driver = FakeDriver()
    driver.redirects[PAGE_URL] = "http://192.168.0.1/admin"
    checked = []

    async def check(url: str) -> str:
        checked.append(url)
        if "192.168." in url:
            raise BlockedAddress("private")
        return url

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            with pytest.raises(BlockedAddress):
                await read_page(browser, db.writer, PAGE_URL, counted, check=check)
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())
    assert checked == [PAGE_URL, "http://192.168.0.1/admin"]
    assert driver.sessions == set()


@pytest.mark.parametrize(
    ("said", "raised", "match"),
    [
        ("net::ERR_CONNECTION_REFUSED", Unreachable, "ERR_CONNECTION_REFUSED"),
        ("net::ERR_HTTP2_PROTOCOL_ERROR", Unreachable, "ERR_HTTP2_PROTOCOL_ERROR$"),
        # Any other failure is the browser's own.
        ("chrome not reachable", BrowserError, None),
    ],
)
def test_a_page_chromium_cant_load_is_unreachable_not_the_browser(
    tmp_path, said, raised, match
):
    driver = FakeDriver()
    driver.failing[PAGE_URL] = said

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            with pytest.raises(raised, match=match):
                await read_page(browser, db.writer, PAGE_URL, counted, check=no_check)
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())
    assert driver.sessions == set()


def test_a_page_whose_address_is_private_is_never_opened(tmp_path):
    driver = FakeDriver()

    async def check(url: str) -> str:
        raise BlockedAddress("private")

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            with pytest.raises(BlockedAddress):
                await read_page(
                    browser, db.writer, "http://10.0.0.1/", counted, check=check
                )
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())
    assert driver.requests == []


def test_text_from_page_is_refused_for_a_browser_source(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_browser_source(db)
        return await asgi_get(
            app,
            f"/api/sources/{source_id}",
            headers={**headers, "content-type": "application/json"},
            method="PATCH",
            content=b'{"text_from": "page"}',
        )

    _problem(run(body), 409, "browser_source")


def test_a_bot_check_stops_the_sources_of_its_site_due_in_the_same_pass(world):
    first = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    second = add_browser_source(world.db, OTHER_URL, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = [CHALLENGE.decode()]
    world.state.driver.pages[OTHER_URL] = [page(1).decode()]

    run(world)

    opened = [
        b["url"]
        for m, p, b in world.state.driver.requests
        if p.endswith("/url") and m == "POST"
    ]
    assert opened == [PAGE_URL]
    assert source(world.db, first)["error_count"] == 1
    assert source(world.db, second)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )


def test_fetch_now_keeps_a_sites_pause(world):
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    sibling = add_browser_source(world.db, OTHER_URL, next_fetch_at=LATER)
    world.state.driver.pages[PAGE_URL] = [CHALLENGE.decode()]
    run(world)

    schedule_now(world.db, NOW + timedelta(minutes=30))

    # Never fetched: no last fetch holds it, the pause does.
    assert source(world.db, sibling)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )


def test_the_floor_holds_at_the_lowest_jitter(world):
    world.jitter.at = 0.0
    browser = add_browser_source(
        world.db,
        last_fetch_at=db_time(NOW),
        next_fetch_at=db_time(NOW + timedelta(hours=2)),
    )
    world.loop._seen = timedelta(hours=2)
    world.loop._interval = lambda: timedelta(minutes=30)
    world.state.driver.down = True
    run(world)

    assert source(world.db, browser)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )

    world.clock.now = NOW + timedelta(hours=1)
    run(world)

    # A failure's first backoff is no shorter.
    assert source(world.db, browser)["next_fetch_at"] == db_time(
        world.clock.now + timedelta(hours=1)
    )


@pytest.mark.parametrize(
    ("shown", "match"),
    [
        (CHROME_ERROR, "The page didn't load: ERR_EMPTY_RESPONSE$"),
        ("<html><body></body></html>", "The page didn't load$"),
    ],
)
def test_a_load_that_failed_is_unreachable(tmp_path, shown, match):
    driver = FakeDriver()
    driver.redirects[PAGE_URL] = "chrome-error://chromewebdata/"
    driver.pages["chrome-error://chromewebdata/"] = [shown]

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            with pytest.raises(Unreachable, match=match):
                await read_page(browser, db.writer, PAGE_URL, counted, check=no_check)
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())


def test_a_read_says_when_it_waits_and_when_its_session_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "POLL_INTERVAL", 0.0)
    monkeypatch.setattr(pages, "SETTLE", 0.0)
    driver = FakeDriver()
    told: list[bool] = []

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            await read_page(
                browser,
                db.writer,
                PAGE_URL,
                counted,
                check=no_check,
                on_wait=told.append,
            )
            assert told == []
            await browser.lock.acquire()
            reading = asyncio.create_task(
                read_page(
                    browser,
                    db.writer,
                    PAGE_URL,
                    counted,
                    check=no_check,
                    on_wait=told.append,
                )
            )
            while not told:
                await asyncio.sleep(0.01)
            assert told == [True]
            browser.lock.release()
            await reading
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())
    assert told == [True, False]


def test_a_page_that_says_it_blocked_the_browser_is_a_bot_check(world):
    # Reddit's first visit of an unknown browser, with its header's links.
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = [
        LINKS_ONLY.replace("</nav>", "</nav><h1>Prove your humanity</h1>")
    ]

    run(world)

    stored = source(world.db, source_id)
    assert stored["error_count"] == 1
    assert stored["last_error"] == "The site said it blocked the browser"
    assert world.db.execute(
        "SELECT empty_fetches FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone() == (0,)


def test_a_long_page_is_cut_between_two_characters(monkeypatch):
    monkeypatch.setitem(pages.BODY_CAPS, pages.Purpose.PAGE, 5)
    assert pages._capped("abcdé") == b"abcd"
    assert pages._capped("abcé") == "abcé".encode()
    assert pages._capped("a\ud800") == b"a?"


def test_a_page_too_large_for_memory_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(webdriver, "MAX_ANSWER", 1000)
    driver = FakeDriver()
    driver.pages[PAGE_URL] = ["x" * 2000]

    async def read():
        db = start_database(tmp_path)
        browser = Browser(
            "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
        )
        try:
            with pytest.raises(BrowserError, match="too large"):
                await read_page(browser, db.writer, PAGE_URL, counted, check=no_check)
        finally:
            await browser.aclose()
            db.close()

    asyncio.run(read())
    assert driver.sessions == set()


def test_a_browser_failure_is_the_sources_own(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.down = True

    run(world)

    stored = source(world.db, source_id)
    assert stored["error_count"] == 1
    assert stored["last_error"].startswith("The browser didn't answer")


def test_the_fetch_loop_leaves_browser_sources_to_their_own(world):
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.browser = None
    world.state.fetcher = None

    passed = asyncio.run(world.loop.run_pass())

    assert world.state.driver.requests == []
    assert passed.next_check is None


def test_a_shorter_interval_never_ends_a_sites_pause(world):
    world.loop._interval = lambda: timedelta(hours=6)
    add_browser_source(world.db, next_fetch_at=db_time(NOW))
    sibling = add_browser_source(
        world.db,
        OTHER_URL,
        last_fetch_at=db_time(NOW - timedelta(hours=1)),
        next_fetch_at=db_time(NOW + timedelta(hours=5)),
    )
    world.state.driver.pages[PAGE_URL] = [CHALLENGE.decode()]
    run(world)

    world.loop._interval = lambda: timedelta(hours=1)
    run(world)

    assert source(world.db, sibling)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )


LOGIN_FORM = (
    "<html><body><form><input name='user'><input type='password' name='p'>"
    "<button>Log in</button></form></body></html>"
)
LOGIN_URL = "https://news.example.com/account/login"


def signed_out_since(db, source_id: int) -> str | None:
    return db.execute(
        "SELECT signed_out_since FROM source_rules WHERE source_id = ?",
        (source_id,),
    ).fetchone()[0]


@pytest.mark.parametrize("to_login", [False, True])
def test_a_page_that_asks_to_sign_in_marks_the_source_signed_out(world, to_login):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    driver = world.state.driver
    if to_login:
        # Sent to a login page, whose footer has links enough for a list.
        driver.redirects[PAGE_URL] = LOGIN_URL
        driver.pages[LOGIN_URL] = [
            LOGIN_FORM.replace("</form>", "</form>" + LINKS_ONLY)
        ]
    else:
        driver.pages[PAGE_URL] = [LOGIN_FORM]

    run(world)

    stored = source(world.db, source_id)
    assert signed_out_since(world.db, source_id) == db_time(NOW)
    assert items(world.db) == []
    # Neither a failure nor an empty fetch: the page didn't change.
    assert (stored["error_count"], stored["last_error"]) == (0, None)
    assert stored["last_fetch_at"] == db_time(NOW)
    assert stored["next_fetch_at"] == db_time(NOW + timedelta(hours=1, minutes=5))
    assert world.db.execute(
        "SELECT empty_fetches FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone() == (0,)

    # Still signed out later: since the first time.
    world.clock.now = NOW + timedelta(hours=2)
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
        (db_time(world.clock.now), source_id),
    )
    run(world)
    assert signed_out_since(world.db, source_id) == db_time(NOW)


def test_a_fetch_with_articles_clears_signed_out(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.db.execute(
        "UPDATE source_rules SET signed_out_since = ? WHERE source_id = ?",
        (db_time(NOW - timedelta(days=1)), source_id),
    )
    world.state.driver.pages[PAGE_URL] = [page(1).decode()]

    run(world)

    assert signed_out_since(world.db, source_id) is None
    assert items(world.db) == [article(1)]


def test_a_page_that_no_longer_asks_to_sign_in_clears_signed_out(world):
    # Signed in again, on a page that lists nothing for now.
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.db.execute(
        "UPDATE source_rules SET signed_out_since = ? WHERE source_id = ?",
        (db_time(NOW - timedelta(days=1)), source_id),
    )
    world.state.driver.pages[PAGE_URL] = [LINKS_ONLY]

    run(world)

    assert signed_out_since(world.db, source_id) is None


def signed_in_seen(db, source_id: int) -> int:
    return db.execute(
        "SELECT signed_in_seen FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone()[0]


def with_sign_in_link(shown: bytes, href: str = "/login/") -> str:
    return shown.decode().replace("</main>", f"</main><a href='{href}'>Log In</a>")


def again(world: World, source_id: int) -> None:
    world.clock.now += timedelta(hours=2)
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
        (db_time(world.clock.now), source_id),
    )
    run(world)


def test_a_source_seen_signed_in_is_signed_out_by_a_link_to_sign_in(world):
    # Reddit signed out: public posts, no password field, a "Log In" link.
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    driver = world.state.driver
    driver.pages[PAGE_URL] = [page(2, 1).decode()]
    run(world)
    assert signed_in_seen(world.db, source_id) == 1

    driver.pages[PAGE_URL] = [with_sign_in_link(page(7, 8, 9))]
    again(world, source_id)

    assert signed_out_since(world.db, source_id) == db_time(world.clock.now)
    assert items(world.db) == [article(1), article(2)]
    stored = source(world.db, source_id)
    assert (stored["error_count"], stored["last_error"]) == (0, None)

    # Signed in again: read, and no longer signed out.
    driver.pages[PAGE_URL] = [page(3, 2, 1).decode()]
    again(world, source_id)
    assert signed_out_since(world.db, source_id) is None
    assert items(world.db) == [article(1), article(2), article(3)]


def test_a_page_always_public_is_read_with_its_link_to_sign_in(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    driver = world.state.driver
    driver.pages[PAGE_URL] = [with_sign_in_link(page(1))]
    run(world)
    driver.pages[PAGE_URL] = [with_sign_in_link(page(2, 1))]
    again(world, source_id)

    assert items(world.db) == [article(1), article(2)]
    assert signed_in_seen(world.db, source_id) == 0
    assert signed_out_since(world.db, source_id) is None


def test_a_link_to_another_sites_login_is_no_sign_in(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.pages[PAGE_URL] = [
        with_sign_in_link(page(1), "https://github.com/login")
    ]
    run(world)
    assert signed_in_seen(world.db, source_id) == 1
    assert items(world.db) == [article(1)]


def test_signed_out_ends_an_earlier_failure(world):
    # The browser was unreachable for days; back, the site signed it out.
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.db.execute(
        "UPDATE sources SET error_count = 5, error_since = ?, last_error = 'down'"
        " WHERE id = ?",
        (db_time(NOW - timedelta(days=3)), source_id),
    )
    world.state.driver.pages[PAGE_URL] = [LOGIN_FORM]

    run(world)

    stored = source(world.db, source_id)
    assert (stored["error_count"], stored["error_since"], stored["last_error"]) == (
        0,
        None,
        None,
    )
    assert signed_out_since(world.db, source_id) == db_time(NOW)


def test_a_login_page_with_a_bot_check_script_is_signed_out(world):
    source_id = add_browser_source(world.db, next_fetch_at=db_time(NOW))
    world.state.driver.redirects[PAGE_URL] = LOGIN_URL
    world.state.driver.pages[LOGIN_URL] = [
        LOGIN_FORM.replace(
            "<body>",
            "<head><script src='/cdn-cgi/challenge-platform/x.js'></script></head>"
            "<body>",
        )
    ]

    run(world)

    assert signed_out_since(world.db, source_id) == db_time(NOW)
    assert source(world.db, source_id)["error_count"] == 0


def test_new_rules_end_signed_out(world):
    source_id = add_browser_source(world.db, next_fetch_at=LATER)
    world.db.execute(
        "UPDATE source_rules SET signed_out_since = ? WHERE source_id = ?",
        (db_time(NOW), source_id),
    )

    with transaction(world.db):
        web.replace_rules(world.db, source_id, PAGE_URL, RULES, ORIGIN)

    assert signed_out_since(world.db, source_id) is None


def test_a_sources_row_says_since_when_it_is_signed_out(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_browser_source(db, next_fetch_at=LATER)
        db.execute(
            "UPDATE source_rules SET signed_out_since = '2026-11-26T08:00:00Z'"
            " WHERE source_id = ?",
            (source_id,),
        )
        reply = await asgi_get(app, "/api/sources", headers)
        return json.loads(reply.body)

    [row] = run(body)
    assert row["rules"]["via_browser"] is True
    assert row["rules"]["signed_out_since"] == "2026-11-26T08:00:00Z"
