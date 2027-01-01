# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from articles import add_item, add_source, add_too_old_rule

from feedora.ai import thread_sites
from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time
from feedora.core.http import Fetcher
from feedora.items.storage import Entry, store_entry
from feedora.sources.rss import RSS
from feedora.sources.x import X_KIND

FIXTURES = Path(__file__).parent / "fixtures"
RSS_FEED = (FIXTURES / "feeds" / "rss.xml").read_bytes()
HN_SEARCH = (FIXTURES / "hn" / "search.json").read_bytes()
XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
HTML = {"Content-Type": "text/html; charset=utf-8"}
FEED_URL = "https://blog.example.com/feed/"
NOW = datetime(2026, 11, 1, 10, tzinfo=UTC)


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


@pytest.mark.parametrize("path", ["/api/sources/preview", "/api/sources"])
def test_the_old_address_of_a_source_moved_for_good_is_already_a_source(
    run, call, path
):
    old, new = "https://old.example.com/feed", "https://example.com/feed"
    site = Site(
        {
            old: httpx2.Response(301, headers={"Location": new}),
            new: httpx2.Response(200, headers=XML, content=RSS_FEED),
        }
    )

    async def body(db, headers):
        add_source(db)
        status, problem = await call(headers, "POST", path, {"url": old})
        return status, problem["code"], len(rows(db))

    assert run(site, body) == (409, "source_exists", 1)


@pytest.mark.parametrize("path", ["/api/sources/preview", "/api/sources"])
@pytest.mark.parametrize("url", ["http://[::1", "https://[a.example/feed"])
def test_an_address_no_url_can_have_is_refused(run, call, path, url):
    async def body(db, headers):
        return await call(headers, "POST", path, {"url": url})

    status, problem = run(Site({}), body)
    assert (status, problem["code"]) == (422, "unsupported_url")


def test_a_preview_for_a_source_id_sqlite_cant_hold_is_refused(run, call):
    async def body(db, headers):
        given = {"url": FEED_URL, "source_id": 10**30}
        return await call(headers, "POST", "/api/sources/preview", given)

    status, _ = run(Site({}), body)
    assert status == 422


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


@pytest.mark.parametrize(
    "url",
    [
        "blog.example.com/feed/",
        # As browsers' subscribe buttons write it.
        "feed://blog.example.com/feed/",
        "FEED:https://blog.example.com/feed/",
    ],
)
def test_an_address_without_its_scheme_is_read_as_https(run, call, url):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, preview = run(site, body)
    assert status == 200, preview
    assert preview["source"]["url"] == FEED_URL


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
    # Its icon is Hacker News's own favicon (§7.4).
    assert source["icon_url"] == "https://news.ycombinator.com/favicon.ico"


def test_hacker_news_own_feed_is_read_as_rss(run, call):
    hn_rss = "https://news.ycombinator.com/rss"
    site = Site({hn_rss: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": hn_rss})

    status, preview = run(site, body)
    assert status == 200, preview
    assert (preview["source"]["kind"], preview["source"]["url"]) == ("rss", hn_rss)
    assert site.asked == [hn_rss]


def test_a_hacker_news_page_feedora_does_not_read_is_refused(run, call):
    site = Site({})

    async def body(db, headers):
        url = "https://news.ycombinator.com/jobs"
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "unsupported_url")
    assert "/newest, /show, /ask, /best" in problem["detail"]
    assert site.asked == []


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


@pytest.mark.parametrize("path", ["/api/sources/preview", "/api/sources"])
def test_an_address_of_a_site_turned_off_is_refused_naming_it(
    run, call, monkeypatch, path
):
    monkeypatch.setattr(X_KIND, "enabled", False)
    site = Site({})

    async def body(db, headers):
        return await call(headers, "POST", path, {"url": "https://x.com/NASA"})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "site_turned_off")
    assert "turned off X" in problem["detail"]
    assert site.asked == []


REDDIT_FEED = "https://www.reddit.com/r/name/.rss"


