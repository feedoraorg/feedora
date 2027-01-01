# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import logging
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx2
import pytest
from starlette.datastructures import State

from feedora.core.db import db_time, start_database
from feedora.core.http import Fetcher
from feedora.core.jobs import Pass
from feedora.core.settings import SettingsChange, fetch_interval, save_settings
from feedora.sources import fetching, rss
from feedora.sources.fetching import FetchLoop, schedule_now

FIXTURES = Path(__file__).parent / "fixtures"
HN_SEARCH = (FIXTURES / "hn" / "search.json").read_bytes()
XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
NOW = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
INTERVAL = timedelta(minutes=30)
FEED_URL = "https://blog.example.com/feed"


def feed(*links: str) -> bytes:
    items = "".join(
        f"<item><title>Post {n}</title><link>{url}</link></item>"
        for n, url in enumerate(links)
    )
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        f"{items}</channel></rss>"
    ).encode()


POSTS = feed("https://blog.example.com/1", "https://blog.example.com/2")


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Jitter(random.Random):
    """Draws what each test sets: `uniform` returns its bound at `at` (0 low, 1
    high), `random` returns `at`."""

    at = 0.5

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.at

    def random(self) -> float:
        return self.at


class Site:
    """Answers each URL with the next of its queued responses, the last one
    repeated, and records the requests."""

    def __init__(self, answers) -> None:
        self.answers = {url: list(a) for url, a in answers.items()}
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        queue = self.answers.get(str(request.url).partition("?")[0])
        if not queue:
            return httpx2.Response(404)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@dataclass
class World:
    """A database, a clock, the jitter, and a fetch loop on them."""

    db: sqlite3.Connection
    state: State
    clock: Clock
    jitter: Jitter
    loop: FetchLoop

    def run(self, site: Site, times: int = 1) -> list[Pass]:
        """Run `times` passes, the fetcher asking `site`."""

        async def passes():
            self.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
            try:
                return [await self.loop.run_pass() for _ in range(times)]
            finally:
                await self.state.fetcher.aclose()

        return asyncio.run(passes())


@pytest.fixture
def world(tmp_path):
    db = start_database(tmp_path)
    state = State()
    state.db = db
    clock, jitter = Clock(), Jitter()
    loop = FetchLoop(state, lambda: INTERVAL, now=clock, rng=jitter)
    yield World(db.writer, state, clock, jitter, loop)
    db.close()


def add_source(db, url=FEED_URL, kind="rss", status="active", due=NOW, **fields):
    columns = {
        "kind": kind,
        "url": url,
        "title": "Blog",
        "status": status,
        "next_fetch_at": due and db_time(due),
        "created_at": db_time(NOW),
        **fields,
    }
    [source_id] = db.execute(
        f"INSERT INTO sources ({', '.join(columns)})"
        f" VALUES ({', '.join('?' * len(columns))}) RETURNING id",
        tuple(columns.values()),
    ).fetchone()
    return source_id


def source(db, source_id):
    row = db.execute(
        "SELECT url, status, etag, last_modified, next_fetch_at, last_fetch_at,"
        " error_count, error_since, last_error FROM sources WHERE id = ?",
        (source_id,),
    ).fetchone()
    names = [
        "url",
        "status",
        "etag",
        "last_modified",
        "next_fetch_at",
        "last_fetch_at",
        "error_count",
        "error_since",
        "last_error",
    ]
    return dict(zip(names, row, strict=True))


def items(db):
    return [url for [url] in db.execute("SELECT url FROM items ORDER BY id")]


def later(delta: timedelta) -> str:
    return db_time(NOW + delta)


# Due sources and the interval


def test_a_due_source_is_fetched_and_its_entries_stored(world):
    source_id = add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    [done] = world.run(site)

    # Undated, so in the feed's order reversed.
    assert items(world.db) == [
        "https://blog.example.com/2",
        "https://blog.example.com/1",
    ]
    stored = source(world.db, source_id)
    assert stored["last_fetch_at"] == db_time(NOW)
    assert stored["next_fetch_at"] == later(INTERVAL)
    assert done == Pass(backlog=0, next_check=INTERVAL.total_seconds())


def test_a_fetch_stores_its_entries_oldest_first(world):
    # Feeds list their newest entries first; ids follow publication instead, so
    # the Latest order, by first-seen time then id, shows one fetch newest first.
    entries = [
        ("a", "Mon, 02 Nov 2026 09:00:00 GMT"),
        ("b", "Mon, 02 Nov 2026 08:00:00 GMT"),
        ("undated", None),
        ("d", "Mon, 02 Nov 2026 08:00:00 GMT"),
        ("e", "Mon, 02 Nov 2026 07:00:00 GMT"),
    ]
    xml = "".join(
        f"<item><title>{name}</title><link>https://blog.example.com/{name}</link>"
        + (f"<pubDate>{date}</pubDate>" if date else "")
        + "</item>"
        for name, date in entries
    )
    content = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        f"{xml}</channel></rss>"
    ).encode()
    add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=content)]})

    world.run(site)

    # Ties and undated entries, last, keep the feed's order reversed.
    assert [url.rsplit("/", 1)[1] for url in items(world.db)] == [
        "e",
        "d",
        "b",
        "a",
        "undated",
    ]


