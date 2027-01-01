# SPDX-License-Identifier: AGPL-3.0-only

"""Categories: set in a source's change, renamed and deleted, their list view,
Mark all as read and the status counts."""

import asyncio
import json

import pytest
from articles import (
    LARGE,
    NOW,
    add_item,
    add_source,
    fill_large,
    hide,
    request_p95,
    set_state,
)
from test_story_lists import a_story, hours, rows

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time
from feedora.items.listing import encode_key


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def call(app, asgi_get):
    async def call(headers, method, path, body=None):
        reply = await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return call


async def put_in(call, headers, source_id, name):
    status, source = await call(
        headers, "PATCH", f"/api/sources/{source_id}", {"category": name}
    )
    assert status == 200, source
    return source["category_id"]


def categories(db):
    return db.execute("SELECT name FROM categories ORDER BY id").fetchall()


def test_a_name_finds_or_makes_the_category(run, call):
    async def body(db, headers):
        one, two, three = (add_source(db, f"S{n}") for n in range(3))
        news = await put_in(call, headers, one, "  Nouvelles  ")
        # Case and accents aside, the same category.
        same = await put_in(call, headers, two, "NOUVELLES")
        blogs = await put_in(call, headers, three, "Blogs")
        _, listed = await call(headers, "GET", "/api/categories")
        return news, same, blogs, listed

    news, same, blogs, listed = run(body)
    assert news == same != blogs
    assert listed == [{"id": blogs, "name": "Blogs"}, {"id": news, "name": "Nouvelles"}]


def test_words_a_mark_tells_apart_are_two_categories(run, call):
    async def body(db, headers):
        one = await put_in(call, headers, add_source(db, "https://a.com/1"), "カキ")
        two = await put_in(call, headers, add_source(db, "https://a.com/2"), "カギ")
        assert one != two

    run(body)


def test_a_category_no_source_has_is_deleted(run, call):
    async def body(db, headers):
        one, two = add_source(db, "S1"), add_source(db, "S2")
        await put_in(call, headers, one, "News")
        await put_in(call, headers, two, "News")
        # Left by one source, kept; by the last, deleted.
        cleared = await put_in(call, headers, one, "")
        kept = categories(db)
        status, _ = await call(headers, "DELETE", f"/api/sources/{two}")
        assert status == 204
        return cleared, kept, categories(db)

    cleared, kept, left = run(body)
    assert cleared is None
    assert kept == [("News",)]
    assert left == []


def test_rename_and_delete_a_category(run, call):
    async def body(db, headers):
        one, two = add_source(db, "S1"), add_source(db, "S2")
        news = await put_in(call, headers, one, "News")
        blogs = await put_in(call, headers, two, "Blogs")
        item = add_item(db, one, 1)
        path = f"/api/categories/{news}"
        renamed = await call(headers, "PATCH", path, {"name": " Press "})
        taken = await call(headers, "PATCH", path, {"name": "blogs"})
        empty = await call(headers, "PATCH", path, {"name": "  "})
        unknown = await call(headers, "PATCH", "/api/categories/99", {"name": "X"})
        deleted, _ = await call(headers, "DELETE", path)
        sources = db.execute("SELECT id, category_id FROM sources ORDER BY id")
        items = db.execute("SELECT id FROM items").fetchall()
        return (
            (one, two, blogs, item),
            renamed,
            taken,
            empty,
            unknown,
            deleted,
            (
                sources.fetchall(),
                items,
            ),
        )

    ids, renamed, taken, empty, unknown, deleted, (sources, items) = run(body)
    one, two, blogs, item = ids
    assert renamed[0] == 200 and renamed[1]["name"] == "Press"
    assert taken[0] == 409 and taken[1]["code"] == "category_exists"
    assert empty[0] == 422
    assert unknown[0] == 404
    assert deleted == 204
    # Its source is left without one; its articles stay.
    assert sources == [(one, None), (two, blogs)]
    assert items == [(item,)]


def test_a_category_lists_its_sources_stories(run, call, app, asgi_get):
    async def body(db, headers):
        (one, two, _), (first, _, _, single, waiting) = a_story(db)
        outside = add_source(db, "Outside")
        news = await put_in(call, headers, one, "News")
        await put_in(call, headers, two, "News")
        add_item(db, outside, 9, seen=hours(6))
        hidden = add_item(db, one, 10, seen=hours(7))
        hide(db, hidden)
        listed = await rows(app, asgi_get, headers, f"view=category&id={news}")
        set_state(db, waiting, read_at=NOW)
        unread = await rows(
            app, asgi_get, headers, f"view=category&id={news}&unread=true"
        )
        return (first, single, waiting), listed, unread

    (first, single, waiting), listed, unread = run(body)
    # The story once, by its first member; nothing of other sources or hidden.
    assert [row_id for row_id, _ in listed] == [waiting, single, first]
    assert [row_id for row_id, _ in unread] == [single, first]