@pytest.mark.parametrize("path", ["/api/sources/preview", "/api/sources"])
@pytest.mark.parametrize(
    ("first", "asked"),
    [
        (httpx2.Response(302, headers={"location": REDDIT_FEED}), True),
        # A page that links a feed there: it isn't asked for.
        (
            httpx2.Response(
                200,
                headers=HTML,
                content=(
                    '<html><head><link rel="alternate" type="application/rss+xml"'
                    f' href="{REDDIT_FEED}"></head></html>'
                ).encode(),
            ),
            False,
        ),
    ],
)
def test_an_address_that_leads_to_a_site_turned_off_is_refused(
    run, call, reddit_off, path, first, asked
):
    there = httpx2.Response(200, headers=XML, content=RSS_FEED)
    site = Site({"https://example.com/news": first, REDDIT_FEED: there})

    async def body(db, headers):
        reply = await call(headers, "POST", path, {"url": "https://example.com/news"})
        return reply, rows(db)

    (status, problem), stored = run(site, body)
    assert (status, problem["code"]) == (422, "site_turned_off")
    assert "turned off Reddit" in problem["detail"]
    assert (REDDIT_FEED in site.asked) is asked
    assert stored == []


def test_a_source_of_a_site_turned_off_keeps_its_row_and_says_so(
    run, call, monkeypatch
):
    monkeypatch.setattr(X_KIND, "enabled", False)

    async def body(db, headers):
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at) VALUES"
            " ('x', 'https://x.com/i/user/1', 'N', '2026-11-01T09:00Z'),"
            " ('rss', 'https://example.com/feed', 'R', '2026-11-01T09:00Z')"
        )
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert status == 200, sources
    assert {s["kind"]: s["turned_off"] for s in sources} == {"x": True, "rss": False}


@pytest.mark.parametrize(
    ("url", "on"),
    [
        ("ftp://example.com/feed", None),
        ("not a url", None),
        ("", None),
        ("https://hn.algolia.com/?type=comment", "hn"),
        ("https://x.com/NASA/status/1", "x"),
    ],
)
def test_an_unsupported_url_is_refused_without_fetching(run, call, url, on):
    site = Site({})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "unsupported_url")
    # The site whose own forms the message then says.
    assert problem.get("site") == on
    assert site.asked == []


@pytest.mark.parametrize(
    "url",
    [
        "https://news.ycombinator.com/item?id=8863",
        "http://news.ycombinator.com/item?id=8863",
        "https://www.reddit.com/r/selfhosted/comments/1y0g6t5/a_title/",
    ],
)
def test_a_discussion_thread_is_no_feed_without_fetching(run, call, url):
    site = Site({})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    # The add dialog offers to save it as an article instead.
    assert (status, problem["code"]) == (422, "discussion_thread")
    assert "This is a discussion on " in problem["detail"]
    assert site.asked == []


@pytest.mark.parametrize(
    "url",
    ["https://news.ycombinator.com/item?id=abc", "https://news.ycombinator.com/item"],
)
def test_a_thread_address_without_a_post_is_refused_without_fetching(run, call, url):
    site = Site({})

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    # Nothing to save as an article either.
    assert (status, problem["code"]) == (422, "no_post")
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


def test_preview_for_a_source_accepts_its_own_feed_but_no_other(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        [own, other] = [
            db.execute(
                "INSERT INTO sources (kind, url, title, created_at)"
                " VALUES ('rss', ?, 'Old', '2026-11-01T09:00:00Z') RETURNING id",
                (url,),
            ).fetchone()[0]
            for url in (FEED_URL, "https://other.example.com/feed")
        ]
        url = "/api/sources/preview"
        return [
            await call(headers, "POST", url, {"url": FEED_URL, "source_id": own}),
            await call(headers, "POST", url, {"url": FEED_URL, "source_id": other}),
        ]

    [(status, preview), (refused, problem)] = run(site, body)
    assert (status, preview["source"]["url"]) == (200, FEED_URL)
    assert (refused, problem["code"]) == (409, "source_exists")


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


def test_add_stores_the_source_with_what_its_feed_gave(run, call):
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
        "feed_title": "Le Journal d'exemple",
        "custom_title": None,
        "text_from": "page",
        "status": "active",
        "unread": 2,
        "error_since": None,
        "last_error": None,
        "last_new_at": source["last_new_at"],
        "fetched": True,
        "icon_url": None,
        "rules": None,
        "text_choice": True,
        "category_id": None,
        "in_stream": True,
        "auto_summaries": False,
        "turned_off": False,
        "login_refused": False,
    }
    [(kind, url, title, next_fetch_at)] = stored
    assert (kind, url, title) == ("rss", FEED_URL, "Le Journal d'exemple")
    # An interval later: Add's answer held the articles.
    assert next_fetch_at > before.replace("+00:00", "Z")