def test_entries_already_stored_are_not_stored_again(world):
    add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})
    world.run(site)
    world.clock.now = NOW + INTERVAL

    world.run(site)

    assert len(items(world.db)) == 2
    assert world.db.execute("SELECT count(*) FROM item_sources").fetchone() == (2,)


def test_entries_go_through_the_filters_of_the_source(world):
    add_source(world.db)
    # Rule 1 hides articles 14 days old when first seen.
    world.db.execute(
        "INSERT INTO filter_rules (kind, params_json) VALUES ('max_age', ?)",
        ('{"days":14}',),
    )
    old = format_datetime(NOW - timedelta(days=20))
    posts = POSTS.replace(
        b"<title>Post 1</title>",
        f"<title>Post 1</title><pubDate>{old}</pubDate>".encode(),
    )
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=posts)]})

    world.run(site)

    rows = world.db.execute(
        "SELECT url, hidden_by_rule_id, hidden_at FROM items ORDER BY id"
    ).fetchall()
    assert rows == [
        ("https://blog.example.com/2", 1, db_time(NOW)),
        ("https://blog.example.com/1", None, None),
    ]


def test_the_interval_is_the_setting_as_currently_stored(world):
    world.loop = FetchLoop(
        world.state,
        lambda: fetch_interval(world.db),
        now=world.clock,
        rng=world.jitter,
    )
    source_id = add_source(world.db)
    save_settings(world.db, 1, SettingsChange(fetch_interval_minutes=120))
    world.run(Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]}))

    assert source(world.db, source_id)["next_fetch_at"] == later(timedelta(hours=2))


def set_interval(world, minutes):
    save_settings(world.db, 1, SettingsChange(fetch_interval_minutes=minutes))


def interval_world(world, minutes):
    """The world's loop on the stored interval, set to `minutes`, and seen by
    one pass."""
    world.loop = FetchLoop(
        world.state, lambda: fetch_interval(world.db), now=world.clock, rng=world.jitter
    )
    set_interval(world, minutes)
    world.run(Site({}))


def scheduled(world, last: timedelta, next: timedelta, **fields) -> int:
    """A source fetched `last` ago, due in `next`."""
    return add_source(
        world.db,
        url=f"https://s{fields.get('error_count', 0)}{next}.example.com/feed",
        due=NOW + next,
        last_fetch_at=db_time(NOW - last),
        **fields,
    )


def test_a_shorter_interval_applies_at_once(world):
    interval_world(world, 720)
    hours = timedelta(hours=1)
    by_interval = scheduled(world, last=hours, next=11 * hours)
    # Error backoff and a server's max-age keep their times.
    failing = scheduled(world, last=hours, next=11 * hours, error_count=2)
    hinted = scheduled(world, last=hours, next=20 * hours)
    set_interval(world, 15)
    world.run(Site({}))

    # Its last fetch plus 15 minutes has passed: due now, and fetched.
    assert source(world.db, by_interval)["last_fetch_at"] == db_time(NOW)
    assert source(world.db, failing)["next_fetch_at"] == later(11 * hours)
    assert source(world.db, hinted)["next_fetch_at"] == later(20 * hours)


def test_a_shorter_interval_keeps_a_max_age_as_long_as_the_old_one(world):
    interval_world(world, 30)
    source_id = add_source(world.db)
    headers = {**XML, "Cache-Control": "max-age=1800"}
    site = Site({FEED_URL: [httpx2.Response(200, headers=headers, content=POSTS)]})
    world.run(site)

    world.clock.now += timedelta(minutes=16)
    set_interval(world, 15)
    world.run(site)

    assert len(site.requests) == 1
    assert source(world.db, source_id)["next_fetch_at"] == later(INTERVAL)


def test_a_longer_interval_applies_at_once(world):
    interval_world(world, 30)
    minutes = timedelta(minutes=1)
    source_id = scheduled(world, last=10 * minutes, next=20 * minutes)
    set_interval(world, 120)
    world.run(Site({}))

    assert source(world.db, source_id)["next_fetch_at"] == later(110 * minutes)


@pytest.mark.parametrize(("at", "factor"), [(0.0, 0.9), (1.0, 1.1)])
def test_the_interval_has_ten_percent_jitter(world, at, factor):
    source_id = add_source(world.db)
    world.jitter.at = at
    world.run(Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]}))

    assert source(world.db, source_id)["next_fetch_at"] == later(INTERVAL * factor)


