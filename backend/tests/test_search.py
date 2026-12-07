import json
import unicodedata
from datetime import timedelta
from urllib.parse import quote

import pytest
from articles import NOW, add_item, add_source, hide, set_state, set_text

from feedora.items.search import Term, fold, parse, readable, snippet


@pytest.mark.parametrize(
    ("typed", "match"),
    [
        ("rust", '"rust"*'),
        ("rust async", '"rust" AND "async"*'),
        ("  rust   async", '"rust" AND "async"*'),
        # A space after the last word ends it.
        ("rust async ", '"rust" AND "async"'),
        ('"open source" rust', '"open source" AND "rust"*'),
        ('rust "open source"', '"rust" AND "open source"'),
        ('"open source', '"open source"'),
        ("rust -go", '("rust") NOT ("go")'),
        ('rust -"open source" -go', '("rust") NOT ("open source" OR "go")'),
        ("-go rust", '("rust"*) NOT ("go")'),
        ("Été", '"Été"*'),
        ("c++", '"c++"*'),
        ("e-mail", '"e-mail"*'),
        ('say"hi', '"say""hi"*'),
        ("title:rust", '"title:rust"*'),
        ("rust AND OR NOT NEAR", '"rust" AND "AND" AND "OR" AND "NOT" AND "NEAR"*'),
        # A part without words is left out, so the word before it is the last.
        ("rust *", '"rust"*'),
        ("rust !!!", '"rust"*'),
        ("rust -", '"rust"*'),
        ("rust\0go", '"rust" AND "go"*'),
        ("--rust go", '("go"*) NOT ("-rust")'),
    ],
)
def test_typed_words_become_a_quoted_expression(typed, match):
    parsed = parse(typed)
    assert parsed is not None
    assert parsed.match == match


@pytest.mark.parametrize(
    "typed", ["", "   ", "-rust", '-rust -"open source"', '"', "* ! ?"]
)
def test_nothing_to_match_is_no_query(typed):
    assert parse(typed) is None


def test_exclusions_have_an_expression_of_their_own():
    parsed = parse('rust -go -"open source"')
    assert parsed is not None
    assert parsed.excluded == '"go" OR "open source"'
    assert parsed.wanted == "rust"
    spaced = parse('  Rust   "open   source" -go')
    assert spaced is not None
    assert spaced.wanted == "Rust open source"
    plain = parse("rust")
    assert plain is not None
    assert plain.excluded is None


def test_the_terms_are_folded_as_the_index_folds_them():
    parsed = parse('Été "Crème brûlée" -noël')
    assert parsed is not None
    assert parsed.terms == (
        Term(("ete",), False),
        Term(("creme", "brulee"), False),
    )
    assert fold("ÉTÉ à Noël, œuvre") == "ete a noel, œuvre"


ODD_INPUTS = [
    'a"b',
    '"""',
    "a AND",
    "(",
    ")",
    "NEAR(a b)",
    "a:b",
    "^a",
    "a*b",
    "{a b}:c",
    "-",
    "'",
    "\\",
    "a\x00b",
    "日本語",
    "x" * 400,
]


def test_no_input_is_an_fts_error(run, app, asgi_get):
    async def body(db, headers):
        add_item(db, add_source(db), 1, title="a b c")
        for typed in ODD_INPUTS:
            status, page = await get(app, asgi_get, headers, f"q={quote(typed)}")
            assert status == 200, (typed, page)

    run(body)


async def get(app, asgi_get, headers, query):
    reply = await asgi_get(app, f"/api/search?{query}", headers)
    return reply.status, json.loads(reply.body)


async def ids(app, asgi_get, headers, query):
    status, page = await get(app, asgi_get, headers, query)
    assert status == 200, page
    return [row["id"] for row in page["items"]]


