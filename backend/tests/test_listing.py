import asyncio
import json
import statistics
import time
from datetime import UTC, datetime, timedelta

import pytest

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time, transaction
from feedora.items.storage import Entry, store_entry

NOW = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, with the writer connection and the
    headers of a signed-in browser."""

    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


def add_source(db, title="A source", custom_title=None) -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, custom_title, created_at)"
        " VALUES ('rss', 'https://example.com/feed', ?, ?, '2026-11-01T09:00:00Z')"
        " RETURNING id",
        (title, custom_title),
    ).fetchone()
    return source_id


def add_item(db, source_id, n, seen=NOW, url=None) -> int:
    entry = Entry(guid=f"g{n}", url=url or f"https://example.com/{n}", title=f"A{n}")
    return store_entry(db, source_id, entry, seen).item_id


def set_state(db, item_id, read_at=None, starred_at=None, user_id=1):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, starred_at)"
        " VALUES (?, ?, ?, ?)",
        (
            user_id,
            item_id,
            read_at and db_time(read_at),
            starred_at and db_time(starred_at),
        ),
    )


async def get(app, asgi_get, headers, query):
    reply = await asgi_get(app, f"/api/items?{query}", headers)
    return reply.status, json.loads(reply.body)


async def ids(app, asgi_get, headers, query):
    status, body = await get(app, asgi_get, headers, query)
    assert status == 200, body
    return [row["id"] for row in body["items"]], body["next_cursor"]


async def all_pages(app, asgi_get, headers, query):
    pages, cursor = [], None
    while True:
        page, cursor = await ids(
            app, asgi_get, headers, query + (f"&cursor={cursor}" if cursor else "")
        )
        pages.append(page)
        if cursor is None:
            return pages


def test_the_stream_lists_every_article_newest_first_with_its_row(run, app, asgi_get):
    async def body(db, headers):
        hn = add_source(db, title="Hacker News")
        blog = add_source(db, title="blog.example.com", custom_title="The blog")
        old = add_item(db, blog, 1, NOW - timedelta(hours=1))
        shared = add_item(db, blog, 2, url="https://example.com/shared")
        add_item(
            db, hn, 3, NOW + timedelta(minutes=5), url="https://example.com/shared"
        )
        pdf = add_item(db, hn, 4)
        db.execute("UPDATE items SET content_from = 'pdf' WHERE id = ?", (pdf,))
        db.execute("UPDATE items SET content_from = 'none' WHERE id = ?", (old,))
        set_state(db, shared, read_at=NOW, starred_at=NOW)
        return await get(app, asgi_get, headers, "view=stream")

    status, page = run(body)
    assert status == 200
    assert page == {
        "items": [
            {
                "id": 3,
                "title": "A4",
                "url": "https://example.com/4",
                "sources": [{"id": 1, "title": "Hacker News"}],
                "first_seen_at": "2026-11-01T10:00:00Z",
                "read": False,
                "starred": False,
                "label": "pdf",
            },
            {
                "id": 2,
                "title": "A2",
                "url": "https://example.com/shared",
                "sources": [
                    {"id": 2, "title": "The blog"},
                    {"id": 1, "title": "Hacker News"},
                ],
                "first_seen_at": "2026-11-01T10:00:00Z",
                "read": True,
                "starred": True,
                "label": None,
            },
            {
                "id": 1,
                "title": "A1",
                "url": "https://example.com/1",
                "sources": [{"id": 2, "title": "The blog"}],
                "first_seen_at": "2026-11-01T09:00:00Z",
                "read": False,
                "starred": False,
                "label": "title_only",
            },
        ],
        "next_cursor": None,
    }


def test_pages_hold_50_rows_and_stay_stable_while_articles_arrive(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        # Many share a second, so the id breaks ties.
        for n in range(120):
            add_item(db, source, n, NOW + timedelta(seconds=n // 7))
        first, cursor = await ids(app, asgi_get, headers, "view=stream")
        for n in range(120, 130):
            add_item(db, source, n, NOW + timedelta(seconds=n // 7))
        second, cursor = await ids(
            app, asgi_get, headers, f"view=stream&cursor={cursor}"
        )
        third, cursor = await ids(
            app, asgi_get, headers, f"view=stream&cursor={cursor}"
        )
        return first, second, third, cursor

    first, second, third, cursor = run(body)
    assert [len(first), len(second), len(third)] == [50, 50, 20]
    assert first + second + third == list(range(120, 0, -1))
    assert cursor is None


def test_a_full_last_page_ends_the_list(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        for n in range(50):
            add_item(db, source, n)
        return await ids(app, asgi_get, headers, "view=stream")

    page, cursor = run(body)
    assert len(page) == 50
    assert cursor is None


def test_unread_keeps_only_unread_articles(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, NOW + timedelta(seconds=n)) for n in range(60)]
        for item_id in items[::2]:
            set_state(db, item_id, read_at=NOW)
        # Starred but unread is still unread.
        set_state(db, items[1], starred_at=NOW)
        return items, await all_pages(app, asgi_get, headers, "view=stream&unread=true")

    items, pages = run(body)
    assert pages == [items[1::2][::-1]]


def test_the_source_view_lists_the_articles_that_source_carries(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        mine = [add_item(db, one, n, NOW + timedelta(seconds=n)) for n in range(55)]
        add_item(db, other, 100, url="https://example.com/elsewhere")
        # Shared with the other source, listed in both.
        add_item(db, other, 101, url="https://example.com/3")
        return mine, await all_pages(app, asgi_get, headers, f"view=source&id={one}")

    mine, pages = run(body)
    assert pages == [mine[::-1][:50], mine[::-1][50:]]


def test_the_source_view_of_an_unknown_source_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        return await get(app, asgi_get, headers, "view=source&id=9")

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


@pytest.mark.parametrize(
    "query",
    [
        "view=source",
        "view=stream&id=1",
        "view=other",
        "view=source&id=0",
        "view=source&id=99999999999999999999",
    ],
)
def test_a_wrong_view_is_refused(run, app, asgi_get, query):
    async def body(db, headers):
        add_source(db)
        return await get(app, asgi_get, headers, query)

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_starred_lists_starred_articles_by_star_time(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, NOW + timedelta(seconds=n)) for n in range(70)]
        # Starred in the reverse order of arrival, with ties on the star time.
        starred = items[:60]
        for n, item_id in enumerate(starred):
            set_state(db, item_id, starred_at=NOW - timedelta(seconds=n // 3))
        set_state(db, items[65], read_at=NOW)
        first, cursor = await ids(app, asgi_get, headers, "view=starred")
        # A star given while scrolling goes to the top, for the next refresh.
        db.execute(
            "UPDATE item_state SET starred_at = ? WHERE item_id = ?",
            (db_time(NOW + timedelta(hours=1)), items[0]),
        )
        rest, cursor = await ids(
            app, asgi_get, headers, f"view=starred&cursor={cursor}"
        )
        return starred, first, rest, cursor

    starred, first, rest, cursor = run(body)
    expected = sorted(starred, key=lambda i: ((i - 1) // 3, -i))
    assert first == expected[:50]
    assert rest == expected[50:]
    assert cursor is None


@pytest.mark.parametrize(
    "cursor",
    [
        "nope!",  # not base64
        "WzEsMl0",  # [1,2]
        "eyJhIjoxfQ",  # {"a":1}
        "WyJ4Iix0cnVlXQ",  # ["x",true]
        "WyJ4IiwwXQ",  # ["x",0]
        "WyJ4IiwxMDAwMDAwMDAwMDAwMDAwMDAwMDBd",  # ["x",10**20]
    ],
)
def test_a_cursor_the_list_did_not_give_is_refused(run, app, asgi_get, cursor):
    async def body(db, headers):
        return await get(app, asgi_get, headers, f"view=stream&cursor={cursor}")

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_the_list_needs_a_session(run, app, asgi_get):
    async def body(db, headers):
        return await get(app, asgi_get, {}, "view=stream")

    status, problem = run(body)
    assert (status, problem["code"]) == (401, "not_signed_in")


def test_another_users_state_is_not_shown(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        item_id = add_item(db, source, 1)
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        set_state(db, item_id, read_at=NOW, starred_at=NOW, user_id=other)
        stream = await get(app, asgi_get, headers, "view=stream&unread=true")
        starred = await ids(app, asgi_get, headers, "view=starred")
        return stream, starred

    (_, stream), starred = run(body)
    [row] = stream["items"]
    assert (row["read"], row["starred"]) == (False, False)
    assert starred == ([], None)


def test_each_view_answers_within_100_ms_on_50k_articles(run, app, asgi_get):
    """The acceptance bound, on the slowest shapes: a source holding nearly every
    article, a sparse one, and Unread with nothing unread past the first page."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        with transaction(db):
            db.executemany(
                "INSERT INTO items (id, url, url_key, title, first_seen_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    (
                        n,
                        f"https://e.com/{n}",
                        f"e.com/{n}",
                        f"Title {n}",
                        db_time(NOW + timedelta(seconds=n * 60)),
                    )
                    for n in range(1, 50_001)
                ),
            )
            db.execute(
                "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
                " SELECT id, CASE WHEN id % 500 = 0 THEN :sparse ELSE :big END, id,"
                " first_seen_at FROM items",
                {"big": big, "sparse": sparse},
            )
            # The usual reader: everything read but the newest, a few starred.
            db.execute(
                "INSERT INTO item_state (user_id, item_id, read_at, starred_at)"
                " SELECT 1, id, first_seen_at,"
                " CASE WHEN id % 100 = 0 THEN first_seen_at END"
                " FROM items WHERE id <= 49_900"
            )
        db.execute("PRAGMA optimize")
        timings = {}
        for view in (
            "view=stream",
            f"view=source&id={big}",
            f"view=source&id={sparse}",
            "view=starred",
        ):
            for query in (view, view + "&unread=true"):
                samples = []
                cursor = None
                for _ in range(40):
                    started = time.perf_counter()
                    _, cursor = await ids(
                        app,
                        asgi_get,
                        headers,
                        query + (f"&cursor={cursor}" if cursor else ""),
                    )
                    samples.append(time.perf_counter() - started)
                timings[query] = statistics.quantiles(samples, n=20)[-1]
        return timings

    timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    assert all(p95 <= 0.1 for p95 in timings.values()), timings