def test_a_site_that_refuses_the_request_after_add_leaves_no_empty_source(run, call):
    feed_headers = {**XML, "ETag": '"1"', "Cache-Control": "max-age=36000"}

    class Busy(Site):
        def __call__(self, request):
            answer = super().__call__(request)
            # Preview's and Add's own reads pass, no other.
            return answer if len(self.feeds_asked) <= 2 else httpx2.Response(429)

    site = Busy(
        {FEED_URL: httpx2.Response(200, headers=feed_headers, content=RSS_FEED)}
    )

    async def body(db, headers):
        await call(headers, "POST", "/api/sources/preview", {"url": FEED_URL})
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        await until(lambda: icon_searched(db))
        stored = db.execute(
            "SELECT etag, error_count, not_before = next_fetch_at FROM sources"
        ).fetchone()
        return item_count(db), stored

    # The wait the feed asks is longer than the interval.
    assert run(site, body) == (2, ('"1"', 0, 1))


def test_a_filter_hides_what_add_stores(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        db.execute(
            "INSERT INTO filter_rules (kind, params_json) VALUES ('domain', ?)",
            ('{"domains": ["blog.example.com"]}',),
        )
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        return db.execute("SELECT count(*), count(hidden_at) FROM items").fetchone()

    assert run(site, body) == (2, 2)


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


def test_lists_saved_pages_first_whatever_its_name(run, call):
    async def body(db, headers):
        def source(kind, url, title):
            [source_id] = db.execute(
                "INSERT INTO sources (kind, url, title, custom_title, created_at)"
                " VALUES (?, ?, ?, ?, '2026-11-01T09:00:00Z') RETURNING id",
                (kind, url, title, "Zz read later" if kind == "pages" else None),
            ).fetchone()
            return source_id

        able = source("rss", "https://able.example.com/feed", "Able")
        pages = source("pages", "feedora:pages", "Saved pages")
        zed = source("rss", "https://zed.example.com/feed", "zed")
        return await call(headers, "GET", "/api/sources"), [pages, able, zed]

    (status, sources), expected = run(Site({}), body)
    assert status == 200
    assert [s["id"] for s in sources] == expected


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
        add_too_old_rule(db)
        store_entry(db, source_id, hidden, now, hide=lambda *_: 1)
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert (status, [s["unread"] for s in sources]) == (200, [1])


def test_each_source_says_when_it_last_brought_a_new_article(run, call):
    async def body(db, headers):
        def source(name):
            [source_id] = db.execute(
                "INSERT INTO sources (kind, url, title, created_at)"
                " VALUES ('rss', ?, ?, '2026-11-01T09:00:00Z') RETURNING id",
                (f"https://{name}.example.com/feed", name),
            ).fetchone()
            return source_id

        quiet, busy = source("a"), source("b")
        source("c")  # No article yet.
        old = datetime(2026, 10, 20, 8, tzinfo=UTC)
        new = datetime(2026, 11, 1, 10, tzinfo=UTC)
        store_entry(db, quiet, Entry("q", "https://a.example.com/1", "Q"), old)
        store_entry(db, busy, Entry("b0", "https://b.example.com/0", "B0"), old)
        store_entry(db, busy, Entry("b1", "https://b.example.com/1", "B1"), new)
        # An article the quiet source had: new to the busy one only.
        store_entry(db, busy, Entry("b2", "https://a.example.com/1", "Q"), new)
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert status == 200
    assert [s["last_new_at"] for s in sources] == [
        "2026-10-20T08:00:00Z",
        "2026-11-01T10:00:00Z",
        None,
    ]


def test_each_source_says_whether_it_was_fetched_once(run, call):
    async def body(db, headers):
        for name, last_fetch_at in (("a", None), ("b", "2026-11-01T09:05:00Z")):
            db.execute(
                "INSERT INTO sources (kind, url, title, created_at, last_fetch_at)"
                " VALUES ('rss', ?, ?, '2026-11-01T09:00:00Z', ?)",
                (f"https://{name}.example.com/feed", name, last_fetch_at),
            )
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert (status, [s["fetched"] for s in sources]) == (200, [False, True])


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


def icon_searched(db) -> bool:
    return db.execute(
        "SELECT count(*) = count(icon_fetched_at) FROM sources"
    ).fetchone()[0]


def test_a_new_source_is_read_by_add_and_the_icon_search_alone(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        await until(lambda: item_count(db) > 0 and icon_searched(db))
        return db.execute("SELECT last_fetch_at, error_count FROM sources").fetchone()

    last_fetch_at, error_count = run(site, body)
    assert last_fetch_at is not None
    assert error_count == 0
    assert site.feeds_asked == [FEED_URL, FEED_URL]


def test_new_articles_are_extracted(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    def pending(db) -> int:
        # Visible ones only: the default age filter hides the fixture's dated
        # post once it is two weeks old, and the loop never extracts it.
        return db.execute(
            "SELECT count(*) FROM items WHERE content_from IS NULL"
            " AND hidden_at IS NULL"
        ).fetchone()[0]

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        await until(lambda: item_count(db) > 0 and pending(db) == 0)
        return db.execute(
            "SELECT DISTINCT content_from FROM items WHERE hidden_at IS NULL"
        ).fetchall()

    # The pages answer 404, so the feed text or the title stands in.
    assert set(run(site, body)) <= {("fallback",), ("none",)}


def add_fetched_source(db, url: str, fetched_ago: timedelta) -> int:
    now = datetime.now(UTC)
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, next_fetch_at, last_fetch_at,"
        " icon_fetched_at, created_at) VALUES ('rss', ?, 'Blog', ?, ?, ?, ?)"
        " RETURNING id",
        (
            url,
            db_time(now + timedelta(hours=1)),
            db_time(now - fetched_ago),
            # Its icon is searched for no sooner than in 30 days.
            db_time(now),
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


def test_fetch_now_of_a_source_of_a_site_turned_off_is_refused(run, call, monkeypatch):
    monkeypatch.setattr(RSS, "enabled", False)
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_fetched_source(db, FEED_URL, timedelta(minutes=10))
        return await call(headers, "POST", f"/api/sources/{source_id}/fetch")

    status, problem = run(site, body)
    assert (status, problem["code"]) == (409, "site_turned_off")
    assert site.feeds_asked == []


def test_a_subreddit_is_turned_off_with_reddit(run, call, reddit_off):
    subreddit = "https://www.reddit.com/r/name"

    async def body(db, headers):
        source_id = add_stored_source(db, subreddit, kind="web")
        add_stored_source(db, "https://example.com/news", kind="web")
        added = await call(headers, "POST", "/api/sources", {"url": subreddit})
        fetched = await call(headers, "POST", f"/api/sources/{source_id}/fetch")
        return added, fetched, await call(headers, "GET", "/api/sources")

    site = Site({})
    (added, problem), (fetched, conflict), (_, sources) = run(site, body)

    assert (added, problem["code"]) == (422, "site_turned_off")
    assert (fetched, conflict["code"]) == (409, "site_turned_off")
    assert "turned off Reddit" in conflict["detail"]
    assert [s["turned_off"] for s in sources if s["url"] == subreddit] == [True]
    assert sum(s["turned_off"] for s in sources) == 1
    assert not any("reddit" in url for url in site.asked)


def test_a_thread_of_a_site_turned_off_is_still_no_source(run, call, monkeypatch):
    off = tuple(replace(s, enabled=False) for s in thread_sites.SITES)
    monkeypatch.setattr(thread_sites, "SITES", off)
    site = Site({})

    async def body(db, headers):
        url = "https://news.ycombinator.com/item?id=1"
        return await call(headers, "POST", "/api/sources/preview", {"url": url})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (422, "discussion_thread")
    assert site.asked == []


# Changing


OTHER_URL = "https://other.example.com/feed/"


def add_stored_source(db, url=FEED_URL, status="active", **fields) -> int:
    columns = {
        "kind": "rss",
        "url": url,
        "title": "Blog",
        "status": status,
        "created_at": "2026-11-01T09:00:00Z",
        **fields,
    }
    [source_id] = db.execute(
        f"INSERT INTO sources ({', '.join(columns)})"
        f" VALUES ({', '.join('?' * len(columns))}) RETURNING id",
        tuple(columns.values()),
    ).fetchone()
    return source_id


def stored_source(db, source_id):
    return db.execute(
        "SELECT kind, url, title, custom_title, text_from, status, etag,"
        " error_count, error_since, last_error, next_fetch_at"
        " FROM sources WHERE id = ?",
        (source_id,),
    ).fetchone()


def test_rename_and_clear_the_name(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db)
        path = f"/api/sources/{source_id}"
        renamed = await call(headers, "PATCH", path, {"custom_title": "  Mine "})
        cleared = await call(headers, "PATCH", path, {"custom_title": " "})
        return renamed, cleared

    (status, renamed), (_, cleared) = run(Site({}), body)
    assert status == 200, renamed
    assert (renamed["title"], renamed["custom_title"]) == ("Mine", "Mine")
    assert renamed["feed_title"] == "Blog"
    assert (cleared["title"], cleared["custom_title"]) == ("Blog", None)


def test_fields_left_out_stay_as_they_are(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db, custom_title="Mine", status="paused")
        status, changed = await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"text_from": "feed"}
        )
        return status, changed

    status, changed = run(Site({}), body)
    assert status == 200
    assert (changed["text_from"], changed["title"], changed["status"]) == (
        "feed",
        "Mine",
        "paused",
    )


def test_pause_and_resume(run, call):
    async def body(db, headers):
        # Not due: the loop leaves it alone once resumed.
        later = db_time(datetime.now(UTC) + timedelta(hours=1))
        source_id = add_stored_source(db, next_fetch_at=later)
        path = f"/api/sources/{source_id}"
        paused = await call(headers, "PATCH", path, {"paused": True})
        resumed = await call(headers, "PATCH", path, {"paused": False})
        return paused, resumed, stored_source(db, source_id)

    (_, paused), (_, resumed), stored = run(Site({}), body)
    assert (paused["status"], resumed["status"]) == ("paused", "active")
    assert stored[-1] is not None


def test_a_gone_source_cannot_be_paused(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db, status="gone")
        reply = await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"paused": True}
        )
        return reply, stored_source(db, source_id)

    (status, problem), stored = run(Site({}), body)
    assert (status, problem["code"]) == (409, "source_gone")
    assert stored[5] == "gone"


