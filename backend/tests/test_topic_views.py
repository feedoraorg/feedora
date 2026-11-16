"""Topic views: the list, Mark all as read, neighbors, counts and search."""

import asyncio
import json
import statistics
import time

import pytest
from articles import LARGE, NOW, add_item, add_source, fill_large, hide, set_state
from test_story_lists import a_story, hours, rows

from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import db_time, transaction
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


def add_topic(db, name="Kernel", user_id=1) -> int:
    [topic_id] = db.execute(
        "INSERT INTO topics (user_id, name, description, keywords, threshold)"
        " VALUES (?, ?, '', '', 0.77) RETURNING id",
        (user_id, name),
    ).fetchone()
    return topic_id


def tag(db, topic_id, *items, source="model") -> None:
    db.executemany(
        "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, ?)",
        [(item_id, topic_id, source) for item_id in items],
    )


async def get(app, asgi_get, headers, path):
    reply = await asgi_get(app, path, headers)
    return reply.status, json.loads(reply.body)


async def status_of(app, asgi_get, headers, query=""):
    status, body = await get(app, asgi_get, headers, f"/api/status?{query}")
    assert status == 200, body
    return body


def test_a_topic_lists_its_stories(run, app, asgi_get):
    async def body(db, headers):
        _, (first, second, third, single, waiting) = a_story(db)
        topic = add_topic(db)
        other = add_topic(db, "Other")
        # Two members of the story, user and model tags alike, and one alone.
        tag(db, topic, second, third, single, source="model")
        tag(db, topic, waiting, source="user")
        tag(db, other, first)
        hidden = add_item(db, add_source(db), 9, seen=hours(5))
        tag(db, topic, hidden)
        hide(db, hidden)
        listed = await rows(app, asgi_get, headers, f"view=topic&id={topic}")
        set_state(db, waiting, read_at=NOW)
        unread = await rows(
            app, asgi_get, headers, f"view=topic&id={topic}&unread=true"
        )
        return (second, single, waiting), listed, unread

    (second, single, waiting), listed, unread = run(body)
    # Newest first; the story once, by its earliest member in the view, as in
    # a saved search.
    assert [row_id for row_id, _ in listed] == [waiting, single, second]
    assert [row_id for row_id, _ in unread] == [single, second]


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ("view=topic", 422),
        ("view=topic&id=99", 404),
        ("view=topic&id={theirs}", 404),
        ("view=stream&id={mine}", 422),
    ],
)
def test_a_topic_view_needs_one_of_the_users_topics(run, app, asgi_get, query, status):
    async def body(db, headers):
        with transaction(db):
            mine = add_topic(db)
            create_account(db, "Other", "hash", "user", NOW)
            theirs = add_topic(db, "Theirs", user_id=2)
        path = "/api/items?" + query.format(mine=mine, theirs=theirs)
        return (await get(app, asgi_get, headers, path))[0]

    assert run(body) == status


def test_mark_all_as_read_and_neighbors_in_a_topic(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, seen=hours(n)) for n in range(5)]
        topic = add_topic(db)
        tag(db, topic, items[0], items[2], items[4])
        status, neighbors = await get(
            app,
            asgi_get,
            headers,
            f"/api/items/{items[2]}/neighbors?view=topic&id={topic}",
        )
        assert status == 200, neighbors
        reply = await asgi_get(
            app,
            "/api/items/mark-read",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps(
                {
                    "view": "topic",
                    "id": topic,
                    "up_to": encode_key(db_time(hours(9)), 99),
                }
            ).encode(),
        )
        assert reply.status == 200, reply.body
        read = {
            item_id
            for [item_id] in db.execute(
                "SELECT item_id FROM item_state WHERE read_at IS NOT NULL"
            )
        }
        return items, neighbors, json.loads(reply.body), read

    items, neighbors, marked, read = run(body)
    assert neighbors["previous"]["id"] == items[4]
    assert neighbors["next"]["id"] == items[0]
    assert sorted(marked["ids"]) == [items[0], items[2], items[4]]
    assert read == {items[0], items[2], items[4]}


def test_search_takes_a_topic_filter(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(3)]
        with transaction(db):
            db.executemany(
                "INSERT INTO items_fts (rowid, title, content) VALUES (?, ?, '')",
                [(item_id, "Kernel news") for item_id in items],
            )
            topic = add_topic(db)
            create_account(db, "Other", "hash", "user", NOW)
            theirs = add_topic(db, "Theirs", user_id=2)
        tag(db, topic, items[1])
        found = await get(app, asgi_get, headers, f"/api/search?q=kernel&topic={topic}")
        missing = await get(
            app, asgi_get, headers, f"/api/search?q=kernel&topic={theirs}"
        )
        return items, found, missing

    items, (status, page), (missing, _) = run(body)
    assert status == 200, page
    assert [row["id"] for row in page["items"]] == [items[1]]
    assert missing == 404


def test_topic_views_and_counts_answer_within_100_ms_on_50k_articles(
    run, app, asgi_get
):
    """Topics tagging one article in 3, in 20 and in 500."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)
        with transaction(db):
            topics = [add_topic(db, f"T{every}") for every in (3, 20, 500)]
            for topic, every in zip(topics, (3, 20, 500), strict=True):
                db.execute(
                    "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
                    " SELECT id, ?, 0.8, 'model' FROM items WHERE id % ? = 0",
                    (topic, every),
                )
        db.execute("PRAGMA optimize")
        timings = {}
        marker = encode_key("2026-11-30T00:00:00Z", LARGE - 40)
        samples = []
        for _ in range(40):
            started = time.perf_counter()
            status = await status_of(app, asgi_get, headers, f"since={marker}")
            samples.append(time.perf_counter() - started)
        timings["status"] = statistics.quantiles(samples, n=20)[-1]
        for topic in topics:
            for query in (
                f"view=topic&id={topic}",
                f"view=topic&id={topic}&unread=true",
            ):
                samples = []
                for _ in range(20):
                    started = time.perf_counter()
                    code, _ = await get(app, asgi_get, headers, f"/api/items?{query}")
                    assert code == 200
                    samples.append(time.perf_counter() - started)
                timings[query] = statistics.quantiles(samples, n=20)[-1]
        return topics, status, timings

    topics, status, timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    # Everything read but the newest 100: 33 of them by one in 3.
    assert {"id": topics[0], "count": 33} in status["unread"]["topics"]
    assert all(p95 <= 0.1 for p95 in timings.values()), timings
