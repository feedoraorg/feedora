# SPDX-License-Identifier: AGPL-3.0-only

import json
from urllib.parse import quote as url_quote

from articles import add_item, add_source

from feedora.core.db import transaction
from feedora.items.storage import merge_item


async def send(app, asgi_get, headers, method, path, body=None):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


def new(quote, start=0, **more):
    return {"quote": quote, "prefix": "", "suffix": "", "start": start, **more}


async def make(app, asgi_get, headers, item_id, body):
    status, answer = await send(
        app, asgi_get, headers, "POST", f"/api/items/{item_id}/highlights", body
    )
    assert status == 201, answer
    return answer


async def reader_highlights(app, asgi_get, headers, item_id):
    _, item = await send(app, asgi_get, headers, "GET", f"/api/items/{item_id}")
    return item["highlights"]


def test_a_highlight_shows_in_the_reader_in_reading_order(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        second = await make(
            app,
            asgi_get,
            headers,
            item_id,
            new("later words", 40, prefix="before ", suffix=" after"),
        )
        first = await make(app, asgi_get, headers, item_id, new("first words", 3))
        return (
            item_id,
            first,
            second,
            await reader_highlights(app, asgi_get, headers, item_id),
        )

    item_id, first, second, shown = run(body)
    assert second["item_id"] == item_id
    assert (second["quote"], second["prefix"], second["suffix"], second["start"]) == (
        "later words",
        "before ",
        " after",
        40,
    )
    assert second["note"] is None
    assert [h["id"] for h in shown] == [first["id"], second["id"]]


def test_a_highlight_needs_text_within_its_limits(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        replies = []
        for bad in (
            new(""),
            new("   \n "),
            new("x" * 5_001),
            new("words", prefix="p" * 33),
            new("words", suffix="s" * 33),
            new("words", -1),
            new("words", note="n" * 2_001),
            {**new("words"), "colour": "yellow"},
        ):
            status, _ = await send(
                app, asgi_get, headers, "POST", f"/api/items/{item_id}/highlights", bad
            )
            replies.append(status)
        missing, problem = await send(
            app, asgi_get, headers, "POST", "/api/items/999/highlights", new("words")
        )
        longest = await make(app, asgi_get, headers, item_id, new("x" * 5_000))
        return replies, missing, problem, longest

    replies, missing, problem, longest = run(body)
    assert replies == [422] * 8
    assert (missing, problem["code"]) == (404, "not_found")
    assert len(longest["quote"]) == 5_000


def test_a_merge_replaces_the_highlights_it_touches_and_joins_their_notes(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        item_id, other = add_item(db, source, 1), add_item(db, source, 2)
        late = await make(app, asgi_get, headers, item_id, new("c", 20, note="Late"))
        early = await make(app, asgi_get, headers, item_id, new("a", 2, note="Early"))
        bare = await make(app, asgi_get, headers, item_id, new("b", 10))
        elsewhere = await make(app, asgi_get, headers, other, new("z", 1))
        merged = await make(
            app,
            asgi_get,
            headers,
            item_id,
            new(
                "a b c",
                2,
                note="Mine",
                merges=[late["id"], early["id"], bare["id"], elsewhere["id"], 12345],
            ),
        )
        return (
            merged,
            await reader_highlights(app, asgi_get, headers, item_id),
            await reader_highlights(app, asgi_get, headers, other),
        )

    merged, shown, other_shown = run(body)
    assert merged["note"] == "Early\nLate\nMine"
    assert shown == [merged]
    # Another article's highlight is no part of the merge.
    assert len(other_shown) == 1


def test_a_note_is_set_changed_and_removed(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        made = await make(app, asgi_get, headers, item_id, new("words"))
        path = f"/api/highlights/{made['id']}"
        answers = []
        was = None
        for note in ("A thought", "  ", "Again", None):
            change = {"note": note, "was": was}
            answers.append(await send(app, asgi_get, headers, "PATCH", path, change))
            was = answers[-1][1]["note"]
        change = {"note": "n" * 2_001, "was": None}
        too_long = await send(app, asgi_get, headers, "PATCH", path, change)
        change = {"note": "x", "was": None}
        missing = await send(
            app, asgi_get, headers, "PATCH", "/api/highlights/999", change
        )
        return answers, too_long[0], missing

    answers, too_long, missing = run(body)
    assert [status for status, _ in answers] == [200] * 4
    assert [answer["note"] for _, answer in answers] == [
        "A thought",
        None,
        "Again",
        None,
    ]
    assert too_long == 422
    assert missing[0] == 404
    assert missing[1]["code"] == "not_found"


def test_a_note_changed_since_it_was_shown_is_kept(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        made = await make(app, asgi_get, headers, item_id, new("words", note="Old"))
        path = f"/api/highlights/{made['id']}"

        async def change(note, was):
            status, answer = await send(
                app, asgi_get, headers, "PATCH", path, {"note": note, "was": was}
            )
            [shown] = await reader_highlights(app, asgi_get, headers, item_id)
            return status, answer.get("code"), shown["note"]

        return [
            await change("From the phone", "Old"),
            # The same request again: its first answer was lost.
            await change("From the phone", "Old"),
            await change("From the computer", "Old"),
            await change(None, "Old"),
            # Asked again by a reader who has seen the phone's note.
            await change("From the computer", "From the phone"),
        ]

    phone = "From the phone"
    assert run(body) == [
        (200, None, phone),
        (200, None, phone),
        (409, "note_changed", phone),
        (409, "note_changed", phone),
        (200, None, "From the computer"),
    ]


def test_the_same_passage_highlighted_again_is_one_highlight(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        first = await make(app, asgi_get, headers, item_id, new("words", note="Mine"))
        plain = await make(app, asgi_get, headers, item_id, new("words"))
        resent = await make(app, asgi_get, headers, item_id, new("words", note="Mine"))
        noted = await make(app, asgi_get, headers, item_id, new("words", note="Other"))
        elsewhere = await make(app, asgi_get, headers, item_id, new("words", 40))
        shown = await reader_highlights(app, asgi_get, headers, item_id)
        return first, plain, resent, noted, elsewhere, shown

    first, plain, resent, noted, elsewhere, shown = run(body)
    assert plain == resent == first
    assert noted["note"] == "Mine\nOther"
    assert shown == [noted, elsewhere]


def test_a_removed_highlight_is_gone(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        made = await make(app, asgi_get, headers, item_id, new("words"))
        path = f"/api/highlights/{made['id']}"
        shown = {"was": None}
        removed = await send(app, asgi_get, headers, "DELETE", path, shown)
        again = await send(app, asgi_get, headers, "DELETE", path, shown)
        return removed, again, await reader_highlights(app, asgi_get, headers, item_id)

    removed, again, shown = run(body)
    assert removed == (204, None)
    assert again[0] == 404
    assert shown == []


def test_a_note_written_since_the_page_showed_it_is_not_removed(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        made = await make(app, asgi_get, headers, item_id, new("words"))
        path = f"/api/highlights/{made['id']}"
        answers = []
        for note, was in [("First", None), ("Second", "First")]:
            change = {"note": note, "was": was}
            await send(app, asgi_get, headers, "PATCH", path, change)
            status, answer = await send(
                app, asgi_get, headers, "DELETE", path, {"was": was}
            )
            [kept] = await reader_highlights(app, asgi_get, headers, item_id)
            answers.append((status, answer["code"], kept["note"]))
        removed = await send(app, asgi_get, headers, "DELETE", path, {"was": "Second"})
        return answers, removed[0]

    assert run(body) == (
        [(409, "note_changed", "First"), (409, "note_changed", "Second")],
        204,
    )


def test_the_status_counts_the_highlights(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        for n in (1, 2):
            await make(app, asgi_get, headers, add_item(db, source, n), new("words"))
        _, status = await send(app, asgi_get, headers, "GET", "/api/status")
        return status["highlights"]

    assert run(body) == 2


def test_the_view_lists_the_newest_first_in_pages(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db, title="The blog"), 1, title="A title")
        db.execute("UPDATE items SET lang = 'fr'")
        made = [
            await make(app, asgi_get, headers, item_id, new(f"quote {n}", n))
            for n in range(55)
        ]
        _, first = await send(app, asgi_get, headers, "GET", "/api/highlights")
        cursor = url_quote(first["next_cursor"])
        _, second = await send(
            app, asgi_get, headers, "GET", f"/api/highlights?cursor={cursor}"
        )
        return made, first, second

    made, first, second = run(body)
    newest_first = [h["id"] for h in reversed(made)]
    assert [h["id"] for h in first["highlights"]] == newest_first[:50]
    assert [h["id"] for h in second["highlights"]] == newest_first[50:]
    assert second["next_cursor"] is None
    row = first["highlights"][0]
    assert (row["title"], row["source"], row["quote"], row["lang"]) == (
        "A title",
        "The blog",
        "quote 54",
        "fr",
    )


def test_the_view_s_search_ignores_case_and_accents(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        school = add_item(db, source, 1, title="Rentrée à l'École")
        other = add_item(db, source, 2, title="Something else")
        by_title = await make(app, asgi_get, headers, school, new("first day"))
        by_quote = await make(app, asgi_get, headers, other, new("ÉCOLE normale"))
        by_note = await make(
            app, asgi_get, headers, other, new("words", note="une école")
        )
        await make(app, asgi_get, headers, other, new("nothing here"))
        found = {}
        for q in ("ecole", "école normale", "rentree DAY", "absent"):
            _, page = await send(
                app, asgi_get, headers, "GET", f"/api/highlights?q={url_quote(q)}"
            )
            found[q] = [h["id"] for h in page["highlights"]]
        return by_title["id"], by_quote["id"], by_note["id"], found

    by_title, by_quote, by_note, found = run(body)
    assert found["ecole"] == [by_note, by_quote, by_title]
    assert found["école normale"] == [by_quote]
    assert found["rentree DAY"] == [by_title]
    assert found["absent"] == []


def test_highlights_follow_a_merged_duplicate_and_go_with_their_article(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        known, duplicate, gone = (add_item(db, source, n) for n in (1, 2, 3))
        await make(app, asgi_get, headers, known, new("kept"))
        moved = await make(app, asgi_get, headers, duplicate, new("moved", 9))
        await make(app, asgi_get, headers, gone, new("deleted"))
        with transaction(db):
            merge_item(db, duplicate, known)
            db.execute("DELETE FROM items WHERE id = ?", (gone,))
        return (
            moved,
            await reader_highlights(app, asgi_get, headers, known),
            db.execute("SELECT count(*) FROM highlights").fetchone()[0],
        )

    moved, shown, count = run(body)
    assert [h["quote"] for h in shown] == ["kept", "moved"]
    assert shown[1]["id"] == moved["id"]
    assert count == 2


def test_half_a_surrogate_pair_is_refused(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        made = await make(app, asgi_get, headers, item_id, new("words"))
        # Written by hand: json.dumps would escape it the same way.
        replies = []
        for path, method, text in (
            (
                f"/api/items/{item_id}/highlights",
                "POST",
                '{"quote": "words", "prefix": "x\\ud83d", "start": 3}',
            ),
            (
                f"/api/highlights/{made['id']}",
                "PATCH",
                '{"note": "\\udc00", "was": null}',
            ),
        ):
            reply = await asgi_get(
                app,
                path,
                {**headers, "content-type": "application/json"},
                method=method,
                content=text.encode(),
            )
            replies.append(reply.status)
        return replies

    assert run(body) == [422, 422]


def test_a_merge_whose_notes_are_too_long_together_changes_nothing(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        old = await make(app, asgi_get, headers, item_id, new("a", note="o" * 1_500))
        status, problem = await send(
            app,
            asgi_get,
            headers,
            "POST",
            f"/api/items/{item_id}/highlights",
            new("a b", note="n" * 600, merges=[old["id"]]),
        )
        return (
            old,
            status,
            problem,
            await reader_highlights(app, asgi_get, headers, item_id),
        )

    old, status, problem, shown = run(body)
    assert (status, problem["code"]) == (422, "notes_too_long")
    assert shown == [old]


def test_another_user_s_highlights_are_out_of_reach(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        with transaction(db):
            db.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at)"
                " VALUES (2, 'b', 'x', 'user', '2026-11-01T00:00:00Z')"
            )
            [theirs] = db.execute(
                "INSERT INTO highlights (user_id, item_id, quote, prefix, suffix,"
                " start, created_at, updated_at) VALUES (2, ?, 'theirs', '', '', 0,"
                " '2026-11-01T00:00:00Z', '2026-11-01T00:00:00Z') RETURNING id",
                (item_id,),
            ).fetchone()
        path = f"/api/highlights/{theirs}"
        change = {"note": "x", "was": None}
        patched = await send(app, asgi_get, headers, "PATCH", path, change)
        shown = {"was": None}
        deleted = await send(app, asgi_get, headers, "DELETE", path, shown)
        await make(app, asgi_get, headers, item_id, new("mine", merges=[theirs]))
        _, listed = await send(app, asgi_get, headers, "GET", "/api/highlights")
        _, status = await send(app, asgi_get, headers, "GET", "/api/status")
        return (
            patched[0],
            deleted[0],
            [
                h["quote"]
                for h in await reader_highlights(app, asgi_get, headers, item_id)
            ],
            [h["quote"] for h in listed["highlights"]],
            status["highlights"],
            db.execute(
                "SELECT note FROM highlights WHERE id = ?", (theirs,)
            ).fetchone(),
        )

    assert run(body) == (404, 404, ["mine"], ["mine"], 1, (None,))


def test_a_search_reads_on_past_a_page_of_other_highlights(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        wanted = []
        for n in range(120):
            made = await make(
                app, asgi_get, headers, item_id, new("rare word" if n % 2 else "x", n)
            )
            if n % 2:
                wanted.append(made["id"])
        pages = []
        path = "/api/highlights?q=rare"
        while True:
            _, page = await send(app, asgi_get, headers, "GET", path)
            pages.append([h["id"] for h in page["highlights"]])
            if page["next_cursor"] is None:
                break
            path = f"/api/highlights?q=rare&cursor={url_quote(page['next_cursor'])}"
        return wanted, pages

    wanted, pages = run(body)
    assert [len(page) for page in pages] == [50, 10]
    assert [id_ for page in pages for id_ in page] == list(reversed(wanted))


def test_a_removed_highlight_s_id_never_reaches_a_newer_one(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        old = (await make(app, asgi_get, headers, item_id, new("old")))["id"]
        path = f"/api/highlights/{old}"
        await send(app, asgi_get, headers, "DELETE", path, {"was": None})
        await make(app, asgi_get, headers, item_id, new("newer", 50, note="Keep"))
        # What a page that still shows the removed one may send.
        change = {"note": "Stale", "was": None}
        patched = await send(app, asgi_get, headers, "PATCH", path, change)
        shown = {"was": None}
        deleted = await send(app, asgi_get, headers, "DELETE", path, shown)
        await make(app, asgi_get, headers, item_id, new("third", 90, merges=[old]))
        kept = await reader_highlights(app, asgi_get, headers, item_id)
        return patched[0], deleted[0], [(h["quote"], h["note"]) for h in kept]

    assert run(body) == (404, 404, [("newer", "Keep"), ("third", None)])
