# SPDX-License-Identifier: AGPL-3.0-only

"""One row per story in the list views; opening a story reads it all."""

import json
from datetime import timedelta

from articles import NOW, add_item, add_source, hide, set_state, set_text

from feedora.core.db import db_time
from feedora.items.listing import encode_key

ORIGIN = "https://feedora.example.com"


def story(db, *items):
    """Puts the articles in one story, the first one's."""
    db.execute(
        f"UPDATE items SET cluster_id = ? WHERE id IN ({','.join('?' * len(items))})",
        (items[0], *items),
    )


def alone(db, *items):
    for item_id in items:
        db.execute("UPDATE items SET cluster_id = id WHERE id = ?", (item_id,))


def hours(n):
    return NOW + timedelta(hours=n)


async def rows(app, asgi_get, headers, query):
    """Every row of a view, page after page, as (id, story_others)."""
    found, cursor = [], None
    while True:
        reply = await asgi_get(
            app,
            f"/api/items?{query}" + (f"&cursor={cursor}" if cursor else ""),
            headers,
        )
        body = json.loads(reply.body)
        assert reply.status == 200, body
        found += [(row["id"], row["story_others"]) for row in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return found


def a_story(db):
    """A story over three sources, its first member the oldest, plus an
    article alone and one not matched yet."""
    one, two, three = (add_source(db, f"S{n}") for n in (1, 2, 3))
    first = add_item(db, one, 1, seen=hours(0))
    second = add_item(db, two, 2, seen=hours(1))
    third = add_item(db, three, 3, seen=hours(2))
    single = add_item(db, one, 4, seen=hours(3))
    waiting = add_item(db, two, 5, seen=hours(4))
    story(db, first, second, third)
    alone(db, single)
    return (one, two, three), (first, second, third, single, waiting)


def test_a_view_shows_a_story_once_by_its_first_member(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        return items, await rows(app, asgi_get, headers, "view=stream")

    (first, _, _, single, waiting), found = run(body)
    # Placed by its first member's own date, with the story's other 2 sources.
    assert found == [(waiting, 0), (single, 0), (first, 2)]


def test_a_source_view_shows_its_own_member_of_a_story(run, app, asgi_get):
    async def body(db, headers):
        (_, two, _), items = a_story(db)
        return items, await rows(app, asgi_get, headers, f"view=source&id={two}")

    (_, second, _, _, waiting), found = run(body)
    assert found == [(waiting, 0), (second, 2)]


def test_unread_shows_the_earliest_unread_member(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, second, third, _, _ = items
        set_state(db, first, read_at=NOW)
        stories = await rows(app, asgi_get, headers, "view=stream&unread=true")
        set_state(db, second, read_at=NOW)
        set_state(db, third, read_at=NOW)
        read = await rows(app, asgi_get, headers, "view=stream&unread=true")
        return items, stories, read

    (_, second, _, single, waiting), stories, read = run(body)
    assert stories == [(waiting, 0), (single, 0), (second, 2)]
    assert read == [(waiting, 0), (single, 0)]


def test_a_hidden_first_member_hands_the_row_to_the_next(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        hide(db, items[0])
        return items, await rows(app, asgi_get, headers, "view=stream")

    (_, second, _, single, waiting), found = run(body)
    # The hidden article's source no longer counts.
    assert found == [(waiting, 0), (single, 0), (second, 1)]


def test_a_saved_view_shows_a_story_once(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        _, second, third, single, _ = items
        for item_id in (second, third, single):
            set_text(db, item_id, "Kernel news")
        [saved] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (1, 'Kernel', 'kernel', ?) RETURNING id",
            (db_time(NOW),),
        ).fetchone()
        return items, await rows(app, asgi_get, headers, f"view=saved&id={saved}")

    (_, second, _, single, _), found = run(body)
    # Its first member doesn't match: the earliest that does stands for it.
    assert found == [(single, 0), (second, 2)]


def test_starred_keeps_every_starred_article(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, second = items[:2]
        set_state(db, first, starred_at=hours(5))
        set_state(db, second, starred_at=hours(6))
        return items, await rows(app, asgi_get, headers, "view=starred")

    (first, second, *_), found = run(body)
    assert found == [(second, 2), (first, 2)]


def test_pages_and_neighbors_walk_rows_across_a_story(run, app, asgi_get):
    """A story whose members fall on either side of a page edge: each row comes
    once, and Previous and Next skip the members that aren't rows."""

    async def body(db, headers):
        one, two = add_source(db, "One"), add_source(db, "Two")
        items = [add_item(db, one, n, seen=hours(n)) for n in range(60)]
        alone(db, *items)
        # The 5th newest leads a story with the 55th newest, on the next page.
        led, member = items[55], items[5]
        other = add_item(db, two, 100, seen=hours(5.5))
        story(db, led, member, other)
        found = await rows(app, asgi_get, headers, "view=stream")

        async def neighbors(item_id):
            reply = await asgi_get(
                app, f"/api/items/{item_id}/neighbors?view=stream", headers
            )
            body = json.loads(reply.body)
            return body["previous"]["id"], body["next"]["id"]

        return items, led, member, found, await neighbors(items[6])

    items, led, member, found, around = run(body)
    expected = [i for i in reversed(items) if i != member]
    assert [i for i, _ in found] == expected
    # Two other articles, one of them from its own source.
    assert dict(found)[led] == 2
    # items[6]'s older neighbor is items[4]: items[5] and `other` aren't rows.
    assert around == (items[7], items[4])


async def put_state(app, asgi_get, headers, item_id, body):
    reply = await asgi_get(
        app,
        f"/api/items/{item_id}/state",
        {**headers, "content-type": "application/json"},
        method="PUT",
        content=json.dumps(body).encode(),
    )
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def states(db):
    return dict(db.execute("SELECT item_id, read_via FROM item_state ORDER BY item_id"))


def test_opening_a_story_reads_its_members(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, second, third, _, _ = items
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
            " VALUES (1, ?, ?, 'manual')",
            (third, db_time(NOW)),
        )
        hidden = add_item(db, add_source(db, "S4"), 6)
        hide(db, hidden)
        story(db, first, hidden)
        await put_state(
            app, asgi_get, headers, second, {"read": True, "read_via": "open"}
        )
        return items, hidden, states(db)

    (first, second, third, _, _), hidden, opened = run(body)
    assert opened == {first: "cluster", second: "open", third: "manual"}
    assert hidden not in opened


def read_as(db, item_id, via):
    db.execute(
        "INSERT OR REPLACE INTO item_state (user_id, item_id, read_at, read_via)"
        " VALUES (1, ?, ?, ?)",
        (item_id, db_time(NOW), via),
    )


def test_marking_an_article_read_reads_its_story(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        _, second, third, single, _ = items
        read_as(db, third, "manual")
        await put_state(app, asgi_get, headers, single, {"read": True})
        await put_state(app, asgi_get, headers, second, {"read": True})
        return items, states(db)

    (first, second, third, single, _), marked = run(body)
    assert marked == {
        first: "cluster",
        second: "manual",
        third: "manual",
        single: "manual",
    }


def test_a_thumbs_down_reads_the_story_and_rates_one_article(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        second = items[1]
        await put_state(app, asgi_get, headers, second, {"feedback": -1})
        rated = dict(
            db.execute("SELECT item_id, feedback FROM item_state ORDER BY item_id")
        )
        return items, states(db), rated

    (first, second, third, _, _), read, rated = run(body)
    assert read == {first: "cluster", second: "manual", third: "cluster"}
    assert rated == {first: None, second: -1, third: None}


def test_marking_unread_gives_the_story_back(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, second, _, _, _ = items
        await put_state(app, asgi_get, headers, second, {"read": True})
        await put_state(app, asgi_get, headers, second, {"read": False})
        undone = states(db)
        await put_state(app, asgi_get, headers, second, {"read": True})
        # A member read with its story, marked unread, changes alone.
        await put_state(app, asgi_get, headers, first, {"read": False})
        return items, undone, states(db)

    (first, second, third, _, _), undone, alone = run(body)
    assert undone == {first: None, second: None, third: None}
    assert alone == {first: None, second: "manual", third: "cluster"}


def test_search_keeps_one_row_per_article(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        for item_id in items[:3]:
            set_text(db, item_id, "Kernel news")
        reply = await asgi_get(app, "/api/search?q=kernel", headers)
        return items, json.loads(reply.body)

    (first, second, third, *_), page = run(body)
    assert sorted((row["id"], row["story_others"]) for row in page["items"]) == [
        (first, 2),
        (second, 2),
        (third, 2),
    ]


async def status(app, asgi_get, headers, query=""):
    reply = await asgi_get(app, f"/api/status?{query}", headers)
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def test_the_counts_count_stories(run, app, asgi_get):
    async def body(db, headers):
        (one, two, three), items = a_story(db)
        first, second, _, single, _ = items
        # A second article of source two in the story.
        extra = add_item(db, two, 7, seen=hours(1.5))
        story(db, first, extra)
        for item_id in (first, second, extra, single):
            set_text(db, item_id, "Kernel news")
        [saved] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (1, 'Kernel', 'kernel', ?) RETURNING id",
            (db_time(NOW),),
        ).fetchone()
        # A topic over the same articles counts as the saved search does.
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Kernel', '', '', 0.77) RETURNING id"
        ).fetchone()
        db.executemany(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, ?)",
            [(i, topic, "model") for i in (first, second, extra, single)],
        )
        set_state(db, single, starred_at=NOW)
        set_state(db, second, starred_at=NOW)
        before = await status(app, asgi_get, headers)
        set_state(db, first, read_at=NOW)
        marker = encode_key(db_time(hours(0.5)), first)
        after = await status(app, asgi_get, headers, f"since={marker}")
        return (one, two, three), (saved, topic), before, after

    (one, two, three), (saved, topic), before, after = run(body)
    # The story, the article alone and the one not matched yet.
    assert before["unread"] == {
        "stream": 3,
        "today": 0,
        "sources": [
            {"id": one, "count": 2},
            {"id": two, "count": 2},
            {"id": three, "count": 1},
        ],
        "saved": [{"id": saved, "count": 2}],
        "topics": [{"id": topic, "count": 2}],
        "categories": [],
        "trends": [],
    }
    assert before["starred"] == 2
    # Read, its first member no longer counts; the story still does.
    assert after["unread"]["stream"] == 3
    assert after["unread"]["sources"][0] == {"id": one, "count": 1}
    # The new rows: the article alone and the one not matched yet. The story's
    # row stays its first member's, older than the marker, except in the
    # sources without it.
    assert after["new"] == {
        "stream": 2,
        "today": 0,
        "sources": [
            {"id": one, "count": 1},
            {"id": two, "count": 2},
            {"id": three, "count": 1},
        ],
        "saved": [{"id": saved, "count": 1}],
        "topics": [{"id": topic, "count": 1}],
        "categories": [],
        "trends": [],
    }


def test_undo_and_opening_again_leave_an_opened_story_read(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, _, third, _, _ = items
        reply = await asgi_get(
            app,
            "/api/items/mark-read",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps(
                {"view": "stream", "up_to": encode_key(db_time(hours(9)), 99)}
            ).encode(),
        )
        marked = json.loads(reply.body)["ids"]
        await put_state(
            app, asgi_get, headers, first, {"read": True, "read_via": "open"}
        )
        await asgi_get(
            app,
            "/api/items/mark-unread",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"ids": marked}).encode(),
        )
        after_undo = states(db)
        # Marked unread on purpose, a member stays so when the story is opened
        # again.
        await put_state(app, asgi_get, headers, third, {"read": False})
        await put_state(
            app, asgi_get, headers, first, {"read": True, "read_via": "open"}
        )
        return items, after_undo, states(db)

    (first, second, third, single, waiting), after_undo, reopened = run(body)
    assert after_undo == {
        first: "open",
        second: "cluster",
        third: "cluster",
        single: None,
        waiting: None,
    }
    assert reopened[third] is None


def test_the_reader_lists_the_articles_of_the_story(run, app, asgi_get):
    async def body(db, headers):
        (one, two, _), items = a_story(db)
        set_state(db, items[1], read_at=NOW)
        reply = await asgi_get(app, f"/api/items/{items[2]}", headers)
        return (one, two), items, json.loads(reply.body)["story"]

    (one, two), (first, second, *_), story = run(body)
    assert story == [
        {
            "id": first,
            "title": "A1",
            "first_seen_at": db_time(hours(0)),
            "read": False,
            "sources": [{"id": one, "title": "S1"}],
        },
        {
            "id": second,
            "title": "A2",
            "first_seen_at": db_time(hours(1)),
            "read": True,
            "sources": [{"id": two, "title": "S2"}],
        },
    ]


def test_marking_unread_leaves_a_story_read_through_another_article(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        first, second, _, _, _ = items
        await put_state(
            app, asgi_get, headers, first, {"read": True, "read_via": "open"}
        )
        # Read with the story, then opened, then marked unread.
        await put_state(
            app, asgi_get, headers, second, {"read": True, "read_via": "open"}
        )
        answer = await put_state(app, asgi_get, headers, second, {"read": False})
        return items, answer, states(db)

    (first, second, third, _, _), answer, after = run(body)
    assert answer["story_changed"] == []
    assert after == {first: "open", second: None, third: "cluster"}


def test_the_answer_names_the_story_articles_it_changed(run, app, asgi_get):
    async def body(db, headers):
        _, items = a_story(db)
        second, waiting = items[1], items[4]
        read = await put_state(app, asgi_get, headers, second, {"read": True})
        unread = await put_state(app, asgi_get, headers, second, {"read": False})
        # Not in a story yet: alone.
        lone = await put_state(app, asgi_get, headers, waiting, {"read": True})
        return items, read, unread, lone

    (first, _, third, _, _), read, unread, lone = run(body)
    assert read["story_changed"] == [first, third]
    assert unread["story_changed"] == [first, third]
    assert lone["story_changed"] == []
