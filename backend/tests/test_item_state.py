# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import timedelta

import pytest
from articles import NOW, add_item, add_source, hide, set_state

from feedora.core.db import db_time
from feedora.items.listing import encode_key

ORIGIN = "https://feedora.example.com"


async def send(app, asgi_get, headers, method, path, body):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode(),
    )
    return reply.status, json.loads(reply.body) if reply.body else None


def state_of(db, item_id):
    row = db.execute(
        "SELECT read_at, read_via, starred_at, feedback, feedback_at, read_seconds,"
        " read_seconds_at, learned_seconds FROM item_state WHERE item_id = ?",
        (item_id,),
    ).fetchone()
    names = "read_at read_via starred_at feedback feedback_at read_seconds"
    return (
        dict(
            zip(
                [*names.split(), "read_seconds_at", "learned_seconds"], row, strict=True
            )
        )
        if row
        else None
    )


def change(run, app, asgi_get, *bodies, before=None):
    """Sends each state change to one article in turn. Returns each answer and
    the stored state after each."""

    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        if before:
            before(db, item_id)
        results = []
        for change in bodies:
            reply = await send(
                app, asgi_get, headers, "PUT", f"/api/items/{item_id}/state", change
            )
            results.append((*reply, state_of(db, item_id)))
        return results

    return run(body)


def test_opening_marks_an_article_read(run, app, asgi_get):
    [(status, answer, state)] = change(
        run, app, asgi_get, {"read": True, "read_via": "open"}
    )
    assert status == 200
    assert answer == {
        "read": True,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": None,
        "story_changed": [],
    }
    assert state["read_via"] == "open"
    assert state["read_at"] is not None


def test_marking_read_twice_keeps_the_first_time_and_an_open_wins(run, app, asgi_get):
    [manual, again, opened, manual_after] = change(
        run,
        app,
        asgi_get,
        {"read": True},
        {"read": True},
        {"read": True, "read_via": "open"},
        {"read": True, "read_via": "manual"},
    )
    assert manual[2]["read_via"] == "manual"
    assert again[2] == manual[2]
    assert opened[2] == {**manual[2], "read_via": "open"}
    assert manual_after[2] == opened[2]


def test_marking_read_by_hand_keeps_it_read_through_an_undo(run, app, asgi_get):
    def before(db, item_id):
        set_state(db, item_id, read_at=NOW)
        db.execute("UPDATE item_state SET read_via = 'bulk'")

    [(_, _, state)] = change(run, app, asgi_get, {"read": True}, before=before)
    assert (state["read_at"], state["read_via"]) == (db_time(NOW), "manual")


def test_marking_unread_clears_the_read_state_only(run, app, asgi_get):
    def before(db, item_id):
        set_state(db, item_id, read_at=NOW, starred_at=NOW)
        db.execute("UPDATE item_state SET read_via = 'open', read_seconds = 40")

    [(status, answer, state)] = change(
        run, app, asgi_get, {"read": False}, before=before
    )
    assert status == 200
    assert answer == {
        "read": False,
        "starred": True,
        "picked": False,
        "picked_at": None,
        "feedback": None,
        "story_changed": [],
    }
    assert (state["read_at"], state["read_via"]) == (None, None)
    assert (state["starred_at"], state["read_seconds"]) == (db_time(NOW), 40)


def test_starring_keeps_the_first_star_time_and_unstarring_clears_it(
    run, app, asgi_get
):
    [star, again, unstar] = change(
        run, app, asgi_get, {"starred": True}, {"starred": True}, {"starred": False}
    )
    assert star[1] == {
        "read": False,
        "starred": True,
        "picked": False,
        "picked_at": None,
        "feedback": None,
        "story_changed": [],
    }
    assert star[2]["starred_at"] is not None
    assert again[2] == star[2]
    assert unstar[1]["starred"] is False
    assert unstar[2]["starred_at"] is None


def test_a_star_never_marks_read(run, app, asgi_get):
    [(_, answer, state)] = change(run, app, asgi_get, {"starred": True})
    assert answer["read"] is False
    assert state["read_at"] is None


