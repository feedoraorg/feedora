# SPDX-License-Identifier: AGPL-3.0-only

"""X accounts whose page comes empty, read through the browser (architecture
§7.2, Empty page)."""

import asyncio
import json
from datetime import timedelta

import httpx2
import pytest
from starlette.datastructures import State

from feedora.browser import pages
from feedora.browser.webdriver import Availability, Browser
from feedora.core import http
from feedora.core.config import load_config
from feedora.core.db import db_time, start_database
from feedora.core.http import Fetcher
from feedora.sources import check_sites, routes
from feedora.sources.check_sites import Probe
from feedora.sources.fetching import FetchLoop, schedule_now
from feedora.sources.kinds import NeedsBrowser, PageChanged
from feedora.sources.layouts import SHIPPED
from feedora.sources.site_fixes import URL as FIXES_URL
from feedora.sources.site_fixes import SiteFixes
from feedora.sources.x import X_KIND, _results, read_answered
from tests.test_browser import FakeDriver
from tests.test_fetching import INTERVAL, NOW, Clock, Jitter, add_source, items, source
from tests.test_x import HTML, STORED, a_post, profile

EMPTY = (
    '<html><head><script>window.__INITIAL_DATA__={"isSsrDisabled":true}'
    "</script></head><body></body></html>"
)
PAGE = "https://x.com/NASA"
API = "https://api.x.com/graphql/aB1-_/"


def answers(page: str) -> list[str]:
    """The documents of `page` as X's scripts are answered them."""
    return [json.dumps(document) for document in _results(SHIPPED.x[0], page)]


def network(page: str) -> list[list[tuple[str, str, str | None]]]:
    """Those answers in the network's log: the accounts first, then, a read
    later, the posts; beside them an answer of another address."""
    [small, full, posts] = answers(page)
    return [
        [
            ("1", API + "UserByScreenName", small),
            ("2", API + "UserByScreenName", full),
            ("3", API + "UserOriginalsTimeline", None),
            ("4", "https://ads.example.com/graphql/x/y", "{}"),
        ],
        [("3", API + "UserOriginalsTimeline", posts)],
    ]


class World:
    def __init__(self, folder) -> None:
        self.db = start_database(folder)
        self.writer = self.db.writer
        self.driver = FakeDriver()
        self.driver.redirects[STORED] = PAGE
        self.page = EMPTY
        self.asked: list[str] = []
        self.woken = 0
        self.state = State()
        self.state.db = self.db
        self.state.site_fixes = SiteFixes(self.state)
        self.clock = Clock()
        self.loop = FetchLoop(
            self.state,
            lambda: INTERVAL,
            now=self.clock,
            rng=Jitter(),
            wake_browser=self.wake,
        )

    def wake(self) -> None:
        self.woken += 1

    def site(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url))
        return httpx2.Response(200, headers=HTML, content=self.page.encode())

    def run(self, *passes: str, ready: bool = True) -> None:
        """The passes named: `fetch`, the fetch loop's, and `browser`, the
        browser's."""

        async def one() -> None:
            self.state.fetcher = Fetcher(transport=httpx2.MockTransport(self.site))
            self.state.browser = Browser(
                "http://browser:4444",
                transport=httpx2.MockTransport(self.driver.handler),
            )
            if ready:
                self.state.browser.availability = Availability.READY
            try:
                for name in passes:
                    if name == "fetch":
                        await self.loop.run_pass()
                    else:
                        await self.loop.run_browser_pass()
            finally:
                await self.state.browser.aclose()
                await self.state.fetcher.aclose()

        asyncio.run(one())

    def needs_browser(self, source_id: int) -> bool:
        [flag] = self.writer.execute(
            "SELECT needs_browser FROM sources WHERE id = ?", (source_id,)
        ).fetchone()
        return bool(flag)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "POLL_INTERVAL", 0.0)
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 0.05)

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(http, "_resolve", resolve)
    world = World(tmp_path)
    yield world
    world.db.close()


def posts(world: World) -> list[str]:
    return [url.rpartition("/")[2] for url in items(world.writer)]


# The page and its answers


