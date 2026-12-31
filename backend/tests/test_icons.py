# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from starlette.datastructures import State

from feedora.core.db import db_time, start_database
from feedora.core.http import Fetched, Fetcher
from feedora.core.jobs import Pass
from feedora.sources import icons
from feedora.sources.icons import PER_PASS, REFRESH, IconLoop, image_type, page_icons
from feedora.sources.registry import BY_NAME

NOW = datetime(2026, 11, 5, 10, tzinfo=UTC)
FEED_URL = "https://blog.example.com/feed"
SITE_URL = "https://www.example.com/blog/"
XML = {"Content-Type": "application/rss+xml"}
HTML = {"Content-Type": "text/html; charset=utf-8"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
ICO = b"\x00\x00\x01\x00" + b"\x00" * 24
SVG = b'<?xml version="1.0"?>\n<!-- logo --><svg xmlns="http://www.w3.org/2000/svg"/>'


def feed(extra: str = "", link: str = SITE_URL) -> bytes:
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        f"<link>{link}</link>{extra}</channel></rss>"
    ).encode()


def image(url: str) -> str:
    return f"<image><url>{url}</url><title>Blog</title><link>{SITE_URL}</link></image>"


def page(head: str) -> bytes:
    return f"<!doctype html><html><head>{head}</head><body></body></html>".encode()


def ok(body: bytes, headers=None) -> httpx2.Response:
    return httpx2.Response(200, headers=headers, content=body)


class Site:
    """Answers each URL with its response, else 404, and records the URLs asked."""

    def __init__(self, answers) -> None:
        self.answers = answers
        self.asked: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.asked.append(url)
        answer = self.answers.get(url, httpx2.Response(404))
        if isinstance(answer, Exception):
            raise answer
        return answer


class World:
    def __init__(self, tmp_path) -> None:
        self.database = start_database(tmp_path)
        self.db = self.database.writer
        self.state = State()
        self.state.db = self.database
        self.now = NOW
        self.loop = IconLoop(self.state, now=lambda: self.now)

    def run(self, site: Callable[[httpx2.Request], httpx2.Response]) -> Pass:
        async def one_pass():
            self.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
            try:
                return await self.loop.run_pass()
            finally:
                await self.state.fetcher.aclose()

        return asyncio.run(one_pass())

    def add(self, url=FEED_URL, kind="rss", status="active", **fields) -> int:
        columns = {
            "kind": kind,
            "url": url,
            "title": "Blog",
            "status": status,
            "created_at": db_time(NOW),
            **fields,
        }
        [source_id] = self.db.execute(
            f"INSERT INTO sources ({', '.join(columns)})"
            f" VALUES ({', '.join('?' * len(columns))}) RETURNING id",
            tuple(columns.values()),
        ).fetchone()
        return source_id

    def icon(self, source_id: int):
        return self.db.execute(
            "SELECT icon, icon_type, icon_fetched_at FROM sources WHERE id = ?",
            (source_id,),
        ).fetchone()


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path)
    yield world
    world.database.close()


# The order of attempts


def test_the_feeds_own_image_comes_first(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: ok(feed(image("https://cdn.example.com/logo.png")), XML),
            "https://cdn.example.com/logo.png": ok(PNG),
        }
    )

    done = world.run(site)

    assert world.icon(source_id) == (PNG, "image/png", db_time(NOW))
    assert site.asked == [FEED_URL, "https://cdn.example.com/logo.png"]
    assert done == Pass(next_check=timedelta(days=1).total_seconds())


