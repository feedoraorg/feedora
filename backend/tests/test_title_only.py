# SPDX-License-Identifier: AGPL-3.0-only

"""The ranking's title-only flag reads `items.content_len`, which is NULL exactly
when the article has no stored text: the same answer as `item_texts`, without
reading that table."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from articles import add_item, add_source, set_state

from feedora.auth.accounts import create_account
from feedora.core.db import start_database, transaction
from feedora.items.retention import remove_old_texts
from feedora.items.texts import Text, write_text
from feedora.ranking.model import Columns, row_facts

NOW = datetime(2026, 11, 25, 4, tzinfo=UTC)
OLD = NOW - timedelta(days=400)
TEXT = "The words of an article, long enough to be a text of its own."


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path).writer
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
    return db


def no_text(db) -> set[int]:
    """The articles without a stored text, as the flag was read before."""
    return {
        item_id
        for [item_id] in db.execute(
            "SELECT i.id FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
            " WHERE t.content_md_z IS NULL"
        )
    }


def flagged(db, ids: list[int]) -> set[int]:
    facts = row_facts(db, Columns(topics=[], sources=[]), np.array(ids))
    flags = facts.title_only[:, 0]
    return {item_id for item_id, flag in zip(ids, flags, strict=True) if flag}


def write(db, item_id: int, text: Text) -> None:
    with transaction(db):
        write_text(db, item_id, "A", text, pending_only=False)


def test_the_flag_matches_the_stored_text_in_every_state(db):
    source = add_source(db)
    ids = [add_item(db, source, n, seen=OLD) for n in range(10)]
    page, none, pdf, feed, empty, refetched, emptied, removed, again, waiting = ids
    write(db, page, Text("page", TEXT))
    write(db, none, Text("none"))
    write(db, pdf, Text("pdf"))
    write(db, feed, Text("feed", TEXT))
    # A text that is only its title leaves nothing.
    write(db, empty, Text("page", "# A"))
    write(db, refetched, Text("none"))
    write(db, refetched, Text("fallback", TEXT))
    write(db, emptied, Text("page", TEXT))
    write(db, emptied, Text("none"))
    for item_id in (removed, again):
        write(db, item_id, Text("page", TEXT))
    with transaction(db):
        # Read long ago: Keep article text takes them; the others are unread.
        for item_id in (removed, again):
            set_state(db, item_id, read_at=OLD)
    assert remove_old_texts(db, NOW, 365) == 2
    write(db, again, Text("page", TEXT))

    assert flagged(db, ids) == no_text(db)
    assert flagged(db, ids) == {none, pdf, empty, emptied, removed, waiting}


def test_the_flag_never_reads_the_texts(db):
    source = add_source(db)
    ids = [add_item(db, source, n) for n in range(3)]
    statements: list[str] = []
    db.set_trace_callback(statements.append)
    try:
        flagged(db, ids)
    finally:
        db.set_trace_callback(None)

    assert statements
    assert not [sql for sql in statements if "item_texts" in sql]
