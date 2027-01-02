# SPDX-License-Identifier: AGPL-3.0-only

"""Offline reading's routes: the list a device keeps, its articles, and the
changes it sends back."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from articles import (
    NOW,
    TARGET,
    add_item,
    add_source,
    fill_large,
    hide,
    request_p95,
    set_state,
    set_text,
)
from json_requests import send

from feedora.core.db import db_time
from feedora.offline import library
from feedora.offline.changes import forget_applied

SUMMARY = (
    "INSERT INTO summaries (item_id, kind, text, lang, detail, model, prompt_hash,"
    " text_hash, created_at, shortened) VALUES"
    " (?, 'article', 'Short', 'en', 'short', 'm', 'p', 'h', ?, 0)"
)


@pytest.fixture
def client(run, app, asgi_get):
    """Runs a test body with the database, a source, and a function that sends
    a request and returns the JSON of its 200."""

    def start(body):
        async def started(db, headers):
            async def ask(method, path, json=None):
                status, answer = await send(app, asgi_get, headers, method, path, json)
                assert status == 200, answer
                return answer

            return await body(db, add_source(db), ask)

        return run(started)

    return start


async def kept(ask):
    return {row["id"]: row for row in (await ask("GET", "/api/offline"))["items"]}


def a_change(n, item_id, seen=NOW, ago=0, **fields):
    return {
        "id": str(UUID(int=n)),
        "item_id": item_id,
        "first_seen_at": db_time(seen),
        "seconds_ago": ago,
        **fields,
    }


async def apply(ask, *sent):
    answer = await ask("POST", "/api/offline/changes", {"changes": list(sent)})
    return answer["states"]


def stored(db, item_id, columns):
    row = db.execute(
        f"SELECT {columns} FROM item_state WHERE item_id = ?", (item_id,)
    ).fetchone()
    return row and (row[0] if len(row) == 1 else row)


# The list


def test_the_list_holds_the_newest_and_the_last_starred_and_picked(client, monkeypatch):
    monkeypatch.setattr(library, "NEWEST", 2)
    monkeypatch.setattr(library, "MARKED", 1)

    async def body(db, source, ask):
        items = [
            add_item(db, source, n, seen=NOW + timedelta(minutes=n)) for n in range(7)
        ]
        set_state(db, items[0], starred_at=NOW)
        set_state(db, items[1], starred_at=NOW + timedelta(hours=1))
        set_state(db, items[2], read_at=NOW)
        db.execute(
            "UPDATE item_state SET picked_at = ? WHERE item_id = ?",
            (db_time(NOW), items[2]),
        )
        hide(db, items[6])
        answer = await ask("GET", "/api/offline")
        listed = await ask("GET", "/api/items")
        return items, [row["id"] for row in answer["items"]], answer, listed

    items, ids, answer, listed = client(body)
    # Newest first; the hidden one and the star given first are left out.
    assert ids == [items[5], items[4], items[2], items[1]]
    assert answer["newest"] == listed["newest"]


def test_a_row_is_the_lists_with_what_sorts_and_filters_it(client):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        add_item(db, add_source(db, "Another"), 1)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Chips', '', '[]', 0.5) RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, 'user')",
            (item, topic),
        )
        db.execute(
            "INSERT INTO item_scores (user_id, item_id, score, first_score,"
            " model_version) VALUES (1, ?, 0.5, 0.5, 1)",
            (item,),
        )
        db.execute("UPDATE items SET cluster_id = id")
        await ask("PUT", f"/api/items/{item}/state", {"starred": True, "feedback": 1})
        [row] = (await ask("GET", "/api/offline"))["items"]
        [listed] = (await ask("GET", "/api/items"))["items"]
        return item, topic, row, listed

    item, topic, row, listed = client(body)
    assert listed.items() <= row.items()
    assert len(row["sources"]) == 2
    extra = {key: row[key] for key in row.keys() - listed.keys()}
    assert extra.pop("version") and extra.pop("starred_at")
    assert extra == {
        "story": item,
        "score": 0.5,
        "topics": [topic],
        "feedback": 1,
        "picked_at": None,
    }


def test_the_version_follows_what_the_reader_shows_and_not_the_state(client):
    async def body(db, source, ask):
        item, other = add_item(db, source, 1), add_item(db, source, 2)
        seen = {}

        async def changed(name):
            rows = await kept(ask)
            now = (rows[item]["version"], rows[other]["version"])
            seen[name] = tuple(
                a != b for a, b in zip(now, seen.get("last", now), strict=True)
            )
            seen["last"] = now

        await changed("start")
        await ask(
            "PUT",
            f"/api/items/{item}/state",
            {"read": True, "starred": True, "feedback": 1},
        )
        await changed("state")
        set_text(db, item, "A new text")
        await changed("text")
        db.execute(SUMMARY, (item, db_time(NOW)))
        await changed("summary")
        db.execute("DELETE FROM summaries")
        db.execute(SUMMARY, (item, db_time(NOW + timedelta(hours=1))))
        await changed("summary made again")
        db.execute("UPDATE items SET cluster_id = ?", (item,))
        await changed("story")
        db.execute("UPDATE sources SET custom_title = 'Mine'")
        await changed("source name")
        await ask("PATCH", "/api/settings", {"summary_detail": "long"})
        await changed("summary detail")
        del seen["last"]
        return seen

    assert client(body) == {
        "start": (False, False),
        "state": (False, False),
        "text": (True, False),
        "summary": (True, False),
        "summary made again": (True, False),
        "story": (True, True),
        "source name": (True, True),
        "summary detail": (True, True),
    }


def test_the_articles_are_the_readers_without_the_deleted(client):
    async def body(db, source, ask):
        items = [add_item(db, source, n) for n in range(3)]
        set_text(db, items[2], "The text")
        answer = await ask(
            "GET", f"/api/offline/articles?ids={items[2]},999,{items[0]}"
        )
        alone = [await ask("GET", f"/api/items/{items[n]}") for n in (2, 0)]
        return answer["items"], alone

    articles, alone = client(body)
    assert articles == alone
    assert articles[0]["text"] == "The text"


@pytest.mark.parametrize("ids", ["", "a", "1,", "1,-2", "9" * 19, ",".join("1" * 51)])
def test_wrong_ids_are_refused(run, app, asgi_get, ids):
    async def body(db, headers):
        path = f"/api/offline/articles?ids={ids}"
        return await send(app, asgi_get, headers, "GET", path)

    assert run(body)[0] == 422


def test_the_routes_need_a_session(run, app, asgi_get):
    async def body(db, headers):
        return [
            (await send(app, asgi_get, {}, "GET", "/api/offline"))[0],
            (await send(app, asgi_get, {}, "GET", "/api/offline/articles?ids=1"))[0],
        ]

    assert run(body) == [401, 401]


# The changes


def test_changes_apply_in_order_at_the_time_they_were_made(client):
    async def body(db, source, ask):
        item, other = add_item(db, source, 1), add_item(db, source, 2)
        db.execute("UPDATE items SET cluster_id = ?", (item,))
        before = datetime.now(UTC)
        db.execute(
            "UPDATE items SET first_seen_at = ?",
            (db_time(before - timedelta(days=1)),),
        )

        def change(n, ago, **fields):
            return a_change(n, item, before - timedelta(days=1), ago, **fields)

        states = await apply(
            ask,
            change(1, 3600, state={"read": True, "read_via": "open"}),
            change(2, 3500, state={"starred": True, "feedback": 1}),
            change(3, 3400, state={"starred": False}),
            change(4, 3300, reading_seconds=40),
        )
        return (
            other,
            before,
            states,
            [
                stored(
                    db, item, "read_at, read_via, starred_at, feedback, feedback_at"
                ),
                stored(db, item, "read_seconds, learned_seconds, read_seconds_at"),
                stored(db, other, "read_via"),
            ],
        )

    other, before, states, [state, reading, story] = client(body)

    def ago(seconds):
        at = before - timedelta(seconds=seconds)
        return [db_time(at + timedelta(seconds=late)) for late in range(5)]

    read_at, via, starred_at, feedback, feedback_at = state
    assert read_at in ago(3600) and feedback_at in ago(3500)
    assert (via, starred_at, feedback, story) == ("open", None, 1, "cluster")
    assert reading[:2] == (40, 40) and reading[2] in ago(3300)
    assert states[0]["story_changed"] == [other]
    assert states[1]["starred"] and not states[2]["starred"]
    assert states[3]["read"] and states[3]["feedback"] == 1


def test_a_change_sent_again_does_nothing(client):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        star = a_change(1, item, state={"starred": True})
        read = a_change(2, item, reading_seconds=30)
        await apply(ask, star, read)
        # Another device takes the star back before the lost answer is made up for.
        await ask("PUT", f"/api/items/{item}/state", {"starred": False})
        again = await apply(ask, star, read, star)
        return again, stored(db, item, "starred_at, read_seconds")

    again, state = client(body)
    assert [answer["starred"] for answer in again] == [False] * 3
    assert state == (None, 30)


@pytest.mark.parametrize(
    "mark, change",
    [
        ({"starred": True}, {"starred": False}),
        ({"picked": True}, {"picked": False}),
        ({"read": True}, {"read": False}),
        ({"feedback": 1}, {"feedback": -1}),
        ({"feedback": 1}, {"feedback": None}),
    ],
)
def test_a_mark_made_later_on_another_device_stays(client, mark, change):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        made = await ask("PUT", f"/api/items/{item}/state", mark)
        [old] = await apply(ask, a_change(1, item, ago=3600, state=change))
        # Within a minute, the order isn't sure: the last to arrive wins.
        [close] = await apply(ask, a_change(2, item, ago=30, state=change))
        [name] = mark
        return made[name], old[name], close[name], change[name]

    made, old, close, asked = client(body)
    assert old == made
    assert close == asked


def test_mark_all_as_read_offline_reads_each_article_alone(client):
    async def body(db, source, ask):
        item, other, opened = (add_item(db, source, n) for n in range(3))
        db.execute("UPDATE items SET cluster_id = ? WHERE id <= ?", (item, other))
        await ask(
            "PUT", f"/api/items/{opened}/state", {"read": True, "read_via": "open"}
        )
        await ask("PUT", f"/api/items/{other}/state", {"read": False})
        bulk = {"read": True, "read_via": "bulk"}
        await apply(ask, a_change(1, item, state=bulk), a_change(2, opened, state=bulk))
        return [stored(db, i, "read_via") for i in (item, other, opened)]

    assert client(body) == ["bulk", None, "open"]


def test_a_change_to_an_article_that_is_gone_or_another_is_dropped(client):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        star = {"starred": True}
        states = await apply(
            ask,
            a_change(1, 999, state=star),
            a_change(2, item, seen=NOW - timedelta(days=1), state=star),
            a_change(3, item, state={"picked": True}),
        )
        return states, stored(db, item, "starred_at")

    [gone, another, picked], starred_at = client(body)
    assert (gone, another, starred_at) == (None, None, None)
    assert picked["picked"] and not picked["starred"]


def test_no_change_is_older_than_its_article(client):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        ten_years = 10 * 365 * 24 * 3600
        await apply(ask, a_change(1, item, ago=ten_years, state={"starred": True}))
        return stored(db, item, "starred_at")

    assert client(body) == db_time(NOW)


def test_a_wrong_change_refuses_them_all(run, app, asgi_get):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        good = a_change(1, item, state={"starred": True})
        refused = []
        for wrong in (
            [good, a_change(2, item, state={"starred": "yes"})],
            [good, a_change(2, item, ago=-1)],
            [good, {**good, "id": "1"}],
            [good] * 201,
        ):
            status, _ = await send(
                app,
                asgi_get,
                headers,
                "POST",
                "/api/offline/changes",
                {"changes": wrong},
            )
            refused.append(status)
        return refused, stored(db, item, "starred_at")

    assert run(body) == ([422] * 4, None)


def test_feedback_and_reading_wake_the_ranking(client, app):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        woken = []
        app.state.retrain.soon = woken.append
        await apply(ask, a_change(1, item, state={"starred": True}))
        quiet = list(woken)
        await apply(ask, a_change(2, item, state={"feedback": 1}))
        await apply(ask, a_change(3, item, reading_seconds=20))
        return quiet, woken

    assert client(body) == ([], [1, 1])


def test_the_ids_applied_are_forgotten_after_90_days(client):
    async def body(db, source, ask):
        item = add_item(db, source, 1)
        await apply(ask, a_change(1, item, state={"starred": True}))
        counts = []
        for days in (89, 91):
            forget_applied(db, datetime.now(UTC) + timedelta(days=days))
            counts += db.execute("SELECT count(*) FROM applied_changes").fetchone()
        return counts

    assert client(body) == [1, 0]


def test_the_list_is_fast_on_a_large_archive(run, app, asgi_get):
    async def body(db, headers):
        fill_large(db, add_source(db), add_source(db, "Sparse"))

        async def request(_):
            reply = await asgi_get(app, "/api/offline", headers)
            assert reply.status == 200

        return await request_p95(request)

    assert run(body) < TARGET