def test_then_the_largest_icon_links_of_the_site_page(world):
    source_id = world.add()
    head = (
        '<link rel="icon" href="/16.png" sizes="16x16">'
        '<link rel="shortcut icon" href="/unsized.ico">'
        '<link rel="icon" href="/48.png" sizes="16x16 48x48">'
        '<link rel="apple-touch-icon" href="/touch.png">'
        '<link rel="mask-icon" href="/mask.svg">'
    )
    site = Site(
        {
            FEED_URL: ok(feed(image("https://cdn.example.com/logo.png")), XML),
            SITE_URL: ok(page(head), HTML),
            "https://www.example.com/48.png": ok(PNG),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (PNG, "image/png")
    assert site.asked == [
        FEED_URL,
        "https://cdn.example.com/logo.png",
        SITE_URL,
        # An apple-touch-icon without sizes is 180 px.
        "https://www.example.com/touch.png",
        "https://www.example.com/48.png",
    ]


def test_then_the_sites_favicon(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: ok(feed(), XML),
            SITE_URL: ok(page('<link rel="icon" href="/broken.png">'), HTML),
            "https://www.example.com/favicon.ico": ok(ICO),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")
    assert site.asked == [
        FEED_URL,
        SITE_URL,
        "https://www.example.com/broken.png",
        "https://www.example.com/favicon.ico",
    ]


def test_the_feeds_own_host_when_it_names_no_site_or_cannot_be_read(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: httpx2.ConnectError("refused"),
            "https://blog.example.com/favicon.ico": ok(SVG),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (SVG, "image/svg+xml")
    assert site.asked == [
        FEED_URL,
        "https://blog.example.com/",
        "https://blog.example.com/favicon.ico",
    ]


def test_the_favicon_is_at_the_root_the_site_page_redirects_to(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: ok(feed(), XML),
            SITE_URL: httpx2.Response(
                301, headers={"Location": "https://example.org/"}
            ),
            "https://example.org/": ok(page(""), HTML),
            "https://example.org/favicon.ico": ok(ICO),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")


# What an icon is


def test_an_icon_over_100_kb_is_refused(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: ok(feed(image("https://cdn.example.com/huge.png")), XML),
            "https://cdn.example.com/huge.png": ok(PNG + b"\x00" * 100 * 1024),
            "https://www.example.com/favicon.ico": ok(ICO),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")


def test_an_answer_that_is_no_image_is_refused(world):
    source_id = world.add()
    site = Site(
        {
            FEED_URL: ok(feed(), XML),
            # A page served for every path, as some sites do.
            "https://www.example.com/favicon.ico": ok(
                page(""), {"Content-Type": "image/x-icon"}
            ),
        }
    )

    world.run(site)

    assert world.icon(source_id) == (None, None, db_time(NOW))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (PNG, "image/png"),
        (b"GIF89a...", "image/gif"),
        (b"\xff\xd8\xff\xe0...", "image/jpeg"),
        (ICO, "image/x-icon"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"\x00\x00\x00\x1cftypavif", "image/avif"),
        (SVG, "image/svg+xml"),
        (b"\xef\xbb\xbf<!DOCTYPE svg><svg>", "image/svg+xml"),
        (b"<html><svg></svg></html>", None),
        (b"", None),
    ],
)
def test_the_image_type_is_read_from_the_body(body, expected):
    assert image_type(body) == expected


def test_page_icons_are_resolved_and_sorted_by_size():
    fetched = Fetched(
        url="https://example.com/news/",
        status=200,
        headers=httpx2.Headers(HTML),
        body=page(
            '<link rel="icon" href="a.png" sizes="32x32">'
            '<link rel="icon" href="logo.svg" type="image/svg+xml">'
            '<link rel="icon" href="b.png" sizes="any">'
            '<link rel="icon" href="a.png" sizes="192x192">'
            '<link rel="icon" href="javascript:alert(1)" sizes="64x64">'
            '<link rel="icon" href="tiny.png" sizes="31x31">'
        )
        + b'<link rel="icon" href="/body.png" sizes="512x512">',
    )

    assert page_icons(fetched) == [
        "https://example.com/news/logo.svg",
        "https://example.com/news/b.png",
        "https://example.com/news/a.png",
    ]


# When to search


def test_a_failed_search_keeps_the_icon_and_waits_30_days(world):
    fetched_at = db_time(NOW - REFRESH)
    source_id = world.add(icon=PNG, icon_type="image/png", icon_fetched_at=fetched_at)

    world.run(Site({}))

    assert world.icon(source_id) == (PNG, "image/png", db_time(NOW))


def test_an_icon_is_searched_again_after_30_days_only(world):
    source_id = world.add(
        icon=PNG,
        icon_type="image/png",
        icon_fetched_at=db_time(NOW - timedelta(days=29)),
    )
    site = Site(
        {FEED_URL: ok(feed(), XML), "https://www.example.com/favicon.ico": ok(ICO)}
    )

    done = world.run(site)

    assert site.asked == []
    assert done == Pass(next_check=timedelta(days=1).total_seconds())
    world.now = NOW + timedelta(days=1)
    world.run(site)
    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")


def test_gone_and_mail_sources_are_not_searched(world):
    world.add(url="imaps://imap.example.com/News", kind="mail")
    world.add(status="gone")

    site = Site({})
    done = world.run(site)

    assert site.asked == []
    assert done == Pass(next_check=timedelta(days=1).total_seconds())


# Platforms


X_HOME = "https://x.com/"
X_ICON = "https://abs.twimg.com/favicons/twitter.3.ico"


def test_a_platform_source_shows_the_platforms_icon_not_its_picture(world):
    source_id = world.add(url="https://x.com/i/user/1", kind="x")
    site = Site(
        {
            X_HOME: ok(page(f'<link rel="icon" href="{X_ICON}">'), HTML),
            X_ICON: ok(ICO),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")
    # The account's page, which names its picture, is not asked.
    assert site.asked == [X_HOME, X_ICON]


@pytest.mark.parametrize(
    ("kind", "url", "home"),
    [
        ("hn", "https://news.ycombinator.com/", "https://news.ycombinator.com/"),
        (
            "youtube",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UC1",
            "https://www.youtube.com/",
        ),
        ("facebook", "https://www.facebook.com/1", "https://www.facebook.com/"),
        ("web", "https://old.reddit.com/r/python/", "https://www.reddit.com/"),
        ("rss", "https://www.reddit.com/r/python/.rss", "https://www.reddit.com/"),
    ],
)
def test_each_platform_has_its_home(world, kind, url, home):
    source_id = world.add(url=url, kind=kind)
    site = Site({home + "favicon.ico": ok(ICO)})

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")
    assert site.asked == [home, home + "favicon.ico"]


def test_a_home_answered_from_another_host_gives_only_the_favicon(world):
    source_id = world.add(
        url="https://www.youtube.com/feeds/videos.xml", kind="youtube"
    )
    consent = "https://consent.youtube.com/m?continue=x"
    site = Site(
        {
            "https://www.youtube.com/": httpx2.Response(
                302, headers={"Location": consent}
            ),
            consent: ok(page('<link rel="icon" href="/g.png" sizes="64x64">'), HTML),
            "https://www.youtube.com/favicon.ico": ok(ICO),
        }
    )

    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")
    assert "https://consent.youtube.com/g.png" not in site.asked


def test_a_platform_is_searched_once_for_all_its_sources(world):
    ids = [world.add(url=f"https://x.com/i/user/{n}", kind="x") for n in range(3)]
    site = Site({X_HOME + "favicon.ico": ok(ICO)})

    world.run(site)

    assert [world.icon(i)[0] for i in ids] == [ICO, ICO, ICO]
    assert site.asked == [X_HOME, X_HOME + "favicon.ico"]


def test_sources_of_a_site_turned_off_are_not_searched(world, monkeypatch):
    monkeypatch.setattr(BY_NAME["rss"], "enabled", False)
    world.add()
    site = Site({})

    done = world.run(site)

    assert done == Pass(next_check=timedelta(days=1).total_seconds())
    assert site.asked == []


def test_a_long_backlog_goes_on_in_the_next_pass(world):
    for n in range(PER_PASS + 3):
        world.add(url=f"https://blog{n}.example.com/feed")

    done = world.run(Site({}))

    assert done == Pass(backlog=3, next_check=0)


@pytest.mark.parametrize("state", [{"status": "paused"}, {"error_count": 1}])
def test_a_source_not_being_fetched_is_searched_once_it_is_again(world, state):
    source_id = world.add(**state)
    site = Site({"https://blog.example.com/favicon.ico": ok(ICO)})

    done = world.run(site)

    assert site.asked == []
    # Looked at again soon, not in 30 days.
    assert done == Pass(next_check=timedelta(days=1).total_seconds())

    world.db.execute("UPDATE sources SET status = 'active', error_count = 0")
    world.run(site)

    assert world.icon(source_id)[:2] == (ICO, "image/x-icon")


def test_a_source_whose_url_changed_during_the_search_keeps_its_state(world):
    source_id = world.add()

    def answer(request: httpx2.Request) -> httpx2.Response:
        world.db.execute(
            "UPDATE sources SET url = 'https://other.example.com/feed' WHERE id = ?",
            (source_id,),
        )
        return ok(ICO)

    world.run(answer)

    assert world.icon(source_id) == (None, None, None)


# Serving


def add_with_icon(db, icon: bytes | None, kind="rss") -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, icon, icon_type, icon_fetched_at,"
        " created_at) VALUES (?, ?, 'Blog', ?, ?, ?, ?) RETURNING id",
        (kind, FEED_URL, icon, icon and "image/svg+xml", db_time(NOW), db_time(NOW)),
    ).fetchone()
    return source_id


def test_the_icon_is_served_with_an_etag_and_a_sandbox(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_with_icon(db, SVG)
        path = f"/api/sources/{source_id}/icon"
        first = await asgi_get(app, path, headers)
        etag = first.headers["etag"]
        again = await asgi_get(app, path, {**headers, "if-none-match": f"W/{etag}"})
        return first, again

    first, again = run(body)
    assert first.status == 200
    assert first.body == SVG
    assert first.headers["content-type"] == "image/svg+xml"
    policy = first.headers["content-security-policy"].split("; ")
    assert {"sandbox", "default-src 'none'", "frame-ancestors 'none'"} <= set(policy)
    assert first.headers["x-content-type-options"] == "nosniff"
    assert first.headers["cache-control"] == "private, no-cache"
    assert again.status == 304
    assert again.body == b""
    assert again.headers["etag"] == first.headers["etag"]


def test_a_source_without_an_icon_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_with_icon(db, None)
        return [
            await asgi_get(app, f"/api/sources/{id}/icon", headers)
            for id in (source_id, source_id + 1)
        ]

    for reply in run(body):
        assert reply.status == 404
        # The app's own policy, as for every other answer.
        assert "default-src 'self'" in reply.headers["content-security-policy"]


def test_the_icon_needs_a_session(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_with_icon(db, SVG)
        return await asgi_get(app, f"/api/sources/{source_id}/icon")

    assert run(body).status == 401


def test_the_source_list_gives_each_icon_a_url_that_changes_with_it(run, app, asgi_get):
    async def body(db, headers):
        with_icon = add_with_icon(db, SVG)
        add_with_icon(db, None, kind="hn")
        first = await asgi_get(app, "/api/sources", headers)
        db.execute(
            "UPDATE sources SET icon_fetched_at = ? WHERE id = ?",
            (db_time(NOW + timedelta(days=30)), with_icon),
        )
        again = await asgi_get(app, "/api/sources", headers)
        return with_icon, first, again

    source_id, first, again = run(body)
    [url, none] = [s["icon_url"] for s in json.loads(first.body)]
    assert url.startswith(f"/api/sources/{source_id}/icon?v=")
    assert none is None
    # A new fetch of the icon, so the page loads it again.
    [newer, _] = [s["icon_url"] for s in json.loads(again.body)]
    assert newer.startswith(f"/api/sources/{source_id}/icon?v=")
    assert newer != url


def test_a_source_read_as_a_browser_has_its_own_site_asked_as_one():
    feed_url = "https://picky.example.com/feed"
    icon_url = "https://cdn.example.net/icon.png"
    link = f'<link rel="icon" sizes="64x64" href="{icon_url}">'
    answers = {
        feed_url: httpx2.Response(
            200,
            headers={"Content-Type": "application/rss+xml"},
            content=b'<rss version="2.0"><channel><title>Picky</title></channel></rss>',
        ),
        "https://picky.example.com/": httpx2.Response(
            200,
            headers={"Content-Type": "text/html"},
            content=f"<html><head>{link}</head><body></body></html>".encode(),
        ),
        icon_url: httpx2.Response(200, content=b"\x89PNG\r\n\x1a\n" + b"\0" * 32),
    }
    agents = {}

    def site(request: httpx2.Request) -> httpx2.Response:
        agents[str(request.url)] = request.headers["user-agent"].split("/")[0]
        return answers[str(request.url)]

    async def search():
        fetcher = Fetcher(transport=httpx2.MockTransport(site))
        try:
            return await icons.find_icon(fetcher, BY_NAME["rss"], feed_url, True)
        finally:
            await fetcher.aclose()

    icon = asyncio.run(search())

    assert icon is not None and icon.type == "image/png"
    # The icon's own host, another site, is asked as Feedora.
    assert agents == {
        feed_url: "Mozilla",
        "https://picky.example.com/": "Mozilla",
        icon_url: "Feedora",
    }


def test_a_source_read_through_the_signed_in_browser_has_its_site_asked_as_one(world):
    # Its site never sees Feedora's own identity (architecture §7.6).
    page_url = "https://social.example.com/r/news/"
    source_id = world.add(url=page_url, kind="web")
    world.db.execute(
        "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
        " prompt_hash, created_at, baseline_items, via_browser)"
        " VALUES (?, '{}', 'list', 'm', 'h', ?, 1, 1)",
        (source_id, db_time(NOW)),
    )
    agents = {}
    site = Site({})

    def asked(request: httpx2.Request) -> httpx2.Response:
        agents[str(request.url)] = request.headers["user-agent"].split("/")[0]
        return site(request)

    world.run(asked)

    assert agents
    assert set(agents.values()) == {"Mozilla"}
