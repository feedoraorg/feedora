# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from types import SimpleNamespace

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
from test_digests import set_up_model
from test_topic_suggestions import add_topic
from test_topics_api import add_suggestion

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time, transaction
from feedora.core.jobs import Job, JobError, Pass
from feedora.core.settings import store_time_zone
from feedora.items.listing import encode_key


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
        "TZ": "Europe/Paris",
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


async def get(app, asgi_get, headers, query=""):
    reply = await asgi_get(app, f"/api/status?{query}", headers)
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def test_status_returns_the_version_the_time_zone_and_empty_counts(run, app, asgi_get):
    async def body(db, headers):
        reply = await asgi_get(app, "/api/status", headers)
        return reply, json.loads(reply.body)

    reply, status = run(body)
    assert reply.headers["content-type"] == "application/json"
    assert reply.headers["cache-control"] == "no-store"
    assert status == {
        "version": version("feedora"),
        "time_zone": "Europe/Paris",
        "time_zone_from_env": True,
        "unread": {
            "stream": 0,
            "today": 0,
            "sources": [],
            "saved": [],
            "topics": [],
            "categories": [],
            "trends": [],
        },
        "starred": 0,
        "picked": 0,
        "highlights": 0,
        "unread_digests": 0,
        "trending": 0,
        "newest": None,
        "new": None,
        "new_unread": None,
        "jobs": [
            {"name": "fetch", "backlog": 0, "failing": False},
            {"name": "browser-fetch", "backlog": 0, "failing": False},
            {"name": "extract", "backlog": 0, "failing": False},
            {"name": "icons", "backlog": 0, "failing": False},
            {"name": "housekeeping", "backlog": 0, "failing": False},
            {"name": "embed", "backlog": 0, "failing": False},
            {"name": "retag", "backlog": 0, "failing": False},
            {"name": "retrain", "backlog": 0, "failing": False},
            {"name": "auto-summary", "backlog": 0, "failing": False},
            {"name": "topic-suggest", "backlog": 0, "failing": False},
            {"name": "trends", "backlog": 0, "failing": False},
            {"name": "audio", "backlog": 0, "failing": False},
            {"name": "pictures", "backlog": 0, "failing": False},
        ],
        "secret_changed_at": None,
        "low_disk_free": None,
        "embedding_model_changed": False,
        "topic_suggestions": None,
        "browser": "absent",
        "writing_digest": None,
    }


def test_without_tz_the_time_zone_setting_decides(tmp_path, sign_in, asgi_get):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    app = create_app(load_config(env))

    async def started():
        async with app.router.lifespan_context(app):
            headers = sign_in(app)
            before = await get(app, asgi_get, headers)
            store_time_zone(app.state.db.writer, "Asia/Tokyo")
            return before, await get(app, asgi_get, headers)

    before, after = asyncio.run(started())
    assert (before["time_zone"], before["time_zone_from_env"]) == ("UTC", False)
    assert (after["time_zone"], after["time_zone_from_env"]) == ("Asia/Tokyo", False)


def test_tz_wins_over_the_time_zone_setting(run, app, asgi_get):
    async def body(db, headers):
        store_time_zone(db, "Asia/Tokyo")
        return await get(app, asgi_get, headers)

    assert run(body)["time_zone"] == "Europe/Paris"


def test_unread_counts_each_article_once_per_view(run, app, asgi_get):
    async def body(db, headers):
        one, two, quiet = add_source(db), add_source(db), add_source(db)
        only_one = add_item(db, one, 1)
        add_item(db, two, 2)
        # In both sources, and twice in `one` under another guid.
        add_item(db, one, 3, url="https://example.com/shared")
        add_item(db, two, 4, url="https://example.com/shared")
        add_item(db, one, 5, url="https://example.com/shared")
        read = add_item(db, one, 6)
        read_starred = add_item(db, quiet, 7)
        unread_starred = add_item(db, two, 8)
        set_state(db, read, read_at=NOW)
        set_state(db, read_starred, read_at=NOW, starred_at=NOW)
        set_state(db, unread_starred, starred_at=NOW)
        # Another user's state changes nothing.
        other = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()[0]
        set_state(db, only_one, read_at=NOW, starred_at=NOW, user_id=other)
        return (one, two), await get(app, asgi_get, headers)

    (one, two), status = run(body)
    assert status["unread"] == {
        "stream": 4,
        "today": 0,
        "sources": [{"id": one, "count": 2}, {"id": two, "count": 3}],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }
    assert status["starred"] == 2


