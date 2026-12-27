# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import UTC, datetime, timedelta

import pytest
from articles import add_item, add_source, set_state, set_texts, texts

from feedora.auth.accounts import create_account
from feedora.core.db import start_database, transaction
from feedora.items.retention import remove_old_texts, text_removal
from feedora.items.search_index import index_text
from feedora.items.storage import Entry, store_entry
from feedora.items.texts import Text, write_text

NOW = datetime(2026, 11, 12, 4, tzinfo=UTC)
OLD = NOW - timedelta(days=366)
RECENT = NOW - timedelta(days=364)
TEXT = "The words of an article that someone read long ago, now old enough to go."


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path).writer
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
    return db


def article(db, n, seen=OLD, read=True, starred=False, source=None) -> int:
    """A read article with a text, its search row, a summary, a translation and
    a chat."""
    item_id = add_item(db, source or add_source(db), n, seen=seen)
    with transaction(db):
        write_text(db, item_id, f"A{n}", Text("page", TEXT), pending_only=False)
        set_texts(db, item_id, feed_content_z=b"\x00")
        if read or starred:
            set_state(
                db,
                item_id,
                read_at=seen if read else None,
                starred_at=seen if starred else None,
            )
        db.execute(
            "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
            " shortened, created_at) VALUES (?, 'article', 'en', 'TL;DR', 'm', 'p',"
            " 0, '2026-01-01T00:00:00Z')",
            (item_id,),
        )
        db.execute(
            "INSERT INTO translations (item_id, lang, title, text, model,"
            " prompt_hash, created_at) VALUES (?, 'fr', 'T', 'Texte', 'm', 'p',"
            " '2026-01-01T00:00:00Z')",
            (item_id,),
        )
        db.execute(
            "INSERT INTO chats (user_id, item_id, messages_json, updated_at)"
            " VALUES (1, ?, '[]', '2026-01-01T00:00:00Z')",
            (item_id,),
        )
    return item_id


def removed(db, item_id) -> bool:
    [at] = db.execute(
        "SELECT text_removed_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    text, feed = texts(db, item_id)
    return text is None and feed is None and at is not None


def found(db, words) -> list[int]:
    return [
        rowid
        for [rowid] in db.execute(
            "SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (words,)
        )
    ]


def count(db, table, item_id) -> int:
    return db.execute(
        f"SELECT count(*) FROM {table} WHERE item_id = ?", (item_id,)
    ).fetchone()[0]


def test_old_read_articles_lose_their_text_and_what_was_made_from_it(db):
    old = article(db, 1)
    recent = article(db, 2, seen=RECENT)
    with transaction(db):
        db.executemany(
            "INSERT INTO embeddings (item_id, vec) VALUES (?, x'0000803f')",
            [(old,), (recent,)],
        )
        db.executemany(
            "INSERT INTO item_scores (user_id, item_id, score, first_score,"
            " model_version) VALUES (1, ?, 0.5, 0.5, 0)",
            [(old,), (recent,)],
        )
        db.executemany(
            "INSERT INTO item_pictures (item_id, picture, fetched_at)"
            " VALUES (?, x'00', '2026-11-01T10:00:00Z')",
            [(old,), (recent,)],
        )

    assert text_removal(db, NOW, 365).model_dump() == {
        "articles": 1,
        "summaries": 1,
        "translations": 1,
        "chats": 1,
    }
    assert remove_old_texts(db, NOW, 365) == 1

    assert removed(db, old) and not removed(db, recent)
    assert (count(db, "summaries", old), count(db, "chats", old)) == (0, 0)
    assert (count(db, "summaries", recent), count(db, "chats", recent)) == (1, 1)
    assert (count(db, "translations", old), count(db, "translations", recent)) == (
        0,
        1,
    )
    assert (count(db, "embeddings", old), count(db, "embeddings", recent)) == (0, 1)
    assert (count(db, "item_scores", old), count(db, "item_scores", recent)) == (0, 1)
    assert (count(db, "item_pictures", old), count(db, "item_pictures", recent)) == (
        0,
        1,
    )
    # The title stays searchable, the text no longer is.
    assert found(db, "A1") == [old]
    assert found(db, "someone") == [recent]
    # The row, its appearance and state stay, so the feed finds it known.
    entry = Entry(guid="g1", url="https://example.com/1", title="A1")
    assert store_entry(db, 1, entry, NOW).item_id == old
    assert db.execute("SELECT read_at FROM item_state WHERE item_id = ?", (old,))
    # A second run finds nothing more.
    assert remove_old_texts(db, NOW, 365) == 0


def test_unread_starred_picked_highlighted_and_saved_articles_keep_their_text(db):
    unread = article(db, 1, read=False)
    starred = article(db, 2, starred=True)
    picked = article(db, 4)
    highlighted = article(db, 5)
    with transaction(db):
        db.execute(
            "UPDATE item_state SET picked_at = ? WHERE item_id = ?",
            ("2026-01-01T00:00:00Z", picked),
        )
        db.execute(
            "INSERT INTO highlights (user_id, item_id, quote, prefix, suffix, start,"
            " created_at, updated_at) VALUES (1, ?, 'words', '', '', 4,"
            " '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (highlighted,),
        )
        [pages] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at) VALUES"
            " ('pages', '', 'Saved pages', '2026-01-01T00:00:00Z') RETURNING id"
        ).fetchone()
    saved = article(db, 3, source=pages)

    assert remove_old_texts(db, NOW, 365) == 0
    assert not any(
        removed(db, item) for item in (unread, starred, picked, highlighted, saved)
    )


