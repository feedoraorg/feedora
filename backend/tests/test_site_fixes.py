# SPDX-License-Identifier: AGPL-3.0-only

"""Site fixes: the download of a new layout when a site changes its page
(architecture §7.7)."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest
from starlette.datastructures import State

from feedora.core.db import db_time, start_database
from feedora.core.http import Fetcher, FetchError, Purpose
from feedora.core.settings import SettingsChange, save_settings
from feedora.core.version import VERSION
from feedora.sources import layouts, site_fixes
from feedora.sources.kinds import PageChanged
from feedora.sources.site_fixes import EVERY, URL, SiteFixes
from feedora.sources.x import X_KIND
from tests.test_fetching import NOW, Clock, add_source
from tests.test_x import HTML, STORED, a_post, profile

SHIPPED = json.loads(Path(layouts.__file__).with_name("layouts.json").read_text())


def moved(key: str = "aNewPlace") -> tuple[str, bytes]:
    """X's page with its posts at another place, and the file that says so."""
    file = json.loads(json.dumps(SHIPPED))
    new = {**file["sites"]["x"][0], "post": ["content", key, "tweet_results", "result"]}
    file["sites"]["x"].insert(0, new)
    return profile(a_post("1"), item=key), json.dumps(file).encode()


class World:
    def __init__(self, folder: Path) -> None:
        self.db = start_database(folder)
        self.clock = Clock()
        self.page, self.file = moved()
        self.answer = httpx2.Response(200, content=self.file)
        self.asked: list[httpx2.Request] = []
        self.start()

    def start(self) -> None:
        """As a new process."""
        layouts.use_downloaded(None)
        self.state = State()
        self.state.db = self.db
        self.woken = 0
        self.fixes = SiteFixes(self.state, on_due=self.wake, now=self.clock)

    def wake(self) -> None:
        self.woken += 1

    def site(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        if request.url.host == "feedora.org":
            return self.answer
        return httpx2.Response(200, headers=HTML, content=self.page.encode())

    def downloads(self) -> int:
        return sum(request.url.host == "feedora.org" for request in self.asked)

    def fetch(self, times: int = 1) -> list[int | str]:
        """How many posts each of `times` X sources fetched at once gives, or
        its error."""

        async def one(fetcher: Fetcher) -> int | str:
            try:
                polled = await self.fixes.read(lambda: X_KIND.fetch(fetcher, STORED))
            except PageChanged as error:
                return str(error)
            assert polled.feed is not None
            return len(polled.feed.entries)

        async def run() -> list[int | str]:
            fetcher = Fetcher(transport=httpx2.MockTransport(self.site))
            self.state.fetcher = fetcher
            try:
                return await asyncio.gather(*(one(fetcher) for _ in range(times)))
            finally:
                await fetcher.aclose()

        return asyncio.run(run())


CHANGED = "X changed its page: no posts found in it"


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path)
    yield world
    world.db.close()


def test_a_page_read_by_a_shipped_layout_downloads_nothing(world):
    world.page = profile(a_post("1"))

    assert world.fetch() == [1]
    assert world.downloads() == 0


def test_a_changed_page_is_read_with_the_downloaded_layout(world):
    assert world.fetch() == [1]
    assert world.downloads() == 1

    [asked] = [r for r in world.asked if r.url.host == "feedora.org"]
    # Nothing of the source is said.
    assert str(asked.url) == URL
    assert asked.headers["user-agent"] == f"Feedora/{VERSION}"
    assert "cookie" not in asked.headers and "referer" not in asked.headers

    # Kept for the next fetches and the next start.
    assert world.fetch() == [1]
    world.start()
    assert world.fetch() == [1]
    assert world.downloads() == 1


@pytest.mark.parametrize(
    "value",
    [
        "{}",
        "[]",
        '{"tried_at": null, "file": 5}',
        '{"tried_at": "2026-12-01T00:00:00", "file": null}',
        '{"tried_at": "soon", "file": null}',
    ],
)
def test_a_damaged_stored_value_stops_no_source_and_is_replaced(world, value):
    world.db.writer.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
        (site_fixes.KEY, value),
    )
    page, world.page = world.page, profile(a_post("1"))
    assert world.fetch() == [1]
    assert world.downloads() == 0

    world.page = page
    assert world.fetch() == [1]
    world.start()
    assert world.fetch() == [1]
    assert world.downloads() == 1