def test_a_thumbs_up_leaves_an_unread_article_unread(run, app, asgi_get):
    [(_, answer, state)] = change(run, app, asgi_get, {"feedback": 1})
    assert answer == {
        "read": False,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": 1,
        "story_changed": [],
    }
    assert state["feedback_at"] is not None
    assert state["read_at"] is None


def test_a_thumbs_down_also_marks_an_unread_article_read(run, app, asgi_get):
    [(_, answer, state)] = change(run, app, asgi_get, {"feedback": -1})
    assert answer == {
        "read": True,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": -1,
        "story_changed": [],
    }
    assert state["read_via"] == "manual"
    assert state["read_at"] == state["feedback_at"]


def test_a_thumbs_down_keeps_how_a_read_article_was_read(run, app, asgi_get):
    def before(db, item_id):
        set_state(db, item_id, read_at=NOW - timedelta(minutes=5))
        db.execute("UPDATE item_state SET read_via = 'open'")

    [(_, _, state)] = change(run, app, asgi_get, {"feedback": -1}, before=before)
    assert (state["read_at"], state["read_via"]) == (
        db_time(NOW - timedelta(minutes=5)),
        "open",
    )


def test_undoing_a_thumbs_down_with_mark_unread(run, app, asgi_get):
    [_, (_, answer, state)] = change(
        run, app, asgi_get, {"feedback": -1}, {"feedback": None, "read": False}
    )
    assert answer == {
        "read": False,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": None,
        "story_changed": [],
    }
    assert (state["read_at"], state["feedback"], state["feedback_at"]) == (
        None,
        None,
        None,
    )


def test_feedback_switches_and_keeps_its_time_when_unchanged(run, app, asgi_get):
    [down, same, up, back] = change(
        run,
        app,
        asgi_get,
        {"feedback": -1},
        {"feedback": -1},
        {"feedback": 1},
        {"feedback": None},
    )
    assert same[2] == down[2]
    assert up[1] == {
        "read": True,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": 1,
        "story_changed": [],
    }
    assert back[1]["feedback"] is None
    assert back[2]["feedback_at"] is None
    # Taking 👍 back leaves the article read.
    assert back[2]["read_at"] == down[2]["read_at"]


def test_a_change_that_changes_nothing_writes_no_row(run, app, asgi_get):
    [(status, answer, state)] = change(
        run, app, asgi_get, {"read": False, "starred": False, "feedback": None}
    )
    assert status == 200
    assert answer == {
        "read": False,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": None,
        "story_changed": [],
    }
    assert state is None


@pytest.mark.parametrize(
    "body",
    [
        {"read": "yes"},
        {"starred": 1},
        {"feedback": 0},
        {"feedback": "1"},
        {"read_via": "cluster", "read": True},
        {"read_via": "open"},
        {"read_via": "open", "read": False},
        {"starred": True, "extra": 1},
    ],
)
def test_a_wrong_change_is_refused(run, app, asgi_get, body):
    [(status, problem, state)] = change(run, app, asgi_get, body)
    assert (status, problem["code"]) == (422, "validation_error")
    assert state is None


