from datetime import timedelta

import httpx2
import pytest
from starlette.datastructures import State
from test_ai_models import send
from test_fetching import INTERVAL, NOW, Clock, Jitter, Site, World, items, source

from feedora.core.db import db_time, start_database, transaction
from feedora.filters.rules import Scope
from feedora.sources import web
from feedora.sources.fetching import FetchLoop
from feedora.sources.registry import BY_NAME, KINDS, kind_for
from feedora.sources.rules import Rules
from feedora.sources.web import Origin, store_web_source

HTML = {"Content-Type": "text/html; charset=utf-8"}
PAGE_URL = "https://news.example.com/latest"
RULES = Rules(item="//article", link=".//h2/a", date=".//time", next="//a[@rel='next']")
ORIGIN = Origin(pattern="Each article", model="m", prompt_hash="h", baseline_items=3)


@pytest.fixture
def world(tmp_path):
    db = start_database(tmp_path)
    state = State()
    state.db = db
    clock, jitter = Clock(), Jitter()
    loop = FetchLoop(state, lambda: INTERVAL, now=clock, rng=jitter)
    yield World(db.writer, state, clock, jitter, loop)
    db.close()


def page(*numbers: int, more: str | None = None, dated: bool = False) -> bytes:
    articles = "".join(
        f"<article><h2><a href='/a/{n}'>Article {n}</a></h2>"
        + (f"<time datetime='2026-11-{n:02}T08:00:00Z'>x</time>" if dated else "")
        + "</article>"
        for n in numbers
    )
    link = f"<a rel='next' href='{more}'>Older</a>" if more else ""
    return f"<html><body><main>{articles}</main>{link}</body></html>".encode()


def html(body: bytes, status: int = 200, **headers: str) -> httpx2.Response:
    return httpx2.Response(status, headers={**HTML, **headers}, content=body)


def add_web(db, url=PAGE_URL, found=RULES, **fields) -> int:
    with transaction(db):
        source_id = store_web_source(db, url, "News", found, ORIGIN)
        if fields:
            columns = ", ".join(f"{name} = ?" for name in fields)
            db.execute(
                f"UPDATE sources SET {columns} WHERE id = ?",
                (*fields.values(), source_id),
            )
    return source_id


def article(number: int) -> str:
    return f"https://news.example.com/a/{number}"


def test_a_web_source_is_stored_with_its_rules_due_at_once(world):
    source_id = add_web(world.db)

    assert world.db.execute(
        "SELECT kind, url, title, status, next_fetch_at IS NOT NULL FROM sources"
    ).fetchall() == [("web", PAGE_URL, "News", "active", 1)]
    assert world.db.execute(
        "SELECT source_id, rules_json, pattern, model, prompt_hash, baseline_items,"
        " empty_fetches, broken_since FROM source_rules"
    ).fetchall() == [(source_id, RULES.to_json(), "Each article", "m", "h", 3, 0, None)]
    assert web.stored_rules(world.db, source_id) == RULES

    world.db.execute("PRAGMA foreign_keys = ON")
    world.db.execute("DELETE FROM sources WHERE id = ?", (source_id,))
    assert world.db.execute("SELECT count(*) FROM source_rules").fetchone() == (0,)


def test_the_fetch_loop_reads_the_page_with_the_rules(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    site = Site({PAGE_URL: [html(page(3, 2, 1, 2, dated=True), ETag='"v1"')]})

    world.run(site)

    # Each address once, oldest first.
    assert items(world.db) == [article(1), article(2), article(3)]
    assert world.db.execute(
        "SELECT title, published_at FROM items ORDER BY id LIMIT 1"
    ).fetchall() == [("Article 1", "2026-11-01T08:00:00Z")]
    stored = source(world.db, source_id)
    assert (stored["etag"], stored["error_count"]) == ('"v1"', 0)
    assert len(site.requests) == 1


def test_an_unchanged_page_costs_a_304(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW), etag='"v1"')
    site = Site({PAGE_URL: [httpx2.Response(304)]})

    world.run(site)

    assert site.requests[0].headers["If-None-Match"] == '"v1"'
    assert items(world.db) == []
    stored = source(world.db, source_id)
    assert (stored["etag"], stored["error_count"]) == ('"v1"', 0)