def test_a_new_url_is_checked_and_restarts_a_gone_source(run, call):
    site = Site({OTHER_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(
            db,
            status="gone",
            custom_title="Mine",
            etag='"old"',
            error_count=3,
            error_since="2026-10-29T08:00:00Z",
            last_error="Gone: the feed answered 410",
        )
        item_id = store_entry(
            db, source_id, Entry("g", "https://blog.example.com/1", "Kept"), NOW
        ).item_id
        db.execute(
            "INSERT INTO item_state (user_id, item_id, starred_at)"
            " VALUES (1, ?, '2026-11-01T10:00:00Z')",
            (item_id,),
        )
        status, changed = await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"url": OTHER_URL}
        )
        await until(lambda: item_count(db) > 1 and icon_searched(db))
        starred = db.execute("SELECT starred_at FROM item_state").fetchall()
        [key] = db.execute(
            "SELECT source_key FROM sources WHERE id = ?", (source_id,)
        ).fetchone()
        return status, changed, stored_source(db, source_id), starred, key

    status, changed, stored, starred, key = run(site, body)
    assert status == 200, changed
    assert key == RSS.source_key(OTHER_URL)
    assert (changed["url"], changed["title"], changed["status"]) == (
        OTHER_URL,
        "Mine",
        "active",
    )
    kind, url, title, custom, _, state, etag, errors, since, error, _ = stored
    assert (kind, url, title, custom, state) == (
        "rss",
        OTHER_URL,
        "Blog",
        "Mine",
        "active",
    )
    # The new feed's own fetch set them again, from its answer.
    assert (errors, since, error) == (0, None, None)
    assert etag != '"old"'
    assert starred == [("2026-11-01T10:00:00Z",)]
    # The fetch loop read the new feed at once, and so did the icon search.
    assert site.feeds_asked.count(OTHER_URL) == 3


