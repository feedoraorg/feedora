# SPDX-License-Identifier: AGPL-3.0-only

"""Top: the list views best score first, then the articles without a score,
newest first (items/listing.py)."""

import json
import random
from datetime import timedelta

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

from feedora.core.db import transaction
from feedora.items.listing import decode_position, encode_key


def score(db, item_id, value):
    db.execute(
        "INSERT INTO item_scores (user_id, item_id, score, first_score, model_version)"
        " VALUES (1, ?, ?, ?, 0)",
        (item_id, value, value),
    )


async def page(app, asgi_get, headers, query):
    reply = await asgi_get(app, f"/api/items?{query}", headers)
    body = json.loads(reply.body)
    assert reply.status == 200, body
    return [row["id"] for row in body["items"]], body["next_cursor"]


async def every_page(app, asgi_get, headers, query):
    pages, cursor = [], None
    while True:
        found, cursor = await page(
            app, asgi_get, headers, query + (f"&cursor={cursor}" if cursor else "")
        )
        pages.append(found)
        if cursor is None:
            return pages


async def neighbors(app, asgi_get, headers, item_id, query):
    reply = await asgi_get(app, f"/api/items/{item_id}/neighbors?{query}", headers)
    body = json.loads(reply.body)
    assert reply.status == 200, body
    return tuple(body[side] and body[side]["id"] for side in ("previous", "next"))


def articles(db, n, source=None, start=0):
    """n articles a second apart, oldest first."""
    source = source or add_source(db)
    return [
        add_item(db, source, k, NOW + timedelta(seconds=k))
        for k in range(start, start + n)
    ]


def test_top_lists_best_score_first_then_the_unscored_newest_first(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 5)
        for item_id, value in zip(items, (0.2, 0.9, 0.5), strict=False):
            score(db, item_id, value)
        # Another user's scores don't count.
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO item_scores VALUES (?, ?, 0.99, 0.99, 0, 0)", (other, items[4])
        )
        return items, await every_page(app, asgi_get, headers, "view=stream&order=top")

    items, pages = run(body)
    assert pages == [[items[1], items[2], items[0], items[4], items[3]]]


def test_without_scores_top_is_latest(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 3)
        return items, await every_page(app, asgi_get, headers, "view=stream&order=top")

    items, pages = run(body)
    assert pages == [items[::-1]]


def test_top_pages_cross_equal_scores_and_into_the_unscored(run, app, asgi_get):
    """Equal scores are cut by id, so no row repeats or goes missing across a
    page, nor where the scored rows end."""

    async def body(db, headers):
        items = articles(db, 130)
        for item_id in items[:80]:
            score(db, item_id, 0.5)
        return items, await every_page(app, asgi_get, headers, "view=stream&order=top")

    items, pages = run(body)
    assert [len(found) for found in pages] == [50, 50, 30]
    assert [row for found in pages for row in found] == (items[79::-1] + items[:79:-1])


def test_top_keeps_the_view_and_unread(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        items = articles(db, 4, one) + articles(db, 1, other, 4)
        for item_id, value in zip(items, (0.1, 0.2, 0.3, 0.4, 0.9), strict=True):
            score(db, item_id, value)
        set_state(db, items[2], read_at=NOW)
        set_state(db, items[0], read_at=NOW)
        return items, [
            await every_page(app, asgi_get, headers, f"view=source&id={one}&order=top"),
            await every_page(
                app, asgi_get, headers, "view=stream&order=top&unread=true"
            ),
        ]

    items, found = run(body)
    assert found == [
        [[items[3], items[2], items[1], items[0]]],
        [[items[4], items[3], items[1]]],
    ]


def test_a_story_is_placed_by_its_best_ranked_member(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 5)
        first, _, best = items[:3]
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?, ?)",
            (first, *items[:3]),
        )
        for item_id, value in zip(items, (0.1, 0.5, 0.9, 0.7), strict=False):
            score(db, item_id, value)
        set_state(db, best, read_at=NOW)
        return items, [
            await every_page(app, asgi_get, headers, "view=stream&order=top"),
            # Read, the best member leaves Unread: the next best stands in.
            await every_page(
                app, asgi_get, headers, "view=stream&order=top&unread=true"
            ),
            await every_page(app, asgi_get, headers, "view=stream"),
        ]

    (first, second, best, alone, unscored), found = run(body)
    assert found == [
        [[best, alone, unscored]],
        [[alone, second, unscored]],
        [[unscored, alone, first]],
    ]