def test_a_title_without_spaces_is_still_found_once_the_text_is_gone(db):
    item_id = article(db, 1)
    title = "新東京駅が開業しました"
    with transaction(db):
        db.execute("UPDATE items SET title = ? WHERE id = ?", (title, item_id))
        write_text(db, item_id, title, Text("page", "本文です。"), pending_only=False)
    assert remove_old_texts(db, NOW, 365) == 1
    assert found(db, f'"{index_text("東京")}"') == [item_id]
    assert found(db, f'"{index_text("本文")}"') == []


def test_forever_removes_nothing(db):
    item = article(db, 1)

    assert remove_old_texts(db, NOW, 0) == 0
    assert not removed(db, item)


def test_a_new_text_clears_the_removal(db):
    item = article(db, 1)
    remove_old_texts(db, NOW, 365)

    with transaction(db):
        write_text(db, item, "A1", Text("page", TEXT), pending_only=False)

    assert db.execute(
        "SELECT text_removed_at FROM items WHERE id = ?", (item,)
    ).fetchone() == (None,)
    assert found(db, "someone") == [item]


def test_the_confirmation_counts_and_the_reader_tells(run, app, asgi_get):
    async def body(db, headers):
        item = article(db, 1)
        get = lambda path: asgi_get(app, path, headers)  # noqa: E731
        counts = await get("/api/settings/text-removal?days=182")
        forever = await get("/api/settings/text-removal?days=0")
        other = await get("/api/settings/text-removal?days=30")
        remove_old_texts(db, datetime.now(UTC), 182)
        reader = await get(f"/api/items/{item}")
        return counts, forever, other, json.loads(reader.body)

    counts, forever, other, item = run(body)

    assert json.loads(counts.body) == {
        "articles": 1,
        "summaries": 1,
        "translations": 1,
        "chats": 1,
    }
    assert json.loads(forever.body) == {
        "articles": 0,
        "summaries": 0,
        "translations": 0,
        "chats": 0,
    }
    assert other.status == 422
    assert (item["text_removed"], item["text"], item["has_feed_text"]) == (
        True,
        None,
        False,
    )


def test_old_articles_lose_their_model_topics_and_keep_the_users(db):
    old = article(db, 1)
    recent = article(db, 2, seen=RECENT)
    with transaction(db):
        topics = [
            topic_id
            for [topic_id] in db.execute(
                "INSERT INTO topics (user_id, name, description, keywords, threshold)"
                " VALUES (1, 'A', '', '', 0.77), (1, 'B', '', '', 0.77) RETURNING id"
            )
        ]
        db.executemany(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, ?)",
            [
                (old, topics[0], "model"),
                (old, topics[1], "user"),
                (recent, topics[0], "model"),
            ],
        )

    remove_old_texts(db, NOW, 365)

    assert db.execute(
        "SELECT item_id, topic_id, source FROM item_topics ORDER BY 1, 2"
    ).fetchall() == [(old, topics[1], "user"), (recent, topics[0], "model")]