def test_sources_not_due_paused_or_gone_are_not_fetched(world):
    add_source(world.db, due=NOW + timedelta(seconds=1))
    add_source(world.db, url="https://b.example.com/feed", status="paused")
    add_source(world.db, url="https://c.example.com/feed", status="gone", due=None)
    site = Site({})

    [done] = world.run(site)

    assert site.requests == []
    assert done.next_check == 1.0


def test_a_source_of_a_site_turned_off_waits_until_a_version_turns_it_on(
    world, monkeypatch
):
    source_id = add_source(world.db)
    monkeypatch.setattr(rss.RSS, "enabled", False)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    [done] = world.run(site)

    assert site.requests == []
    assert done == Pass(backlog=0, next_check=None)
    assert source(world.db, source_id)["next_fetch_at"] == db_time(NOW)

    monkeypatch.setattr(rss.RSS, "enabled", True)
    world.run(site)

    assert len(site.requests) == 1


def test_only_the_sources_on_reddit_wait_when_it_is_turned_off(world, reddit_off):
    add_source(world.db, url="https://old.reddit.com/r/name/.rss")
    add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    world.run(site)

    assert len(site.requests) == 1


def test_with_no_active_source_the_loop_waits_to_be_woken(world):
    add_source(world.db, status="paused")

    assert world.run(Site({})) == [Pass(backlog=0, next_check=None)]


def test_a_long_backlog_goes_on_in_the_next_pass(world, monkeypatch):
    monkeypatch.setattr(fetching, "PER_PASS", 2)
    for n in range(3):
        add_source(world.db, url=f"https://{n}.example.com/feed")
    site = Site({})

    first, second = world.run(site, times=2)

    assert first == Pass(backlog=1, next_check=0)
    assert second.backlog == 0
    assert len(site.requests) == 3


def test_overdue_sources_are_spread_over_five_minutes_at_startup(world):
    overdue = add_source(world.db, due=NOW - timedelta(hours=3))
    new = add_source(world.db, url="https://b.example.com/feed")
    future = add_source(world.db, url="https://c.example.com/feed", due=NOW + INTERVAL)
    paused = add_source(
        world.db, url="https://d.example.com/feed", status="paused", due=NOW
    )
    world.jitter.at = 0.5

    world.loop.spread_overdue()

    for source_id in (overdue, new):
        assert source(world.db, source_id)["next_fetch_at"] == later(
            timedelta(minutes=2, seconds=30)
        )
    assert source(world.db, future)["next_fetch_at"] == later(INTERVAL)
    assert source(world.db, paused)["next_fetch_at"] == db_time(NOW)


def test_a_corrected_clock_leaves_no_source_waiting_for_the_old_time(world):
    # Fetched while the clock was 14 days ahead.
    hour, ahead = timedelta(hours=1), timedelta(days=14)
    plain = scheduled(world, last=-ahead, next=ahead + INTERVAL)
    asked = scheduled(
        world,
        last=-ahead,
        next=ahead + 5 * hour,
        error_count=1,
        not_before=later(ahead + 5 * hour),
    )
    paused = scheduled(world, last=-ahead, next=ahead + 2 * hour, status="paused")
    before = scheduled(world, last=hour, next=3 * hour)

    [done] = world.run(Site({}))

    assert done.next_check == INTERVAL.total_seconds()
    for source_id, next_at in ((plain, INTERVAL), (asked, 5 * hour)):
        fetched = source(world.db, source_id)
        assert fetched["last_fetch_at"] == db_time(NOW)
        assert fetched["next_fetch_at"] == later(next_at)
    assert world.db.execute(
        "SELECT not_before FROM sources WHERE id = ?", (asked,)
    ).fetchone() == (later(5 * hour),)
    assert source(world.db, paused)["next_fetch_at"] == later(ahead + 2 * hour)
    assert source(world.db, before)["next_fetch_at"] == later(3 * hour)


def test_a_long_wait_checks_the_clock_every_hour(world):
    scheduled(world, last=timedelta(), next=timedelta(hours=12))

    [done] = world.run(Site({}))

    assert done.next_check == 3600


@pytest.mark.parametrize(("page", "at_arrival"), [("", True), ("newest", False)])
def test_front_page_stories_are_listed_at_their_arrival(world, page, at_arrival):
    add_source(world.db, url=f"https://news.ycombinator.com/{page}", kind="hn")
    path = "search_by_date" if page else "search"
    answer = httpx2.Response(
        200, headers={"Content-Type": "application/json"}, content=HN_SEARCH
    )
    world.run(Site({f"https://hn.algolia.com/api/v1/{path}": [answer]}))
    rows = world.db.execute(
        "SELECT listed_at, published_at, first_seen_at FROM items"
    ).fetchall()
    assert rows
    for listed_at, published_at, first_seen_at in rows:
        assert published_at < first_seen_at
        assert listed_at == (first_seen_at if at_arrival else published_at)