def test_the_state_of_an_unknown_article_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        return await send(
            app, asgi_get, headers, "PUT", "/api/items/9/state", {"read": True}
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_state_changes_need_feedoras_origin(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        return await send(
            app,
            asgi_get,
            {**headers, "origin": "https://evil.example.com"},
            "PUT",
            f"/api/items/{item_id}/state",
            {"read": True},
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (403, "origin_refused")


def test_state_is_kept_per_user(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        set_state(db, item_id, read_at=NOW, starred_at=NOW, user_id=other)
        reply = await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"/api/items/{item_id}/state",
            {"feedback": 1},
        )
        rows = db.execute(
            "SELECT user_id, read_at IS NOT NULL, starred_at IS NOT NULL, feedback"
            " FROM item_state ORDER BY user_id"
        ).fetchall()
        return reply, rows

    (_, answer), rows = run(body)
    assert answer == {
        "read": False,
        "starred": False,
        "picked": False,
        "picked_at": None,
        "feedback": 1,
        "story_changed": [],
    }
    assert rows == [(1, 0, 0, 1), (2, 1, 1, None)]


# Mark all as read and its Undo


async def mark_read(app, asgi_get, headers, **body):
    return await send(app, asgi_get, headers, "POST", "/api/items/mark-read", body)


def marker(db, item_id):
    """The `newest` marker a list gave while `item_id` was the newest article."""
    [seen_at] = db.execute(
        "SELECT first_seen_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    return encode_key(seen_at, item_id)


def read_items(db):
    rows = db.execute(
        "SELECT item_id, read_via FROM item_state WHERE read_at IS NOT NULL"
        " ORDER BY item_id"
    )
    return dict(rows.fetchall())


def test_mark_all_read_marks_the_unread_articles_up_to_the_marker(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, NOW + timedelta(seconds=n)) for n in range(6)]
        set_state(db, items[1], read_at=NOW)
        db.execute("UPDATE item_state SET read_via = 'open'")
        # Starred but unread: marked too.
        set_state(db, items[2], starred_at=NOW)
        # items[4] and items[5] arrived after the user's view was loaded.
        reply = await mark_read(
            app, asgi_get, headers, view="stream", up_to=marker(db, items[3])
        )
        return items, reply, read_items(db)

    items, (status, answer), read = run(body)
    assert status == 200
    assert answer["ids"] == [items[0], items[2], items[3]]
    assert read == {
        items[0]: "bulk",
        items[1]: "open",
        items[2]: "bulk",
        items[3]: "bulk",
    }


def test_mark_all_read_leaves_hidden_articles_alone(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        hidden = add_item(db, source, 1)
        shown = add_item(db, source, 2, NOW + timedelta(seconds=1))
        hide(db, hidden)
        reply = await mark_read(
            app, asgi_get, headers, view="stream", up_to=marker(db, shown)
        )
        return shown, reply, read_items(db)

    shown, (status, answer), read = run(body)
    assert (status, answer["ids"]) == (200, [shown])
    assert read == {shown: "bulk"}


def test_mark_all_read_in_a_source_leaves_other_sources_unread(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        mine = add_item(db, one, 1)
        shared = add_item(db, one, 2)
        add_item(db, other, 3, url="https://example.com/2")
        add_item(db, other, 4)
        reply = await mark_read(
            app, asgi_get, headers, view="source", id=one, up_to=marker(db, shared)
        )
        return [mine, shared], reply, read_items(db)

    mine, (_, answer), read = run(body)
    assert answer["ids"] == mine
    assert sorted(read) == mine


@pytest.mark.parametrize("view", ["saved", "topic"])
def test_mark_all_read_refuses_a_list_edited_since_it_was_loaded(
    run, app, asgi_get, view
):
    """The new words match as many articles: only what the list looks for tells
    them from the ones the user saw."""

    async def body(db, headers):
        source = add_source(db)
        seen = add_item(db, source, 1, title="Solar panels")
        unseen = add_item(db, source, 2, title="Wind farms")
        if view == "saved":
            db.execute(
                "INSERT INTO saved_searches (id, user_id, name, query, created_at)"
                " VALUES (1, 1, 'Energy', 'solar', '2026-11-01T00:00:00Z')"
            )
            edit = "UPDATE saved_searches SET query = 'wind'"
        else:
            db.execute(
                "INSERT INTO topics (id, user_id, name, description, keywords,"
                " threshold) VALUES (1, 1, 'Energy', '', 'solar', 0.5)"
            )
            db.execute(
                "INSERT INTO item_topics (item_id, topic_id, source)"
                " VALUES (?, 1, 'user')",
                (seen,),
            )
            edit = "UPDATE topics SET keywords = 'wind'"
        path = f"/api/items?view={view}&id=1"
        page = json.loads((await asgi_get(app, path, headers)).body)
        loaded = {
            "view": view,
            "id": 1,
            "up_to": page["newest"],
            "definition": page["definition"],
        }
        db.execute(edit)
        refused = await mark_read(app, asgi_get, headers, **loaded)
        nothing = read_items(db)
        page = json.loads((await asgi_get(app, path, headers)).body)
        loaded["definition"] = page["definition"]
        status, marked = await mark_read(app, asgi_get, headers, **loaded)
        return refused, nothing, status, marked["ids"], [seen, unseen]

    (status, problem), nothing, again, marked, (seen, unseen) = run(body)
    assert (status, problem["code"]) == (409, "view_changed")
    assert nothing == {}
    assert (again, marked) == (200, [unseen if view == "saved" else seen])


def test_mark_all_read_in_starred_marks_what_arrived_up_to_the_marker(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, NOW + timedelta(seconds=n)) for n in range(5)]
        # Starred in another order than they arrived; items[4] arrived after
        # the user's view was loaded, items[1] isn't starred.
        for item_id, minutes in [(items[4], 1), (items[0], 2), (items[3], 3)]:
            set_state(db, item_id, starred_at=NOW + timedelta(minutes=minutes))
        set_state(db, items[2], starred_at=NOW + timedelta(minutes=9))
        reply = await mark_read(
            app, asgi_get, headers, view="starred", up_to=marker(db, items[3])
        )
        return items, reply, read_items(db)

    items, (_, answer), read = run(body)
    assert answer["ids"] == [items[0], items[2], items[3]]
    assert read == dict.fromkeys(answer["ids"], "bulk")


def test_mark_all_read_takes_only_markers_feedora_gave(run, app, asgi_get):
    async def body(db, headers):
        add_item(db, add_source(db), 1)
        return await mark_read(
            app, asgi_get, headers, view="stream", up_to="not-a-marker"
        ), read_items(db)

    (status, problem), read = run(body)
    assert (status, problem["code"]) == (422, "validation_error")
    assert read == {}


def test_mark_all_read_with_nothing_unread_marks_nothing(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        set_state(db, item_id, read_at=NOW)
        return await mark_read(
            app, asgi_get, headers, view="stream", up_to=marker(db, item_id)
        )

    status, answer = run(body)
    assert (status, answer["ids"]) == (200, [])


@pytest.mark.parametrize(
    "body",
    [
        {"view": "source", "up_to": "WyIyMDI2IiwxXQ"},
        {"view": "stream", "id": 1, "up_to": "WyIyMDI2IiwxXQ"},
        {"view": "stream"},
        {"view": "stream", "up_to": 1},
    ],
)
def test_a_wrong_mark_all_read_is_refused(run, app, asgi_get, body):
    async def body_(db, headers):
        add_item(db, add_source(db), 1)
        reply = await mark_read(app, asgi_get, headers, **body)
        return reply, read_items(db)

    (status, problem), read = run(body_)
    assert (status, problem["code"]) == (422, "validation_error")
    assert read == {}


def test_mark_all_read_in_an_unknown_source_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        return await mark_read(
            app, asgi_get, headers, view="source", id=9, up_to="WyIyMDI2IiwxXQ"
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_undo_marks_unread_what_mark_all_read_marked(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(4)]
        set_state(db, items[0], read_at=NOW)
        db.execute("UPDATE item_state SET read_via = 'manual'")
        _, marked = await mark_read(
            app, asgi_get, headers, view="stream", up_to=marker(db, items[-1])
        )
        # Opened before the Undo: stays read.
        await send(
            app,
            asgi_get,
            headers,
            "PUT",
            f"/api/items/{items[1]}/state",
            {"read": True, "read_via": "open"},
        )
        # Ids Mark all as read didn't mark are left alone.
        undo = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/items/mark-unread",
            {**marked, "ids": [*marked["ids"], items[0], 999]},
        )
        return items, marked, undo, read_items(db)

    items, marked, (status, answer), read = run(body)
    assert marked["ids"] == items[1:]
    assert status == 200
    assert answer == {"ids": items[2:]}
    assert read == {items[0]: "manual", items[1]: "open"}


def test_undo_leaves_what_another_mark_all_as_read_marked(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(1, 3)]
        up_to = marker(db, items[-1])
        _, marked = await mark_read(app, asgi_get, headers, view="stream", up_to=up_to)
        # The first is unread again, then marked with others on another device.
        db.execute(
            "UPDATE item_state SET read_at = '2026-11-02T08:00:00Z' WHERE item_id = ?",
            (items[0],),
        )
        path = "/api/items/mark-unread"
        undo = await send(app, asgi_get, headers, "POST", path, marked)
        without = {"ids": marked["ids"]}
        untimed = await send(app, asgi_get, headers, "POST", path, without)
        # A time that UTC has no year for.
        late = without | {"read_at": "9999-12-31T23:59:59-12:00"}
        too_late = await send(app, asgi_get, headers, "POST", path, late)
        return items, undo, (untimed[0], too_late[0]), read_items(db)

    items, undo, refused, read = run(body)
    assert undo == (200, {"ids": [items[1]]})
    assert refused == (422, 422)
    assert read == {items[0]: "bulk"}


# Reading time


async def add_time(app, asgi_get, headers, item_id, seconds):
    return await send(
        app,
        asgi_get,
        headers,
        "POST",
        f"/api/items/{item_id}/reading-time",
        {"seconds": seconds},
    )


def test_reading_time_adds_up_without_marking_read(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        first = await add_time(app, asgi_get, headers, item_id, 25)
        second = await add_time(app, asgi_get, headers, item_id, 40)
        return first, second, state_of(db, item_id)

    first, second, state = run(body)
    assert first == second == (204, None)
    assert state["read_seconds"] == state["learned_seconds"] == 65
    assert state["read_seconds_at"] is not None
    assert state["read_at"] is None


def test_reading_time_keeps_the_rest_of_the_state(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        set_state(db, item_id, read_at=NOW, starred_at=NOW)
        await add_time(app, asgi_get, headers, item_id, 30)
        return state_of(db, item_id)

    state = run(body)
    assert (state["read_at"], state["starred_at"]) == (db_time(NOW), db_time(NOW))
    assert state["read_seconds"] == 30


@pytest.mark.parametrize("seconds", [0, -5, 86_401, 1.5])
def test_a_wrong_reading_time_is_refused(run, app, asgi_get, seconds):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        return await add_time(app, asgi_get, headers, item_id, seconds), state_of(
            db, item_id
        )

    (status, problem), state = run(body)
    assert (status, problem["code"]) == (422, "validation_error")
    assert state is None


def test_reading_time_for_an_unknown_article_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        return await add_time(app, asgi_get, headers, 9, 30)

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_picking_keeps_the_first_pick_time_and_unpicking_clears_it(run, app, asgi_get):
    def picked_at(db, item_id):
        return db.execute(
            "SELECT picked_at FROM item_state WHERE item_id = ?", (item_id,)
        ).fetchone()[0]

    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        path = f"/api/items/{item_id}/state"
        replies = []
        for change in ({"picked": True}, {"picked": True}, {"picked": False}):
            reply = await send(app, asgi_get, headers, "PUT", path, change)
            replies.append((*reply, picked_at(db, item_id), state_of(db, item_id)))
        return replies

    pick, again, unpick = run(body)
    assert pick[1] == {
        "read": False,
        "starred": False,
        "picked": True,
        "picked_at": pick[2],
        "feedback": None,
        "story_changed": [],
    }
    assert pick[2] is not None and again[2] == pick[2]
    # No read state, star or feedback: a pick is no ranking signal.
    assert (pick[3]["read_at"], pick[3]["starred_at"], pick[3]["feedback"]) == (
        None,
        None,
        None,
    )
    assert unpick[1]["picked"] is False and unpick[2] is None


def test_clear_picks_unpicks_every_article_of_the_user_only(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(1, 4)]
        set_state(db, items[2], read_at=NOW)
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " VALUES (?, ?, '2026-11-01T09:00:00Z') ON CONFLICT (user_id, item_id)"
            " DO UPDATE SET picked_at = excluded.picked_at",
            [(1, items[0]), (1, items[2]), (other, items[1])],
        )
        reply = await send(app, asgi_get, headers, "POST", "/api/items/clear-picks", {})
        left = db.execute(
            "SELECT user_id, item_id FROM item_state WHERE picked_at IS NOT NULL"
        ).fetchall()
        read = state_of(db, items[2])["read_at"]
        return items, other, reply, left, read

    items, other, reply, left, read = run(body)
    at = "2026-11-01T09:00:00Z"
    assert reply == (
        200,
        {
            "picks": [
                {"id": items[0], "picked_at": at},
                {"id": items[2], "picked_at": at},
            ]
        },
    )
    assert left == [(other, items[1])]
    assert read is not None


def test_undo_of_clear_picks_restores_each_pick_time(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(1, 5)]
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, picked_at) VALUES (1, ?, ?)",
            [(items[0], "2026-11-01T09:00:00Z"), (items[1], "2026-11-01T09:05:00Z")],
        )
        cleared = await send(
            app, asgi_get, headers, "POST", "/api/items/clear-picks", {}
        )
        # Picked again meanwhile: that newer pick stays.
        db.execute(
            "UPDATE item_state SET picked_at = '2026-11-02T08:00:00Z'"
            " WHERE item_id = ?",
            (items[1],),
        )
        picks = [
            *cleared[1]["picks"],
            # A time ahead of now is taken as now; a gone article is left out.
            {"id": items[2], "picked_at": "2999-01-01T00:00:00Z"},
            {"id": 999_999, "picked_at": "2026-11-01T09:00:00Z"},
        ]
        reply = await send(
            app, asgi_get, headers, "POST", "/api/items/restore-picks", {"picks": picks}
        )
        times = db.execute(
            "SELECT item_id, picked_at FROM item_state WHERE picked_at IS NOT NULL"
            " ORDER BY item_id"
        ).fetchall()
        bad = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/items/restore-picks",
            {"picks": [{"id": items[3], "picked_at": "2026-11-01T09:00:00"}]},
        )
        ancient = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/items/restore-picks",
            {"picks": [{"id": items[3], "picked_at": "0001-01-01T00:00:00+01:00"}]},
        )
        return items, reply, times, (bad, ancient)

    items, reply, times, bad = run(body)
    assert reply == (200, {"ids": [items[0], items[2]]})
    assert times[:2] == [
        (items[0], "2026-11-01T09:00:00Z"),
        (items[1], "2026-11-02T08:00:00Z"),
    ]
    assert times[2][0] == items[2] and times[2][1] < "2999"
    # A time without its zone is no time, nor one before any pick.
    assert [answer[0] for answer in bad] == [422, 422]


def test_cancel_of_pick_articles_puts_the_picks_back_as_they_were(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(1, 6)]
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " VALUES (?, ?, '2026-11-01T09:00:00Z')",
            (other, items[2]),
        )
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, picked_at) VALUES (1, ?, ?)",
            [(items[0], "2026-11-01T09:00:00Z"), (items[1], "2026-11-01T09:05:00Z")],
        )
        found = await send(app, asgi_get, headers, "GET", "/api/picks", None)
        # Pick articles… unticks the first, unticks and ticks the second, and
        # ticks the third and the fifth. Meanwhile, on another device, the
        # fourth is picked and the fifth unpicked.
        db.execute(
            "UPDATE item_state SET picked_at = NULL WHERE item_id = ?", (items[0],)
        )
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " VALUES (1, ?, '2026-11-02T08:00:00Z') ON CONFLICT (user_id, item_id)"
            " DO UPDATE SET picked_at = excluded.picked_at",
            [(items[1],), (items[2],), (items[3],)],
        )
        nine, five_past = (pick["picked_at"] for pick in found[1]["picks"])
        changes = [
            {"id": items[0], "picked": False, "picked_at": nine},
            {"id": items[1], "picked": True, "picked_at": five_past},
            {"id": items[2], "picked": True, "picked_at": None},
            {"id": items[4], "picked": True, "picked_at": "2026-11-01T09:10:00Z"},
            {"id": 999_999, "picked": False, "picked_at": nine},
        ]
        path = "/api/picks/undo"
        reply = await send(app, asgi_get, headers, "POST", path, {"changes": changes})
        # Its answer lost, it is sent again.
        again = await send(app, asgi_get, headers, "POST", path, {"changes": changes})
        times = db.execute(
            "SELECT item_id, picked_at FROM item_state"
            " WHERE user_id = 1 AND picked_at IS NOT NULL ORDER BY item_id"
        ).fetchall()
        others = db.execute(
            "SELECT item_id FROM item_state"
            " WHERE user_id = ? AND picked_at IS NOT NULL",
            (other,),
        ).fetchall()
        return items, found, (reply, again), times, others

    items, found, replies, times, others = run(body)
    assert found == (
        200,
        {
            "picks": [
                {"id": items[0], "picked_at": "2026-11-01T09:00:00Z"},
                {"id": items[1], "picked_at": "2026-11-01T09:05:00Z"},
            ]
        },
    )
    assert replies == ((200, {"ids": items[:2]}),) * 2
    assert times == [
        (items[0], "2026-11-01T09:00:00Z"),
        (items[1], "2026-11-01T09:05:00Z"),
        (items[3], "2026-11-02T08:00:00Z"),
    ]
    # Another user's picks are theirs.
    assert others == [(items[2],)]


