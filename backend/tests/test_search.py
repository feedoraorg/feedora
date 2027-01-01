# SPDX-License-Identifier: AGPL-3.0-only

import json
import unicodedata
from datetime import timedelta
from urllib.parse import quote

import pytest
from articles import NOW, add_item, add_source, hide, set_state, set_text

from feedora.core.stored import stored_json
from feedora.items.search import (
    NO_FILTERS,
    Order,
    Term,
    find_page,
    fold,
    parse,
    readable,
    snippet,
)
from feedora.items.search_index import VERSION
from feedora.items.texts import update_search_index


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
        # A script without spaces: each character is a word.
        ("東京", '" 東  京 "*'),
        ("AI技術 -東", '("AI 技  術 ") NOT (" 東 ")'),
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
        # Without a time zone, or with no such time in UTC.
        for since in (
            "2026-11-01",
            "0001-01-01T00:00:00%2B01:00",
            "9999-12-31T23:59:59-12:00",
        ):
            status, page = await get(app, asgi_get, headers, f"q=kernel&since={since}")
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


@pytest.mark.parametrize("order", Order)
def test_only_the_texts_of_the_page_are_read(run, order):
    """Not those of every match, which sorting the whole rows reads."""

    async def body(db, headers):
        set_text(db, add_item(db, add_source(db), 1, title="Kernel"), "kernel")
        query = parse("kernel")
        assert query
        statements: list[str] = []
        db.set_trace_callback(statements.append)
        page = find_page(db, 1, query, order, NO_FILTERS, None)
        db.set_trace_callback(None)
        assert len(page.items) == 1
        [matches] = [sql for sql in statements if "MATCH" in sql]
        assert "item_texts" not in matches

    run(body)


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


@pytest.mark.parametrize(
    ("text", "found", "lost"),
    [
        (
            "新東京駅が開業しました。",
            ["東京", "京駅", "開業", "駅が開"],
            ["京東", "東駅"],
        ),
        ("新しいiPhoneの写真", ["iphone", "写真", "iPhoneの"], ["phone", "真写"]),
        ("カメラとガラス", ["ガラス", "メラ"], ["カラス"]),
        ("我们在北京大学学习", ["大学", "北京大学", "学习"], ["北大"]),
        ("ผมชอบดื่มกาแฟที่บ้าน", ["กาแฟ", "ที่", "ดื่ม"], ["ดม", "ทบ"]),
        ("ຂ້ອຍມັກກາເຟ", ["ກາເຟ"], ["ເຟກາ"]),
        ("ខ្ញុំចូលចិត្តកាហ្វេ", ["កាហ្វេ"], ["វេកា"]),
        ("ကျွန်တော်ကော်ဖီကြိုက်တယ်", ["ကော်ဖီ"], ["ဖီကော်"]),
        ("커피를 좋아해요", ["커피"], ["피를"]),
    ],
)
def test_a_word_is_found_inside_a_sentence_without_spaces(
    run, app, asgi_get, text, found, lost
):
    async def scenario(db, headers):
        source_id = add_source(db)
        title = add_item(db, source_id, "title", title=text)
        body = add_item(db, source_id, "body", title="News")
        set_text(db, body, f"Before. {text} After.")
        for words in found:
            _, page = await get(app, asgi_get, headers, f"q={quote(words)}")
            assert {row["id"] for row in page["items"]} == {title, body}, words
            shown = next(row for row in page["items"] if row["id"] == body)["snippet"]
            marked = "".join(part["text"] for part in shown if part["match"])
            assert fold(marked).startswith(fold(words)), words
        for words in lost:
            assert await ids(app, asgi_get, headers, f"q={quote(words)}") == [], words

    run(scenario)


def nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