def test_hacker_news_sources_are_fetched_too(world):
    add_source(world.db, url="https://news.ycombinator.com/", kind="hn")
    site = Site(
        {
            "https://hn.algolia.com/api/v1/search": [
                httpx2.Response(
                    200,
                    headers={"Content-Type": "application/json"},
                    content=HN_SEARCH,
                )
            ]
        }
    )

    world.run(site)

    assert items(world.db)


# Conditional requests and server hints


def test_requests_are_conditional_and_a_304_changes_nothing(world):
    source_id = add_source(world.db)
    validators = {"ETag": '"v1"', "Last-Modified": "Mon, 02 Nov 2026 09:00:00 GMT"}
    site = Site(
        {
            FEED_URL: [
                httpx2.Response(200, headers={**XML, **validators}, content=POSTS),
                httpx2.Response(304),
            ]
        }
    )
    world.run(site)
    world.clock.now = NOW + INTERVAL

    world.run(site)

    first, second = site.requests
    assert "if-none-match" not in first.headers
    assert second.headers["if-none-match"] == '"v1"'
    assert second.headers["if-modified-since"] == validators["Last-Modified"]
    stored = source(world.db, source_id)
    assert (stored["etag"], stored["last_modified"]) == (
        '"v1"',
        validators["Last-Modified"],
    )
    assert stored["next_fetch_at"] == later(INTERVAL * 2)
    assert stored["error_count"] == 0


def test_a_new_response_without_validators_clears_them(world):
    source_id = add_source(world.db, etag='"v1"', last_modified="yesterday")
    world.run(Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]}))

    stored = source(world.db, source_id)
    assert (stored["etag"], stored["last_modified"]) == (None, None)


@pytest.mark.parametrize(
    ("headers", "next_fetch"),
    [
        ({"Cache-Control": "public, max-age=3600"}, timedelta(hours=1)),
        # Shorter than the interval: the interval wins.
        ({"Cache-Control": "max-age=60"}, INTERVAL),
        # No answer can stop a source: 12 hours at most.
        ({"Cache-Control": "max-age=31536000"}, timedelta(hours=12)),
    ],
)
def test_cache_control_max_age_delays_the_next_fetch(world, headers, next_fetch):
    source_id = add_source(world.db)
    response = httpx2.Response(200, headers={**XML, **headers}, content=POSTS)
    world.run(Site({FEED_URL: [response]}))

    assert source(world.db, source_id)["next_fetch_at"] == later(next_fetch)


@pytest.mark.parametrize(
    ("status", "retry_after", "next_fetch"),
    [
        (429, "7200", timedelta(hours=2)),
        (
            503,
            format_datetime(NOW + timedelta(hours=3), usegmt=True),
            timedelta(hours=3),
        ),
        (429, "999999", timedelta(hours=12)),
        # Unreadable: the backoff alone.
        (503, "soon", INTERVAL),
    ],
)
def test_retry_after_delays_the_next_fetch(world, status, retry_after, next_fetch):
    source_id = add_source(world.db)
    response = httpx2.Response(status, headers={"Retry-After": retry_after})
    world.run(Site({FEED_URL: [response]}))

    stored = source(world.db, source_id)
    assert stored["next_fetch_at"] == later(next_fetch)
    assert stored["last_error"] == f"The feed answered {status}"


# Errors


def test_a_429_that_names_a_wait_holds_for_the_whole_host(world):
    urls = [f"https://busy.example.com/{n}.xml" for n in range(6)]
    ids = [add_source(world.db, url) for url in urls]
    paused = add_source(world.db, "https://busy.example.com/p.xml", status="paused")
    other = add_source(world.db, "https://calm.example.com/feed.xml")
    busy = httpx2.Response(429, headers={"Retry-After": "7200"})
    calm = httpx2.Response(200, headers=XML, content=POSTS)
    site = Site(
        {**{url: [busy] for url in urls}, "https://calm.example.com/feed.xml": [calm]}
    )

    world.run(site)

    asked = [r.url.host for r in site.requests]
    # Those under way when the answer came, and none after.
    assert asked.count("busy.example.com") <= 2
    assert asked.count("calm.example.com") == 1
    until = later(timedelta(hours=2))
    rows = [source(world.db, i) for i in ids]
    assert {row["next_fetch_at"] for row in rows} == {until}
    # Only the ones asked count a failure.
    assert sum(row["error_count"] for row in rows) == asked.count("busy.example.com")
    assert source(world.db, paused)["next_fetch_at"] == db_time(NOW)
    assert source(world.db, other)["error_count"] == 0