def test_a_pick_put_back_is_never_ahead_of_now(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        db.execute(
            "INSERT INTO item_state (user_id, item_id) VALUES (1, ?)", (item_id,)
        )
        change = {"id": item_id, "picked": False, "picked_at": "2999-01-01T00:00:00Z"}
        await send(
            app, asgi_get, headers, "POST", "/api/picks/undo", {"changes": [change]}
        )
        return db.execute("SELECT picked_at FROM item_state").fetchone()[0]

    assert "2026" < run(body) < "2999"


def test_cancel_keeps_an_article_picked_again_since(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in (1, 2)]
        changes = []
        for item_id in items:
            path = f"/api/items/{item_id}/state"
            _, state = await send(app, asgi_get, headers, "PUT", path, {"picked": True})
            left = {"picked": True, "left_at": state["picked_at"], "picked_at": None}
            changes.append({"id": item_id, **left})
        # Unpicked and picked again on another device.
        db.execute(
            "UPDATE item_state SET picked_at = '2026-11-02T08:00:00Z'"
            " WHERE item_id = ?",
            (items[1],),
        )
        reply = await send(
            app, asgi_get, headers, "POST", "/api/picks/undo", {"changes": changes}
        )
        return items, reply

    items, reply = run(body)
    assert reply == (200, {"ids": [items[1]]})


def test_clear_picks_and_its_undo_take_any_number_of_picks(run, app, asgi_get):
    count = 10_001

    async def body(db, headers):
        source = add_source(db)
        first = add_item(db, source, 1)
        db.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n"
            f" WHERE i < {count - 1})"
            " INSERT INTO items (url, url_key, title, first_seen_at, listed_at)"
            " SELECT 'https://e.org/' || i, 'e.org/' || i, 't', first_seen_at,"
            " listed_at FROM n, items WHERE id = ?",
            (first,),
        )
        db.execute(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " SELECT 1, id, '2026-11-01T09:00:00Z' FROM items"
        )
        found = await send(app, asgi_get, headers, "GET", "/api/picks", None)
        cleared = await send(
            app, asgi_get, headers, "POST", "/api/items/clear-picks", {}
        )
        restored = await send(
            app, asgi_get, headers, "POST", "/api/items/restore-picks", cleared[1]
        )
        return found, cleared, restored

    found, cleared, restored = run(body)
    assert found == cleared
    assert found[0] == 200 and len(found[1]["picks"]) == count
    assert restored[0] == 200 and len(restored[1]["ids"]) == count
