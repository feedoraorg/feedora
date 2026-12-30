# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json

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

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import transaction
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


async def send(app, asgi_get, headers, method, path, body=None):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


async def save(app, asgi_get, headers, **body):
    status, saved = await send(
        app, asgi_get, headers, "POST", "/api/saved-searches", body
    )
    assert status == 201, saved
    return saved["id"]


async def listed(app, asgi_get, headers, query):
    status, page = await send(app, asgi_get, headers, "GET", f"/api/items?{query}")
    assert status == 200, page
    return [row["id"] for row in page["items"]], page


async def status_of(app, asgi_get, headers, query=""):
    status, body = await send(app, asgi_get, headers, "GET", f"/api/status?{query}")
    assert status == 200, body
    return body


def test_saved_searches_are_created_listed_by_name_changed_and_deleted(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        base = "/api/saved-searches"
        rust = await save(app, asgi_get, headers, name="  rust  ", query="rust -go")
        cve = await save(
            app, asgi_get, headers, name="CVE", query='"open source"', source_id=source
        )
        _, first = await send(app, asgi_get, headers, "GET", base)
        changed = await send(
            app, asgi_get, headers, "PATCH", f"{base}/{cve}", {"source_id": None}
        )
        renamed = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            f"{base}/{rust}",
            {"name": "Zig", "query": "zig"},
        )
        deleted = await send(app, asgi_get, headers, "DELETE", f"{base}/{cve}")
        _, last = await send(app, asgi_get, headers, "GET", base)
        return (rust, cve, source), first, changed, renamed, deleted, last

    (rust, cve, source), first, changed, renamed, deleted, last = run(body)
    # By name, whatever the case; the name is trimmed, the query kept as typed.
    assert first == [
        {"id": cve, "name": "CVE", "query": '"open source"', "source_id": source},
        {"id": rust, "name": "rust", "query": "rust -go", "source_id": None},
    ]
    assert changed == (
        200,
        {"id": cve, "name": "CVE", "query": '"open source"', "source_id": None},
    )
    assert renamed == (
        200,
        {"id": rust, "name": "Zig", "query": "zig", "source_id": None},
    )
    assert deleted == (204, None)
    assert last == [{"id": rust, "name": "Zig", "query": "zig", "source_id": None}]


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"name": "", "query": "rust"}, 422),
        ({"name": "   ", "query": "rust"}, 422),
        ({"name": "x" * 101, "query": "rust"}, 422),
        ({"name": "Rust", "query": "-rust"}, 422),
        ({"name": "Rust", "query": "* !"}, 422),
        ({"name": "Rust", "query": "x" * 501}, 422),
        ({"name": "Rust", "query": "rust", "other": 1}, 422),
        ({"name": "Rust", "query": "rust", "source_id": 9}, 404),
    ],
)
def test_a_wrong_saved_search_is_refused(run, app, asgi_get, body, status):
    async def test(db, headers):
        return await send(app, asgi_get, headers, "POST", "/api/saved-searches", body)

    got, problem = run(test)
    assert got == status, problem
    assert problem["code"] == ("not_found" if status == 404 else "validation_error")


def test_another_users_saved_search_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        [theirs] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (?, 'Theirs', 'rust', '2026-11-01T09:00:00Z') RETURNING id",
            (other,),
        ).fetchone()
        path = f"/api/saved-searches/{theirs}"
        return [
            await send(app, asgi_get, headers, "GET", "/api/saved-searches"),
            await send(app, asgi_get, headers, "PATCH", path, {"name": "Mine"}),
            await send(app, asgi_get, headers, "DELETE", path),
            await send(
                app, asgi_get, headers, "GET", f"/api/items?view=saved&id={theirs}"
            ),
        ]

    listed_, changed, deleted, view = run(body)
    assert listed_ == (200, [])
    assert [reply[0] for reply in (changed, deleted, view)] == [404, 404, 404]


def test_the_saved_view_lists_the_matching_articles_as_a_list_does(run, app, asgi_get):
    async def body(db, headers):
        blog, news = add_source(db), add_source(db)
        older = add_item(db, blog, 1, title="Rust in the kernel")
        add_item(db, blog, 2, title="Go generics")
        newer = add_item(db, news, 3, title="Rustacean news")
        read = add_item(db, news, 4, title="Rust 2.0 released")
        set_state(db, read, read_at=NOW)
        hidden = add_item(db, news, 5, title="Rust sponsored")
        hide(db, hidden)
        add_item(db, news, 6, title="Rust and Go")
        everywhere = await save(app, asgi_get, headers, name="Rust", query="-go rust")
        on_blog = await save(
            app, asgi_get, headers, name="Blog", query="rust", source_id=blog
        )
        view = f"view=saved&id={everywhere}"
        return (older, newer, read), [
            (await listed(app, asgi_get, headers, view))[0],
            (await listed(app, asgi_get, headers, view + "&unread=true"))[0],
            (await listed(app, asgi_get, headers, view + "&order=oldest"))[0],
            (await listed(app, asgi_get, headers, f"view=saved&id={on_blog}"))[0],
        ]

    (older, newer, read), (all_, unread, oldest, on_blog) = run(body)
    # The last word is a prefix, as in the search box; hidden articles are out.
    assert all_ == [read, newer, older]
    assert unread == [newer, older]
    assert oldest == [older, newer, read]
    assert on_blog == [older]


