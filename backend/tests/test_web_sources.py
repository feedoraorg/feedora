# SPDX-License-Identifier: AGPL-3.0-only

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
from feedora.sources.site_fixes import SiteFixes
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
    state.site_fixes = SiteFixes(state)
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


def test_a_password_protected_list_is_followed_with_its_password(world):
    url = "https://reader:pw@news.example.com/latest"
    source_id = add_web(world.db, url, next_fetch_at=db_time(NOW))
    world.run(Site({url: [html(page(2, 1))]}))
    world.clock.now = NOW + timedelta(hours=1)
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
        (db_time(world.clock.now), source_id),
    )
    site = Site(
        {
            url: [html(page(6, 5, more="/latest/2"))],
            url + "/2": [html(page(4, 3, more="https://news.example.com/latest"))],
        }
    )

    world.run(site)

    # Page 2 gets the password; its link back to page 1 is no new page.
    assert [str(request.url) for request in site.requests] == [url, url + "/2"]
    assert all("authorization" in request.headers for request in site.requests)
    assert sorted(items(world.db)) == [article(n) for n in range(1, 7)]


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


def counters(db):
    return db.execute(
        "SELECT empty_fetches, empty_since, broken_since, low_fetches FROM source_rules"
    ).fetchone()


def fetch_again(world, source_id, answer, after=timedelta(hours=1)):
    world.clock.now += after
    world.db.execute(
        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
        (db_time(world.clock.now), source_id),
    )
    world.run(Site({PAGE_URL: [answer]}))


def test_a_page_without_articles_for_a_day_has_changed(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    assert counters(world.db) == (0, None, None, 0)

    # Three fetches in a row, though within the day: the list may be empty.
    for _ in range(3):
        fetch_again(world, source_id, html(page()))
    first = db_time(NOW + timedelta(hours=1))
    assert counters(world.db) == (3, first, None, 3)
    # The page answered: the fetch itself did not fail.
    assert source(world.db, source_id)["error_count"] == 0

    # Not modified is no fetch of the page: it tells nothing.
    fetch_again(world, source_id, httpx2.Response(304), timedelta(hours=24))
    assert counters(world.db) == (3, first, None, 3)

    fetch_again(world, source_id, html(page()))
    assert counters(world.db) == (4, first, first, 4)

    fetch_again(world, source_id, html(page(3, 2, 1)))
    assert counters(world.db) == (0, None, None, 0)


def test_the_third_empty_fetch_a_day_after_the_first_is_enough(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page())]}))

    fetch_again(world, source_id, html(page()), timedelta(hours=12))
    fetch_again(world, source_id, html(page()), timedelta(hours=12))

    assert counters(world.db) == (3, db_time(NOW), db_time(NOW), 3)


def test_a_page_the_rules_cant_read_tells_nothing_of_its_articles(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page())]}))
    pdf = httpx2.Response(
        200, headers={"Content-Type": "application/pdf"}, content=b"%PDF"
    )

    fetch_again(world, source_id, pdf)

    assert counters(world.db) == (1, db_time(NOW), None, 1)
    assert source(world.db, source_id)["error_count"] == 1


def test_two_empty_fetches_a_day_apart_are_not_enough(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page())]}))

    fetch_again(world, source_id, html(page()), timedelta(hours=25))

    assert counters(world.db) == (2, db_time(NOW), None, 2)


def test_a_failed_fetch_tells_nothing_of_the_page(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page())]}))

    fetch_again(world, source_id, httpx2.Response(500))

    assert counters(world.db) == (1, db_time(NOW), None, 1)


def test_far_fewer_articles_than_at_first_are_counted(world):
    # ORIGIN: the rules found 3 articles when approved.
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.db.execute("UPDATE source_rules SET baseline_items = 7")
    world.run(Site({PAGE_URL: [html(page(2, 1))]}))
    assert counters(world.db) == (0, None, None, 1)

    fetch_again(world, source_id, html(page(2, 1)))
    fetch_again(world, source_id, html(page(3, 2, 1)))

    # A third of them is enough.
    assert counters(world.db) == (0, None, None, 0)


