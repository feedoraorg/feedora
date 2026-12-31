# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from datetime import timedelta
from unittest.mock import ANY

import pytest
from articles import (
    NOW,
    add_item,
    add_source,
    fill_large,
    hide,
    request_p95,
    set_state,
)

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time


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
        db.execute(
            "UPDATE items SET content_from = 'none', published_at = ? WHERE id = ?",
            ("2026-10-31T08:00:00Z", old),
        )
        db.execute("UPDATE items SET lang = 'fr' WHERE id = ?", (shared,))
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
                "sources": [{"id": 1, "title": "Hacker News", "sender": None}],
                "published_at": None,
                "first_seen_at": "2026-11-01T10:00:00Z",
                "listed_at": "2026-11-01T10:00:00Z",
                "read": False,
                "starred": False,
                "picked": False,
                "label": "pdf",
                "story_others": 0,
                "picture": None,
                "lang": None,
            },
            {
                "id": 2,
                "title": "A2",
                "url": "https://example.com/shared",
                "sources": [
                    {"id": 2, "title": "The blog", "sender": None},
                    {"id": 1, "title": "Hacker News", "sender": None},
                ],
                "published_at": None,
                "first_seen_at": "2026-11-01T10:00:00Z",
                "listed_at": "2026-11-01T10:00:00Z",
                "read": True,
                "starred": True,
                "picked": False,
                "label": None,
                "story_others": 0,
                "picture": None,
                "lang": "fr",
            },
            {
                "id": 1,
                "title": "A1",
                "url": "https://example.com/1",
                "sources": [{"id": 2, "title": "The blog", "sender": None}],
                "published_at": "2026-10-31T08:00:00Z",
                "first_seen_at": "2026-11-01T09:00:00Z",
                "listed_at": "2026-11-01T09:00:00Z",
                "read": False,
                "starred": False,
                "picked": False,
                "label": "title_only",
                "story_others": 0,
                "picture": None,
                "lang": None,
            },
        ],
        "next_cursor": None,
        "newest": ANY,
        "reranked": False,
        "definition": None,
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