def test_small_views_are_ordered_the_same(run, app, asgi_get):
    """A source, topic or saved search with few of the articles is found from
    them rather than along the scores: the order stays Top's."""

    async def body(db, headers):
        crowd = articles(db, 30)
        few = add_source(db, "Few")
        mine = [
            add_item(db, few, 100 + n, NOW + timedelta(seconds=n), title=f"Rust {n}")
            for n in range(3)
        ]
        for item_id, value in zip(crowd + mine, [0.5] * 30 + [0.1, 0.8], strict=False):
            score(db, item_id, value)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Rust', '', '', 0.77) RETURNING id"
        ).fetchone()
        db.executemany(
            "INSERT INTO item_topics (item_id, topic_id, source)"
            " VALUES (?, ?, 'model')",
            [(item_id, topic) for item_id in mine],
        )
        [saved] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (1, 'Rust', 'rust', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        return mine, [
            await every_page(app, asgi_get, headers, f"{view}&order=top")
            for view in (
                f"view=source&id={few}",
                f"view=topic&id={topic}",
                f"view=saved&id={saved}",
            )
        ]

    mine, found = run(body)
    assert found == [[[mine[1], mine[0], mine[2]]]] * 3


def test_a_page_holding_both_kinds_resumes_among_the_unscored(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 120)
        for item_id in items[:30]:
            score(db, item_id, 0.5)
        first, cursor = await page(app, asgi_get, headers, "view=stream&order=top")
        rest = await every_page(
            app, asgi_get, headers, f"view=stream&order=top&cursor={cursor}"
        )
        return items, first, cursor, rest

    items, first, cursor, rest = run(body)
    assert first == items[29::-1] + items[:99:-1]
    # The page ended among the unscored: its cursor is a time.
    assert isinstance(decode_position(cursor, "cursor")[0], str)
    assert [row for found in rest for row in found] == items[99:29:-1]


def test_a_story_with_an_unscored_member_is_listed_once(run, app, asgi_get):
    """Its scored member stands for it; the unscored one isn't listed again
    among the unscored, in Top's list or its neighbors."""

    async def body(db, headers):
        items = articles(db, 4)
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?)",
            (items[0], items[0], items[3]),
        )
        score(db, items[0], 0.4)
        score(db, items[1], 0.6)
        query = "view=stream&order=top"
        return items, [
            await every_page(app, asgi_get, headers, query),
            await neighbors(app, asgi_get, headers, items[0], query),
            await neighbors(app, asgi_get, headers, items[2], query),
        ]

    items, found = run(body)
    assert found == [
        [[items[1], items[0], items[2]]],
        (items[1], items[2]),
        (items[0], None),
    ]


@pytest.mark.parametrize("scored", [True, False])
def test_a_page_says_when_the_ranking_changed_since_the_one_before(
    run, app, asgi_get, scored
):
    async def body(db, headers):
        items = articles(db, 60)
        for n, item in enumerate(items if scored else []):
            score(db, item, n / 100)

        async def read(cursor=""):
            path = f"/api/items?view=stream&order=top{cursor}"
            return json.loads((await asgi_get(app, path, headers)).body)

        first = await read()
        after = f"&cursor={first['next_cursor']}"
        same = await read(after)
        db.execute("DELETE FROM item_scores")
        for n, item in enumerate(items):
            score(db, item, 1 - n / 100)
        return first, same, await read(after), await read()

    first, same, changed, again = run(body)
    assert [page["reranked"] for page in (first, same, changed, again)] == [
        False,
        False,
        True,
        False,
    ]


def test_starred_ignores_top(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 3)
        for n, item_id in enumerate(items):
            score(db, item_id, 1 - n / 10)
            set_state(db, item_id, starred_at=NOW + timedelta(seconds=n))
        return items, await every_page(app, asgi_get, headers, "view=starred&order=top")

    items, pages = run(body)
    assert pages == [items[::-1]]


@pytest.mark.parametrize(
    "cursor",
    [
        "nonsense",
        encode_key(True, 1),
        encode_key(0.5, 2**64),
        encode_key(float("nan"), 1),
        encode_key(float("inf"), 1),
    ],
)
def test_a_wrong_top_cursor_is_refused(run, app, asgi_get, cursor):
    async def body(db, headers):
        reply = await asgi_get(
            app, f"/api/items?view=stream&order=top&cursor={cursor}", headers
        )
        return reply.status, json.loads(reply.body)

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_neighbors_follow_top_across_the_unscored(run, app, asgi_get):
    async def body(db, headers):
        items = articles(db, 4)
        score(db, items[0], 0.9)
        score(db, items[1], 0.3)
        get = lambda item_id: neighbors(  # noqa: E731
            app, asgi_get, headers, item_id, "view=stream&order=top"
        )
        # Top: items[0], items[1], then items[3], items[2] unscored.
        return items, [await get(item_id) for item_id in items]

    items, found = run(body)
    assert found == [
        (None, items[1]),
        (items[0], items[3]),
        (items[3], None),
        (items[1], items[2]),
    ]


@pytest.mark.timing
def test_top_answers_within_100_ms_on_50k_articles(run, app, asgi_get):
    async def body(db, headers):
        big, sparse = add_source(db, "Big"), add_source(db, "Sparse")
        fill_large(db, big, sparse)
        # Scored but the newest, not embedded yet; unread among both.
        rng = random.Random(1)
        with transaction(db):
            db.executemany(
                "INSERT INTO item_scores (user_id, item_id, score, first_score,"
                " model_version) VALUES (1, ?, ?, 0, 0)",
                ((n, rng.random()) for n in range(1, LARGE - 50)),
            )

        def following(query):
            """Requests the pages of `query` one after the other, from the first
            in each round."""
            cursor = None

            async def request(n):
                nonlocal cursor
                if n == 0:
                    cursor = None
                after = f"&cursor={cursor}" if cursor else ""
                _, cursor = await page(app, asgi_get, headers, query + after)

            return request

        timings = {}
        for view in (
            "view=stream",
            f"view=source&id={big}",
            f"view=source&id={sparse}",
            "view=today",
        ):
            for query in (view + "&order=top", view + "&order=top&unread=true"):
                timings[query] = await request_p95(following(query))
        return timings

    timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    assert all(p95 <= 0.1 for p95 in timings.values()), timings
