"""Today: the Stream's articles listed since midnight in the app time zone
(items/listing.py), in its list, Mark all as read, the status and digests."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from articles import add_item, add_source, set_state
from test_digests import post, set_up_model, writer

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.items.listing import encode_key, today_scope

PARIS = ZoneInfo("Europe/Paris")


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
    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


def midnight() -> datetime:
    """Today's start in Paris, as the server finds it while the test runs."""
    since = today_scope(PARIS, datetime.now(PARIS)).since
    assert since is not None
    return datetime.fromisoformat(since)


def day(db):
    """Articles that arrive now: two published today, one undated, one dated
    tomorrow, one published just before midnight and one from a back catalog;
    the first two in one story."""
    now, start = datetime.now(UTC), midnight()
    source, other = add_source(db, "A"), add_source(db, "B")
    ids = {
        "today": add_item(db, source, 1, now, published=start + timedelta(seconds=1)),
        "undated": add_item(db, source, 2, now),
        "future": add_item(db, source, 3, now, published=now + timedelta(days=1)),
        "late": add_item(db, source, 4, now, published=start - timedelta(minutes=10)),
        "old": add_item(db, source, 5, now, published=start - timedelta(days=30)),
        "also": add_item(db, other, 6, now, published=start + timedelta(seconds=2)),
    }
    db.execute(
        "UPDATE items SET cluster_id = ? WHERE id IN (?, ?)",
        (ids["today"], ids["today"], ids["also"]),
    )
    return ids


async def get(app, asgi_get, headers, path):
    reply = await asgi_get(app, path, headers)
    body = json.loads(reply.body)
    assert reply.status == 200, body
    return body


def test_today_starts_at_midnight_in_the_app_time_zone():
    def since(now):
        return today_scope(PARIS, datetime.fromisoformat(now)).since

    assert since("2026-12-01T10:00:00Z") == "2026-11-30T23:00:00Z"
    # Already the next day in Paris.
    assert since("2026-11-30T23:30:00Z") == "2026-11-30T23:00:00Z"
    assert since("2026-11-30T22:59:59Z") == "2026-11-29T23:00:00Z"
    # The day summer time starts: midnight was still at +01:00.
    assert since("2026-03-29T12:00:00Z") == "2026-03-28T23:00:00Z"
    assert (
        today_scope(
            ZoneInfo("Asia/Tokyo"), datetime.fromisoformat("2026-12-01T10:00:00Z")
        ).since
        == "2026-11-30T15:00:00Z"
    )


def test_today_lists_the_articles_published_today_one_row_per_story(run, app, asgi_get):
    async def body(db, headers):
        ids = day(db)
        set_state(db, ids["undated"], read_at=datetime.now(UTC))
        every = await get(app, asgi_get, headers, "/api/items?view=today")
        unread = await get(app, asgi_get, headers, "/api/items?view=today&unread=true")
        top = await get(app, asgi_get, headers, "/api/items?view=today&order=top")
        stream = await get(app, asgi_get, headers, "/api/items?view=stream")
        return ids, every, unread, top, stream

    ids, every, unread, top, stream = run(body)
    # Undated and future-dated articles count on the day they arrive; one
    # published before midnight or long ago keeps its own day.
    shown = {ids["today"], ids["undated"], ids["future"]}
    assert {row["id"] for row in every["items"]} == shown
    assert {row["id"] for row in unread["items"]} == shown - {ids["undated"]}
    # Top shows a story by its best-ranked member, here the newest.
    assert {row["id"] for row in top["items"]} == shown - {ids["today"]} | {ids["also"]}
    assert len(stream["items"]) == 5


def test_a_view_id_with_today_is_refused(run, app, asgi_get):
    async def body(db, headers):
        reply = await asgi_get(app, "/api/items?view=today&id=1", headers)
        return reply.status

    assert run(body) == 422


def test_mark_all_as_read_in_today_leaves_the_other_days(run, app, asgi_get):
    async def body(db, headers):
        ids = day(db)
        [seen_at] = db.execute(
            "SELECT first_seen_at FROM items WHERE id = ?", (ids["also"],)
        ).fetchone()
        reply = await asgi_get(
            app,
            "/api/items/mark-read",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps(
                {"view": "today", "up_to": encode_key(seen_at, ids["also"])}
            ).encode(),
        )
        assert reply.status == 200, reply.body
        read = {
            item_id
            for [item_id] in db.execute(
                "SELECT item_id FROM item_state WHERE read_at IS NOT NULL"
            )
        }
        return ids, read

    ids, read = run(body)
    assert read == {ids["today"], ids["undated"], ids["future"], ids["also"]}


def test_the_status_counts_today_s_unread_and_new_rows(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        add_item(db, source, 0, datetime.now(UTC), published=midnight())
        first = await get(app, asgi_get, headers, "/api/status")
        ids = day(db)
        set_state(db, ids["undated"], read_at=datetime.now(UTC))
        later = await get(
            app, asgi_get, headers, f"/api/status?since={first['newest']}"
        )
        return first, later

    first, later = run(body)
    assert (first["unread"]["today"], first["unread"]["stream"]) == (1, 1)
    # A story counts once; a read article leaves Unread but is still new.
    assert (later["unread"]["today"], later["unread"]["stream"]) == (3, 5)
    assert (later["new"]["today"], later["new"]["stream"]) == (3, 5)


def test_a_today_digest_takes_today_s_unread_articles(app, run, asgi_get):
    async def body(db, headers):
        ids = day(db)
        set_up_model(app, writer())
        estimate = await get(app, asgi_get, headers, "/api/digests/estimate?view=today")
        _, written = await post(app, asgi_get, headers, view="today")
        return ids, estimate, written

    ids, estimate, written = run(body)
    assert (estimate["articles"], estimate["stories"]) == (4, 3)
    digest = written[-1][1]["digest"]
    assert digest["scope"] == {"view": "today", "id": None, "name": ""}
    # One article per story, its best-ranked: the newest of the two.
    assert set(digest["items"]) == {ids["also"], ids["undated"], ids["future"]}