def test_a_gone_source_given_its_own_url_again_is_checked_and_restarted(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(
            db, status="gone", error_since="2026-10-29T08:00:00Z", last_error="410"
        )
        return await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"url": FEED_URL}
        )

    status, changed = run(site, body)
    assert (status, changed["status"], changed["last_error"]) == (200, "active", None)
    assert site.feeds_asked.count(FEED_URL) >= 1


def test_a_new_url_may_be_the_sources_own(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(db)
        return await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"url": FEED_URL}
        )

    status, changed = run(site, body)
    assert (status, changed["url"]) == (200, FEED_URL)


@pytest.mark.parametrize(
    ("answers", "url", "status", "code"),
    [
        ({}, FEED_URL, 409, "source_exists"),
        ({}, "ftp://example.com/feed", 422, "unsupported_url"),
        ({OTHER_URL: httpx2.Response(500)}, OTHER_URL, 502, "source_unreachable"),
    ],
)
def test_a_new_url_is_refused_like_an_added_one(run, call, answers, url, status, code):
    async def body(db, headers):
        add_stored_source(db, url=FEED_URL)
        source_id = add_stored_source(db, url="https://third.example.com/feed")
        reply = await call(headers, "PATCH", f"/api/sources/{source_id}", {"url": url})
        return reply, stored_source(db, source_id)

    (got, problem), stored = run(Site(answers), body)
    assert (got, problem["code"]) == (status, code)
    assert stored[1] == "https://third.example.com/feed"