@pytest.mark.parametrize("query", ["view=saved", "view=stream&id=1", "view=saved&id=0"])
def test_the_saved_view_needs_its_id(run, app, asgi_get, query):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET", f"/api/items?{query}")

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_mark_all_as_read_marks_the_saved_views_unread_matches_up_to_the_marker(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        match = add_item(db, source, 1, title="Rust")
        other = add_item(db, source, 2, title="Go")
        saved = await save(app, asgi_get, headers, name="Rust", query="rust")
        _, page = await listed(app, asgi_get, headers, f"view=saved&id={saved}")
        later = add_item(db, source, 3, title="Rust again")
        marked = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/items/mark-read",
            {"view": "saved", "id": saved, "up_to": page["newest"]},
        )
        unread = (await listed(app, asgi_get, headers, "view=stream&unread=true"))[0]
        return (match, other, later), marked, unread

    (match, other, later), marked, unread = run(body)
    assert (marked[0], marked[1]["ids"]) == (200, [match])
    assert unread == [later, other]


def test_the_status_counts_each_saved_searchs_unread_and_new_articles(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        add_item(db, source, 1, title="Rust")
        read = add_item(db, source, 2, title="Rust read")
        set_state(db, read, read_at=NOW)
        hidden = add_item(db, source, 3, title="Rust hidden")
        hide(db, hidden)
        rust = await save(app, asgi_get, headers, name="Rust", query="rust")
        await save(app, asgi_get, headers, name="Zig", query="zig")
        first = await status_of(app, asgi_get, headers)
        add_item(db, source, 4, title="Rust new")
        add_item(db, source, 5, title="Go new")
        later = await status_of(app, asgi_get, headers, f"since={first['newest']}")
        return rust, first, later

    rust, first, later = run(body)
    # Zig matches nothing, so it isn't listed.
    assert first["unread"]["saved"] == [{"id": rust, "count": 1}]
    assert later["unread"]["saved"] == [{"id": rust, "count": 2}]
    assert later["new"]["saved"] == [{"id": rust, "count": 1}]


def test_deleting_a_source_deletes_its_saved_searches_and_says_so_first(
    run, app, asgi_get
):
    """Left over every source, a published one would serve other sources'
    articles at the same address."""

    async def body(db, headers):
        gone, kept = add_source(db), add_source(db)
        own = add_item(db, gone, 1, title="Rust")
        shared = add_item(db, gone, 2, title="Rust too")
        with transaction(db):
            db.execute(
                "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
                " SELECT item_id, ?, guid, first_seen_at FROM item_sources"
                " WHERE item_id = ?",
                (kept, shared),
            )
            db.execute(
                "INSERT INTO categories (id, name, created_at)"
                " VALUES (1, 'Trains', '2026-11-01T10:00:00Z')"
            )
            db.execute("UPDATE sources SET category_id = 1 WHERE id = ?", (gone,))
            for item in (own, shared):
                db.execute(
                    "INSERT INTO highlights (user_id, item_id, quote, prefix, suffix,"
                    " start, note, created_at, updated_at)"
                    " VALUES (1, ?, 'q', '', '', 0, 'Ask', '2026-11-01T10:00:00Z',"
                    " '2026-11-01T10:00:00Z')",
                    (item,),
                )
        limited = await save(
            app, asgi_get, headers, name="Rust", query="rust", source_id=gone
        )
        every = await save(app, asgi_get, headers, name="All", query="rust")
        for view, id in [("saved", limited), ("saved", every), ("category", 1)]:
            await send(
                app,
                asgi_get,
                headers,
                "POST",
                "/api/list-feeds",
                {"view": view, "id": id},
            )
        path = f"/api/sources/{gone}"
        _, preview = await send(app, asgi_get, headers, "GET", f"{path}/delete-preview")
        with transaction(db):
            db.execute("UPDATE sources SET category_id = 1 WHERE id = ?", (kept,))
        _, both = await send(app, asgi_get, headers, "GET", f"{path}/delete-preview")
        await send(app, asgi_get, headers, "DELETE", path)
        _, after = await send(app, asgi_get, headers, "GET", "/api/saved-searches")
        _, feeds = await send(app, asgi_get, headers, "GET", "/api/list-feeds")
        return every, preview, both, after, feeds

    every, preview, both, after, feeds = run(body)
    assert preview == {
        "articles": 1,
        "starred": 0,
        "highlights": 1,
        "searches": ["Rust"],
        "feeds": 2,
    }
    # The category keeps another source: its feed goes on.
    assert both["feeds"] == 1
    assert [(s["id"], s["source_id"]) for s in after] == [(every, None)]
    assert sorted(feed["view"] for feed in feeds) == ["category", "saved"]


@pytest.mark.timing
def test_saved_views_and_their_counts_answer_within_100_ms_on_50k_articles(
    run, app, asgi_get
):
    """Five saved searches: a word in one article in 10, then rarer ones, and one
    of a source holding one article in 500."""

    async def body(db, headers):
        big, sparse = add_source(db), add_source(db)
        fill_large(db, big, sparse)
        with transaction(db):
            db.execute(
                "INSERT INTO items_fts (rowid, title, content)"
                " SELECT id, title, CASE WHEN id % 100 = 0 THEN 'rust kernel'"
                " WHEN id % 10 = 1 THEN 'news' ELSE 'other words' END FROM items"
            )
        ids = [
            await save(app, asgi_get, headers, name="Rust", query="rust"),
            await save(app, asgi_get, headers, name="News", query="news"),
            await save(app, asgi_get, headers, name="Kernel", query='"rust kernel"'),
            await save(app, asgi_get, headers, name="Not", query="rust -kernel"),
            await save(
                app, asgi_get, headers, name="Sparse", query="rust", source_id=sparse
            ),
        ]
        timings = {}
        marker = encode_key("2026-11-30T00:00:00Z", LARGE - 40)
        status = {}

        async def poll(_):
            status.update(await status_of(app, asgi_get, headers, f"since={marker}"))

        timings["status"] = await request_p95(poll, 40)
        for saved in ids:
            for query in (
                f"view=saved&id={saved}",
                f"view=saved&id={saved}&unread=true",
            ):
                timings[query] = await request_p95(
                    lambda _, query=query: listed(app, asgi_get, headers, query)
                )
        return ids, status, timings

    ids, status, timings = run(body)
    print({query: f"{p95 * 1000:.1f} ms" for query, p95 in timings.items()})
    # The usual reader: everything read but the newest 100.
    assert {"id": ids[0], "count": 1} in status["unread"]["saved"]
    assert all(p95 <= 0.1 for p95 in timings.values()), timings


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"name": None}, 422),
        ({"query": None}, 422),
        ({"name": " "}, 422),
        ({"query": "-rust"}, 422),
        ({"source_id": 9}, 404),
        ({}, 200),
    ],
)
def test_a_wrong_change_is_refused_and_an_empty_one_changes_nothing(
    run, app, asgi_get, change, status
):
    async def body(db, headers):
        saved = await save(app, asgi_get, headers, name="Rust", query="rust")
        path = f"/api/saved-searches/{saved}"
        reply = await send(app, asgi_get, headers, "PATCH", path, change)
        _, after = await send(app, asgi_get, headers, "GET", "/api/saved-searches")
        return reply, after

    (got, _), after = run(body)
    assert got == status
    assert [(s["name"], s["query"]) for s in after] == [("Rust", "rust")]


def test_another_users_saved_search_is_neither_counted_nor_marked(run, app, asgi_get):
    async def body(db, headers):
        add_item(db, add_source(db), 1, title="Rust")
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        [theirs] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (?, 'Theirs', 'rust', '2026-11-01T09:00:00Z') RETURNING id",
            (other,),
        ).fetchone()
        status = await status_of(app, asgi_get, headers)
        marked = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/items/mark-read",
            {"view": "saved", "id": theirs, "up_to": status["newest"]},
        )
        return status, marked

    status, (code, _) = run(body)
    assert status["unread"]["saved"] == []
    assert code == 404


def test_a_saved_search_of_one_source_counts_that_sources_matches(run, app, asgi_get):
    async def body(db, headers):
        blog, news = add_source(db), add_source(db)
        add_item(db, blog, 1, title="Rust")
        add_item(db, news, 2, title="Rust news")
        saved = await save(
            app, asgi_get, headers, name="Rust", query="rust ", source_id=blog
        )
        return saved, await status_of(app, asgi_get, headers)

    saved, status = run(body)
    # Only the blog's match counts.
    assert status["unread"]["saved"] == [{"id": saved, "count": 1}]