def test_an_empty_page_needs_the_browser_and_asks_for_no_site_fix(world):
    async def run() -> None:
        async with asyncio.timeout(5):
            fetcher = Fetcher(transport=httpx2.MockTransport(world.site))
            world.state.fetcher = fetcher
            for read in (X_KIND.discover, X_KIND.fetch):
                with pytest.raises(NeedsBrowser, match="X is read through"):
                    await world.state.site_fixes.read(lambda: read(fetcher, PAGE))  # noqa: B023
            await fetcher.aclose()

    asyncio.run(run())

    assert FIXES_URL not in world.asked


def test_the_answers_give_what_the_page_gave():
    page = profile(a_post("2"), pinned=a_post("1"))

    feed = read_answered([*answers(page), "not JSON"])

    assert not isinstance(feed, str)
    assert (feed.url, feed.title) == (STORED, "NASA (@NASA)")
    assert [e.guid.rpartition("/")[2] for e in feed.entries] == ["1", "2"]


@pytest.mark.parametrize(
    "answer",
    [{"data": {}}, {"data": {"user_result_by_rest_id": {"id": "VXNlcg=="}}}],
)
def test_an_answer_without_an_account_says_there_is_none(answer):
    assert read_answered([json.dumps(answer)]) == "No X account at this address"


@pytest.mark.parametrize(
    "documents",
    [
        [],
        [{"errors": []}],
        [{"data": {"user": {"result": {"rest_id": "1"}}}}],
        # The account came, its posts not yet.
        [json.loads(a) for a in answers(profile(a_post()))[:2]],
    ],
)
def test_answers_that_cant_be_read_are_a_change(documents):
    with pytest.raises(PageChanged):
        read_answered([json.dumps(d) for d in documents])


# The loops


def test_a_source_whose_page_comes_empty_moves_to_the_browsers_loop(world):
    source_id = add_source(world.writer, STORED, "x")
    world.driver.network = network(profile(a_post("2"), a_post("1")))

    world.run("fetch")

    # Nothing failed, and the browser's loop has it now.
    assert source(world.writer, source_id)["error_count"] == 0
    assert (world.needs_browser(source_id), world.woken) == (True, 1)
    assert world.driver.requests == []

    world.run("fetch", "browser")

    assert sorted(posts(world)) == ["1", "2"]
    stored = source(world.writer, source_id)
    assert (stored["error_count"], stored["last_error"]) == (0, None)
    # At the browser's pace: an hour and half its chance.
    assert stored["next_fetch_at"] == db_time(NOW + timedelta(hours=1, minutes=5))
    assert world.driver.sessions == set()


def test_the_page_is_opened_as_a_visitor_signed_in_nowhere(world):
    add_source(world.writer, STORED, "x")
    world.driver.network = network(profile(a_post()))

    world.run("fetch", "browser")

    asked = world.driver.new_session()
    assert "--incognito" in asked["goog:chromeOptions"]["args"]
    assert asked["goog:loggingPrefs"] == {"performance": "ALL"}
    # Only the answers of X's own data are read, and nothing runs in the page.
    read = [
        b["params"]["requestId"]
        for _, path, b in world.driver.requests
        if path.endswith("/cdp/execute") and b
    ]
    assert read == ["1", "2", "3"]
    assert not any(p.endswith("/execute/sync") for _, p, _ in world.driver.requests)


def test_a_page_that_holds_its_data_again_leaves_the_browser(world):
    source_id = add_source(world.writer, STORED, "x")
    world.driver.network = network(profile(a_post("1")))
    world.run("fetch", "browser")
    opened = len(world.driver.requests)

    world.page = profile(a_post("2"))
    world.clock.now += timedelta(hours=2)
    world.run("browser")

    assert sorted(posts(world)) == ["1", "2"]
    assert not world.needs_browser(source_id)
    assert len(world.driver.requests) == opened


def test_without_the_browser_the_source_says_what_it_needs(world):
    source_id = add_source(world.writer, STORED, "x")

    world.run("fetch", ready=False)

    stored = source(world.writer, source_id)
    assert stored["error_count"] == 1
    assert "signed-in browser" in stored["last_error"]
    # It stays with the fetch loop, which finds the browser once it is there.
    assert not world.needs_browser(source_id)