def test_oldest_first_pages_the_other_way_and_ends_with_new_arrivals(
    run, app, asgi_get
):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        for n in range(60):
            add_item(db, one if n % 3 else other, n, NOW + timedelta(seconds=n // 7))
        query = "view=stream&order=oldest"
        first, cursor = await ids(app, asgi_get, headers, query)
        # Arrived meanwhile: at the end, where the paging reaches them.
        add_item(db, one, 60, NOW + timedelta(minutes=5))
        rest = await all_pages(app, asgi_get, headers, f"{query}&cursor={cursor}")
        source = await all_pages(
            app, asgi_get, headers, f"view=source&id={other}&order=oldest"
        )
        return first, rest, source

    first, rest, source = run(body)
    assert first + [n for page in rest for n in page] == list(range(1, 62))
    assert source == [[n for n in range(1, 61) if (n - 1) % 3 == 0]]


def test_latest_interleaves_the_sources_by_publication_date_capped_at_arrival(
    run, app, asgi_get
):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        later = NOW + timedelta(minutes=30)
        # Two fetches, one per source, each a block of arrivals.
        a9 = add_item(db, one, 1, NOW, published=NOW - timedelta(hours=1))
        a7 = add_item(db, one, 2, NOW, published=NOW - timedelta(hours=3))
        b8 = add_item(db, other, 3, later, published=NOW - timedelta(hours=2))
        undated = add_item(db, other, 4, later)
        # A date after the arrival counts as the arrival.
        future = add_item(db, other, 5, later, published=NOW + timedelta(days=1))
        newest = await all_pages(app, asgi_get, headers, "view=stream")
        oldest = await all_pages(app, asgi_get, headers, "view=stream&order=oldest")
        return [a9, a7, b8, undated, future], newest, oldest

    (a9, a7, b8, undated, future), newest, oldest = run(body)
    assert newest == [[future, undated, a9, b8, a7]]
    assert oldest == [[a7, b8, a9, undated, future]]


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
        "view=stream&order=up",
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


def test_hidden_articles_are_in_no_view(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        shown = add_item(db, source, 1)
        hidden = add_item(db, source, 2, NOW + timedelta(minutes=1))
        set_state(db, shown, starred_at=NOW)
        set_state(db, hidden, starred_at=NOW)
        hide(db, hidden)
        return shown, [
            await ids(app, asgi_get, headers, query)
            for query in (
                "view=stream",
                "view=stream&unread=true",
                f"view=source&id={source}",
                "view=starred",
            )
        ]

    shown, views = run(body)
    assert views == [([shown], None)] * 4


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


@pytest.mark.timing
def test_each_view_answers_within_100_ms_on_50k_articles(run, app, asgi_get):
    """The acceptance bound, on the slowest shapes: a source holding nearly every
    article, a sparse one, and Unread with nothing unread past the first page."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)

        def following(query):
            """Requests the pages of `query` one after the other, from the first
            in each round."""
            cursor = None

            async def request(n):
                nonlocal cursor
                if n == 0:
                    cursor = None
                after = f"&cursor={cursor}" if cursor else ""
                _, cursor = await ids(app, asgi_get, headers, query + after)

            return request

        timings = {}
        for view in (
            "view=stream",
            f"view=source&id={big}",
            f"view=source&id={sparse}",
            "view=starred",
            "view=today",
        ):
            for query in (view, view + "&unread=true"):
                timings[query] = await request_p95(following(query), 40)
        return timings

    timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    assert all(p95 <= 0.1 for p95 in timings.values()), timings


async def neighbors(app, asgi_get, headers, item_id, query):
    reply = await asgi_get(app, f"/api/items/{item_id}/neighbors?{query}", headers)
    body = json.loads(reply.body)
    assert reply.status == 200, body
    return tuple(body[side] and body[side]["id"] for side in ("previous", "next"))


def test_an_articles_neighbors_follow_its_view_and_order(run, app, asgi_get):
    """Previous and Next of an article opened by its URL, which the loaded list
    may not hold: read in an Unread view, or pages away."""

    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        items = [add_item(db, one, n, NOW + timedelta(seconds=n)) for n in range(6)]
        elsewhere = add_item(db, other, 50, NOW + timedelta(seconds=3, milliseconds=1))
        set_state(db, items[2], read_at=NOW)
        set_state(db, items[3], read_at=NOW, starred_at=NOW + timedelta(seconds=3))
        hide(db, items[4])
        for n in (1, 5):
            set_state(db, items[n], starred_at=NOW + timedelta(seconds=n))
        get = lambda item_id, query: neighbors(app, asgi_get, headers, item_id, query)  # noqa: E731
        return (
            items,
            elsewhere,
            [
                # Newest first: previous is the newer one; hidden ones are skipped.
                await get(items[3], "view=stream"),
                await get(items[3], "view=stream&order=oldest"),
                # A read article in Unread still has the unread ones around it.
                await get(items[3], "view=stream&unread=true"),
                await get(items[3], f"view=source&id={one}"),
                await get(items[0], "view=stream"),
                await get(items[3], "view=starred"),
                # Not starred: nothing to step to in Starred.
                await get(items[2], "view=starred"),
            ],
        )

    items, elsewhere, found = run(body)
    assert found == [
        (elsewhere, items[2]),
        (items[2], elsewhere),
        (elsewhere, items[1]),
        (items[5], items[2]),
        (items[1], None),
        (items[5], items[1]),
        (None, None),
    ]


def test_the_neighbors_of_an_unknown_article_are_not_found(run, app, asgi_get):
    async def body(db, headers):
        return await asgi_get(app, "/api/items/999/neighbors?view=stream", headers)

    assert run(body).status == 404


def test_picked_lists_picked_articles_read_or_not_by_pick_time(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, NOW + timedelta(seconds=n)) for n in range(5)]
        set_state(db, items[1], read_at=NOW)
        for n, item_id in enumerate(items[:3]):
            db.execute(
                "INSERT INTO item_state (user_id, item_id, picked_at) VALUES (1, ?, ?)"
                " ON CONFLICT (user_id, item_id)"
                " DO UPDATE SET picked_at = excluded.picked_at",
                (item_id, db_time(NOW + timedelta(minutes=n))),
            )
        newest, _ = await ids(app, asgi_get, headers, "view=picked")
        oldest, _ = await ids(app, asgi_get, headers, "view=picked&order=oldest")
        # Picked has no Top: by pick time, newest first.
        top, _ = await ids(app, asgi_get, headers, "view=picked&order=top")
        # Every list's rows say which are picked.
        _, stream = await get(app, asgi_get, headers, "view=stream")
        flags = {row["id"]: row["picked"] for row in stream["items"]}
        return items, newest, oldest, top, flags

    items, newest, oldest, top, flags = run(body)
    assert [flags[item] for item in items] == [True, True, True, False, False]
    assert newest == [items[2], items[1], items[0]]
    assert oldest == [items[0], items[1], items[2]]
    assert top == newest