def test_a_429_without_a_wait_holds_for_its_source_alone(world):
    urls = [f"https://busy.example.com/{n}.xml" for n in range(4)]
    for url in urls:
        add_source(world.db, url)
    site = Site({url: [httpx2.Response(429)] for url in urls})

    world.run(site)

    assert len(site.requests) == 4


def test_failures_back_off_exponentially_up_to_twelve_hours(world):
    source_id = add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(500)]})
    delays = []
    for _ in range(7):
        world.run(site)
        stored = source(world.db, source_id)
        next_at = datetime.fromisoformat(stored["next_fetch_at"])
        delays.append(next_at - world.clock.now)
        world.clock.now = next_at

    hours = [delay / timedelta(hours=1) for delay in delays]
    assert hours == [0.5, 1, 2, 4, 8, 12, 12]
    assert stored["error_count"] == 7
    assert stored["error_since"] == db_time(NOW)
    assert stored["status"] == "active"


def test_a_success_clears_the_errors(world):
    source_id = add_source(world.db)
    site = Site(
        {
            FEED_URL: [
                httpx2.Response(500),
                httpx2.Response(200, headers=XML, content=POSTS),
            ]
        }
    )
    world.run(site)
    world.clock.now = NOW + INTERVAL

    world.run(site)

    stored = source(world.db, source_id)
    assert (stored["error_count"], stored["error_since"], stored["last_error"]) == (
        0,
        None,
        None,
    )
    assert stored["next_fetch_at"] == db_time(world.clock.now + INTERVAL)


def test_the_last_error_hides_secrets_in_the_url(world):
    url = "https://blog.example.com/feed?token=s3cret"
    source_id = add_source(world.db, url=url)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=b"<html/>")]})

    world.run(site)

    error = source(world.db, source_id)["last_error"]
    assert error == "https://blog.example.com/feed?token=*** is not an RSS or Atom feed"


def test_a_network_failure_is_recorded(world):
    source_id = add_source(world.db)
    world.run(Site({FEED_URL: [httpx2.ConnectError("Connection refused")]}))

    stored = source(world.db, source_id)
    assert stored["last_error"] == "Connection refused"
    assert stored["last_fetch_at"] == db_time(NOW)
    assert stored["next_fetch_at"] == later(INTERVAL)


def test_a_crash_on_one_source_spares_the_others(world, monkeypatch):
    broken = add_source(world.db, url="https://broken.example.com/feed")
    fine = add_source(world.db)
    parse = rss.parse

    def crash_on_broken(fetched, url):
        if "broken" in url:
            raise RuntimeError("parser crash")
        return parse(fetched, url)

    monkeypatch.setattr(rss, "parse", crash_on_broken)
    response = httpx2.Response(200, headers=XML, content=POSTS)
    site = Site({FEED_URL: [response], "https://broken.example.com/feed": [response]})

    world.run(site)

    error = "Unexpected error while reading the feed"
    assert source(world.db, broken)["last_error"] == error
    assert source(world.db, fine)["last_error"] is None
    assert len(items(world.db)) == 2


def test_a_source_deleted_during_its_fetch_is_left_alone(world):
    source_id = add_source(world.db)

    def delete_then_answer(request):
        world.db.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        return httpx2.Response(200, headers=XML, content=POSTS)

    async def one_pass():
        world.state.fetcher = Fetcher(
            transport=httpx2.MockTransport(delete_then_answer)
        )
        try:
            return await world.loop.run_pass()
        finally:
            await world.state.fetcher.aclose()

    assert asyncio.run(one_pass()) == Pass(backlog=0, next_check=None)
    assert items(world.db) == []


def test_a_source_given_a_new_url_during_its_fetch_keeps_it(world):
    source_id = add_source(world.db)
    new_url = "https://other.example.com/feed"

    def move_then_fail(request):
        world.db.execute(
            "UPDATE sources SET url = ? WHERE id = ?", (new_url, source_id)
        )
        return httpx2.Response(410)

    async def one_pass():
        world.state.fetcher = Fetcher(transport=httpx2.MockTransport(move_then_fail))
        try:
            return await world.loop.run_pass()
        finally:
            await world.state.fetcher.aclose()

    asyncio.run(one_pass())
    # The old feed's answer is dropped: the new URL isn't gone.
    stored = source(world.db, source_id)
    assert (stored["url"], stored["status"], stored["error_count"]) == (
        new_url,
        "active",
        0,
    )


# Redirects and gone feeds


def redirect(status: int, to: str) -> httpx2.Response:
    return httpx2.Response(status, headers={"Location": to})