def test_a_browser_that_stopped_fails_the_fetch(world):
    source_id = add_source(world.writer, STORED, "x")
    world.run("fetch")

    world.run("browser", ready=False)

    stored = source(world.writer, source_id)
    assert stored["error_count"] == 1
    assert "signed-in browser" in stored["last_error"]
    assert world.needs_browser(source_id)


def test_a_page_that_gets_no_answer_is_no_change_of_x(world):
    source_id = add_source(world.writer, STORED, "x")

    world.run("fetch", "browser")

    assert "didn't answer" in source(world.writer, source_id)["last_error"]
    assert FIXES_URL not in world.asked


def test_an_account_that_is_gone_fails_its_fetch(world):
    source_id = add_source(world.writer, STORED, "x")
    world.driver.network = [[("1", API + "UserByScreenName", '{"data":{}}')]]

    world.run("fetch", "browser")

    assert "No X account" in source(world.writer, source_id)["last_error"]


def test_fetch_now_keeps_the_browsers_pace(world):
    source_id = add_source(world.writer, STORED, "x")
    world.driver.network = network(profile(a_post()))
    world.run("fetch", "browser")

    schedule_now(world.writer, NOW + timedelta(minutes=10), source_id)

    assert source(world.writer, source_id)["next_fetch_at"] == db_time(
        NOW + timedelta(hours=1)
    )


# Preview, and the live check


@pytest.fixture
def preview(world, run, app, asgi_get):
    """Previews NASA's account in the started app, whose fetcher gets the
    world's page: the answer's status and body."""

    def preview(ready: bool = True, held: bool = False) -> tuple[int, dict]:
        async def body(db, headers):
            await app.state.fetcher.aclose()
            app.state.fetcher = Fetcher(transport=httpx2.MockTransport(world.site))
            app.state.browser = Browser(
                "http://browser:4444",
                transport=httpx2.MockTransport(world.driver.handler),
            )
            if ready:
                app.state.browser.availability = Availability.READY
            if held:
                await app.state.browser.lock.acquire()
            reply = await asgi_get(
                app,
                "/api/sources/preview",
                {**headers, "content-type": "application/json"},
                method="POST",
                content=json.dumps({"url": "x.com/NASA"}).encode(),
            )
            return reply.status, json.loads(reply.body)

        return run(body)

    return preview


def test_preview_reads_an_empty_page_through_the_browser(world, preview):
    world.driver.network = network(profile(a_post()))

    status, found = preview()

    assert status == 200, found
    assert (found["source"]["kind"], found["source"]["url"]) == ("x", STORED)
    assert [h["title"] for h in found["source"]["headlines"]] == ["Hello"]


@pytest.mark.parametrize(
    ("ready", "held", "status", "code"),
    [
        (False, False, 503, "site_needs_browser"),
        (True, True, 409, "browser_busy"),
        (True, False, 503, "browser_unreachable"),
    ],
)
def test_preview_says_what_is_missing(
    world, preview, monkeypatch, ready, held, status, code
):
    monkeypatch.setattr(routes, "BROWSER_WAIT", 0.01)
    world.driver.down = True

    answered, problem = preview(ready, held)

    assert (answered, problem["code"]) == (status, code)


def test_preview_of_an_account_that_doesnt_exist(world, preview):
    world.driver.network = [[("1", API + "UserByScreenName", '{"data":{}}')]]

    status, problem = preview()

    assert (status, problem["code"]) == (422, "no_feed_found")
    assert "No X account" in problem["detail"]


def test_check_sites_reads_an_empty_page_through_the_browser_or_skips_it(
    world, tmp_path, monkeypatch
):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    world.driver.network = network(profile(a_post()))

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "x.com":
            return world.site(request)
        return world.driver.handler(request)

    config = load_config({"FEEDORA_DATA_DIR": str(tmp_path / "data")})
    probes = (Probe("X", PAGE, "x"),)

    def outcome() -> tuple[str, str]:
        [result] = asyncio.run(
            check_sites.check_sites(config, None, probes, httpx2.MockTransport(handler))
        )
        return result.outcome, result.detail

    assert outcome() == ("ok", "1 entries, through the browser")
    world.driver.down = True
    assert outcome()[0] == "skipped"