def test_title_matches_rank_first(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        in_text = add_item(db, source, 1, title="Weekly notes")
        set_text(db, in_text, "Some words about kernels and other things.")
        in_title = add_item(db, source, 2, title="Kernels explained")
        set_text(db, in_title, "Nothing else to see here.")
        other = add_item(db, source, 3, title="Gardening")
        set_text(db, other, "Tomatoes.")
        assert await ids(app, asgi_get, headers, "q=kernels") == [in_title, in_text]
        assert await ids(app, asgi_get, headers, "q=kernels&order=latest") == [
            in_title,
            in_text,
        ]

    run(body)


def test_accents_case_phrases_exclusions_and_prefix(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        summer = add_item(db, source, 1, title="L'été à Paris")
        set_text(db, summer, "Le **café** est bon, la crème brûlée aussi.")
        rust = add_item(db, source, 2, title="Rust async runtimes")
        set_text(db, rust, "Tokio and others, compared.")
        go = add_item(db, source, 3, title="Rust and Go")
        set_text(db, go, "Async in Go is different.")

        async def found(typed):
            return await ids(app, asgi_get, headers, f"q={quote(typed)}")

        assert await found("ETE") == [summer]
        assert await found("cafe") == [summer]
        assert await found('"creme brulee"') == [summer]
        assert await found('"brulee creme"') == []
        assert await found("asy") == sorted([rust, go])
        assert await found("-go rust asy") == [rust]
        # A word followed by an exclusion is complete.
        assert await found("rust asy -go") == []
        # Only the last word is a prefix.
        assert await found("rust asy") == sorted([rust, go])
        assert await found("asy rust") == []
        assert await found("-go") == []

    run(body)


def test_every_visible_article_matches_read_or_not(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        read = add_item(db, source, 1, title="Kernel one")
        set_state(db, read, read_at=NOW)
        unread = add_item(db, source, 2, title="Kernel two")
        hide(db, add_item(db, source, 3, title="Kernel three"))
        found = await ids(app, asgi_get, headers, "q=kernel&order=latest")
        assert found == [unread, read]

    run(body)


def test_filters_by_source_starred_and_date(run, app, asgi_get):
    async def body(db, headers):
        blog = add_source(db, title="Blog")
        news = add_source(db, title="News")
        old = add_item(db, blog, 1, seen=NOW - timedelta(days=10), title="Kernel old")
        starred = add_item(db, blog, 2, seen=NOW - timedelta(days=2), title="Kernel")
        set_state(db, starred, starred_at=NOW)
        recent = add_item(db, news, 3, seen=NOW, title="Kernel news")
        # Arrived now, published 5 days ago: the date bounds what rows show.
        archive = add_item(
            db, news, 4, seen=NOW, published=NOW - timedelta(days=5), title="Kernel"
        )

        async def found(query):
            return await ids(app, asgi_get, headers, f"q=kernel&order=latest&{query}")

        assert await found(f"source={blog}") == [starred, old]
        assert await found(f"source={news}") == [recent, archive]
        assert await found("starred=true") == [starred]
        since = quote((NOW - timedelta(days=3)).isoformat())
        until = quote(NOW.isoformat())
        assert await found(f"since={since}") == [recent, starred]
        assert await found(f"until={until}") == [starred, archive, old]
        assert await found(f"since={since}&until={until}") == [starred]
        status, page = await get(app, asgi_get, headers, "q=kernel&source=999")
        assert (status, page["code"]) == (404, "not_found")
        status, page = await get(app, asgi_get, headers, "q=kernel&since=2026-11-01")
        assert (status, page["code"]) == (422, "validation_error")

    run(body)


@pytest.mark.parametrize("order", ["relevance", "latest"])
def test_pages_follow_each_other(run, app, asgi_get, order):
    async def body(db, headers):
        source = add_source(db)
        for n in range(1, 121):
            item = add_item(
                db,
                source,
                n,
                seen=NOW + timedelta(minutes=n),
                title="Kernel" + " notes" * (n % 7),
            )
            set_text(db, item, "kernel " * (n % 5))
        seen, cursor, pages = [], None, 0
        while True:
            query = f"q=kernel&order={order}" + (f"&cursor={cursor}" if cursor else "")
            status, page = await get(app, asgi_get, headers, query)
            assert status == 200, page
            seen += [row["id"] for row in page["items"]]
            cursor, pages = page["next_cursor"], pages + 1
            if cursor is None:
                break
        assert pages == 3
        assert sorted(seen) == list(range(1, 121))
        expected = await all_in_one(db, order)
        assert seen == expected

    run(body)


async def all_in_one(db, order):
    key = "bm25(items_fts, 5.0, 1.0)" if order == "relevance" else "i.first_seen_at"
    direction = "ASC" if order == "relevance" else "DESC"
    rows = db.execute(
        f"SELECT i.id FROM items_fts f JOIN items i ON i.id = f.rowid"
        f" WHERE items_fts MATCH 'kernel' ORDER BY {key} {direction}, i.id {direction}"
    )
    return [item_id for (item_id,) in rows]


def test_a_cursor_of_the_other_order_is_refused(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        for n in range(1, 52):
            add_item(db, source, n, title="Kernel")
        _, page = await get(app, asgi_get, headers, "q=kernel&order=latest")
        cursor = page["next_cursor"]
        status, page = await get(app, asgi_get, headers, f"q=kernel&cursor={cursor}")
        assert (status, page["code"]) == (422, "validation_error")

    run(body)


def test_rows_carry_a_snippet(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db, title="Blog")
        item = add_item(db, source, 1, title="Notes")
        set_text(db, item, "# Notes\n\nThe **kernel** was [patched](https://e.com/p).")
        title_only = add_item(db, source, 2, title="Kernel only")
        _, page = await get(app, asgi_get, headers, "q=kernel&order=latest")
        rows = {row["id"]: row for row in page["items"]}
        assert rows[item]["snippet"] == [
            {"text": "Notes The ", "match": False},
            {"text": "kernel", "match": True},
            {"text": " was patched .", "match": False},
        ]
        blog = {"id": source, "title": "Blog", "sender": None}
        assert rows[item]["sources"] == [blog]
        assert rows[title_only]["snippet"] == []

    run(body)


def test_markdown_marks_are_left_out_of_snippets():
    markdown = (
        "## Title\n\n> A *quote*\n\n- one\n- two\n\n1. first\n\n"
        "| a | b |\n|---|:--|\n| c | d |\n\n`code` ![alt](x.png) \\*star\\* snake_case"
    )
    assert readable(markdown) == (
        "Title A quote one two first a b c d code alt star snake_case"
    )


def test_a_snippet_shows_the_place_with_most_terms():
    text = "rust " + "filler " * 60 + "rust and tokio together " + "filler " * 60
    parsed = parse("rust tokio")
    assert parsed is not None
    segments = snippet(text, parsed)
    assert segments[0].text == "…"
    matched = [segment.text for segment in segments if segment.match]
    assert matched == ["rust", "tokio"]
    assert segments[-1].text == "…"
    assert sum(len(segment.text) for segment in segments) <= 210


def test_a_snippet_matches_whole_words_and_prefixes_and_phrases():
    parsed = parse('"e mail" Café rus')
    assert parsed is not None
    segments = snippet("Trust no e-mail at the CAFÉ, cafés or rustic places", parsed)
    assert [(s.text, s.match) for s in segments] == [
        ("Trust no ", False),
        ("e-mail", True),
        (" at the ", False),
        ("CAFÉ", True),
        (", cafés or ", False),
        ("rus", True),
        ("tic places", False),
    ]


def test_without_a_match_in_the_text_a_snippet_is_its_beginning():
    parsed = parse("kernel")
    assert parsed is not None
    segments = snippet("word " * 100, parsed)
    assert [s.match for s in segments] == [False, False]
    assert segments[0].text.startswith("word word")
    assert segments[-1].text == "…"


def test_accents_written_as_separate_marks_still_match():
    decomposed = unicodedata.normalize("NFD", "Mon résumé est prêt.")
    parsed = parse("resume")
    assert parsed is not None
    assert [s.text for s in snippet(decomposed, parsed) if s.match] == ["résumé"]
    parsed = parse(unicodedata.normalize("NFD", "prêt"))
    assert parsed is not None
    assert [s.text for s in snippet("Mon résumé est prêt.", parsed) if s.match] == [
        "prêt"
    ]


def test_pick_these_n_picks_the_best_200_results_and_keeps_earlier_picks(
    run, app, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, title=f"Kernel {n}") for n in range(1, 211)]
        other = add_item(db, source, 300, title="Gardening")
        hidden = add_item(db, source, 301, title="Kernel hidden")
        hide(db, hidden)
        db.execute(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            " VALUES (1, ?, '2026-01-01 00:00:00')",
            (items[0],),
        )
        reply = await asgi_get(
            app, "/api/items/pick-search?q=kernel", headers, method="POST"
        )
        picks = db.execute(
            "SELECT item_id, picked_at FROM item_state WHERE picked_at IS NOT NULL"
        ).fetchall()
        found = await all_in_one(db, "relevance")
        best = [item for item in found if item != hidden][:200]
        return json.loads(reply.body), dict(picks), best, other, items

    picked, picks, best, other, items = run(body)
    assert picks.keys() == {*best, items[0]}
    assert other not in picks
    # One picked before keeps its time and isn't counted as picked now.
    assert picks[items[0]] == "2026-01-01 00:00:00"
    assert picked["ids"] == sorted(set(best) - {items[0]})