@pytest.mark.parametrize(
    ("chain", "stored_url"),
    [
        ([301], "https://new.example.com/0"),
        ([308], "https://new.example.com/0"),
        ([302], FEED_URL),
        ([307], FEED_URL),
        # The URL to keep is the last one reached by permanent redirects only.
        ([301, 301], "https://new.example.com/1"),
        ([301, 302], "https://new.example.com/0"),
        ([302, 301], FEED_URL),
    ],
)
def test_permanent_redirects_rewrite_the_url(world, chain, stored_url):
    source_id = add_source(world.db)
    hops = [FEED_URL] + [f"https://new.example.com/{n}" for n in range(len(chain))]
    answers = {
        url: [redirect(s, to)]
        for url, s, to in zip(hops[:-1], chain, hops[1:], strict=True)
    }
    answers[hops[-1]] = [httpx2.Response(200, headers=XML, content=POSTS)]
    world.run(Site(answers))

    stored = source(world.db, source_id)
    assert stored["url"] == stored_url
    assert stored["last_error"] is None
    # A move stores the new URL's key; a source that stays keeps its own,
    # none for this one, added as before keys were stored.
    moved = stored_url != FEED_URL
    assert world.db.execute(
        "SELECT source_key FROM sources WHERE id = ?", (source_id,)
    ).fetchone() == (rss.RSS.source_key(stored_url) if moved else None,)


@pytest.mark.parametrize(
    ("to", "stored_url"),
    [
        ("https://example.org/feed", "https://me:p%40ss@example.org/feed"),
        ("http://example.org/new", "http://me:p%40ss@example.org/new"),
        # Another site never gets them.
        ("https://new.example.com/feed", "https://new.example.com/feed"),
    ],
)
def test_a_moved_feed_keeps_its_password_on_its_own_site(world, to, stored_url):
    source_id = add_source(world.db, url="http://me:p%40ss@example.org/feed")
    site = Site(
        {
            "http://me:p%40ss@example.org/feed": [redirect(301, to)],
            to: [httpx2.Response(200, headers=XML, content=POSTS)],
        }
    )
    world.run(site)
    assert source(world.db, source_id)["url"] == stored_url


def test_a_hacker_news_source_keeps_its_url_after_a_redirect(world):
    source_id = add_source(world.db, url="https://news.ycombinator.com/", kind="hn")
    api = "https://hn.algolia.com/api/v1/search"
    site = Site(
        {
            api: [redirect(301, "https://hn2.example.com/search")],
            "https://hn2.example.com/search": [
                httpx2.Response(
                    200, headers={"Content-Type": "application/json"}, content=HN_SEARCH
                )
            ],
        }
    )

    world.run(site)

    assert source(world.db, source_id)["url"] == "https://news.ycombinator.com/"


def test_a_410_marks_the_source_gone_and_ends_its_polling(world):
    source_id = add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(410)]})

    [done] = world.run(site)

    stored = source(world.db, source_id)
    assert (stored["status"], stored["next_fetch_at"]) == ("gone", None)
    assert stored["last_error"] == "Gone: the feed answered 410"
    assert done.next_check is None


@pytest.mark.parametrize("chain", [(302,), (307,), (301, 302)])
def test_a_410_behind_a_temporary_redirect_is_an_error_like_another(world, chain):
    source_id = add_source(world.db)
    hops = [FEED_URL, *(f"https://cdn.example.com/{n}" for n in range(len(chain)))]
    answers: dict = {
        url: [redirect(status, to)]
        for url, to, status in zip(hops, hops[1:], chain, strict=False)
    }
    answers[hops[-1]] = [httpx2.Response(410)]
    answers[FEED_URL].append(httpx2.Response(200, headers=XML, content=POSTS))
    site = Site(answers)

    world.run(site)
    stored = source(world.db, source_id)
    assert (stored["status"], stored["error_count"]) == ("active", 1)

    world.clock.now += timedelta(days=1)
    world.run(site)
    assert len(items(world.db)) == 2


def test_a_moved_feed_is_first_read_without_the_old_addresss_validators(world):
    source_id = add_source(world.db, etag='"1"', last_modified="Mon, 02 Nov 2026")
    moved = "https://new.example.com/feed"
    headers = {**XML, "ETag": '"1"'}
    site = Site(
        {
            FEED_URL: [redirect(301, moved)],
            moved: [
                httpx2.Response(200, headers=headers, content=POSTS),
                httpx2.Response(304),
            ],
        }
    )

    world.run(site)
    world.clock.now += INTERVAL
    world.run(site)

    assert len(items(world.db)) == 2
    asked = [r.headers.get("If-None-Match") for r in site.requests]
    assert asked == ['"1"', None, '"1"']
    assert "If-Modified-Since" not in site.requests[1].headers
    assert source(world.db, source_id)["url"] == moved