def test_a_new_file_makes_the_failing_sources_of_its_sites_due(world):
    later = NOW + timedelta(hours=9)
    db = world.db.writer
    failing = add_source(db, STORED, "x", due=later, error_count=5)
    working = add_source(db, "https://x.com/i/user/2", "x", due=later)
    feed = add_source(db, due=later, error_count=5)

    assert world.fetch() == [1]

    due = dict(db.execute("SELECT id, next_fetch_at FROM sources"))
    assert due[failing] == db_time(world.clock.now)
    assert due[working] == due[feed] == db_time(later)
    assert world.woken == 1


def test_the_sources_of_a_site_break_together_and_ask_once(world, monkeypatch):
    monkeypatch.setattr("feedora.core.http.HOST_INTERVAL", 0.0)

    assert world.fetch(times=5) == [1] * 5
    assert world.downloads() == 1


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(404),
        httpx2.Response(200, content=b"<html></html>"),
        httpx2.Response(200, content=b"\xff\xfe"),
        httpx2.Response(200, content=json.dumps(SHIPPED).encode()),
        httpx2.Response(200, content=b" " * 70_000),
        httpx2.Response(302, headers={"Location": "https://e.com/1.json"}),
        httpx2.Response(302, headers={"Location": "http://feedora.org/1.json"}),
    ],
)
def test_a_download_that_gives_nothing_waits_six_hours(world, answer):
    world.answer = answer

    assert world.fetch() == [CHANGED]
    world.clock.now += EVERY - timedelta(minutes=1)
    world.start()
    assert world.fetch() == [CHANGED]
    assert world.downloads() == 1
    assert {r.url.host for r in world.asked} == {"feedora.org", "x.com"}

    world.answer = httpx2.Response(200, content=world.file)
    world.clock.now += timedelta(minutes=1)
    assert world.fetch() == [1]
    assert world.downloads() == 2


def test_a_failed_download_keeps_the_last_file(world):
    assert world.fetch() == [1]
    old, world.page = world.page, moved("another")[0]
    world.answer = httpx2.Response(500)
    world.clock.now += EVERY

    assert world.fetch() == [CHANGED]
    world.page = old
    assert world.fetch() == [1]


def test_turned_off_nothing_is_downloaded_nor_used(world):
    assert world.fetch() == [1]
    save_settings(world.db.writer, 1, SettingsChange(site_fixes=False))
    world.clock.now += EVERY

    assert world.fetch() == [CHANGED]
    assert world.downloads() == 1

    # What was downloaded is used again at once.
    save_settings(world.db.writer, 1, SettingsChange(site_fixes=True))
    assert world.fetch() == [1]
    assert world.downloads() == 1


def test_shipped_layouts_come_first_and_are_not_tried_twice(world):
    layouts.use_downloaded(layouts.parse_layouts(world.file))

    known = layouts.x_layouts()
    assert known[:-1] == layouts.SHIPPED.x
    assert known[-1].post[1] == "aNewPlace"
    assert layouts.facebook_layouts() == layouts.SHIPPED.facebook


def test_a_stored_file_this_version_cannot_read_is_left_alone(world):
    assert world.fetch() == [1]
    world.db.writer.execute(
        "UPDATE settings SET value_json = json_set(value_json, '$.file', '{}')"
        " WHERE key = ?",
        (site_fixes.KEY,),
    )
    world.start()

    assert world.fetch() == [CHANGED]


def test_a_redirect_on_the_same_site_is_followed():
    def site(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/layouts/1.json":
            return httpx2.Response(301, headers={"Location": "/new.json"})
        return httpx2.Response(200, content=b"{}")

    async def body() -> None:
        fetcher = Fetcher(transport=httpx2.MockTransport(site))
        try:
            assert (await fetcher.fetch(URL, Purpose.LAYOUTS)).body == b"{}"
            with pytest.raises(FetchError, match="over 64000 bytes"):
                big = httpx2.MockTransport(
                    lambda _: httpx2.Response(200, content=b" " * 64_001)
                )
                await Fetcher(transport=big).fetch(URL, Purpose.LAYOUTS)
        finally:
            await fetcher.aclose()

    asyncio.run(body())