def test_the_masked_url_sent_back_keeps_the_credentials(run, call):
    secret = "https://user:pw@blog.example.com/feed/?token=abc"
    site = Site({})

    async def body(db, headers):
        source_id = add_stored_source(db, url=secret)
        path = f"/api/sources/{source_id}"
        masked = "https://***@blog.example.com/feed/?token=***"
        unchanged = await call(headers, "PATCH", path, {"url": masked, "paused": True})
        edited = await call(headers, "PATCH", path, {"url": masked + "&x=1"})
        return unchanged, edited, stored_source(db, source_id)

    (status, changed), (got, problem), stored = run(site, body)
    assert (status, changed["status"]) == (200, "paused")
    assert (got, problem["code"]) == (422, "masked_url")
    assert stored[1] == secret
    assert site.asked == []


@pytest.mark.parametrize(
    "elsewhere",
    [
        "UPDATE sources SET url = 'https://third.example.com/feed'",
        "UPDATE sources SET password_enc = x'00'",
    ],
)
def test_a_new_url_never_replaces_one_saved_while_it_was_checked(run, call, elsewhere):
    writers = []

    class Meanwhile(Site):
        def __call__(self, request):
            for db in writers:
                db.execute(elsewhere)
            return super().__call__(request)

    site = Meanwhile({OTHER_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(db)
        writers.append(db)
        change = {"url": OTHER_URL, "custom_title": "Mine"}
        reply = await call(headers, "PATCH", f"/api/sources/{source_id}", change)
        kept = db.execute("SELECT url, custom_title FROM sources").fetchone()
        return reply, kept

    (status, problem), (url, title) = run(site, body)
    assert (status, problem["code"]) == (409, "source_moved")
    assert (url != OTHER_URL, title) == (True, None)


def test_a_new_url_with_a_pause_applies_both_to_a_gone_source(run, call):
    site = Site({OTHER_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(db, status="gone")
        return await call(
            headers,
            "PATCH",
            f"/api/sources/{source_id}",
            {"url": OTHER_URL, "paused": True},
        )

    status, changed = run(site, body)
    assert (status, changed["url"], changed["status"]) == (200, OTHER_URL, "paused")


def test_a_refused_change_changes_nothing(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db, status="gone")
        reply = await call(
            headers,
            "PATCH",
            f"/api/sources/{source_id}",
            {"custom_title": "Mine", "paused": True},
        )
        return reply, stored_source(db, source_id)

    (status, _), stored = run(Site({}), body)
    assert status == 409
    assert stored[3] is None


def test_changing_an_unknown_source_is_not_found_without_fetching(run, call):
    site = Site({})

    async def body(db, headers):
        return await call(headers, "PATCH", "/api/sources/9", {"url": FEED_URL})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (404, "not_found")
    assert site.asked == []


@pytest.mark.parametrize(
    "change",
    [{"status": "paused"}, {"text_from": "web"}, {"custom_title": "x" * 301}],
)
def test_an_invalid_change_is_a_validation_error(run, call, change):
    async def body(db, headers):
        source_id = add_stored_source(db)
        return await call(headers, "PATCH", f"/api/sources/{source_id}", change)

    status, problem = run(Site({}), body)
    assert (status, problem["code"]) == (422, "validation_error")


# Deleting


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/sources/9/delete-preview"), ("DELETE", "/api/sources/9")],
)
def test_deleting_an_unknown_source_is_not_found(run, call, method, path):
    async def body(db, headers):
        return await call(headers, method, path)

    status, problem = run(Site({}), body)
    assert (status, problem["code"]) == (404, "not_found")


def test_delete_preview_counts_the_articles_in_no_other_source(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db)
        other = add_stored_source(db, url=OTHER_URL)
        ids = [
            store_entry(
                db, source_id, Entry(f"g{n}", f"https://blog.example.com/{n}", "A"), NOW
            ).item_id
            for n in range(4)
        ]
        # Shared, and starred: it stays, so it isn't counted.
        store_entry(db, other, Entry("o", "https://blog.example.com/0", "A"), NOW)
        hidden = Entry("h", "https://blog.example.com/h", "H")
        add_too_old_rule(db)
        store_entry(db, source_id, hidden, NOW, hide=lambda *_: 1)
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, starred_at)"
            " VALUES (1, ?, '2026-11-01T10:00:00Z')",
            [(ids[0],), (ids[1],)],
        )
        return await call(headers, "GET", f"/api/sources/{source_id}/delete-preview")

    status, preview = run(Site({}), body)
    assert status == 200
    # Three of its own and the hidden one; one of them starred.
    assert preview == {
        "articles": 4,
        "starred": 1,
        "highlights": 0,
        "searches": [],
        "feeds": 0,
    }


def test_delete_removes_the_source_and_its_own_articles(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db)
        other = add_stored_source(db, url=OTHER_URL)
        own = store_entry(
            db, source_id, Entry("a", "https://blog.example.com/a", "Own"), NOW
        ).item_id
        shared = store_entry(
            db, source_id, Entry("b", "https://blog.example.com/b", "Shared"), NOW
        ).item_id
        store_entry(db, other, Entry("b2", "https://blog.example.com/b", "Shared"), NOW)
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, starred_at)"
            " VALUES (1, ?, '2026-11-01T10:00:00Z')",
            [(own,), (shared,)],
        )
        db.executemany(
            "INSERT INTO embeddings (item_id, vec) VALUES (?, x'0000803f')",
            [(own,), (shared,)],
        )
        status, _ = await call(headers, "DELETE", f"/api/sources/{source_id}")
        tables = {
            table: db.execute(f"SELECT {column} FROM {table}").fetchall()
            for table, column in [
                ("sources", "id"),
                ("items", "id"),
                ("item_sources", "source_id"),
                ("item_state", "item_id"),
                ("items_fts", "rowid"),
                ("embeddings", "item_id"),
            ]
        }
        gone = await call(headers, "DELETE", f"/api/sources/{source_id}")
        return status, tables, gone, (other, shared)

    status, tables, (gone, _), (other, shared) = run(Site({}), body)
    assert status == 204
    assert tables == {
        "sources": [(other,)],
        "items": [(shared,)],
        # The shared article only lost this appearance.
        "item_sources": [(other,)],
        "item_state": [(shared,)],
        "items_fts": [(shared,)],
        "embeddings": [(shared,)],
    }
    assert gone == 404