@pytest.mark.parametrize(
    ("text", "found", "lost", "marked"),
    [
        # A letter and its mark stored apart, as in text copied from a Mac.
        (nfd("東京が空"), ["東京が空", nfd("東京が空")], ["東京か空"], "東京が空"),
        (nfd("한글 소식"), ["한글", nfd("한글")], ["한국"], "한글"),
        # Vowel signs are part of a word, a dot below isn't.
        ("तेल महंगा", ["तेल", '"तेल"'], ["ताल", '"ताल"', "तल"], "तेल"),
        ("आज हिन्दी दिवस", ["हिन्दी", "हिन्"], ["हिन्दू", "दी"], "हिन्दी"),
        ("यह सड़क बंद", ["सड़क", "सडक"], ["सुडक"], "सड़क"),
        ("பழைய தமிழ் நூல்", ["தமிழ்"], ["தமழ"], "தமிழ்"),
        ("क्\u200dष", ["क्\u200dष", "क्ष"], ["कष"], "क्\u200dष"),
        # Vowels few write.
        ("هذا بَيْت كبير", ["بيت", "بَيْت"], ["بنت", "يت"], "بَيْت"),
        ("مهم جدًا اليوم", ["جدا", "جدًا"], ["اليومي"], "جدًا"),
        ("שָׁלוֹם עולם", ["שלום"], ["לום"], "שָׁלוֹם"),
    ],
)
def test_a_word_keeps_its_signs_and_matches_without_its_optional_marks(
    run, app, asgi_get, text, found, lost, marked
):
    async def scenario(db, headers):
        source_id = add_source(db)
        title = add_item(db, source_id, "title", title=text)
        body = add_item(db, source_id, "body", title="News")
        set_text(db, body, f"Before. {text}. After.")
        for words in found:
            _, page = await get(app, asgi_get, headers, f"q={quote(words)}")
            assert {row["id"] for row in page["items"]} == {title, body}, words
            [row] = [row for row in page["items"] if row["id"] == body]
            [match] = [part["text"] for part in row["snippet"] if part["match"]]
            # A prefix highlights what was typed.
            whole = unicodedata.normalize("NFC", marked)
            assert match == (whole if words != "हिन्" else words)
        for words in lost:
            assert await ids(app, asgi_get, headers, f"q={quote(words)}") == [], words

    run(scenario)


def test_rows_stored_with_their_marks_apart_are_indexed_again(run, app, asgi_get):
    async def scenario(db, headers):
        source_id = add_source(db)
        title = nfd("한글 소식")
        item_id = add_item(db, source_id, "ko", title=title)
        db.execute("UPDATE settings SET value_json = '1' WHERE key = 'search_index'")
        db.execute(
            "UPDATE items_fts SET title = ?, content = '' WHERE rowid = ?",
            (title, item_id),
        )
        q = f"q={quote('한글')}"
        assert await ids(app, asgi_get, headers, q) == []
        update_search_index(db)
        assert await ids(app, asgi_get, headers, q) == [item_id]

    run(scenario)


def test_two_words_side_by_side_are_no_phrase():
    query = parse('"open source"')
    assert not any(part.match for part in snippet("opensource", query))
    assert any(part.match for part in snippet("open-source", query))


def test_rows_written_under_older_rules_are_indexed_again(run, app, asgi_get):
    async def scenario(db, headers):
        source_id = add_source(db)
        japanese = add_item(db, source_id, "ja", title="新東京駅")
        english = add_item(db, source_id, "en", title="Tokyo")
        set_text(db, english, "In 新東京駅 today")
        plain = add_item(db, source_id, "plain", title="Only English")
        db.execute("DELETE FROM settings WHERE key = 'search_index'")
        for item_id, title, text in (
            (japanese, "新東京駅", ""),
            (english, "Tokyo", "In 新東京駅 today"),
        ):
            db.execute(
                "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
                (title, text, item_id),
            )
        q = f"q={quote('東京')}"
        assert await ids(app, asgi_get, headers, q) == []
        update_search_index(db)
        assert set(await ids(app, asgi_get, headers, q)) == {japanese, english}
        assert await ids(app, asgi_get, headers, "q=english") == [plain]
        assert await ids(app, asgi_get, headers, "q=today") == [english]
        # Once is enough.
        before = db.total_changes
        update_search_index(db)
        assert db.total_changes == before

    run(scenario)


def test_a_full_disk_puts_the_index_update_off(run, caplog):
    async def scenario(db, headers):
        source_id = add_source(db)
        for n in range(20):
            set_text(db, add_item(db, source_id, n), "新東京駅" * 500)
        db.execute("DELETE FROM settings WHERE key = 'search_index'")
        db.execute("VACUUM")
        [pages] = db.execute("PRAGMA page_count").fetchone()
        db.execute(f"PRAGMA max_page_count = {pages}")
        update_search_index(db)
        assert "Search index not updated" in caplog.text
        assert stored_json(db, "search_index") is None
        db.execute("PRAGMA max_page_count = 1000000")
        update_search_index(db)
        assert stored_json(db, "search_index") == str(VERSION)

    run(scenario)
