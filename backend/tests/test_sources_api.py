import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time
from feedora.core.http import Fetcher
from feedora.items.storage import Entry, store_entry

FIXTURES = Path(__file__).parent / "fixtures"
RSS_FEED = (FIXTURES / "feeds" / "rss.xml").read_bytes()
HN_SEARCH = (FIXTURES / "hn" / "search.json").read_bytes()
XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
HTML = {"Content-Type": "text/html; charset=utf-8"}
FEED_URL = "https://blog.example.com/feed/"


def feed(*items: tuple[str, str | None], extra: str = "") -> bytes:
    """An RSS feed with the given (title, pubDate) items."""
    entries = "".join(
        f"<item><title>{title}</title><link>https://blog.example.com/{n}</link>"
        + (f"<pubDate>{date}</pubDate>" if date else "")
        + "</item>"
        for n, (title, date) in enumerate(items)
    )
    return (
        f'<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        f"{extra}{entries}</channel></rss>"
    ).encode()


def page(head: str) -> bytes:
    return f"<!doctype html><html><head>{head}</head><body></body></html>".encode()


def link(href: str, title: str = "") -> str:
    return (
        f'<link rel="alternate" type="application/rss+xml" href="{href}"'
        f' title="{title}">'
    )


class Site:
    """Answers each URL by its host and path, and records the URLs asked for."""

    def __init__(self, answers):
        self.answers = answers
        self.asked: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.asked.append(url)
        answer = self.answers.get(url.partition("?")[0], httpx2.Response(404))
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def feeds_asked(self) -> list[str]:
        """The feeds asked for, without the article pages the extract loop asks."""
        return [url for url in self.asked if url.rstrip("/").endswith("/feed")]


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, whose fetcher asks `site`."""

    def run(site: Site, body):
        async def started():
            async with app.router.lifespan_context(app):
                await app.state.fetcher.aclose()
                app.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def call(app, asgi_get):
    async def call(headers, method, path, body=None):
        content = json.dumps(body).encode() if body is not None else b""
        reply = await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=content,
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return call


def rows(db):
    return db.execute("SELECT kind, url, title, next_fetch_at FROM sources").fetchall()


# Preview


def test_preview_shows_a_feed_without_storing_anything(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        status, preview = await call(
            headers, "POST", "/api/sources/preview", {"url": f"  {FEED_URL} "}
        )
        assert status == 200, preview
        assert rows(db) == []
        assert db.execute("SELECT count(*) FROM items").fetchone() == (0,)
        return preview

    preview = run(site, body)
    assert preview["feeds"] == []
    source = preview["source"]
    assert source["kind"] == "rss"
    assert source["url"] == FEED_URL
    assert source["title"] == "Le Journal d'exemple"
    assert source["default_icon"] == "rss"
    assert source["icon_url"] is None
    assert source["headlines"][0] == {
        "title": "Éléphants & girafes",
        "url": "https://blog.example.com/2026/11/elephants",
        "published_at": "2026-11-01T08:30:00Z",
    }


def test_preview_lists_the_five_newest_headlines_then_undated_ones(run, call):
    items = [
        ("Undated", None),
        *((f"Day {d}", f"Mon, {d:02} Nov 2026 10:00:00 GMT") for d in range(1, 7)),
    ]
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=feed(*items))})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": FEED_URL})

    _, preview = run(site, body)
    titles = [h["title"] for h in preview["source"]["headlines"]]
    assert titles == ["Day 6", "Day 5", "Day 4", "Day 3", "Day 2"]


def test_preview_of_a_short_undated_feed_keeps_its_order(run, call):
    items = [("First", None), ("Second", None)]
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=feed(*items))})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": FEED_URL})

    _, preview = run(site, body)
    assert [h["title"] for h in preview["source"]["headlines"]] == ["First", "Second"]


def test_preview_shows_the_feed_found_from_a_page(run, call):
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(link("/feed/"))
            ),
            FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED),
        }
    )

    async def body(db, headers):
        return await call(
            headers,
            "POST",
            "/api/sources/preview",
            {"url": "https://blog.example.com/"},
        )

    status, preview = run(site, body)
    assert status == 200
    # The feed is what gets added, not the page.
    assert preview["source"]["url"] == FEED_URL


def test_preview_offers_the_feeds_of_a_page_that_links_to_several(run, call):
    head = link("/feed/", "Posts") + link("/comments/feed/")
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(head)
            )
        }
    )

    async def body(db, headers):
        return await call(
            headers,
            "POST",
            "/api/sources/preview",
            {"url": "https://blog.example.com/"},
        )

    status, preview = run(site, body)
    assert status == 200
    assert preview == {
        "source": None,
        "feeds": [
            {"url": FEED_URL, "title": "Posts"},
            {"url": "https://blog.example.com/comments/feed/", "title": None},
        ],
    }


def test_preview_shows_a_hacker_news_source(run, call):
    site = Site(
        {
            "https://hn.algolia.com/api/v1/search": httpx2.Response(
                200, headers={"Content-Type": "application/json"}, content=HN_SEARCH
            )
        }
    )

    async def body(db, headers):
        return await call(
            headers,
            "POST",
            "/api/sources/preview",
            {"url": "https://news.ycombinator.com/"},
        )

    status, preview = run(site, body)
    assert status == 200, preview
    source = preview["source"]
    assert (source["kind"], source["title"], source["default_icon"]) == (
        "hn",
        "Hacker News",
        "hn",
    )
    assert source["url"] == "https://news.ycombinator.com/"
    assert 0 < len(source["headlines"]) <= 5


def test_preview_shows_the_icon_a_feed_declares(run, call):
    icon = "<image><url>https://blog.example.com/icon.png</url></image>"
    site = Site(
        {
            FEED_URL: httpx2.Response(
                200, headers=XML, content=feed(("A", None), extra=icon)
            )
        }
    )

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": FEED_URL})

    _, preview = run(site, body)
    assert preview["source"]["icon_url"] == "https://blog.example.com/icon.png"


# Problems


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/feed",
        "not a url",
        "",
        "https://news.ycombinator.com/item?id=1",
    ],
)
def test_an_unsupported_url_is_refused_without_fetching(run, call, url):
    site = Site({})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "unsupported_url")
    assert site.asked == []


def test_a_page_without_a_feed_is_no_feed_found(run, call):
    site = Site(
        {"https://example.com/": httpx2.Response(200, headers=HTML, content=page(""))}
    )

    async def body(db, headers):
        return await call(
            headers, "POST", "/api/sources/preview", {"url": "https://example.com/"}
        )

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "no_feed_found")


@pytest.mark.parametrize(
    "answer", [httpx2.Response(500), httpx2.ConnectError("refused")]
)
def test_a_url_that_cannot_be_fetched_is_unreachable(run, call, answer):
    site = Site({FEED_URL: answer})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": FEED_URL})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (502, "source_unreachable")


def test_a_url_with_credentials_is_masked_in_problems(run, call):
    site = Site({})
    url = "https://reader:hunter2@blog.example.com/feed?token=s3cret"

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    assert status == 502
    assert "hunter2" not in problem["detail"]
    assert "s3cret" not in problem["detail"]


def test_a_too_long_url_is_a_validation_error(run, call):
    async def body(db, headers):
        url = "https://example.com/" + "a" * 5000
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(Site({}), body)
    assert (status, problem["code"]) == (422, "validation_error")


@pytest.mark.parametrize(
    ("stored", "pasted"),
    [
        (FEED_URL, FEED_URL),
        (FEED_URL, "http://www.blog.example.com/feed"),
        ("https://news.ycombinator.com/", "https://news.ycombinator.com/news"),
        (
            "https://hn.algolia.com/?query=rust&page=0",
            "https://hn.algolia.com/?page=2&query=rust",
        ),
    ],
)
def test_a_source_already_added_is_refused_without_fetching(run, call, stored, pasted):
    site = Site({})

    async def body(db, headers):
        kind = "hn" if "ycombinator" in stored or "algolia" in stored else "rss"
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES (?, ?, 'Old', '2026-11-01T09:00:00Z')",
            (kind, stored),
        )
        preview = await call(headers, "POST", "/api/sources/preview", {"url": pasted})
        added = await call(headers, "POST", "/api/sources", {"url": pasted})
        return preview, added

    preview, added = run(site, body)
    assert (preview[0], preview[1]["code"]) == (409, "source_exists")
    assert (added[0], added[1]["code"]) == (409, "source_exists")
    assert site.asked == []


def test_a_page_whose_feed_is_already_added_is_refused(run, call):
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(link("/feed/"))
            ),
            FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED),
        }
    )

    async def body(db, headers):
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('rss', ?, 'Old', '2026-11-01T09:00:00Z')",
            (FEED_URL,),
        )
        return await call(
            headers, "POST", "/api/sources", {"url": "https://blog.example.com/"}
        )

    status, problem = run(site, body)
    assert (status, problem["code"]) == (409, "source_exists")


def test_another_hn_page_is_another_source(run, call):
    site = Site(
        {
            "https://hn.algolia.com/api/v1/search_by_date": httpx2.Response(
                200, headers={"Content-Type": "application/json"}, content=HN_SEARCH
            )
        }
    )

    async def body(db, headers):
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('hn', 'https://news.ycombinator.com/', 'HN', '2026-11-01T09:00Z')"
        )
        return await call(
            headers,
            "POST",
            "/api/sources",
            {"url": "https://news.ycombinator.com/show"},
        )

    status, source = run(site, body)
    assert status == 201, source
    assert source["title"] == "Show HN"


# Adding


def test_add_stores_the_source_for_the_fetch_loop(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        before = datetime.now(UTC).isoformat(timespec="seconds")
        status, source = await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        return status, source, rows(db), before

    status, source, stored, before = run(site, body)
    assert status == 201, source
    assert source == {
        "id": 1,
        "kind": "rss",
        "url": FEED_URL,
        "title": "Le Journal d'exemple",
        "status": "active",
        "unread": 0,
        "error_since": None,
        "last_error": None,
    }
    [(kind, url, title, next_fetch_at)] = stored
    assert (kind, url, title) == ("rss", FEED_URL, "Le Journal d'exemple")
    # Due at once: the fetch loop imports the articles.
    assert next_fetch_at >= before.replace("+00:00", "Z")


def test_add_from_a_page_stores_its_feed(run, call):
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(link("/feed/"))
            ),
            FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED),
        }
    )

    async def body(db, headers):
        await call(
            headers, "POST", "/api/sources", {"url": "https://blog.example.com/"}
        )
        return rows(db)

    [(kind, url, _, _)] = run(site, body)
    assert (kind, url) == ("rss", FEED_URL)


def test_add_refuses_a_page_with_several_feeds(run, call):
    head = link("/feed/") + link("/comments/feed/")
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(head)
            )
        }
    )

    async def body(db, headers):
        reply = await call(
            headers, "POST", "/api/sources", {"url": "https://blog.example.com/"}
        )
        return reply, rows(db)

    (status, problem), stored = run(site, body)
    assert (status, problem["code"]) == (422, "several_feeds")
    assert stored == []


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (httpx2.Response(503), 502, "source_unreachable"),
        (httpx2.Response(200, headers=HTML, content=page("")), 422, "no_feed_found"),
    ],
)
def test_add_stores_nothing_on_a_problem(run, call, answer, status, code):
    site = Site({FEED_URL: answer})

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        return reply, rows(db)

    (got, problem), stored = run(site, body)
    assert (got, problem["code"]) == (status, code)
    assert stored == []


def test_the_same_feed_added_twice_at_once_is_stored_once(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        replies = await asyncio.gather(
            *(call(headers, "POST", "/api/sources", {"url": FEED_URL}) for _ in "ab")
        )
        return sorted(status for status, _ in replies), rows(db)

    statuses, stored = run(site, body)
    assert statuses == [201, 409]
    assert len(stored) == 1


# Listing


def test_lists_sources_by_name_with_unread_counts_and_masked_urls(run, call):
    async def body(db, headers):
        def source(title, url, custom=None, status="active", error=None):
            [source_id] = db.execute(
                "INSERT INTO sources (kind, url, title, custom_title, status,"
                " error_since, last_error, created_at)"
                " VALUES ('rss', ?, ?, ?, ?, ?, ?, '2026-11-01T09:00:00Z')"
                " RETURNING id",
                (url, title, custom, status, error and "2026-10-29T08:00:00Z", error),
            ).fetchone()
            return source_id

        now = datetime(2026, 11, 1, 10, tzinfo=UTC)
        zed = source("zed", "https://user:pw@zed.example.com/feed?token=abc")
        able = source("Feed title", "https://able.example.com/feed", custom="Able")
        mid = source("Mid", "https://mid.example.com/", status="gone", error="410")
        for n in range(3):
            entry = Entry(f"g{n}", f"https://zed.example.com/{n}", f"Z{n}")
            item_id = store_entry(db, zed, entry, now).item_id
        # The same article twice in one source counts once.
        store_entry(db, zed, Entry("g9", "https://zed.example.com/2", "Z2"), now)
        # Shared with another source, and read there: read here too.
        store_entry(db, able, Entry("a", "https://zed.example.com/2", "Z2"), now)
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at)"
            " VALUES (1, ?, '2026-11-01T10:05:00Z')",
            (item_id,),
        )
        return await call(headers, "GET", "/api/sources"), (able, mid, zed)

    (status, sources), (able, mid, zed) = run(Site({}), body)
    assert status == 200
    assert [(s["id"], s["title"], s["unread"]) for s in sources] == [
        (able, "Able", 0),
        (mid, "Mid", 0),
        (zed, "zed", 2),
    ]
    assert sources[2]["url"] == "https://***@zed.example.com/feed?token=***"
    assert (sources[1]["status"], sources[1]["last_error"]) == ("gone", "410")
    assert sources[1]["error_since"] == "2026-10-29T08:00:00Z"


def test_hidden_articles_are_not_counted_unread(run, call):
    async def body(db, headers):
        [source_id] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('rss', 'https://a.example.com/feed', 'A',"
            " '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        now = datetime(2026, 11, 1, 10, tzinfo=UTC)
        shown = Entry("g0", "https://a.example.com/0", "A0")
        store_entry(db, source_id, shown, now)
        hidden = Entry("g1", "https://a.example.com/1", "A1")
        store_entry(db, source_id, hidden, now, hide=lambda *_: 1)
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert (status, [s["unread"] for s in sources]) == (200, [1])


def test_sources_need_a_session(app, asgi_get):
    async def body():
        async with app.router.lifespan_context(app):
            return [
                (await asgi_get(app, "/api/sources")).status,
                (
                    await asgi_get(
                        app,
                        "/api/sources/preview",
                        {"origin": "https://feedora.example.com"},
                        method="POST",
                    )
                ).status,
            ]

    assert asyncio.run(body()) == [401, 401]


def test_the_fetcher_refuses_local_addresses(app, asgi_get, sign_in, call):
    async def body():
        # The app's own fetcher, with its SSRF guard.
        async with app.router.lifespan_context(app):
            return await call(
                sign_in(app),
                "POST",
                "/api/sources/preview",
                {"url": "http://127.0.0.1/feed"},
            )

    status, problem = asyncio.run(body())
    assert (status, problem["code"]) == (502, "source_unreachable")


@pytest.mark.parametrize("path", ["/api/sources", "/api/sources/preview"])
def test_adding_needs_feedoras_own_origin(run, call, path):
    async def body(db, headers):
        foreign = {**headers, "origin": "https://evil.example.com"}
        return await call(foreign, "POST", path, {"url": FEED_URL})

    site = Site({})
    status, problem = run(site, body)
    assert (status, problem["code"]) == (403, "origin_refused")
    assert site.asked == []


# Fetching


async def until(condition) -> None:
    """Let the loops run until `condition()` holds, a second at most."""
    async with asyncio.timeout(1):
        while not condition():
            await asyncio.sleep(0.01)


def item_count(db) -> int:
    return db.execute("SELECT count(*) FROM items").fetchone()[0]


def test_the_fetch_loop_imports_a_new_source_at_once(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        await until(lambda: item_count(db) > 0)
        return db.execute("SELECT last_fetch_at, error_count FROM sources").fetchone()

    last_fetch_at, error_count = run(site, body)
    assert last_fetch_at is not None
    assert error_count == 0
    # Add's own fetch, then the loop's.
    assert site.feeds_asked == [FEED_URL, FEED_URL]


def test_new_articles_are_extracted(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    def pending(db) -> int:
        return db.execute(
            "SELECT count(*) FROM items WHERE content_from IS NULL"
        ).fetchone()[0]

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        await until(lambda: item_count(db) > 0 and pending(db) == 0)
        return db.execute("SELECT DISTINCT content_from FROM items").fetchall()

    # The pages answer 404, so the feed text or the title stands in.
    assert set(run(site, body)) <= {("fallback",), ("none",)}


def add_fetched_source(db, url: str, fetched_ago: timedelta) -> int:
    now = datetime.now(UTC)
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, next_fetch_at, last_fetch_at,"
        " created_at) VALUES ('rss', ?, 'Blog', ?, ?, ?) RETURNING id",
        (
            url,
            db_time(now + timedelta(hours=1)),
            db_time(now - fetched_ago),
            db_time(now),
        ),
    ).fetchone()
    return source_id


def test_refresh_all_fetches_the_sources_not_fetched_in_the_last_two_minutes(run, call):
    stale_url = "https://stale.example.com/feed"
    site = Site(
        {
            stale_url: httpx2.Response(200, headers=XML, content=RSS_FEED),
            FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED),
        }
    )

    async def body(db, headers):
        add_fetched_source(db, stale_url, timedelta(minutes=10))
        add_fetched_source(db, FEED_URL, timedelta(minutes=1))
        status, _ = await call(headers, "POST", "/api/sources/refresh")
        await until(lambda: item_count(db) > 0)
        return status

    assert run(site, body) == 204
    assert site.feeds_asked == [stale_url]


def test_fetch_now_fetches_one_source(run, call):
    other_url = "https://other.example.com/feed"
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_fetched_source(db, FEED_URL, timedelta(minutes=10))
        add_fetched_source(db, other_url, timedelta(minutes=10))
        status, _ = await call(headers, "POST", f"/api/sources/{source_id}/fetch")
        await until(lambda: item_count(db) > 0)
        return status

    assert run(site, body) == 204
    assert site.feeds_asked == [FEED_URL]


def test_fetch_now_of_an_unknown_source_is_not_found(run, call):
    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/9/fetch")

    status, problem = run(Site({}), body)
    assert (status, problem["code"]) == (404, "not_found")