def test_a_page_that_moved_keeps_its_address(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    moved = "https://news.example.com/login"
    site = Site(
        {
            PAGE_URL: [httpx2.Response(301, headers={"Location": moved})],
            moved: [html(page())],
        }
    )

    world.run(site)

    # The rules were written for the page: a move, here to one without any
    # article, is not adopted.
    assert source(world.db, source_id)["url"] == PAGE_URL


def test_the_first_fetch_reads_one_page(world):
    add_web(world.db, next_fetch_at=db_time(NOW))
    site = Site(
        {
            PAGE_URL: [html(page(6, 5, more="/latest/2"))],
            PAGE_URL + "/2": [html(page(4, 3))],
        }
    )

    world.run(site)

    assert items(world.db) == [article(5), article(6)]
    assert len(site.requests) == 1


def test_a_page_of_only_new_articles_is_followed_to_a_known_one(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    world.clock.now = NOW + timedelta(hours=1)
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
        (db_time(world.clock.now), source_id),
    )
    site = Site(
        {
            PAGE_URL: [html(page(8, 7, more="/latest/2"))],
            PAGE_URL + "/2": [html(page(6, 5, more="/latest/3"))],
            PAGE_URL + "/3": [html(page(4, 3, more="/latest/4"))],
            PAGE_URL + "/4": [html(page(2, 1))],
        }
    )

    world.run(site)

    # Three pages at most, though the fourth holds the known articles.
    assert [str(request.url) for request in site.requests] == [
        PAGE_URL,
        PAGE_URL + "/2",
        PAGE_URL + "/3",
    ]
    assert sorted(items(world.db)) == [article(n) for n in range(1, 9)]


def test_a_page_with_a_known_article_is_not_followed(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?", (db_time(NOW), source_id)
    )
    site = Site({PAGE_URL: [html(page(3, 2, more="/latest/2"))]})

    world.run(site)

    assert len(site.requests) == 1
    assert items(world.db) == [article(1), article(2), article(3)]


@pytest.mark.parametrize(
    "more", ["https://elsewhere.example.org/latest/2", "/latest", "/latest/broken"]
)
def test_a_next_page_elsewhere_in_a_circle_or_broken_ends_the_catch_up(world, more):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?", (db_time(NOW), source_id)
    )
    site = Site(
        {
            PAGE_URL: [html(page(8, 7, more=more))],
            PAGE_URL + "/broken": [httpx2.Response(500)],
        }
    )

    world.run(site)

    assert article(8) in items(world.db)
    assert source(world.db, source_id)["error_count"] == 0
    assert [str(request.url) for request in site.requests] == [
        PAGE_URL,
        *([PAGE_URL + "/broken"] if more == "/latest/broken" else []),
    ]


def test_a_next_page_that_leads_off_the_site_is_not_read(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW), etag='"v1"')
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?", (db_time(NOW), source_id)
    )
    elsewhere = "https://elsewhere.example.org/latest"
    site = Site(
        {
            PAGE_URL: [html(page(8, 7, more="/latest/2"))],
            PAGE_URL + "/2": [httpx2.Response(302, headers={"Location": elsewhere})],
            elsewhere: [html(page(6, 5))],
        }
    )

    world.run(site)

    assert sorted(items(world.db)) == [article(n) for n in (1, 2, 7, 8)]
    # The next page is asked for whole: the validators are the first page's.
    assert "If-None-Match" not in site.requests[1].headers


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx2.Response(500), "The feed answered 500"),
        (
            httpx2.Response(
                200, headers={"Content-Type": "application/pdf"}, content=b"%PDF"
            ),
            "is a PDF",
        ),
    ],
)
def test_a_page_that_cant_be_read_fails_the_fetch(world, answer, error):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))

    world.run(Site({PAGE_URL: [answer]}))

    stored = source(world.db, source_id)
    assert stored["error_count"] == 1
    assert error in stored["last_error"]


def test_a_source_without_usable_rules_fails_the_fetch(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.db.execute(
        "UPDATE source_rules SET rules_json = ?",
        ('{"version": 1, "item": "//a", "link": "document(1)"}',),
    )
    site = Site({PAGE_URL: [html(page(1))]})

    world.run(site)

    assert site.requests == []
    assert "rules can't be used" in source(world.db, source_id)["last_error"]


def test_no_pasted_address_gives_a_web_source():
    assert BY_NAME["web"] is web.WEB
    assert web.WEB not in KINDS
    assert not web.WEB.accepts(PAGE_URL)
    assert kind_for(PAGE_URL).name == "rss"


def test_two_lists_of_one_page_are_two_sources(world):
    first = add_web(world.db)
    other = Rules(item="//aside//li", link="./a")

    assert web.same_list(world.db, "http://www.news.example.com/latest/", RULES) == (
        first
    )
    assert web.same_list(world.db, PAGE_URL, other) is None
    assert web.same_list(world.db, PAGE_URL + "/2", RULES) is None


def test_a_web_source_is_listed_and_keeps_its_address(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_web(db, next_fetch_at=None)
        path = f"/api/sources/{source_id}"
        listed = await send(app, asgi_get, headers, "GET", "/api/sources")
        moved = await send(
            app, asgi_get, headers, "PATCH", path, {"url": "https://b.example.com/feed"}
        )
        renamed = await send(
            app, asgi_get, headers, "PATCH", path, {"custom_title": "Mine"}
        )
        return listed, moved, renamed, db.execute("SELECT kind FROM sources").fetchall()

    (_, listed), (status, moved), (renamed, _), kinds = run(body)
    assert [(s["kind"], s["title"]) for s in listed] == [("web", "News")]
    assert (status, moved["code"]) == (409, "web_source")
    assert renamed == 200
    assert kinds == [("web",)]


def test_a_filter_rule_can_be_limited_to_web_pages():
    scope = Scope(kinds=["web"], sources=[])

    assert scope.covers(1, "web")
    assert not scope.covers(1, "rss")