@pytest.mark.parametrize(
    ("query", "status"),
    [("view=category", 422), ("view=category&id=99", 404)],
)
def test_a_category_view_needs_a_category(run, app, asgi_get, query, status):
    async def body(db, headers):
        reply = await asgi_get(app, f"/api/items?{query}", headers)
        return reply.status

    assert run(body) == status


def test_mark_all_as_read_in_a_category(run, call, app, asgi_get):
    async def body(db, headers):
        inside, outside = add_source(db, "In"), add_source(db, "Out")
        news = await put_in(call, headers, inside, "News")
        mine = [add_item(db, inside, n, seen=hours(n)) for n in range(2)]
        add_item(db, outside, 5, seen=hours(1))
        status, marked = await call(
            headers,
            "POST",
            "/api/items/mark-read",
            {
                "view": "category",
                "id": news,
                "up_to": encode_key(db_time(hours(9)), 99),
            },
        )
        assert status == 200, marked
        return mine, marked

    mine, marked = run(body)
    assert sorted(marked["ids"]) == mine


def test_the_status_counts_each_category(run, call, app, asgi_get):
    async def body(db, headers):
        one, two, other = add_source(db, "S1"), add_source(db, "S2"), add_source(db)
        news = await put_in(call, headers, one, "News")
        await put_in(call, headers, two, "News")
        blogs = await put_in(call, headers, other, "Blogs")
        shared = add_item(db, one, 1, seen=hours(0))
        # Brought by both sources of the category: counted once.
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " VALUES (?, ?, 'g1', ?)",
            (shared, two, db_time(hours(0))),
        )
        add_item(db, two, 2, seen=hours(1))
        read = add_item(db, other, 3, seen=hours(2))
        set_state(db, read, read_at=NOW)
        marker = encode_key(db_time(hours(0)), shared)
        reply = await asgi_get(app, f"/api/status?since={marker}", headers)
        return news, blogs, json.loads(reply.body)

    news, blogs, status = run(body)
    assert status["unread"]["categories"] == [{"id": news, "count": 2}]
    assert status["new"]["categories"] == [
        {"id": news, "count": 1},
        {"id": blogs, "count": 1},
    ]


@pytest.mark.timing
def test_category_views_and_counts_answer_within_100_ms_on_50k_articles(
    run, call, app, asgi_get
):
    """A category of the big source, and one of the sparse source."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)
        wide = await put_in(call, headers, big, "Wide")
        narrow = await put_in(call, headers, sparse, "Narrow")
        db.execute("PRAGMA optimize")
        marker = encode_key("2026-11-30T00:00:00Z", LARGE - 40)
        status = {}

        async def poll(_):
            reply = await asgi_get(app, f"/api/status?since={marker}", headers)
            status.update(json.loads(reply.body))

        async def listed(query):
            reply = await asgi_get(app, f"/api/items?{query}", headers)
            assert reply.status == 200

        timings = {"status": await request_p95(poll, 40)}
        for category in (wide, narrow):
            for query in (
                f"view=category&id={category}",
                f"view=category&id={category}&unread=true",
                f"view=category&id={category}&order=top",
            ):
                timings[query] = await request_p95(lambda _, query=query: listed(query))
        return status, timings

    status, timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    assert status["unread"]["categories"]
    assert all(p95 <= 0.1 for p95 in timings.values()), timings


def test_a_name_is_trimmed_before_its_length_is_checked(run, call):
    async def body(db, headers):
        source = add_source(db)
        path = f"/api/sources/{source}"
        fits = await call(headers, "PATCH", path, {"category": f" {'a' * 100} "})
        long = await call(headers, "PATCH", path, {"category": "a" * 101})
        return fits[0], long[0]

    assert run(body) == (200, 422)


def test_saved_pages_have_no_category(run, call):
    async def body(db, headers):
        [pages] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('pages', 'feedora:pages', 'Saved pages', ?) RETURNING id",
            (db_time(NOW),),
        ).fetchone()
        return await call(headers, "PATCH", f"/api/sources/{pages}", {"category": "X"})

    status, problem = run(body)
    assert (status, problem["code"]) == (409, "saved_pages")
