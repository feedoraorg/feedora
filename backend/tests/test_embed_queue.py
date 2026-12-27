# SPDX-License-Identifier: AGPL-3.0-only

"""The work queues of the embed and extract loops (architecture §8): triggers
keep `embed_queue` equal to the articles waiting for a vector, and neither
loop's query walks the archive."""

import random

import numpy as np
import pytest
from articles import add_item, add_source, hide

from feedora.core.db import MIGRATIONS_DIR, migrate, start_database, transaction
from feedora.embeddings.loop import _WAITING
from feedora.embeddings.vectors import delete, store

# The query the embed loop ran before the queue: the oracle.
ORACLE = f"SELECT i.id FROM items i WHERE {_WAITING} ORDER BY i.id"


@pytest.fixture
def db(tmp_path):
    database = start_database(tmp_path)
    yield database.writer
    database.close()


def queued(db) -> list[int]:
    return [i for [i] in db.execute("SELECT item_id FROM embed_queue ORDER BY 1")]


def waiting(db) -> list[int]:
    return [i for [i] in db.execute(ORACLE)]


def extract(db, item_id: int, content_from: str = "page") -> None:
    db.execute(
        "UPDATE items SET content_from = ?, text_hash = 'h' WHERE id = ?",
        (content_from, item_id),
    )


def test_the_queue_follows_every_change_of_an_article(db):
    """Random changes, as the app's code paths make them, in random
    transactions: after each, the queue is what the old query finds."""
    rng = random.Random(358)
    source_id = add_source(db)
    vector = np.ones(4, np.float32)
    ids: list[int] = []
    most_waiting = most_stored = 0
    for step in range(1500):
        if not ids or rng.randrange(4) == 0:
            # Stored in a transaction of its own.
            ids.append(add_item(db, source_id, step))
            assert queued(db) == waiting(db), f"step {step}"
            continue
        with transaction(db):
            for _ in range(rng.randint(1, 3)):
                if not ids:
                    break
                item_id = rng.choice(ids)
                operation = rng.randrange(1, 11)
                if operation == 1:
                    extract(db, item_id, rng.choice(["page", "feed", "none"]))
                elif operation == 2:
                    # A restored article, or Re-fetch's first step.
                    db.execute(
                        "UPDATE items SET content_from = NULL WHERE id = ?", (item_id,)
                    )
                elif operation == 3:
                    hide(db, item_id)
                elif operation == 4:
                    db.execute(
                        "UPDATE items SET hidden_at = NULL, hidden_by_rule_id = NULL"
                        " WHERE id = ?",
                        (item_id,),
                    )
                elif operation == 5:
                    # Keep article text.
                    db.execute(
                        "UPDATE items SET text_removed_at = '2026-11-25T04:00:00Z'"
                        " WHERE id = ?",
                        (item_id,),
                    )
                    delete(db, item_id)
                elif operation == 6:
                    db.execute(
                        "UPDATE items SET text_removed_at = NULL WHERE id = ?",
                        (item_id,),
                    )
                elif operation == 7:
                    # The embed loop's write, which stores only a waiting one.
                    if item_id in waiting(db):
                        store(db, item_id, vector)
                elif operation == 8:
                    # A new text: the vector goes.
                    delete(db, item_id)
                elif operation == 9:
                    # Hidden purge, or a source's article deleted.
                    db.execute("DELETE FROM items WHERE id = ?", (item_id,))
                    ids.remove(item_id)
                else:
                    db.execute(
                        "UPDATE items SET first_seen_at = ? WHERE id = ?",
                        (f"2026-11-{rng.randint(1, 28):02d}T10:00:00Z", item_id),
                    )
        assert queued(db) == waiting(db), f"step {step}"
        most_waiting = max(most_waiting, len(waiting(db)))
        [stored] = db.execute("SELECT count(*) FROM embeddings").fetchone()
        most_stored = max(most_stored, stored)
    # The run went through the states it should.
    assert most_waiting > 2
    assert most_stored > 2


def test_reset_embeddings_queues_every_article_again(db):
    source_id = add_source(db)
    ids = [add_item(db, source_id, n) for n in range(3)]
    with transaction(db):
        for item_id in ids:
            extract(db, item_id)
            store(db, item_id, np.ones(4, np.float32))
    assert queued(db) == []

    db.execute("DELETE FROM embeddings")

    assert queued(db) == ids


def test_the_queue_keeps_each_article_s_arrival(db):
    source_id = add_source(db)
    item_id = add_item(db, source_id, 1)
    extract(db, item_id)

    assert db.execute("SELECT item_id, first_seen_at FROM embed_queue").fetchall() == (
        db.execute("SELECT id, first_seen_at FROM items").fetchall()
    )


def test_the_migration_queues_the_articles_already_waiting(tmp_path):
    database = start_database(tmp_path / "new")
    database.close()
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name.startswith("0042"):
            break
        (migrations / path.name).write_text(path.read_text())
    old = start_database(tmp_path / "old")
    try:
        db = old.writer
        # Built at the version before the queue, then filled.
        db.execute("PRAGMA user_version = 0")
        for name in ["embed_queue"]:
            db.execute(f"DROP TABLE IF EXISTS {name}")
        db.execute("DROP INDEX IF EXISTS items_unextracted")
        for [trigger] in db.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'trigger'"
            " AND name LIKE 'embed_queue_%'"
        ).fetchall():
            db.execute(f"DROP TRIGGER {trigger}")
        db.execute(f"PRAGMA user_version = {len(list(migrations.glob('*.sql')))}")
        source_id = add_source(db)
        ids = [add_item(db, source_id, n) for n in range(5)]
        for item_id in ids[:4]:
            extract(db, item_id)
        hide(db, ids[1])
        store(db, ids[2], np.ones(4, np.float32))

        # Only this migration, not the later ones the database already has.
        queue = MIGRATIONS_DIR / "0042_embed_queue.sql"
        (migrations / queue.name).write_text(queue.read_text())
        migrate(db, tmp_path / "backups", migrations)

        assert queued(db) == [ids[0], ids[3]] == waiting(db)
    finally:
        old.close()


def plan(db, sql: str, parameters=()) -> str:
    return " | ".join(
        row[-1] for row in db.execute(f"EXPLAIN QUERY PLAN {sql}", parameters)
    )


def test_the_loops_read_their_queue_and_partial_indexes(db):
    embed = plan(
        db,
        "SELECT i.id FROM embed_queue q JOIN items i ON i.id = q.item_id"
        " WHERE q.item_id NOT IN (SELECT value FROM json_each('[]'))"
        " ORDER BY q.first_seen_at DESC, q.item_id DESC LIMIT 9",
    )
    unextracted = plan(
        db,
        "SELECT id, url FROM items WHERE hidden_at IS NULL AND content_from IS NULL"
        " ORDER BY first_seen_at DESC, id DESC LIMIT 9",
    )
    retry = plan(
        db,
        "SELECT id, url FROM items WHERE hidden_at IS NULL"
        " AND content_from IS NOT NULL AND page_retry_at <= ?"
        " ORDER BY first_seen_at DESC, id DESC LIMIT 9",
        ("2026-11-25T10:00:00Z",),
    )

    assert "INDEX embed_queue_first_seen_at" in embed, embed
    assert "INDEX items_unextracted" in unextracted, unextracted
    assert "USING INDEX items_page_retry_at" in retry, retry
    assert "TEMP B-TREE" not in embed + unextracted
