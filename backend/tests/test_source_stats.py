import json
import statistics
import time
from datetime import timedelta

import pytest
from articles import LARGE, NOW, add_item, add_source, fill_large, hide, set_state

from feedora.sources import stats

# Every figure is about the 30 days before this.
TODAY = NOW + timedelta(days=40)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(stats, "now", lambda: TODAY)


async def get(app, asgi_get, headers):
    reply = await asgi_get(app, "/api/sources/stats", headers)
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def paused_source(db, title="A source") -> int:
    """A source the fetch loop leaves alone during the test."""
    source = add_source(db, title)
    db.execute("UPDATE sources SET status = 'paused' WHERE id = ?", (source,))
    return source


def give(db, item_id, read_seconds=None, feedback=None, starred=False):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at,"
        " feedback, read_seconds) VALUES (1, ?, ?, 'bulk', ?, ?, ?)",
        (
            item_id,
            "2026-12-01T00:00:00Z",
            "2026-12-01T00:00:00Z" if starred else None,
            feedback,
            read_seconds,
        ),
    )


def zero(id):
    return {
        "id": id,
        "arrived": 0,
        "hidden": 0,
        "opened": 0,
        "read_seconds": 0,
        "liked": 0,
        "disliked": 0,
        "starred": 0,
    }


def test_figures_count_the_articles_that_arrived_in_the_last_30_days(
    run, app, asgi_get
):
    async def body(db, headers):
        source = paused_source(db)
        recent = TODAY - timedelta(days=29)
        # Before the window: none of its figures count.
        give(db, add_item(db, source, 1, seen=TODAY - timedelta(days=31)), 600, 1)
        # Opened: it has reading time.
        give(db, add_item(db, source, 2, seen=recent), read_seconds=90, feedback=1)
        give(db, add_item(db, source, 3, seen=recent), read_seconds=30, starred=True)
        # Read by Mark all as read only: not opened.
        give(db, add_item(db, source, 4, seen=recent), feedback=-1)
        add_item(db, source, 5, seen=TODAY)
        # Hidden: counted apart, and in none of the other figures.
        hidden = add_item(db, source, 6, seen=recent)
        hide(db, hidden)
        give(db, hidden, read_seconds=500, feedback=1, starred=True)
        return source, await get(app, asgi_get, headers)

    source, figures = run(body)
    assert figures == [
        {
            "id": source,
            "arrived": 5,
            "hidden": 1,
            "opened": 2,
            "read_seconds": 120,
            "liked": 1,
            "disliked": 1,
            "starred": 1,
        }
    ]


def test_every_source_is_listed_and_a_shared_article_counts_in_each(run, app, asgi_get):
    async def body(db, headers):
        first, second = paused_source(db, "First"), paused_source(db, "Second")
        quiet = paused_source(db, "Quiet")
        shared = add_item(db, first, 1, seen=TODAY)
        give(db, shared, read_seconds=60)
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " SELECT id, ?, 'other', first_seen_at FROM items WHERE id = ?",
            (second, shared),
        )
        # Twice in one source, under two guids: still one article.
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " SELECT id, ?, 'again', first_seen_at FROM items WHERE id = ?",
            (first, shared),
        )
        return first, second, quiet, await get(app, asgi_get, headers)

    first, second, quiet, figures = run(body)
    opened = {"arrived": 1, "opened": 1, "read_seconds": 60}
    assert figures == [
        zero(first) | opened,
        zero(second) | opened,
        zero(quiet),
    ]


def test_figures_are_the_signed_in_users_own(run, app, asgi_get):
    async def body(db, headers):
        source = paused_source(db)
        item = add_item(db, source, 1, seen=TODAY)
        db.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (2, 'other', 'x', 'admin', '2026-11-01T00:00:00Z')"
        )
        set_state(db, item, starred_at=TODAY, user_id=2)
        return source, await get(app, asgi_get, headers)

    source, figures = run(body)
    assert figures == [zero(source) | {"arrived": 1}]


def test_the_figures_need_a_session(run, app, asgi_get):
    async def body(db, headers):
        return await asgi_get(app, "/api/sources/stats")

    assert run(body).status == 401


def test_the_figures_come_quickly_on_a_large_database(run, app, asgi_get):
    async def body(db, headers):
        big, sparse = paused_source(db, "Big"), paused_source(db, "Sparse")
        fill_large(db, big, sparse)
        samples = []
        for _ in range(20):
            started = time.perf_counter()
            figures = await get(app, asgi_get, headers)
            samples.append(time.perf_counter() - started)
        return figures, statistics.quantiles(samples, n=20)[-1]

    figures, p95 = run(body)
    # fill_large spreads LARGE articles a minute apart from NOW: about 35 days.
    print(f"stats: {p95 * 1000:.1f} ms")
    assert sum(source["arrived"] for source in figures) < LARGE
    assert p95 <= 0.1
