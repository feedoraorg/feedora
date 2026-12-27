# SPDX-License-Identifier: AGPL-3.0-only

"""The stored source keys (architecture §7.2): the check that a URL is already
a source is one indexed lookup, and startup fills the keys a source lacks."""

import pytest
from articles import add_source

from feedora.core.db import start_database, transaction
from feedora.core.secrets import Secrets
from feedora.sources.fetching import fill_source_keys, same_source
from feedora.sources.hn import HN
from feedora.sources.kinds import Feed
from feedora.sources.routes import store_source
from feedora.sources.rss import RSS

SECRETS = Secrets(b"a test secret of 32 characters..")


@pytest.fixture
def db(tmp_path):
    database = start_database(tmp_path)
    yield database.writer
    database.close()


def keyless(db, kind: str, url: str) -> int:
    """A source as stored before keys were: none."""
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, created_at)"
        " VALUES (?, ?, 'A source', '2026-11-01T09:00:00Z') RETURNING id",
        (kind, url),
    ).fetchone()
    return source_id


def keys(db) -> list[tuple[int, str | None]]:
    return db.execute("SELECT id, source_key FROM sources ORDER BY id").fetchall()


def test_startup_fills_the_missing_keys(db):
    feed = keyless(db, "rss", "http://www.example.com/feed/")
    search = keyless(db, "hn", "https://news.ycombinator.com/newest")
    # Not a source's URL any more, after a change of its kind's rules.
    lost = keyless(db, "hn", "https://news.ycombinator.com/item?id=1")
    pages = keyless(db, "pages", "feedora:pages")

    fill_source_keys(db)

    assert keys(db) == [
        (feed, RSS.source_key("https://example.com/feed")),
        (search, HN.source_key("https://news.ycombinator.com/newest")),
        (lost, None),
        (pages, None),
    ]


def test_a_new_source_stores_its_key(db):
    with transaction(db):
        source_id = store_source(
            db,
            SECRETS,
            RSS,
            Feed(url="https://example.com/feed", title="Blog", entries=()),
        )

    assert keys(db) == [(source_id, RSS.source_key("https://example.com/feed"))]


def test_the_same_source_is_found_by_its_key_or_without_one(db):
    with transaction(db):
        stored = store_source(
            db,
            SECRETS,
            RSS,
            Feed(url="https://example.com/feed", title="Blog", entries=()),
        )
    old = keyless(db, "rss", "https://other.example.com/rss")

    assert same_source(db, RSS, "http://www.example.com/feed/", None) == stored
    assert same_source(db, RSS, "https://example.com/feed", stored) is None
    # Before startup fills it in.
    assert same_source(db, RSS, "https://other.example.com/rss/", None) == old
    assert same_source(db, RSS, "https://example.com/elsewhere", None) is None


def test_the_check_reads_only_the_matching_sources(db):
    for n in range(50):
        keyless(db, "rss", f"https://example.com/{n}/feed")
    fill_source_keys(db)
    statements = []
    db.set_trace_callback(statements.append)
    try:
        assert same_source(db, RSS, "https://example.com/7/feed", None) == 8
    finally:
        db.set_trace_callback(None)
    [statement] = statements

    plan = db.execute(
        f"EXPLAIN QUERY PLAN {statement}".replace(
            "?", "NULL"
        )  # the plan doesn't depend on the values
    ).fetchall()

    assert any("USING INDEX sources_key" in row[-1] for row in plan), plan


def test_add_source_helper_rows_are_still_checked(db):
    source_id = add_source(db)

    assert same_source(db, RSS, "https://example.com/feed", None) == source_id
