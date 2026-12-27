# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import timedelta

import pytest
from articles import NOW, add_item, add_source, add_too_old_rule, hide

from feedora.core.db import db_time
from feedora.filters import hidden

# The articles of `articles.py` are hidden at NOW: recently, a day later.
TODAY = NOW + timedelta(days=1)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(hidden, "now", lambda: TODAY)


def hide_at(db, item_id, at, rule_id=1) -> None:
    add_too_old_rule(db)
    db.execute(
        "UPDATE items SET hidden_by_rule_id = ?, hidden_at = ? WHERE id = ?",
        (rule_id, db_time(at), item_id),
    )


def add_rule(db) -> int:
    """A title rule, after rule 1."""
    add_too_old_rule(db)
    [rule_id] = db.execute(
        "INSERT INTO filter_rules (kind, params_json)"
        " VALUES ('title_pattern', '{\"terms\":[\"ask hn\"]}') RETURNING id"
    ).fetchone()
    return rule_id


async def send(app, asgi_get, headers, method, path):
    reply = await asgi_get(
        app, path, {**headers, "content-type": "application/json"}, method=method
    )
    return reply.status, json.loads(reply.body) if reply.body else None


# Recently hidden


def test_the_last_30_days_are_listed_last_hidden_first_with_the_rule(
    run, app, asgi_get
):
    async def body(db, headers):
        source_id = add_source(db, title="Blog")
        rule_id = add_rule(db)
        add_item(db, source_id, 1)  # shown
        by_default = add_item(db, source_id, 2)
        by_title = add_item(db, source_id, 3)
        orphaned = add_item(db, source_id, 4)
        too_old = add_item(db, source_id, 5)
        hide_at(db, by_default, NOW - timedelta(hours=2))
        hide_at(db, by_title, NOW - timedelta(hours=1), rule_id)
        hide_at(db, orphaned, NOW - timedelta(hours=3), None)
        hide_at(db, too_old, TODAY - timedelta(days=30, seconds=1))
        oldest = add_item(db, source_id, 6)
        hide_at(db, oldest, TODAY - timedelta(days=30))
        listed = await send(app, asgi_get, headers, "GET", "/api/filters/hidden")
        return listed, (by_default, by_title, orphaned)

    (status, page), (by_default, by_title, orphaned) = run(body)
    assert status == 200
    assert page == {
        "items": [
            {
                "id": by_title,
                "title": "A3",
                "url": "https://example.com/3",
                "sources": [{"id": 1, "title": "Blog", "sender": None}],
                "hidden_at": "2026-11-01T09:00:00Z",
                "rule_id": 2,
            },
            {
                "id": by_default,
                "title": "A2",
                "url": "https://example.com/2",
                "sources": [{"id": 1, "title": "Blog", "sender": None}],
                "hidden_at": "2026-11-01T08:00:00Z",
                "rule_id": 1,
            },
            {
                "id": orphaned,
                "title": "A4",
                "url": "https://example.com/4",
                "sources": [{"id": 1, "title": "Blog", "sender": None}],
                "hidden_at": "2026-11-01T07:00:00Z",
                "rule_id": None,
            },
            {
                "id": 6,
                "title": "A6",
                "url": "https://example.com/6",
                "sources": [{"id": 1, "title": "Blog", "sender": None}],
                "hidden_at": "2026-10-03T10:00:00Z",
                "rule_id": 1,
            },
        ],
        "next_cursor": None,
        "total": 4,
    }


def test_recently_hidden_comes_in_pages(run, app, asgi_get, monkeypatch):
    monkeypatch.setattr(hidden, "PAGE_SIZE", 2)

    async def body(db, headers):
        source_id = add_source(db)
        for n in range(5):
            item_id = add_item(db, source_id, n)
            # Two articles hidden in each hour but the last.
            hide_at(db, item_id, NOW - timedelta(hours=n // 2))
        pages, path = [], "/api/filters/hidden"
        while True:
            status, page = await send(app, asgi_get, headers, "GET", path)
            assert status == 200
            pages.append([item["id"] for item in page["items"]])
            # Every page counts them all, so the list can say "10 of 143".
            assert page["total"] == 5
            if page["next_cursor"] is None:
                return pages
            path = f"/api/filters/hidden?cursor={page['next_cursor']}"

    # Last hidden first; hidden at the same time, the newest article first.
    assert run(body) == [[2, 1], [4, 3], [5]]


def test_a_bad_cursor_is_refused(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET", "/api/filters/hidden?cursor=x")

    assert run(body)[0] == 422


def test_each_rule_counts_the_articles_it_hid_recently(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_source(db)
        rule_id = add_rule(db)
        for n in range(3):
            hide(db, add_item(db, source_id, n), rule_id)
        hide_at(db, add_item(db, source_id, 3), TODAY - timedelta(days=31), rule_id)
        await send(app, asgi_get, headers, "POST", "/api/items/1/restore")
        return await send(app, asgi_get, headers, "GET", "/api/filters")

    status, rules = run(body)
    assert status == 200
    assert [(rule["id"], rule["hidden"]) for rule in rules] == [(1, 0), (2, 2)]


# Restore


def test_restore_shows_the_article_again_and_wakes_extraction(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        hide(db, item_id)
        woken = []
        app.state.jobs.wake = woken.append
        restored = await send(
            app, asgi_get, headers, "POST", f"/api/items/{item_id}/restore"
        )
        fields = db.execute(
            "SELECT hidden_by_rule_id, hidden_at FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        _, listed = await send(app, asgi_get, headers, "GET", "/api/items")
        _, still_hidden = await send(
            app, asgi_get, headers, "GET", "/api/filters/hidden"
        )
        return restored, fields, listed, still_hidden, woken

    restored, fields, listed, still_hidden, woken = run(body)
    assert restored == (204, None)
    assert fields == (None, None)
    assert [item["id"] for item in listed["items"]] == [1]
    assert still_hidden["items"] == []
    assert woken == ["extract"]


def test_restoring_a_shown_article_changes_nothing(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        woken = []
        app.state.jobs.wake = woken.append
        reply = await send(
            app, asgi_get, headers, "POST", f"/api/items/{item_id}/restore"
        )
        return reply, woken

    assert run(body) == ((204, None), [])


def test_restoring_an_unknown_article_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        woken = []
        app.state.jobs.wake = woken.append
        reply = await send(app, asgi_get, headers, "POST", "/api/items/9/restore")
        return reply, woken

    (status, problem), woken = run(body)
    assert (status, problem["code"], woken) == (404, "not_found", [])


def test_recently_hidden_and_restore_need_a_session(run, app, asgi_get):
    async def body(db, headers):
        signed_out = {"origin": headers["origin"]}
        return [
            (await send(app, asgi_get, signed_out, method, path))[0]
            for method, path in [
                ("GET", "/api/filters/hidden"),
                ("POST", "/api/items/1/restore"),
            ]
        ]

    assert run(body) == [401, 401]