def test_new_counts_the_articles_after_the_marker(run, app, asgi_get):
    async def body(db, headers):
        one, two = add_source(db), add_source(db)
        add_item(db, one, 1)
        first = await get(app, asgi_get, headers)
        marker = first["newest"]
        read = add_item(db, one, 2)
        set_state(db, read, read_at=NOW)
        add_item(db, two, 3, url="https://example.com/shared")
        add_item(db, one, 4, url="https://example.com/shared")
        # An older article that appears in another source isn't new.
        add_item(db, two, 5, url="https://example.com/1")
        later = await get(app, asgi_get, headers, f"since={marker}")
        latest = await get(app, asgi_get, headers, f"since={later['newest']}")
        return (one, two), first, later, latest

    (one, two), first, later, latest = run(body)
    assert first["new"] is None
    # Read or not: the banner counts what the list doesn't show yet.
    assert later["new"] == {
        "stream": 2,
        "today": 0,
        "sources": [{"id": one, "count": 2}, {"id": two, "count": 1}],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }
    assert later["newest"] != first["newest"]
    assert latest["new"] == {
        "stream": 0,
        "today": 0,
        "sources": [],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }


def test_the_new_unread_articles_of_the_shown_list_are_counted(run, app, asgi_get):
    """What Mark all as read leaves: read or not, `new` counts them all."""

    async def body(db, headers):
        one, two = add_source(db), add_source(db)
        add_item(db, one, 1)
        since = f"since={(await get(app, asgi_get, headers))['newest']}"
        arrived = [add_item(db, one, n) for n in (2, 3)]
        add_item(db, two, 4)

        async def left(query):
            status = await get(app, asgi_get, headers, f"{since}{query}")
            return status["new_unread"]

        shown = f"&view=source&id={one}"
        counts = [await left(shown)]
        for item in arrived:
            set_state(db, item, read_at=NOW)
            counts.append(await left(shown))
        others = [await left("&view=stream"), await left("")]
        # A list deleted meanwhile, or named wrongly, never fails the poll.
        gone = [await left("&view=source&id=99"), await left("&view=topic")]
        return counts, others, gone

    assert run(body) == ([2, 1, 0], [1, None], [None, None])