def test_a_source_tells_its_rules_and_whether_the_page_changed(run, app, asgi_get):
    async def body(db, headers):
        add_web(db, next_fetch_at=None)
        with transaction(db):
            db.execute(
                "INSERT INTO sources (kind, url, title, created_at)"
                " VALUES ('rss', 'https://a.example.com/feed', 'A', ?)",
                (db_time(NOW),),
            )
        before = await send(app, asgi_get, headers, "GET", "/api/sources")
        db.execute(
            "UPDATE source_rules SET broken_since = ?, low_fetches = 2",
            (db_time(NOW),),
        )
        two = await send(app, asgi_get, headers, "GET", "/api/sources")
        db.execute("UPDATE source_rules SET low_fetches = 3")
        after = await send(app, asgi_get, headers, "GET", "/api/sources")
        return before[1], two[1], after[1]

    before, two, after = run(body)
    assert [s["rules"]["finds_fewer"] for s in two if s["kind"] == "web"] == [False]
    by_kind = {s["kind"]: s["rules"] for s in before}
    assert by_kind["rss"] is None
    written_at = by_kind["web"].pop("written_at")
    assert written_at.endswith("Z")
    assert by_kind["web"] == {
        "model": "m",
        "changed_since": None,
        "finds_fewer": False,
        "via_browser": False,
        "signed_out_since": None,
    }
    [changed] = [s["rules"] for s in after if s["kind"] == "web"]
    assert (changed["changed_since"], changed["finds_fewer"]) == (db_time(NOW), True)


def test_a_fetch_under_way_when_the_rules_are_replaced_counts_for_nothing(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    other = Rules(item="//aside//li", link="./a")

    def site(request):
        # The page is analyzed again while it is fetched with the old rules.
        with transaction(world.db):
            web.replace_rules(world.db, source_id, PAGE_URL, other, ORIGIN)
        return html(page(), ETag='"old"')

    world.run(site)

    stored = source(world.db, source_id)
    assert (stored["etag"], stored["last_fetch_at"]) == (None, None)
    assert stored["next_fetch_at"] is not None
    assert counters(world.db) == (0, None, None, 0)
    assert web.stored_rules(world.db, source_id) == other


def test_new_rules_start_the_source_over_and_keep_what_it_has(world):
    source_id = add_web(world.db, next_fetch_at=db_time(NOW))
    world.run(Site({PAGE_URL: [html(page(2, 1), ETag='"v1"')]}))
    world.db.execute(
        "UPDATE sources SET status = 'paused', custom_title = 'Mine', icon = x'00',"
        " icon_type = 'image/png', icon_fetched_at = ?, as_browser = 0",
        (db_time(NOW),),
    )
    moved = "https://other.example.org/news"

    with transaction(world.db):
        web.replace_rules(world.db, source_id, moved, RULES, ORIGIN, as_browser=True)

    assert world.db.execute(
        "SELECT url, status, custom_title, etag, icon, icon_fetched_at, as_browser"
        " FROM sources"
    ).fetchall() == [(moved, "paused", "Mine", None, None, None, 1)]
    assert len(items(world.db)) == 2


def test_no_pasted_address_gives_a_web_source():
    assert BY_NAME["web"] is web.WEB
    assert web.WEB not in KINDS
    assert not web.WEB.accepts(PAGE_URL)
    assert kind_for(PAGE_URL).name == "rss"


def test_the_sources_of_a_page_come_with_their_rules(world):
    other = Rules(item="//aside//li", link="./a")
    first = add_web(world.db)
    second = add_web(world.db, "http://www.news.example.com/latest/", other)
    add_web(world.db, PAGE_URL + "/2")

    assert web.page_rules(world.db, PAGE_URL) == [(first, RULES), (second, other)]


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
