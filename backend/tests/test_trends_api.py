# SPDX-License-Identifier: AGPL-3.0-only

"""The trends API (architecture §10.6): the list of trends, a trend's name,
its articles as a list view, and the status poll's count."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from articles import NOW, add_item, add_source, hide, set_state
from test_story_lists import a_story, hours, rows

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time
from feedora.core.jobs import Pass
from feedora.items.listing import encode_key
from feedora.trends.loop import TrendsLoop


@pytest.fixture
def app(tmp_path, monkeypatch):
    # Idle, or it ends the trends a test adds: no vector supports them.
    async def idle(self) -> Pass:
        return Pass(ran=False)

    monkeypatch.setattr(TrendsLoop, "run_pass", idle)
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


def add_trend(db, items, lead=None, seen=None, ended=None, score=1.0) -> int:
    seen = seen or datetime.now(UTC)
    [trend_id] = db.execute(
        "INSERT INTO trends (lead_item_id, articles, sources, score, first_seen_at,"
        " last_seen_at, ended_at) VALUES (?, ?, 3, ?, ?, ?, ?) RETURNING id",
        (
            lead if lead is not None else items[0],
            len(items),
            score,
            db_time(seen),
            db_time(seen),
            None if ended is None else db_time(ended),
        ),
    ).fetchone()
    db.executemany(
        "INSERT INTO trend_items (trend_id, item_id) VALUES (?, ?)",
        [(trend_id, item_id) for item_id in items],
    )
    return trend_id


async def get(app, asgi_get, headers, path):
    reply = await asgi_get(app, path, headers)
    return reply.status, json.loads(reply.body)


def test_a_trend_lists_every_article_of_its_stories(run, app, asgi_get):
    async def body(db, headers):
        _, (first, second, third, single, waiting) = a_story(db)
        hidden = add_item(db, add_source(db), 9, seen=hours(5))
        hide(db, hidden)
        trend = add_trend(db, [second, third, single, waiting, hidden])
        add_trend(db, [first])
        listed = await rows(app, asgi_get, headers, f"view=trend&id={trend}")
        top = await rows(app, asgi_get, headers, f"view=trend&id={trend}&order=top")
        set_state(db, waiting, read_at=NOW)
        unread = await rows(
            app, asgi_get, headers, f"view=trend&id={trend}&unread=true"
        )
        return (second, third, single, waiting), listed, top, unread

    (second, third, single, waiting), listed, top, unread = run(body)
    # Each its own row, "+N more" left to its own other sources.
    assert listed == [(waiting, 0), (single, 0), (third, 0), (second, 0)]
    assert sorted(top) == sorted(listed)
    assert [row_id for row_id, _ in unread] == [single, third, second]


def test_a_trends_counts_and_neighbors_take_every_article(run, app, asgi_get):
    async def body(db, headers):
        _, (first, second, third, _, _) = a_story(db)
        trend = add_trend(db, [first, second, third])
        _, neighbors = await get(
            app,
            asgi_get,
            headers,
            f"/api/items/{second}/neighbors?view=trend&id={trend}",
        )
        _, status = await get(app, asgi_get, headers, "/api/status")
        return (first, third), trend, neighbors, status["unread"]["trends"]

    (first, third), trend, neighbors, unread = run(body)
    assert neighbors["previous"]["id"] == third
    assert neighbors["next"]["id"] == first
    assert unread == [{"id": trend, "count": 3}]


@pytest.mark.parametrize(
    ("query", "status"),
    [("view=trend", 422), ("view=trend&id=99", 404), ("view=stream&id={trend}", 422)],
)
def test_a_trend_view_needs_a_trend(run, app, asgi_get, query, status):
    async def body(db, headers):
        trend = add_trend(db, [add_item(db, add_source(db), 1)])
        path = "/api/items?" + query.format(trend=trend)
        return (await get(app, asgi_get, headers, path))[0]

    assert run(body) == status


def test_mark_all_as_read_and_neighbors_in_a_trend(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, seen=hours(n)) for n in range(5)]
        trend = add_trend(db, [items[0], items[2], items[4]])
        status, neighbors = await get(
            app,
            asgi_get,
            headers,
            f"/api/items/{items[2]}/neighbors?view=trend&id={trend}",
        )
        assert status == 200, neighbors
        reply = await asgi_get(
            app,
            "/api/items/mark-read",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps(
                {
                    "view": "trend",
                    "id": trend,
                    "up_to": encode_key(db_time(hours(9)), 99),
                }
            ).encode(),
        )
        assert reply.status == 200, reply.body
        return items, neighbors, json.loads(reply.body)

    items, neighbors, marked = run(body)
    assert neighbors["previous"]["id"] == items[4]
    assert neighbors["next"]["id"] == items[0]
    assert sorted(marked["ids"]) == [items[0], items[2], items[4]]


def test_the_list_of_trends(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [
            add_item(db, source, n, seen=hours(n), title=f"Title {n}") for n in range(6)
        ]
        now = datetime.now(UTC)
        strong = add_trend(db, items[0:2], lead=items[1], score=5.0)
        older = add_trend(db, items[2:4], seen=now - timedelta(hours=30), score=2.0)
        add_trend(db, items[4:5], ended=now)
        set_state(db, items[2], read_at=NOW)
        set_state(db, items[3], read_at=NOW)
        # The lead deleted: the trend takes its earliest article's title.
        db.execute("DELETE FROM items WHERE id = ?", (items[1],))
        return strong, older, await get(app, asgi_get, headers, "/api/trends")

    strong, older, (status, listed) = run(body)
    assert status == 200
    assert listed["ready"] is False
    assert listed["trends"] == [
        {
            "id": strong,
            "name": "Title 0",
            "articles": 2,
            "sources": 3,
            "first_listed_at": db_time(hours(0)),
            "new": True,
            "unread": True,
        },
        {
            "id": older,
            "name": "Title 2",
            "articles": 2,
            "sources": 3,
            "first_listed_at": db_time(hours(2)),
            "new": False,
            "unread": False,
        },
    ]


def test_a_trends_name_and_whether_it_ended(run, app, asgi_get):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1, title="Cloudflare leaves Belgium")
        current = add_trend(db, [item])
        ended = add_trend(db, [item], ended=datetime.now(UTC))
        return (
            current,
            ended,
            await get(app, asgi_get, headers, f"/api/trends/{current}"),
            await get(app, asgi_get, headers, f"/api/trends/{ended}"),
            (await get(app, asgi_get, headers, "/api/trends/99"))[0],
        )

    current, ended, (_, first), (_, second), missing = run(body)
    assert first == {"id": current, "name": "Cloudflare leaves Belgium", "ended": False}
    assert second == {"id": ended, "name": "Cloudflare leaves Belgium", "ended": True}
    assert missing == 404


def test_the_status_counts_current_trends_with_an_unread_article(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(4)]
        add_trend(db, items[0:2])
        add_trend(db, items[2:3])
        add_trend(db, items[3:4], ended=datetime.now(UTC))
        set_state(db, items[2], read_at=NOW)
        return (await get(app, asgi_get, headers, "/api/status"))[1]["trending"]

    assert run(body) == 1


def test_the_status_counts_each_trends_unread_and_new_rows(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, seen=hours(n)) for n in range(4)]
        current = add_trend(db, items[0:3])
        ended = add_trend(db, items[3:4], ended=datetime.now(UTC))
        set_state(db, items[0], read_at=NOW)
        [seen_at] = db.execute(
            "SELECT first_seen_at FROM items WHERE id = ?", (items[1],)
        ).fetchone()
        since = encode_key(seen_at, items[1])
        _, reply = await get(app, asgi_get, headers, f"/api/status?since={since}")
        return current, ended, reply["unread"]["trends"], reply["new"]["trends"]

    current, ended, unread, new = run(body)
    assert unread == [{"id": current, "count": 2}, {"id": ended, "count": 1}]
    assert new == [{"id": current, "count": 1}, {"id": ended, "count": 1}]


def test_trending_is_ready_once_a_vector_exists(run, app, asgi_get):
    async def body(db, headers):
        app.state.embeddings.vectors.add(
            add_item(db, add_source(db), 1),
            np.ones(app.state.embeddings.vectors.dimension, np.float32),
        )
        return (await get(app, asgi_get, headers, "/api/trends"))[1]["ready"]

    assert run(body) is True