def test_a_stale_delete_leaves_the_source_added_since(run, call):
    """The page still shows a source deleted elsewhere; another one came after."""

    async def body(db, headers):
        stale = add_source(db, "Amber")
        add_item(db, stale, 1)
        await call(headers, "DELETE", f"/api/sources/{stale}")
        add_item(db, add_source(db, "Lime"), 2)
        again = await call(headers, "DELETE", f"/api/sources/{stale}")
        star = await call(headers, "PUT", "/api/items/1/state", {"starred": True})
        titles = db.execute("SELECT s.title, i.title FROM sources s, items i")
        return again[0], star[0], titles.fetchall()

    assert run(Site({}), body) == (404, 404, [("Lime", "A2")])


def test_delete_removes_the_source_from_filter_scopes(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db)
        other = add_stored_source(db, url=OTHER_URL)

        def rule(sources, kinds=()):
            scope = json.dumps({"kinds": list(kinds), "sources": sources})
            [rule_id] = db.execute(
                "INSERT INTO filter_rules (kind, params_json, scope_json)"
                " VALUES ('title_pattern', '{\"terms\":[\"x\"]}', ?) RETURNING id",
                (scope,),
            ).fetchone()
            return rule_id

        both = rule([source_id, other])
        alone = rule([source_id])
        by_kind = rule([source_id], kinds=["hn"])
        await call(headers, "DELETE", f"/api/sources/{source_id}")
        scopes = db.execute("SELECT id, scope_json FROM filter_rules").fetchall()
        return scopes, (both, alone, by_kind, other)

    scopes, (both, alone, by_kind, other) = run(Site({}), body)
    # The rule limited to it alone would apply to every source: it goes.
    assert {rule_id: json.loads(scope) for rule_id, scope in scopes} == {
        both: {"kinds": [], "sources": [other]},
        by_kind: {"kinds": ["hn"], "sources": []},
    }
    assert alone not in dict(scopes)


