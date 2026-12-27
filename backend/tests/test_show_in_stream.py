# SPDX-License-Identifier: AGPL-3.0-only

"""Show in Stream: a source left out of Stream and Today, its articles still
in every other list."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from articles import (
    LARGE,
    NOW,
    add_item,
    add_source,
    fill_large,
    request_p95,
    set_state,
)
from test_story_lists import rows, story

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


async def leave_out(call, headers, source_id):
    status, source = await call(
        headers, "PATCH", f"/api/sources/{source_id}", {"in_stream": False}
    )
    assert status == 200, source
    assert source["in_stream"] is False


# Ten hours back from the real time, so that the articles are in Today.
START = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=10)


def hours(n):
    return START + timedelta(hours=n)


def also_in(db, item_id, source_id, n):
    """Article `item_id` brought by `source_id` too."""
    db.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (?, ?, ?, ?)",
        (item_id, source_id, f"also{n}", db_time(NOW)),
    )


def test_a_source_left_out_leaves_stream_and_today(run, call, app, asgi_get):
    async def body(db, headers):
        shown, busy = add_source(db, "Shown"), add_source(db, "Busy")
        mine = add_item(db, shown, 1, seen=hours(0), published=hours(0))
        noise = add_item(db, busy, 2, seen=hours(1), published=hours(1))
        both = add_item(db, busy, 3, seen=hours(2), published=hours(2))
        also_in(db, both, shown, 3)
        await leave_out(call, headers, busy)
        stream = await rows(app, asgi_get, headers, "view=stream")
        today = await rows(app, asgi_get, headers, "view=today")
        own = await rows(app, asgi_get, headers, f"view=source&id={busy}")
        return (mine, noise, both), stream, today, own

    (mine, noise, both), stream, today, own = run(body)
    # Brought by a shown source too, an article stays.
    assert [row_id for row_id, _ in stream] == [both, mine]
    assert [row_id for row_id, _ in today] == [both, mine]
    assert [row_id for row_id, _ in own] == [both, noise]


def test_a_story_shows_by_its_first_member_in_stream(run, call, app, asgi_get):
    async def body(db, headers):
        shown, busy = add_source(db, "Shown"), add_source(db, "Busy")
        first = add_item(db, busy, 1, seen=hours(0))
        second = add_item(db, shown, 2, seen=hours(1))
        story(db, first, second)
        await leave_out(call, headers, busy)
        return second, await rows(app, asgi_get, headers, "view=stream")

    second, stream = run(body)
    assert [row_id for row_id, _ in stream] == [second]


def test_the_counts_and_mark_all_leave_it_out(run, call, app, asgi_get):
    async def body(db, headers):
        shown, busy = add_source(db, "Shown"), add_source(db, "Busy")
        mine = add_item(db, shown, 1, seen=hours(0), published=hours(0))
        add_item(db, busy, 2, seen=hours(1), published=hours(1))
        add_item(db, busy, 3, seen=hours(2), published=hours(2))
        later = add_item(db, shown, 4, seen=hours(3), published=hours(3))
        read = add_item(db, shown, 5, seen=hours(4), published=hours(4))
        set_state(db, read, read_at=NOW)
        await leave_out(call, headers, busy)
        marker = encode_key(db_time(hours(0)), mine)
        reply = await asgi_get(app, f"/api/status?since={marker}", headers)
        status = json.loads(reply.body)
        code, marked = await call(
            headers,
            "POST",
            "/api/items/mark-read",
            {"view": "stream", "up_to": encode_key(db_time(hours(9)), 99)},
        )
        assert code == 200, marked
        return (busy, mine, later), status, marked

    (busy, mine, later), status, marked = run(body)
    assert status["unread"]["stream"] == 2
    assert status["unread"]["today"] == 2
    # Its own count stays.
    assert {"id": busy, "count": 2} in status["unread"]["sources"]
    # After the marker: the shown source's two, read or not.
    assert status["new"]["stream"] == 2
    assert status["new"]["today"] == 2
    assert sorted(marked["ids"]) == [mine, later]


def test_shown_again_it_comes_back(run, call, app, asgi_get):
    async def body(db, headers):
        busy = add_source(db, "Busy")
        noise = add_item(db, busy, 1)
        await leave_out(call, headers, busy)
        status, source = await call(
            headers, "PATCH", f"/api/sources/{busy}", {"in_stream": True}
        )
        assert status == 200
        return noise, source, await rows(app, asgi_get, headers, "view=stream")

    noise, source, stream = run(body)
    assert source["in_stream"] is True
    assert [row_id for row_id, _ in stream] == [noise]


def test_saved_pages_stay_in_stream(run, call):
    async def body(db, headers):
        [pages] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('pages', 'feedora:pages', 'Saved pages', ?) RETURNING id",
            (db_time(NOW),),
        ).fetchone()
        return await call(
            headers, "PATCH", f"/api/sources/{pages}", {"in_stream": False}
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (409, "saved_pages")


@pytest.mark.timing
def test_stream_with_a_source_left_out_answers_within_100_ms_on_50k_articles(
    run, call, app, asgi_get
):
    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)
        await leave_out(call, headers, sparse)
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
        for query in (
            "view=stream",
            "view=stream&unread=true",
            "view=stream&order=top",
            "view=today",
        ):
            timings[query] = await request_p95(lambda _, query=query: listed(query))
        return status, timings

    status, timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    assert status["unread"]["stream"]
    assert all(p95 <= 0.1 for p95 in timings.values()), timings