def test_hidden_articles_are_not_counted(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        add_item(db, source, 1)
        marker = (await get(app, asgi_get, headers))["newest"]
        hidden = add_item(db, source, 2, NOW + timedelta(minutes=1))
        set_state(db, hidden, starred_at=NOW)
        hide(db, hidden)
        return marker, await get(app, asgi_get, headers, f"since={marker}")

    marker, status = run(body)
    assert status["unread"] == {
        "stream": 1,
        "today": 0,
        "sources": [{"id": 1, "count": 1}],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }
    assert status["starred"] == 0
    # The banner and the marker skip it too.
    assert status["new"] == {
        "stream": 0,
        "today": 0,
        "sources": [],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }
    assert status["newest"] == marker


def test_jobs_show_their_backlog_and_whether_they_fail(run, app, asgi_get):
    async def body(db, headers):
        async def run_pass():
            return Pass()

        job = Job("later", run_pass)
        job.backlog = 3
        job.last_error = JobError(datetime.now(UTC), "OperationalError")
        job.failing = True
        app.state.jobs.jobs.append(job)
        return await get(app, asgi_get, headers)

    assert run(body)["jobs"] == [
        {"name": "fetch", "backlog": 0, "failing": False},
        {"name": "browser-fetch", "backlog": 0, "failing": False},
        {"name": "extract", "backlog": 0, "failing": False},
        {"name": "icons", "backlog": 0, "failing": False},
        {"name": "housekeeping", "backlog": 0, "failing": False},
        {"name": "embed", "backlog": 0, "failing": False},
        {"name": "retag", "backlog": 0, "failing": False},
        {"name": "retrain", "backlog": 0, "failing": False},
        {"name": "auto-summary", "backlog": 0, "failing": False},
        {"name": "topic-suggest", "backlog": 0, "failing": False},
        {"name": "trends", "backlog": 0, "failing": False},
        {"name": "audio", "backlog": 0, "failing": False},
        {"name": "pictures", "backlog": 0, "failing": False},
        {"name": "later", "backlog": 3, "failing": True},
    ]


def test_an_article_that_follows_a_deleted_newest_one_is_new(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        add_item(db, source, 1)
        deleted = add_item(db, source, 2)
        marker = (await get(app, asgi_get, headers))["newest"]
        db.execute("DELETE FROM items WHERE id = ?", (deleted,))
        later = add_item(db, source, 3, NOW + timedelta(minutes=1))
        status = await get(app, asgi_get, headers, f"since={marker}")
        return source, deleted, later, status

    source, deleted, later, status = run(body)
    assert later > deleted
    assert status["new"] == {
        "stream": 1,
        "today": 0,
        "sources": [{"id": source, "count": 1}],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }


def test_a_list_page_carries_the_newest_article_of_any_view(run, app, asgi_get):
    async def body(db, headers):
        one, two = add_source(db), add_source(db)
        add_item(db, one, 1)
        newest = add_item(db, two, 2, NOW + timedelta(minutes=1))
        set_state(db, newest, read_at=NOW)
        reply = await asgi_get(
            app, f"/api/items?view=source&id={one}&unread=true", headers
        )
        page = json.loads(reply.body)
        return page, await get(app, asgi_get, headers, f"since={page['newest']}")

    page, status = run(body)
    assert page["newest"] == status["newest"]
    assert status["new"] == {
        "stream": 0,
        "today": 0,
        "sources": [],
        "saved": [],
        "topics": [],
        "categories": [],
        "trends": [],
    }


@pytest.mark.parametrize("since", ["-1", "x", "WzEsMV0", "a" * 201])
def test_a_wrong_marker_is_refused(run, app, asgi_get, since):
    async def body(db, headers):
        reply = await asgi_get(app, f"/api/status?since={since}", headers)
        return reply.status, json.loads(reply.body)

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


@pytest.mark.parametrize(
    ("total", "free", "shown"),
    [
        (10**12, 500_000_000, None),
        (10**12, 499_999_999, 499_999_999),
        (10**12, 0, 0),
        # A file system that doesn't say, such as some network ones.
        (0, 0, None),
    ],
)
def test_little_room_on_the_disk_is_told(
    run, app, asgi_get, monkeypatch, tmp_path, total, free, shown
):
    def disk_usage(path):
        assert path == tmp_path
        return SimpleNamespace(total=total, used=total - free, free=free)

    monkeypatch.setattr("feedora.core.disk.shutil.disk_usage", disk_usage)

    async def body(db, headers):
        status = await get(app, asgi_get, headers)
        database = await asgi_get(app, "/api/database", headers)
        return status["low_disk_free"], json.loads(database.body)["free"]

    assert run(body) == (shown, free if total else None)


def test_the_status_needs_a_session(run, app, asgi_get):
    async def body(db, headers):
        return await asgi_get(app, "/api/status", {"origin": headers["origin"]})

    assert run(body).status == 401


@pytest.mark.timing
@pytest.mark.parametrize("read", ["usual", "nothing"])
def test_the_status_answers_within_100_ms_on_50k_articles(run, app, asgi_get, read):
    """The acceptance bound for the usual reader, and for one who has read
    nothing, where every article is unread."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)
        if read == "nothing":
            db.execute("UPDATE item_state SET read_at = NULL")
        status = {}

        async def request(n):
            marker = encode_key(db_time(NOW + timedelta(minutes=LARGE - n)), LARGE - n)
            status.update(
                await get(app, asgi_get, headers, f"since={marker}&view=stream")
            )

        return status, await request_p95(request, 40)

    status, p95 = run(body)
    print(f"{read}: {p95 * 1000:.1f} ms")
    # Stories: one article in 50 shares the story of the one before it.
    assert status["unread"]["stream"] == (98 if read == "usual" else LARGE * 49 // 50)
    assert status["unread"]["today"] == (98 if read == "usual" else 294)
    assert status["new"]["stream"] == 38
    assert p95 <= 0.1


@pytest.mark.timing
def test_the_status_answers_within_100_ms_with_every_kind_of_view(run, app, asgi_get):
    """A reader with 500 sources in 20 categories, 20 topics on a third of the
    articles and 3 saved searches, one matching them all, who leaves one
    article in seven unread and has a source out of Stream."""

    async def body(db, headers):
        first = add_source(db)
        fill_large(db, first, first)
        with transaction(db):
            others = [add_source(db) for _ in range(499)]
            db.execute(
                "UPDATE item_sources SET source_id = :low + item_id % 500",
                {"low": first},
            )
            db.executemany(
                "INSERT INTO categories (id, name, created_at) VALUES (?, ?, '')",
                [(n, f"Category {n}") for n in range(1, 21)],
            )
            db.execute("UPDATE sources SET category_id = 1 + id % 20")
            db.execute("UPDATE sources SET in_stream = 0 WHERE id = ?", (others[0],))
            for n in range(1, 21):
                add_topic(db, f"Topic {n}")
            db.execute(
                "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
                " SELECT id, (SELECT min(id) FROM topics) + id % 20, 0.7, 'model'"
                " FROM items WHERE id % 3 = 0"
            )
            db.executemany(
                "INSERT INTO saved_searches (user_id, name, query, created_at)"
                " VALUES (1, ?, ?, '')",
                [(word, word) for word in ("title", "4999", "missing")],
            )
            db.execute("UPDATE item_state SET read_at = NULL WHERE item_id % 7 = 0")
            db.execute(
                "INSERT INTO items_fts (rowid, title, content)"
                " SELECT id, title, '' FROM items"
            )
        db.execute("PRAGMA optimize")
        status = {}

        async def request(_):
            marker = encode_key(db_time(NOW + timedelta(minutes=LARGE)), LARGE)
            status.update(
                await get(app, asgi_get, headers, f"since={marker}&view=stream")
            )

        return status, await request_p95(request, 40)

    status, p95 = run(body)
    print(f"{p95 * 1000:.1f} ms")
    unread = status["unread"]
    assert (len(unread["sources"]), len(unread["categories"])) == (500, 20)
    assert (len(unread["topics"]), len(unread["saved"])) == (20, 2)
    assert status["new"]["stream"] == 0
    assert p95 <= 0.1


def test_an_article_waiting_for_its_story_counts_apart(run, app, asgi_get):
    """Its text changed, so it left the story that carries its id: the story's
    other articles keep it until they are matched again."""

    async def body(db, headers):
        source = add_source(db)
        first = add_item(db, source, 1)
        for n in (2, 3):
            other = add_item(db, source, n)
            db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (first, other))
        db.execute("UPDATE items SET cluster_id = NULL WHERE id = ?", (first,))
        return await get(app, asgi_get, headers)

    unread = run(body)["unread"]
    assert unread["stream"] == 2
    assert [each["count"] for each in unread["sources"]] == [2]


def test_the_pending_suggestions_count_once_a_text_model_is_set_up(run, app, asgi_get):
    async def body(db, headers):
        def suggestions():
            return asgi_get(app, "/api/status", headers)

        add_suggestion(db)
        before = json.loads((await suggestions()).body)["topic_suggestions"]
        set_up_model(app, lambda request: None)
        add_suggestion(db, status="dismissed")
        add_suggestion(db)
        after = json.loads((await suggestions()).body)["topic_suggestions"]
        return before, after

    assert run(body) == (None, 2)