def test_changing_and_deleting_need_feedoras_own_origin(run, call):
    async def body(db, headers):
        source_id = add_stored_source(db)
        foreign = {**headers, "origin": "https://evil.example.com"}
        path = f"/api/sources/{source_id}"
        return [
            (await call(foreign, "PATCH", path, {"paused": True}))[0],
            (await call(foreign, "DELETE", path))[0],
        ], stored_source(db, source_id)

    statuses, stored = run(Site({}), body)
    assert statuses == [403, 403]
    assert stored[5] == "active"


def test_a_new_url_drops_the_old_icon(run, call):
    site = Site({OTHER_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        source_id = add_stored_source(
            db, icon=b"GIF89a", icon_type="image/gif", icon_fetched_at=db_time(NOW)
        )
        await call(headers, "PATCH", f"/api/sources/{source_id}", {"url": OTHER_URL})
        # Searched again at once, for the new feed's site.
        await until(lambda: icon_searched(db))
        return db.execute("SELECT icon, icon_type FROM sources").fetchone()

    assert run(site, body) == (None, None)
    # The site the new feed names.
    assert "https://blog.example.com/favicon.ico" in site.asked


# Sites that refuse feed readers


class BrowsersOnly(Site):
    """A site that answers browsers only, and 403 to every other client."""

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.headers["user-agent"].startswith("Mozilla/"):
            return super().__call__(request)
        self.asked.append(str(request.url))
        return httpx2.Response(403)


def test_a_feed_that_refuses_feedora_is_added_and_read_as_a_browser(run, call):
    site = BrowsersOnly({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        status, added = await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        assert status == 201, added
        return added, db.execute("SELECT url, as_browser FROM sources").fetchall()

    added, stored = run(site, body)
    # Nothing in the source tells the reader: it is a source like any other.
    assert added["title"] == "Le Journal d'exemple"
    assert "as_browser" not in added
    assert stored == [(FEED_URL, 1)]


def test_a_feed_that_answers_feedora_is_added_as_before(run, call):
    site = Site({FEED_URL: httpx2.Response(200, headers=XML, content=RSS_FEED)})

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        return db.execute("SELECT as_browser FROM sources").fetchall()

    assert run(site, body) == [(0,)]


@pytest.mark.parametrize("path", ["/api/sources/preview", "/api/sources"])
def test_a_site_that_allows_no_feed_reader_says_so(run, call, path):
    site = Site({FEED_URL: httpx2.Response(403)})

    async def body(db, headers):
        return await call(headers, "POST", path, {"url": FEED_URL})

    status, problem = run(site, body)
    assert (status, problem["code"]) == (502, "source_refused")
    assert problem["detail"] == f"{FEED_URL} doesn't allow feed readers"


def test_a_new_url_sets_whether_the_source_is_read_as_a_browser(run, call):
    other = "https://picky.example.com/feed"

    def site(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        browser = request.headers["user-agent"].startswith("Mozilla/")
        if url == other and not browser:
            return httpx2.Response(403)
        if url in (FEED_URL, other):
            return httpx2.Response(200, headers=XML, content=RSS_FEED)
        return httpx2.Response(404)

    async def body(db, headers):
        _, added = await call(headers, "POST", "/api/sources", {"url": FEED_URL})
        flags = [db.execute("SELECT as_browser FROM sources").fetchone()[0]]
        for url in (other, FEED_URL):
            path = f"/api/sources/{added['id']}"
            status, changed = await call(headers, "PATCH", path, {"url": url})
            assert status == 200, changed
            flags.append(db.execute("SELECT as_browser FROM sources").fetchone()[0])
        return flags

    assert run(site, body) == [0, 1, 0]


@pytest.mark.parametrize(
    ("kind", "url", "choice"),
    [
        ("rss", "https://example.com/feed", True),
        ("hn", "https://news.ycombinator.com/", True),
        ("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=1", False),
        ("x", "https://x.com/i/user/1", False),
        ("facebook", "https://www.facebook.com/1", False),
        ("web", "https://example.com/news", False),
        ("pages", "feedora:pages", False),
    ],
)
def test_a_source_offers_the_text_choice_by_its_kind(run, call, kind, url, choice):
    async def body(db, headers):
        db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES (?, ?, 'S', '2026-11-01T09:00Z')",
            (kind, url),
        )
        return await call(headers, "GET", "/api/sources")

    status, sources = run(Site({}), body)
    assert status == 200, sources
    assert [s["text_choice"] for s in sources] == [choice]