def test_a_temporary_redirect_keeps_the_validators(world):
    add_source(world.db, etag='"1"')
    cdn = "https://cdn.example.com/feed"
    site = Site({FEED_URL: [redirect(302, cdn)], cdn: [httpx2.Response(304)]})

    world.run(site)

    assert site.requests[1].headers["If-None-Match"] == '"1"'


def test_a_304_gives_its_new_validator_and_keeps_the_other(world):
    source_id = add_source(world.db, etag='"1"', last_modified="Mon")
    answer = httpx2.Response(304, headers={"ETag": 'W/"2"'})

    world.run(Site({FEED_URL: [answer]}))

    stored = source(world.db, source_id)
    assert (stored["etag"], stored["last_modified"]) == ('W/"2"', "Mon")


@pytest.mark.parametrize(
    ("sent", "whole"),
    [("bytes 0-99/5000", False), ("bytes 0-99/100", True), ("", False)],
)
def test_a_part_of_a_feed_is_no_answer(world, sent, whole):
    source_id = add_source(world.db, etag='"1"')
    headers = {**XML, "ETag": '"part"', "Content-Range": sent}

    world.run(Site({FEED_URL: [httpx2.Response(206, headers=headers, content=POSTS)]}))

    stored = source(world.db, source_id)
    assert stored["error_count"] == (0 if whole else 1)
    assert stored["etag"] == ('"part"' if whole else '"1"')


# Fetch now and Refresh all


def test_schedule_now_skips_sources_fetched_in_the_last_two_minutes(world):
    db = world.db
    later_due = NOW + INTERVAL
    old = add_source(
        db, due=later_due, last_fetch_at=db_time(NOW - timedelta(minutes=2))
    )
    recent = add_source(
        db, due=later_due, last_fetch_at=db_time(NOW - timedelta(seconds=119))
    )
    never = add_source(db, due=later_due)
    paused = add_source(db, status="paused", due=later_due)

    assert schedule_now(db, NOW) == 2

    due = {s: source(db, s)["next_fetch_at"] for s in (old, recent, never, paused)}
    assert due == {
        old: db_time(NOW),
        recent: db_time(later_due),
        never: db_time(NOW),
        paused: db_time(later_due),
    }


def test_a_site_that_asked_to_wait_is_not_asked_before(world):
    source_id = add_source(world.db)
    busy = httpx2.Response(429, headers={"Retry-After": "7200"})
    site = Site({FEED_URL: [busy, httpx2.Response(200, headers=XML, content=POSTS)]})
    world.run(site)

    # Refresh all, three minutes later.
    world.clock.now += timedelta(minutes=3)
    schedule_now(world.db, world.clock.now)
    world.run(site)
    assert len(site.requests) == 1
    assert source(world.db, source_id)["next_fetch_at"] == later(timedelta(hours=2))

    world.clock.now = NOW + timedelta(hours=2)
    world.run(site)
    assert len(items(world.db)) == 2
    # The wait is over with the answer.
    assert world.db.execute("SELECT not_before FROM sources").fetchone() == (None,)


def test_a_refresh_passes_over_a_max_age(world):
    add_source(world.db)
    headers = {**XML, "Cache-Control": "max-age=7200"}
    site = Site({FEED_URL: [httpx2.Response(200, headers=headers, content=POSTS)]})
    world.run(site)

    world.clock.now += timedelta(minutes=3)
    assert schedule_now(world.db, world.clock.now) == 1
    world.run(site)

    assert len(site.requests) == 2


def test_schedule_now_can_take_one_source(world):
    one = add_source(world.db, due=NOW + INTERVAL)
    other = add_source(world.db, due=NOW + INTERVAL)

    assert schedule_now(world.db, NOW, one) == 1
    assert source(world.db, other)["next_fetch_at"] == later(INTERVAL)


def test_a_move_to_an_error_keeps_the_url(world):
    source_id = add_source(world.db)
    moved = "https://new.example.com/feed"
    world.run(Site({FEED_URL: [redirect(301, moved)], moved: [httpx2.Response(404)]}))

    stored = source(world.db, source_id)
    assert stored["url"] == FEED_URL
    assert stored["last_error"] == "The feed answered 404"


def test_a_move_onto_another_sources_url_keeps_the_url(world, caplog):
    moved = "https://new.example.com/feed"
    source_id = add_source(world.db)
    other = add_source(world.db, url=moved, due=NOW + INTERVAL)
    ok = httpx2.Response(200, headers=XML, content=POSTS)
    world.run(Site({FEED_URL: [redirect(301, moved)], moved: [ok]}))

    stored = source(world.db, source_id)
    # Two sources would read one feed.
    assert stored["url"] == FEED_URL
    assert stored["last_error"] is None
    assert source(world.db, other)["url"] == moved
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.getMessage() == "Source moved onto another source"
    assert warning.fields == {"source": source_id, "other": other}


