# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from feedora.core.db import start_database
from feedora.items.media import Media
from feedora.items.storage import (
    Entry,
    Outcome,
    decompress,
    one_line,
    store_entries,
    store_entry,
)

NOW = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=30)


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path)
    yield db
    db.close()


def add_source(db, kind="rss", url="https://example.com/feed") -> int:
    [source_id] = db.writer.execute(
        "INSERT INTO sources (kind, url, title, created_at)"
        " VALUES (?, ?, 'A source', '2026-11-01T09:00:00Z') RETURNING id",
        (kind, url),
    ).fetchone()
    return source_id


def item(db, item_id):
    return db.reader.execute(
        "SELECT url, url_key, title, author, published_at, first_seen_at,"
        " t.feed_content_z, lang"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()


def appearances(db):
    return db.reader.execute(
        "SELECT item_id, source_id, guid, comments_url, first_seen_at"
        " FROM item_sources ORDER BY first_seen_at, source_id"
    ).fetchall()


def count(db, table):
    return db.reader.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def search(db, query):
    rows = db.reader.execute(
        "SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (query,)
    )
    return [rowid for [rowid] in rows]


ENTRY = Entry(
    guid="post-1",
    url="https://www.example.com/2026/11/post/?utm_source=rss",
    title="Éléphants à Paris",
    author="Ada",
    published_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
    content="<p>The feed text</p>",
    lang="fr",
)


def test_a_new_entry_becomes_an_item_with_one_appearance(db):
    source = add_source(db)
    stored = store_entry(db.writer, source, ENTRY, NOW)

    assert stored.outcome is Outcome.NEW
    url, key, title, author, published, first_seen, content, lang = item(
        db, stored.item_id
    )
    assert (url, key) == (ENTRY.url, "https://example.com/2026/11/post")
    assert (title, author) == ("Éléphants à Paris", "Ada")
    assert (published, first_seen) == ("2026-11-01T12:00:00Z", "2026-11-01T10:00:00Z")
    assert decompress(content) == "<p>The feed text</p>"
    assert lang == "fr"
    assert appearances(db) == [
        (stored.item_id, source, "post-1", None, "2026-11-01T10:00:00Z")
    ]
    # The title is searchable at once, diacritics folded.
    assert search(db, "elephants paris") == [stored.item_id]


def test_two_sources_carrying_the_same_link_make_one_item(db):
    blog = add_source(db)
    hn = add_source(db, "hn", "https://news.ycombinator.com/")
    first = store_entry(db.writer, blog, ENTRY, NOW)
    second = store_entry(
        db.writer,
        hn,
        Entry(
            guid="hn-42",
            url="http://example.com/2026/11/post#top",
            title="Elephants in Paris (example.com)",
            comments_url="https://news.ycombinator.com/item?id=42",
        ),
        LATER,
    )

    assert (second.item_id, second.outcome) == (first.item_id, Outcome.ATTACHED)
    assert count(db, "items") == 1
    assert appearances(db) == [
        (first.item_id, blog, "post-1", None, "2026-11-01T10:00:00Z"),
        (
            first.item_id,
            hn,
            "hn-42",
            "https://news.ycombinator.com/item?id=42",
            "2026-11-01T10:30:00Z",
        ),
    ]
    # The item keeps what the first source said.
    assert item(db, first.item_id)[2] == "Éléphants à Paris"
    assert search(db, "elephants") == [first.item_id]


def test_an_edited_entry_is_ignored(db):
    source = add_source(db)
    first = store_entry(db.writer, source, ENTRY, NOW)
    edited = Entry(
        guid="post-1",
        url="https://example.com/2026/11/post-renamed",
        title="A new title",
        author="Someone else",
        published_at=NOW + timedelta(days=1),
        content="<p>Rewritten</p>",
    )
    stored = store_entry(db.writer, source, edited, LATER)

    assert (stored.item_id, stored.outcome) == (first.item_id, Outcome.KNOWN)
    assert count(db, "items") == count(db, "item_sources") == 1
    assert item(db, first.item_id)[:6] == (
        ENTRY.url,
        "https://example.com/2026/11/post",
        "Éléphants à Paris",
        "Ada",
        "2026-11-01T12:00:00Z",
        "2026-11-01T10:00:00Z",
    )
    assert decompress(item(db, first.item_id)[6]) == "<p>The feed text</p>"
    assert search(db, "new") == []


def test_a_later_entry_fills_only_the_gaps(db):
    blog = add_source(db)
    hn = add_source(db, "hn", "https://news.ycombinator.com/")
    bare = Entry(guid="hn-42", url=ENTRY.url, title="Elephants")
    first = store_entry(db.writer, hn, bare, NOW)
    store_entry(
        db.writer,
        hn,
        Entry(
            guid="hn-42",
            url=ENTRY.url,
            title="Ignored",
            content="<p>Story text</p>",
            comments_url="https://news.ycombinator.com/item?id=42",
        ),
        LATER,
    )
    store_entry(db.writer, blog, ENTRY, LATER)

    _, _, title, author, published, _, content, lang = item(db, first.item_id)
    assert (title, author, published) == ("Elephants", "Ada", "2026-11-01T12:00:00Z")
    assert lang == "fr"
    assert decompress(content) == "<p>Story text</p>"
    assert appearances(db)[0][3] == "https://news.ycombinator.com/item?id=42"


def title_only(db, item_id):
    db.writer.execute(
        "UPDATE items SET content_from = 'none', page_retry_at = :at, page_tries = 1"
        " WHERE id = :id",
        {"at": "2026-11-01T10:30:00Z", "id": item_id},
    )


def extraction(db, item_id):
    return db.reader.execute(
        "SELECT content_from, page_retry_at, page_tries FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()


@pytest.mark.parametrize("known", [True, False])
def test_a_late_feed_text_sends_a_title_only_article_to_extraction_once(db, known):
    source_id = add_source(db)
    item_id = store_entry(
        db.writer, source_id, replace(ENTRY, content=None), NOW
    ).item_id
    title_only(db, item_id)
    if not known:
        source_id = add_source(db, url="https://other.example.com/feed")

    late = store_entry(db.writer, source_id, ENTRY, LATER)
    assert (late.item_id, late.outcome) == (item_id, Outcome.FILLED)
    assert extraction(db, item_id) == (None, None, 0)

    # The feed text gave nothing to read either: not tried at each fetch.
    title_only(db, item_id)
    again = store_entry(db.writer, source_id, ENTRY, LATER)
    assert again.outcome is Outcome.KNOWN
    assert extraction(db, item_id)[0] == "none"


def test_a_late_feed_text_leaves_a_text_already_read(db):
    source_id = add_source(db)
    item_id = store_entry(
        db.writer, source_id, replace(ENTRY, content=None), NOW
    ).item_id
    db.writer.execute("UPDATE items SET content_from = 'page'")

    late = store_entry(db.writer, source_id, ENTRY, LATER)

    assert late.outcome is Outcome.KNOWN
    assert decompress(item(db, item_id)[6]) == ENTRY.content
    assert extraction(db, item_id)[0] == "page"


@pytest.mark.parametrize("source", ["the same", "another"])
def test_a_removed_text_is_not_stored_again(db, source):
    source_id = add_source(db)
    item_id = store_entry(db.writer, source_id, ENTRY, NOW).item_id
    db.writer.execute("DELETE FROM item_texts")
    db.writer.execute(
        "UPDATE items SET content_from = 'none',"
        " text_removed_at = '2026-11-01T10:10:00Z'"
    )
    if source == "another":
        source_id = add_source(db, url="https://other.example.com/feed")

    store_entry(db.writer, source_id, ENTRY, LATER)

    assert count(db, "item_texts") == 0
    assert extraction(db, item_id)[0] == "none"


def test_a_guid_given_to_another_article_fills_nothing(db):
    source_id = add_source(db)
    bare = Entry(guid="1", url="https://blog.example.com/a", title="First")
    item_id = store_entry(db.writer, source_id, bare, NOW).item_id
    title_only(db, item_id)
    media = Media("https://blog.example.com/b.mp3", "audio/mpeg", 60)
    other = replace(ENTRY, guid="1", media=media, comments_url="https://c.example.com")

    stored = store_entry(db.writer, source_id, other, LATER)

    assert (stored.item_id, stored.outcome) == (item_id, Outcome.KNOWN)
    assert item(db, item_id)[2:] == (
        *("First", None, None, "2026-11-01T10:00:00Z"),
        *(None, None),
    )
    assert appearances(db)[0][3] is None
    assert db.reader.execute("SELECT media_url FROM items").fetchone() == (None,)

    # A corrected title alone, or a corrected address, still fills.
    moved = replace(other, title="First")
    assert store_entry(db.writer, source_id, moved, LATER).outcome is Outcome.FILLED


def test_the_same_guid_in_two_sources_is_two_appearances(db):
    one, two = add_source(db), add_source(db, url="https://example.org/feed")
    store_entry(db.writer, one, ENTRY, NOW)
    other = store_entry(
        db.writer,
        two,
        Entry(guid="post-1", url="https://example.org/a", title="B"),
        NOW,
    )
    assert other.outcome is Outcome.NEW
    assert count(db, "items") == count(db, "item_sources") == 2


def test_an_entry_without_an_http_url_stores_nothing(db):
    source = add_source(db)
    with pytest.raises(ValueError):
        store_entry(
            db.writer,
            source,
            Entry(guid="x", url="mailto:a@example.com", title="A"),
            NOW,
        )
    assert count(db, "items") == count(db, "item_sources") == 0


def test_a_failed_write_leaves_nothing_behind(db):
    with pytest.raises(Exception, match="FOREIGN KEY"):
        store_entry(db.writer, 999, ENTRY, NOW)
    assert not db.writer.in_transaction
    assert count(db, "items") == count(db, "item_sources") == 0
    assert search(db, "elephants") == []


def test_deleting_a_source_cascades_to_its_appearances(db):
    source = add_source(db)
    stored = store_entry(db.writer, source, ENTRY, NOW)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'admin', 'x', 'admin', '2026-11-01T09:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
        " VALUES (1, ?, '2026-11-01T10:05:00Z', 'open')",
        (stored.item_id,),
    )
    db.writer.execute("DELETE FROM sources WHERE id = ?", (source,))
    assert count(db, "item_sources") == 0
    db.writer.execute("DELETE FROM items WHERE id = ?", (stored.item_id,))
    db.writer.execute("DELETE FROM items_fts WHERE rowid = ?", (stored.item_id,))
    assert count(db, "item_state") == 0
    assert search(db, "elephants") == []


def test_a_repost_in_the_same_source_is_one_more_appearance(db):
    hn = add_source(db, "hn", "https://news.ycombinator.com/")
    first = store_entry(db.writer, hn, Entry("hn-1", ENTRY.url, "A"), NOW)
    again = store_entry(db.writer, hn, Entry("hn-2", ENTRY.url, "A"), LATER)
    assert (again.item_id, again.outcome) == (first.item_id, Outcome.ATTACHED)
    assert [row[2] for row in appearances(db)] == ["hn-1", "hn-2"]


def test_an_item_listed_now_lists_by_its_arrival_not_its_date(db):
    source_id = add_source(db, kind="pages", url="feedora:pages")
    entry = Entry(
        guid="g1",
        url="https://example.com/old",
        title="Old",
        published_at=NOW - timedelta(days=3000),
    )
    item_id = store_entry(db.writer, source_id, entry, NOW, listed_now=True).item_id

    [listed_at, published_at] = db.reader.execute(
        "SELECT listed_at, published_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    assert listed_at == "2026-11-01T10:00:00Z"
    assert published_at.startswith("2018-")


def listed(db, item_id):
    return db.reader.execute(
        "SELECT published_at, listed_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()


def test_an_older_date_from_another_feed_moves_an_undated_article(db):
    first, second = add_source(db), add_source(db, url="https://example.org/feed")
    item_id = store_entry(db.writer, first, Entry("g1", ENTRY.url, "A"), NOW).item_id
    dated = Entry("g2", ENTRY.url, "A", published_at=NOW - timedelta(days=2))

    store_entry(db.writer, second, dated, LATER)

    assert listed(db, item_id) == ("2026-10-30T10:00:00Z",) * 2


def test_a_later_date_or_a_saved_page_keeps_the_article_s_place(db):
    feed = add_source(db)
    pages = add_source(db, kind="pages", url="feedora:pages")
    later = store_entry(db.writer, feed, Entry("g1", ENTRY.url, "A"), NOW).item_id
    store_entry(db.writer, feed, Entry("g1", ENTRY.url, "A", published_at=LATER), LATER)
    page = Entry("p1", "https://example.com/saved", "B")
    saved = store_entry(db.writer, pages, page, NOW, listed_now=True).item_id
    store_entry(
        db.writer,
        feed,
        Entry("g3", page.url, "B", published_at=NOW - timedelta(days=2)),
        LATER,
    )

    assert listed(db, later) == ("2026-11-01T10:30:00Z", "2026-11-01T10:00:00Z")
    assert listed(db, saved)[1] == "2026-11-01T10:00:00Z"


def test_an_entry_with_half_an_emoji_is_stored(db):
    half = "Hi \ud83d"
    entry = Entry(half, "https://blog.example.com/a", half, half, content=half)

    assert store_entries(db.writer, add_source(db), [entry], NOW) == {Outcome.NEW: 1}

    [_, _, title, author, _, _, content_z, _] = item(db, 1)
    assert [title, author, decompress(content_z)] == ["Hi \ufffd"] * 3


def test_the_entries_of_one_fetch_are_stored_in_one_transaction(db):
    source_id = add_source(db)
    statements = []
    db.writer.set_trace_callback(statements.append)
    entries = [
        Entry(guid="a", url="https://blog.example.com/a", title="A"),
        # Not an http(s) URL once normalized: skipped, the others stay.
        Entry(guid="b", url="mailto:someone@example.com", title="B"),
        Entry(guid="c", url="https://blog.example.com/c", title="C"),
        Entry(guid="a2", url="https://blog.example.com/a", title="A again"),
    ]

    outcomes = store_entries(db.writer, source_id, entries, NOW)

    db.writer.set_trace_callback(None)
    assert outcomes == {Outcome.NEW: 2, Outcome.ATTACHED: 1}
    assert [s for s in statements if s.startswith(("BEGIN", "COMMIT"))] == [
        "BEGIN IMMEDIATE",
        "COMMIT",
    ]
    urls = [url for [url] in db.reader.execute("SELECT url FROM items ORDER BY id")]
    assert urls == ["https://blog.example.com/a", "https://blog.example.com/c"]
    assert count(db, "item_sources") == 3


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("  Two\n  lines\t", "Two lines"),
        ("NUL\x00here", "NUL here"),
        ("C1\x85and DEL\x7f", "C1 and DEL"),
        # The joiners and direction marks are kept: emoji and scripts need them.
        ("Family 👨\u200d👩", "Family 👨\u200d👩"),
        (
            "\u0645\u06cc\u200c\u062e\u0648\u0627\u0645 \u200fv2",
            "\u0645\u06cc\u200c\u062e\u0648\u0627\u0645 \u200fv2",
        ),
        # Those that hide or reverse part of a title are dropped.
        ("zero\u200bwidth\ufeff", "zerowidth"),
        ("HN \u202egnp.exe\u202c search", "HN gnp.exe search"),
        ("\u2066isolate\u2069 d", "isolate d"),
        ("\x00\x01", ""),
    ],
)
def test_one_line_makes_a_title_plain(text, line):
    assert one_line(text) == line