def test_a_huge_max_age_waits_twelve_hours(world):
    source_id = add_source(world.db)
    headers = {**XML, "Cache-Control": "max-age=" + "9" * 5000}
    world.run(Site({FEED_URL: [httpx2.Response(200, headers=headers, content=POSTS)]}))

    stored = source(world.db, source_id)
    assert stored["last_error"] is None
    assert stored["next_fetch_at"] == later(timedelta(hours=12))


def test_a_huge_retry_after_waits_twelve_hours(world):
    source_id = add_source(world.db)
    response = httpx2.Response(503, headers={"Retry-After": "9" * 5000})
    world.run(Site({FEED_URL: [response]}))

    assert source(world.db, source_id)["next_fetch_at"] == later(timedelta(hours=12))


def test_validators_that_cant_be_sent_back_are_dropped(world):
    source_id = add_source(world.db)
    headers = [
        (b"Content-Type", b"application/rss+xml"),
        (b"ETag", b'"caf\xe9"'),
        (b"Last-Modified", b"Mon, 02 Nov 2026 09:00:00 GMT"),
    ]
    site = Site({FEED_URL: [httpx2.Response(200, headers=headers, content=POSTS)]})
    world.run(site)
    world.clock.now = NOW + INTERVAL

    world.run(site)

    stored = source(world.db, source_id)
    assert stored["etag"] is None
    assert stored["last_error"] is None
    assert "if-none-match" not in site.requests[1].headers


def test_urls_in_error_messages_are_masked(world):
    source_id = add_source(world.db)
    moved = "https://new.example.com/feed?key=s3cret"
    error = httpx2.ConnectError(f"Connection to {moved} refused")
    world.run(
        Site({FEED_URL: [redirect(302, moved)], moved.partition("?")[0]: [error]})
    )

    last_error = source(world.db, source_id)["last_error"]
    assert last_error == "Connection to https://new.example.com/feed?key=*** refused"


def test_new_articles_wake_the_extract_loop(world):
    add_source(world.db)
    woken = []
    world.loop = FetchLoop(
        world.state,
        lambda: INTERVAL,
        on_new=lambda: woken.append(True),
        now=world.clock,
        rng=world.jitter,
    )
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    world.run(site)
    world.clock.now = NOW + INTERVAL
    world.run(site)

    # Once for the first fetch; the second stored nothing new.
    assert woken == [True]

    # A title-only article whose feed gives its text now is no new one either.
    world.db.execute("UPDATE items SET content_from = 'none'")
    texts = POSTS.replace(b"</link>", b"</link><description>Text</description>")
    world.clock.now = NOW + 3 * INTERVAL
    world.run(Site({FEED_URL: [httpx2.Response(200, headers=XML, content=texts)]}))
    assert woken == [True, True]


# Sites that refuse feed readers


class BrowsersOnly(Site):
    """A site that answers browsers only, and 403 to every other client."""

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.headers["user-agent"].startswith("Mozilla/"):
            return super().__call__(request)
        self.requests.append(request)
        return httpx2.Response(403)


def agents(site: Site) -> list[str]:
    return [r.headers["user-agent"].split("/")[0] for r in site.requests]


def as_browser(db, source_id) -> int:
    [flag] = db.execute(
        "SELECT as_browser FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    return flag


def test_a_source_that_starts_refusing_feedora_is_read_as_a_browser_from_then_on(
    world,
):
    source_id = add_source(world.db)
    site = BrowsersOnly({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    world.run(site)

    # Refused as Feedora, answered as a browser: stored, and no error.
    assert agents(site) == ["Feedora", "Mozilla"]
    assert len(items(world.db)) == 2
    assert as_browser(world.db, source_id) == 1
    assert source(world.db, source_id)["error_count"] == 0

    world.clock.now = NOW + timedelta(hours=1)
    world.run(site)

    # The next fetch asks as a browser at once.
    assert agents(site) == ["Feedora", "Mozilla", "Mozilla"]


def test_a_source_refused_as_a_browser_too_fails_as_before(world):
    source_id = add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(403)]})

    world.run(site)

    assert as_browser(world.db, source_id) == 0
    stored = source(world.db, source_id)
    assert (stored["error_count"], stored["last_error"]) == (
        1,
        "The feed answered 403",
    )


def test_a_source_that_answers_feedora_stays_read_as_feedora(world):
    source_id = add_source(world.db)
    site = Site({FEED_URL: [httpx2.Response(200, headers=XML, content=POSTS)]})

    world.run(site)

    assert agents(site) == ["Feedora"]
    assert as_browser(world.db, source_id) == 0
