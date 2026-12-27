# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import shutil
import sqlite3
from pathlib import Path
from typing import cast

import pytest

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import (
    MIGRATIONS_DIR,
    DatabaseError,
    migrate,
    open_database,
    start_database,
)
from feedora.pages.saving import KIND as PAGES_KIND
from feedora.sources.registry import BY_NAME


@pytest.fixture
def migrations(tmp_path):
    folder = tmp_path / "migrations"
    folder.mkdir()
    return folder


@pytest.fixture
def db(tmp_path):
    db = open_database(tmp_path / "data")
    yield db
    db.close()


def add(folder, name, sql):
    (folder / name).write_text(sql)


def version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


def tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
    return {name for [name] in rows}


def test_a_new_database_gets_the_whole_schema_and_no_copy(tmp_path):
    db = start_database(tmp_path)
    try:
        assert version(db.writer) == len(list(MIGRATIONS_DIR.glob("*.sql")))
        assert {"users", "settings", "sources", "items", "items_fts"} <= tables(
            db.reader
        )
        assert db.writer.execute("PRAGMA auto_vacuum").fetchone() == (2,)
        assert db.writer.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        db.close()
    assert not (tmp_path / "backups").exists()


def test_an_up_to_date_database_is_left_alone(tmp_path):
    start_database(tmp_path).close()
    db = start_database(tmp_path)
    db.close()
    assert not (tmp_path / "backups").exists()


def test_upgrade_copies_the_database_first_and_keeps_only_that_copy(
    tmp_path, db, migrations
):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x); INSERT INTO a VALUES (1);")
    migrate(db.writer, backups, migrations)
    backups.mkdir()
    (backups / "pre-0001.db").write_bytes(b"an older copy")

    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    add(migrations, "0003_third.sql", "INSERT INTO b SELECT x FROM a;")
    migrate(db.writer, backups, migrations)

    assert version(db.writer) == 3
    assert db.reader.execute("SELECT y FROM b").fetchall() == [(1,)]
    assert [path.name for path in backups.iterdir()] == ["pre-0003.db"]
    copy = sqlite3.connect(backups / "pre-0003.db")
    assert (version(copy), tables(copy)) == (1, {"a"})
    copy.close()


def test_a_failing_migration_rolls_back_and_keeps_the_copy(tmp_path, db, migrations):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    add(
        migrations,
        "0003_third.sql",
        "CREATE TABLE c (z); INSERT INTO nowhere VALUES (1);",
    )

    with pytest.raises(DatabaseError, match=r"0003_third\.sql failed: no such table"):
        migrate(db.writer, backups, migrations)
    assert not db.writer.in_transaction
    # Each migration commits on its own: 0002 stays applied, 0003 left nothing.
    assert (version(db.writer), tables(db.reader)) == (2, {"a", "b"})

    # A restart tries again, and keeps the copy of the schema it started from.
    with pytest.raises(DatabaseError, match=r"pre-0003\.db"):
        migrate(db.writer, backups, migrations)
    assert [path.name for path in backups.iterdir()] == ["pre-0003.db"]
    copy = sqlite3.connect(backups / "pre-0003.db")
    assert (version(copy), tables(copy)) == (1, {"a"})
    copy.close()


def test_a_database_newer_than_the_app_is_refused(tmp_path, db, migrations):
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    db.writer.execute("PRAGMA user_version = 2")
    with pytest.raises(DatabaseError, match="version 2, newer than this Feedora's 1"):
        migrate(db.writer, tmp_path / "backups", migrations)
    assert tables(db.reader) == set()


def test_misnumbered_migrations_are_refused(tmp_path, db, migrations):
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    add(migrations, "0003_third.sql", "CREATE TABLE c (x);")
    with pytest.raises(DatabaseError, match=r"0003_third\.sql should be numbered 0002"):
        migrate(db.writer, tmp_path / "backups", migrations)
    assert version(db.writer) == 0


def test_startup_stops_with_one_clear_line_and_closes_the_database(tmp_path, caplog):
    start_database(tmp_path).close()
    connection = sqlite3.connect(tmp_path / "feedora.db")
    connection.execute("PRAGMA user_version = 999")
    connection.close()
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )
    app = create_app(config)

    async def run():
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(DatabaseError):
        asyncio.run(run())
    [record] = [r for r in caplog.records if r.levelname == "CRITICAL"]
    assert "newer than this Feedora" in str(record.fields["error"])
    # Closed: the WAL was folded back into the database file.
    assert not (tmp_path / "feedora.db-wal").exists()


class TestAccountsSchema:
    @pytest.fixture
    def db(self, tmp_path):
        db = start_database(tmp_path)
        db.writer.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (1, 'admin', 'hash', 'admin', '2026-10-31T00:00:00Z')"
        )
        yield db
        db.close()

    def test_a_setting_has_one_value_per_user_and_one_instance_wide(self, db):
        upsert = (
            "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)"
            " ON CONFLICT (ifnull(user_id, 0), key)"
            " DO UPDATE SET value_json = excluded.value_json"
        )
        for user_id, value in [(None, "1"), (None, "2"), (1, "3"), (1, "4")]:
            db.writer.execute(upsert, (user_id, "theme", value))
        rows = db.reader.execute(
            "SELECT user_id, value_json FROM settings ORDER BY user_id"
        ).fetchall()
        assert rows == [(None, "2"), (1, "4")]

    def test_a_setting_value_must_be_json(self, db):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.writer.execute(
                "INSERT INTO settings (key, value_json) VALUES ('k', 'not json')"
            )

    def test_deleting_a_user_deletes_their_sessions_and_settings(self, db):
        db.writer.execute(
            "INSERT INTO sessions VALUES (?, 1, 'a', 'b', 'c')", (bytes(32),)
        )
        db.writer.execute("INSERT INTO settings VALUES (1, 'theme', '\"dark\"')")
        db.writer.execute("INSERT INTO settings VALUES (NULL, 'interval', '30')")
        db.writer.execute("DELETE FROM users")
        assert db.reader.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
        assert db.reader.execute("SELECT key FROM settings").fetchall() == [
            ("interval",)
        ]

    def test_roles_and_types_are_checked(self, db):
        insert = (
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES (?, 'hash', ?, 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.writer.execute(insert, ("other", "owner"))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.writer.execute(insert, ("admin", "user"))
        with pytest.raises(sqlite3.IntegrityError, match="cannot store"):
            db.writer.execute("INSERT INTO sessions VALUES ('text', 1, 'a', 'b', 'c')")


def test_a_copy_left_by_an_earlier_successful_upgrade_is_replaced(
    tmp_path, db, migrations
):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    migrate(db.writer, backups, migrations)
    # The copy is restored, used for a while with the older version, then upgraded.
    db.writer.execute("DROP TABLE b")
    db.writer.execute("PRAGMA user_version = 1")
    db.writer.execute("INSERT INTO a VALUES ('new')")
    migrate(db.writer, backups, migrations)

    copy = sqlite3.connect(backups / "pre-0002.db")
    assert copy.execute("SELECT x FROM a").fetchall() == [("new",)]
    copy.close()


def test_a_failed_copy_stops_before_any_migration(tmp_path, db, migrations):
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, tmp_path / "backups", migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    not_a_folder = tmp_path / "file"
    not_a_folder.write_text("")
    with pytest.raises(DatabaseError, match="Copy before migrating"):
        migrate(db.writer, not_a_folder / "backups", migrations)
    assert version(db.writer) == 1


def test_an_unreadable_migration_rolls_back_as_a_failure(tmp_path, db, migrations):
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    (migrations / "0002_second.sql").write_bytes(b"\xff\xfe")
    with pytest.raises(DatabaseError, match=r"0002_second\.sql failed"):
        migrate(db.writer, tmp_path / "backups", migrations)
    assert not db.writer.in_transaction
    assert version(db.writer) == 1


def test_existing_articles_get_their_listed_time(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:5]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO items (url, url_key, title, published_at, first_seen_at)"
        " VALUES (?, ?, 'T', ?, '2026-11-01T10:00:00Z')",
        [
            ("https://e.com/1", "e.com/1", "2026-10-30T08:00:00Z"),
            ("https://e.com/2", "e.com/2", None),
            ("https://e.com/3", "e.com/3", "2026-12-01T00:00:00Z"),
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute("SELECT listed_at FROM items ORDER BY id").fetchall()
    assert rows == [
        ("2026-10-30T08:00:00Z",),
        ("2026-11-01T10:00:00Z",),
        ("2026-11-01T10:00:00Z",),
    ]


def test_upgrade_drops_the_web_vitals_table(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:6]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO web_vitals (metric, value, device, page, created_at)"
        " VALUES ('LCP', 900, 'phone', 'list', '2026-11-01T10:00:00Z')"
    )

    migrate(db.writer, tmp_path / "backups")

    assert "web_vitals" not in tables(db.writer)
    indexes = db.writer.execute(
        "SELECT name FROM sqlite_schema WHERE name = 'web_vitals_created_at'"
    ).fetchall()
    assert indexes == []


def test_upgrade_deletes_the_platform_players_setting(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:47]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
        [("reader_embeds", "true"), ("summary_detail", '"long"')],
    )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute("SELECT key FROM settings WHERE user_id IS NULL")
    assert [key for [key] in rows] == ["summary_detail"]


def test_upgrade_deletes_the_theme_and_reader_size(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:73]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'admin', 'hash', 'admin', '2026-10-31T00:00:00Z')"
    )
    db.writer.executemany(
        "INSERT INTO settings (user_id, key, value_json) VALUES (1, ?, ?)",
        [("theme", '"dark"'), ("reader_size", '"l"'), ("region", '"FR"')],
    )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute("SELECT key FROM settings WHERE user_id = 1")
    assert [key for [key] in rows] == ["region"]


def test_upgrade_searches_platform_sources_icons_again(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:74]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO sources (id, kind, url, title, status, created_at, icon,"
        " icon_type, icon_fetched_at) VALUES (?, ?, ?, 'S', 'active',"
        " '2026-12-01T00:00:00Z', x'00', 'image/png', '2026-12-01T00:00:00Z')",
        [
            (1, "x", "https://x.com/i/user/1"),
            (2, "facebook", "https://www.facebook.com/1"),
            (3, "web", "https://www.reddit.com/r/python/"),
            (4, "rss", "https://blog.example.com/feed"),
            # A site whose address only holds Reddit's name keeps its icon.
            (5, "web", "https://example.com/www.reddit.com/"),
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute(
        "SELECT id, icon IS NULL, icon_type, icon_fetched_at FROM sources ORDER BY id"
    ).fetchall()
    kept = (0, "image/png", "2026-12-01T00:00:00Z")
    assert rows == [
        (1, 1, None, None),
        (2, 1, None, None),
        (3, 1, None, None),
        (4, *kept),
        (5, *kept),
    ]


def test_a_new_database_has_no_filter_rule(tmp_path):
    db = start_database(tmp_path)
    try:
        rules = db.reader.execute("SELECT * FROM filter_rules").fetchall()
    finally:
        db.close()
    assert rules == []


def test_upgrade_deletes_too_old_when_first_seen_only_as_seeded(
    tmp_path, db, migrations
):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:49]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    every = '{"kinds":[],"sources":[]}'
    db.writer.executemany(
        "INSERT INTO filter_rules (kind, params_json, scope_json) VALUES (?, ?, ?)",
        [
            ("max_age", '{"days":30}', every),
            ("max_age", '{"days":14}', '{"kinds":["hn"],"sources":[]}'),
            ("title_pattern", '{"terms":["x"]}', every),
        ],
    )
    seen = "2026-11-01T09:00:00Z"
    db.writer.executemany(
        "INSERT INTO items (url, url_key, title, first_seen_at, listed_at,"
        " hidden_by_rule_id, hidden_at) VALUES (?, ?, 'A', ?, ?, ?, ?)",
        [
            (f"https://example.com/{n}", f"example.com/{n}", seen, seen, rule, seen)
            for n, rule in ((1, 1), (2, 2))
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    rules = db.writer.execute("SELECT id FROM filter_rules ORDER BY id").fetchall()
    assert rules == [(2,), (3,), (4,)]
    hidden = db.writer.execute(
        "SELECT hidden_by_rule_id, hidden_at IS NOT NULL FROM items ORDER BY id"
    ).fetchall()
    # Still hidden, under a deleted rule, as when a rule is deleted.
    assert hidden == [(None, 1), (2, 1)]


def test_a_rebuilt_table_keeps_the_rows_that_reference_it(tmp_path, db, migrations):
    # SQLite's way to change a constraint: a table dropped with foreign keys on
    # would delete the rows that reference it.
    add(
        migrations,
        "0001_first.sql",
        "CREATE TABLE a (id INTEGER PRIMARY KEY, x TEXT CHECK (x IN ('one')));"
        "CREATE TABLE b (a_id INTEGER REFERENCES a (id) ON DELETE CASCADE);"
        "INSERT INTO a VALUES (1, 'one'); INSERT INTO b VALUES (1);",
    )
    add(
        migrations,
        "0002_rebuild.sql",
        "CREATE TABLE a_new (id INTEGER PRIMARY KEY,"
        " x TEXT CHECK (x IN ('one', 'two')));"
        "INSERT INTO a_new SELECT * FROM a; DROP TABLE a;"
        "ALTER TABLE a_new RENAME TO a;",
    )

    migrate(db.writer, tmp_path / "backups", migrations)

    assert db.writer.execute("SELECT * FROM b").fetchall() == [(1,)]
    db.writer.execute("INSERT INTO a VALUES (2, 'two')")
    assert db.writer.execute("PRAGMA foreign_keys").fetchone() == (1,)
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute("INSERT INTO b VALUES (9)")


def test_a_migration_that_breaks_a_reference_is_rolled_back(tmp_path, db, migrations):
    add(
        migrations,
        "0001_first.sql",
        "CREATE TABLE a (id INTEGER PRIMARY KEY);"
        "CREATE TABLE b (a_id INTEGER REFERENCES a (id));"
        "INSERT INTO a VALUES (1); INSERT INTO b VALUES (1);",
    )
    add(migrations, "0002_break.sql", "DELETE FROM a;")

    with pytest.raises(DatabaseError, match=r"0002_break\.sql failed"):
        migrate(db.writer, tmp_path / "backups", migrations)

    assert version(db.writer) == 1
    assert db.writer.execute("SELECT * FROM a").fetchall() == [(1,)]
    assert db.writer.execute("PRAGMA foreign_keys").fetchone() == (1,)


def test_upgrade_allows_the_saved_pages_kind_and_keeps_appearances(
    tmp_path, db, migrations
):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:7]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, custom_title, created_at)"
        " VALUES (1, 'rss', 'https://e.com/feed', 'Feed', 'Mine',"
        " '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at)"
        " VALUES (1, 'https://e.com/1', 'e.com/1', 'A', '2026-11-01T10:00:00Z',"
        " '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (1, 1, 'g1', '2026-11-01T10:00:00Z')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('pages', 'feedora:pages', 'Saved pages', '2026-11-01T10:00:00Z')"
        )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT kind, url, title, custom_title, text_from, status FROM sources"
    ).fetchall() == [("rss", "https://e.com/feed", "Feed", "Mine", "page", "active")]
    assert db.writer.execute("SELECT * FROM item_sources").fetchall() == [
        (1, 1, "g1", None, "2026-11-01T10:00:00Z")
    ]
    db.writer.execute(
        "INSERT INTO sources (kind, url, title, created_at)"
        " VALUES ('pages', 'feedora:pages', 'Saved pages', '2026-11-01T10:00:00Z')"
    )
    # One Saved pages source at most.
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('pages', 'feedora:pages', 'Saved pages', '2026-11-01T10:00:00Z')"
        )


def test_existing_articles_are_stories_of_their_own(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:19]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at)"
        " VALUES (?, ?, ?, 'T', '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z')",
        [(n, f"https://e.com/{n}", f"e.com/{n}") for n in (3, 7)],
    )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT id, cluster_id FROM items ORDER BY id"
    ).fetchall() == [(3, 3), (7, 7)]


def test_existing_topics_are_retagged_from_the_centered_start(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:24]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'Reader', 'hash', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO topics (user_id, name, description, keywords, threshold,"
        " prototype) VALUES (1, 'T', '', '', 0.83, x'00000000')"
    )
    path = sorted(MIGRATIONS_DIR.glob("*.sql"))[24]
    add(migrations, path.name, path.read_text())

    migrate(db.writer, tmp_path / "backups", migrations)

    assert db.writer.execute("SELECT threshold, prototype FROM topics").fetchall() == [
        (0.15, None)
    ]


def test_existing_topics_are_retagged_from_the_new_start(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:48]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'Reader', 'hash', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO topics (user_id, name, description, keywords, threshold,"
        " prototype) VALUES (1, 'T', '', '', 0.15, x'00000000')"
    )
    path = sorted(MIGRATIONS_DIR.glob("*.sql"))[48]
    assert path.name == "0049_topic_start_025.sql"
    add(migrations, path.name, path.read_text())

    migrate(db.writer, tmp_path / "backups", migrations)

    assert db.writer.execute("SELECT threshold, prototype FROM topics").fetchall() == [
        (0.25, None)
    ]


def test_articles_sharing_one_page_text_are_extracted_again(tmp_path, db, migrations):
    FEED, LATER = b"feed", "2026-11-01T11:00:00Z"
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:25]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " content_from, text_hash, page_retry_at, page_tries, feed_content_z,"
        " text_removed_at)"
        " VALUES (?, ?, ?, 'T', '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z',"
        " ?, ?, ?, ?, ?, ?)",
        [
            (1, "https://e.com/1", "e.com/1", "page", "same", None, 0, FEED, None),
            (2, "https://e.com/2", "e.com/2", "page", "same", LATER, 1, FEED, None),
            (3, "https://e.com/3", "e.com/3", "page", "own", None, 0, FEED, None),
            # The feed's text, the same as another's page, stays.
            (4, "https://e.com/4", "e.com/4", "fallback", "same", None, 0, FEED, None),
            # No feed text to stand in for it.
            (5, "https://e.com/5", "e.com/5", "page", "same", None, 0, None, None),
            # Its text removed by Keep article text: it stays removed.
            (6, "https://e.com/6", "e.com/6", "page", "same", None, 0, FEED, LATER),
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT id, content_from, page_retry_at, page_tries FROM items ORDER BY id"
    ).fetchall() == [
        (1, None, None, 0),
        (2, None, None, 0),
        (3, "page", None, 0),
        (4, "fallback", None, 0),
        (5, "page", None, 0),
        (6, "page", None, 0),
    ]


def test_article_texts_move_to_their_own_table(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:27]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " feed_content_z, content_md_z, cluster_id)"
        " VALUES (?, ?, ?, 'T', '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z',"
        " ?, ?, ?)",
        [
            (1, "https://e.com/1", "e.com/1", b"feed", b"page", 1),
            (2, "https://e.com/2", "e.com/2", None, b"page", 1),
            # Neither text: no row.
            (3, "https://e.com/3", "e.com/3", None, None, 3),
        ],
    )
    db.writer.execute("INSERT INTO embeddings (item_id, vec) VALUES (2, x'00000000')")

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT item_id, feed_content_z, content_md_z FROM item_texts ORDER BY item_id"
    ).fetchall() == [(1, b"feed", b"page"), (2, None, b"page")]
    columns = {row[1] for row in db.writer.execute("PRAGMA table_info(items)")}
    assert not columns & {"feed_content_z", "content_md_z"}
    # The rest of the row, and the rows that reference it, stay.
    assert db.writer.execute(
        "SELECT id, cluster_id FROM items ORDER BY id"
    ).fetchall() == [(1, 1), (2, 1), (3, 3)]
    assert db.writer.execute("SELECT item_id FROM embeddings").fetchall() == [(2,)]
    db.writer.execute("DELETE FROM items WHERE id = 1")
    assert db.writer.execute("SELECT item_id FROM item_texts").fetchall() == [(2,)]


def test_upgrade_drops_heard_tracking_and_keeps_the_state(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:28]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'me', 'x', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " cluster_id) VALUES (1, 'https://e.com/1', 'e.com/1', 'T',"
        " '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z', 1)"
    )
    db.writer.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, audio_covered_at)"
        " VALUES (1, 1, '2026-11-02T10:00:00Z', '2026-11-02T11:00:00Z')"
    )

    migrate(db.writer, tmp_path / "backups")

    columns = {row[1] for row in db.writer.execute("PRAGMA table_info(item_state)")}
    assert "audio_covered_at" not in columns
    assert db.writer.execute(
        "SELECT user_id, item_id, read_at FROM item_state"
    ).fetchall() == [(1, 1, "2026-11-02T10:00:00Z")]


def test_upgrade_allows_the_feed_discovery_setting(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:34]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO providers (id, name, base_url) VALUES (1, 'A', 'https://a')"
    )
    db.writer.execute(
        "INSERT INTO ai_models (kind, provider_id, model, price_in, price_out,"
        " max_input_tokens, extra_instructions, extra_json, voice, routing)"
        " VALUES ('text', 1, 'm', 1.5, 2.5, 8000, 'Be brief', '{}', NULL, 'nitro')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute("INSERT INTO ai_models (kind) VALUES ('discovery')")

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute("SELECT * FROM ai_models").fetchall() == [
        ("text", 1, "m", 1.5, 2.5, 8000, "Be brief", "{}", None, "nitro")
    ]
    db.writer.execute(
        "INSERT INTO ai_models (kind, provider_id) VALUES ('discovery', 1)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute("INSERT INTO ai_models (kind) VALUES ('other')")
    indexes = {row[1] for row in db.writer.execute("PRAGMA index_list(ai_models)")}
    assert "ai_models_provider_id" in indexes


def test_upgrade_allows_web_sources_and_their_rules(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:35]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, custom_title, etag, created_at,"
        " as_browser) VALUES (1, 'rss', 'https://e.com/feed', 'Feed', 'Mine',"
        " 'v1', '2026-11-01T10:00:00Z', 1)"
    )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " cluster_id) VALUES (1, 'https://e.com/1', 'e.com/1', 'A',"
        " '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z', 1)"
    )
    db.writer.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (1, 1, 'g1', '2026-11-01T10:00:00Z')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('web', 'https://e.com/news', 'News', '2026-11-01T10:00:00Z')"
        )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT kind, url, custom_title, etag, status, as_browser FROM sources"
    ).fetchall() == [("rss", "https://e.com/feed", "Mine", "v1", "active", 1)]
    assert db.writer.execute(
        "SELECT item_id, source_id FROM item_sources"
    ).fetchall() == [(1, 1)]
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at)"
        " VALUES (2, 'web', 'https://e.com/news', 'News', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
        " prompt_hash, created_at, baseline_items)"
        " VALUES (2, '{}', 'p', 'm', 'h', '2026-11-01T10:00:00Z', 4)"
    )
    db.writer.execute("DELETE FROM sources WHERE id = 2")
    assert db.writer.execute("SELECT count(*) FROM source_rules").fetchone() == (0,)
    # Still one Saved pages source at most.
    for _ in range(2):
        try:
            db.writer.execute(
                "INSERT INTO sources (kind, url, title, created_at) VALUES"
                " ('pages', 'feedora:pages', 'Saved pages', '2026-11-01T10:00:00Z')"
            )
        except sqlite3.IntegrityError:
            break
    else:
        pytest.fail("Two Saved pages sources were stored")


def test_upgrade_reads_youtube_feeds_as_the_youtube_kind(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:38]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    feed = "https://www.youtube.com/feeds/videos.xml?channel_id=UC1"
    for source_id, url in [
        (1, feed),
        (2, "http://youtube.com/feeds/videos.xml?user=a"),
        (3, "https://e.com/feeds/videos.xml?channel_id=UC1"),
        (4, "https://www.youtube.com/feeds/other.xml"),
        (5, "https://e.com/x?http://youtube.com/feeds/videos.xml?a"),
    ]:
        db.writer.execute(
            "INSERT INTO sources (id, kind, url, title, icon, icon_type, created_at)"
            " VALUES (?, 'rss', ?, 'Feed', x'00', 'image/png',"
            " '2026-11-01T10:00:00Z')",
            (source_id, url),
        )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " cluster_id) VALUES (1, 'https://e.com/1', 'e.com/1', 'A',"
        " '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z', 1)"
    )
    db.writer.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (1, 1, 'g1', '2026-11-01T10:00:00Z')"
    )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT id, kind, icon IS NULL FROM sources ORDER BY id"
    ).fetchall() == [
        (1, "youtube", 1),
        (2, "youtube", 1),
        (3, "rss", 0),
        (4, "rss", 0),
        (5, "rss", 0),
    ]
    assert db.writer.execute(
        "SELECT item_id, source_id FROM item_sources"
    ).fetchall() == [(1, 1)]
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('other', 'https://e.com/', 'E', '2026-11-01T10:00:00Z')"
        )


class FullDisk:
    """A connection whose `VACUUM INTO` stops part way, as on a full disk,
    leaving its partial copy and journal."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def execute(self, sql: str, *args):
        if sql.startswith("VACUUM INTO"):
            [target] = args[0]
            Path(target).write_bytes(b"part of a copy")
            Path(f"{target}-journal").write_bytes(b"journal")
            raise sqlite3.OperationalError("database or disk is full")
        return self._connection.execute(sql, *args)

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def test_a_copy_that_fails_part_way_leaves_nothing_behind(tmp_path, db, migrations):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")

    with pytest.raises(DatabaseError, match="disk is full"):
        migrate(cast(sqlite3.Connection, FullDisk(db.writer)), backups, migrations)

    assert version(db.writer) == 1
    assert not list(backups.glob("*"))


def test_a_copy_without_room_is_refused_before_it_starts(
    tmp_path, db, migrations, monkeypatch
):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    used = shutil.disk_usage(tmp_path)
    # Room for the database, not for the margin.
    room = 64 * 1024 * 1024 - 1
    monkeypatch.setattr(
        "feedora.core.db.shutil.disk_usage",
        lambda path: used._replace(free=room),
    )

    with pytest.raises(
        DatabaseError,
        match=r"The copy before migrating needs 0\.1 GB free in .*backups,"
        r" which has 0\.1 GB",
    ):
        migrate(db.writer, backups, migrations)

    assert version(db.writer) == 1
    assert not list(backups.glob("*"))


def test_a_copy_left_part_way_by_an_earlier_version_is_deleted_first(
    tmp_path, db, migrations
):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    backups.mkdir()
    (backups / "pre-0001.partial").write_bytes(b"part of a copy")
    (backups / "pre-0001.partial-journal").write_bytes(b"journal")
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")

    migrate(db.writer, backups, migrations)

    assert sorted(path.name for path in backups.iterdir()) == ["pre-0002.db"]


def test_upgrade_names_each_digest_s_scope_and_keeps_its_articles(
    tmp_path, db, migrations
):
    paths = sorted(MIGRATIONS_DIR.glob("*.sql"))
    assert paths[56].name == "0057_digest_scopes.sql"
    for path in paths[:56]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executescript(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'Reader', 'hash', 'admin', '2026-11-01T10:00:00Z');"
        "INSERT INTO sources (id, kind, url, title, custom_title, created_at)"
        " VALUES (4, 'rss', 'https://e.com/feed', 'E', 'Mine',"
        " '2026-11-01T10:00:00Z');"
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at)"
        " VALUES (7, 'https://e.com/1', 'e.com/1', 'T', '2026-11-01T10:00:00Z',"
        " '2026-11-01T10:00:00Z');"
        "INSERT INTO digests (id, user_id, source_id, days, lang, text, model,"
        " created_at, detail) VALUES"
        " (1, 1, 4, 3, 'en', 'A.', 'm', '2026-11-02T10:00:00Z', 'long'),"
        " (2, 1, NULL, 1, 'fr', 'B.', 'm', '2026-11-03T10:00:00Z', 'short');"
        "INSERT INTO digest_items (digest_id, item_id, position) VALUES (1, 7, 0);"
    )
    add(migrations, paths[56].name, paths[56].read_text())

    migrate(db.writer, tmp_path / "backups", migrations)

    assert db.writer.execute(
        "SELECT id, scope, scope_id, scope_name, lang, detail, text FROM digests"
        " ORDER BY id"
    ).fetchall() == [
        (1, "source", 4, "Mine", "en", "long", "A."),
        (2, "stream", None, "", "fr", "short", "B."),
    ]
    assert db.writer.execute("SELECT * FROM digest_items").fetchall() == [(1, 7, 0)]


def test_upgrade_keeps_a_learned_output_ratio_as_totals(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:59]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    [provider] = db.writer.execute(
        "INSERT INTO providers (name, base_url)"
        " VALUES ('A', 'https://ai.example/v1') RETURNING id"
    ).fetchone()
    db.writer.execute(
        "INSERT INTO output_ratios (provider_id, model, task, ratio, updated_at)"
        " VALUES (?, 'm', 'digest', 2.5, '2026-11-28T10:00:00Z')",
        (provider,),
    )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute("SELECT task, tokens, words FROM output_ratios").fetchall()
    assert rows == [("digest", 2_500.0, 1_000.0)]


def upgraded_to(tmp_path, db, migrations, name: str) -> None:
    """Migrates to the version just before the named migration."""
    paths = sorted(MIGRATIONS_DIR.glob("*.sql"))
    before = [path.name for path in paths].index(name)
    for path in paths[:before]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)


def test_upgrade_keeps_the_feeds_language_where_the_text_is_the_feeds(
    tmp_path, db, migrations
):
    upgraded_to(tmp_path, db, migrations, "0015_feed_lang.sql")
    db.writer.executemany(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at,"
        " lang, content_from)"
        " VALUES (?, ?, ?, 'T', '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z', ?, ?)",
        [
            (n, f"https://e.com/{n}", f"e.com/{n}", lang, content_from)
            for n, lang, content_from in [
                (1, "fr", None),
                (2, "fr", "feed"),
                (3, "de", "page"),
                (4, "en", "fallback"),
            ]
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    # A page's text took the page's language: the feed's is lost.
    assert db.writer.execute(
        "SELECT id, lang, feed_lang FROM items ORDER BY id"
    ).fetchall() == [(1, "fr", "fr"), (2, "fr", "fr"), (3, "de", None), (4, "en", "en")]


@pytest.mark.parametrize(
    ("setting", "detail"),
    [('"long"', "long"), ('"short"', "short"), ('"huge"', "medium"), (None, "medium")],
)
def test_upgrade_gives_earlier_digests_the_summary_detail_setting(
    tmp_path, db, migrations, setting, detail
):
    upgraded_to(tmp_path, db, migrations, "0052_digest_detail.sql")
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'Reader', 'hash', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO digests (user_id, days, lang, text, model, created_at)"
        " VALUES (1, 1, 'en', 'Digest', 'm', '2026-11-01T10:00:00Z')"
    )
    if setting is not None:
        db.writer.execute(
            "INSERT INTO settings (user_id, key, value_json)"
            " VALUES (NULL, 'summary_detail', ?)",
            (setting,),
        )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute("SELECT detail FROM digests").fetchall() == [(detail,)]


def test_upgrade_keeps_sources_and_their_keys_and_takes_the_x_kind(
    tmp_path, db, migrations
):
    upgraded_to(tmp_path, db, migrations, "0063_x_sources.sql")
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at, source_key)"
        " VALUES (1, 'rss', 'https://e.com/feed', 'E', '2026-11-01T10:00:00Z',"
        " 'e.com/feed')"
    )

    migrate(db.writer, tmp_path / "backups")
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at)"
        " VALUES (2, 'x', 'https://x.com/i/user/1', 'A (@a)', '2026-11-01T10:00:00Z')"
    )

    assert db.writer.execute(
        "SELECT id, kind, source_key FROM sources ORDER BY id"
    ).fetchall() == [(1, "rss", "e.com/feed"), (2, "x", None)]
    assert {
        name
        for [name] in db.writer.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type = 'index' AND tbl_name = 'sources'"
        )
    } == {"sources_one_pages", "sources_key", "sources_category_id"}


def test_upgrade_keeps_sources_and_their_keys_and_takes_the_facebook_kind(
    tmp_path, db, migrations
):
    upgraded_to(tmp_path, db, migrations, "0064_facebook_sources.sql")
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at, source_key)"
        " VALUES (1, 'x', 'https://x.com/i/user/1', 'A (@a)', '2026-11-01T10:00:00Z',"
        " 'x.com/i/user/1')"
    )

    migrate(db.writer, tmp_path / "backups")
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at)"
        " VALUES (2, 'facebook', 'https://www.facebook.com/1', 'P',"
        " '2026-11-01T10:00:00Z')"
    )

    assert db.writer.execute(
        "SELECT id, kind, source_key FROM sources ORDER BY id"
    ).fetchall() == [(1, "x", "x.com/i/user/1"), (2, "facebook", None)]
    assert {
        name
        for [name] in db.writer.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type = 'index' AND tbl_name = 'sources'"
        )
    } == {"sources_one_pages", "sources_key", "sources_category_id"}


def test_upgrade_keeps_sources_and_makes_their_kind_reference_the_kinds_table(
    tmp_path, db, migrations
):
    upgraded_to(tmp_path, db, migrations, "0067_source_kinds.sql")
    db.writer.execute(
        "INSERT INTO categories (id, name, created_at)"
        " VALUES (3, 'News', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO sources (id, kind, url, title, created_at, source_key,"
        " category_id, in_stream) VALUES (1, 'facebook', 'https://www.facebook.com/1',"
        " 'P', '2026-11-01T10:00:00Z', 'www.facebook.com/1', 3, 0)"
    )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at)"
        " VALUES (7, 'https://e.com/7', 'e.com/7', 'T',"
        " '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (7, 1, 'g', '2026-11-01T10:00:00Z')"
    )

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute(
        "SELECT id, kind, source_key, category_id, in_stream FROM sources"
    ).fetchall() == [(1, "facebook", "www.facebook.com/1", 3, 0)]
    # The rows that name a source still name it.
    assert db.writer.execute(
        "SELECT item_id, source_id FROM item_sources"
    ).fetchall() == [(7, 1)]
    assert db.writer.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(sqlite3.IntegrityError):
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('gopher', 'gopher://a', 'G', '2026-11-01T10:00:00Z')"
        )
    db.writer.execute("INSERT INTO source_kinds (name) VALUES ('gopher')")
    db.writer.execute(
        "INSERT INTO sources (kind, url, title, created_at)"
        " VALUES ('gopher', 'gopher://a', 'G', '2026-11-01T10:00:00Z')"
    )
    assert {
        name
        for [name] in db.writer.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type = 'index' AND tbl_name = 'sources'"
        )
    } == {"sources_one_pages", "sources_key", "sources_category_id"}


def test_the_kinds_table_holds_every_source_kind(tmp_path, db):
    migrate(db.writer, tmp_path / "backups")

    stored = {name for [name] in db.writer.execute("SELECT name FROM source_kinds")}

    assert stored == {*BY_NAME, PAGES_KIND}


def test_upgrade_makes_a_digest_s_audio_its_whole_episode(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:72]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'a', 'x', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.executemany(
        "INSERT INTO digests (id, user_id, lang, text, model, created_at,"
        " audio_status, script, voice, audio_file, audio_seconds,"
        " audio_created_at, audio_job, deep)"
        " VALUES (?, 1, 'fr', 'T', 'm', '2026-11-01T10:00:00Z', ?, ?, ?, ?, ?, ?,"
        " ?, ?)",
        [
            (1, "ready", "Bonjour.", "af_heart", "1.mp3", 61.5, "2026-11-02", 7, 1),
            (2, None, None, None, None, None, None, None, 0),
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    episodes = db.writer.execute(
        "SELECT digest_id, number, kind, status, script, voice, audio_file,"
        " seconds, created_at, job FROM digest_episodes ORDER BY digest_id"
    ).fetchall()
    assert episodes == [
        (
            1,
            1,
            "whole",
            "ready",
            "Bonjour.",
            "af_heart",
            "1.mp3",
            61.5,
            "2026-11-02",
            7,
        ),
        (2, 1, "whole", None, None, None, None, None, None, None),
    ]
    columns = [row[1] for row in db.writer.execute("PRAGMA table_info(digests)")]
    assert not [name for name in columns if "audio" in name or name == "script"]
    assert db.writer.execute("SELECT id, deep FROM digests").fetchall() == [
        (1, 1),
        (2, 0),
    ]


@pytest.mark.parametrize(
    ("stored", "on", "limit"),
    [
        # On with the old default: every source on, the limit kept at 25.
        ({"automatic_summaries": "true"}, 1, "25"),
        # On with a chosen limit: that limit.
        (
            {"automatic_summaries": "true", "automatic_summaries_per_day": "10"},
            1,
            "10",
        ),
        # Off: no source on, the new default.
        ({"automatic_summaries": "false"}, 0, None),
        ({}, 0, None),
    ],
)
def test_upgrade_turns_automatic_summaries_on_per_source(
    tmp_path, db, migrations, stored, on, limit
):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:75]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'a', 'x', 'admin', '2026-11-01T10:00:00Z')"
    )
    db.writer.executemany(
        "INSERT INTO sources (id, kind, url, title, created_at)"
        " VALUES (?, ?, ?, 'S', '2026-11-01T10:00:00Z')",
        [(1, "rss", "https://e.com/feed"), (2, "pages", "")],
    )
    db.writer.executemany(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
        stored.items(),
    )
    db.writer.execute(
        "INSERT INTO settings (user_id, key, value_json)"
        " VALUES (1, 'relevance_floor', '0.5')"
    )

    migrate(db.writer, tmp_path / "backups")

    # Saved pages has no switch.
    assert db.writer.execute(
        "SELECT id, auto_summaries FROM sources ORDER BY id"
    ).fetchall() == [(1, on), (2, 0)]
    assert db.writer.execute("SELECT key, value_json FROM settings").fetchall() == (
        [("automatic_summaries_per_day", limit)] if limit else []
    )


def test_upgrade_moves_articles_dated_after_they_were_stored(tmp_path, db, migrations):
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))[:78]:
        add(migrations, path.name, path.read_text())
    migrate(db.writer, tmp_path / "backups", migrations)
    db.writer.executemany(
        "INSERT INTO sources (id, kind, url, title, created_at)"
        " VALUES (?, ?, ?, 'S', '2026-11-01T10:00:00Z')",
        [(1, "rss", "https://e.com/feed"), (2, PAGES_KIND, "")],
    )
    seen = "2026-11-01T10:00:00Z"
    db.writer.executemany(
        "INSERT INTO items (id, url, url_key, title, published_at, first_seen_at,"
        " listed_at) VALUES (?, ?, ?, 'T', ?, ?, ?)",
        [
            (1, "https://e.com/1", "e.com/1", "2026-10-30T08:00:00Z", seen, seen),
            (2, "https://e.com/2", "e.com/2", None, seen, seen),
            (3, "https://e.com/3", "e.com/3", "2026-12-01T00:00:00Z", seen, seen),
            (4, "https://e.com/4", "e.com/4", "2026-10-30T08:00:00Z", seen, seen),
        ],
    )
    db.writer.executemany(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (?, ?, ?, ?)",
        [
            (1, 1, "g1", seen),
            (2, 1, "g2", seen),
            (3, 1, "g3", seen),
            (4, 2, "g4", seen),
        ],
    )

    migrate(db.writer, tmp_path / "backups")

    # The older date lowers it; none, a later one and a saved page don't.
    rows = db.writer.execute("SELECT listed_at FROM items ORDER BY id").fetchall()
    assert rows == [("2026-10-30T08:00:00Z",), (seen,), (seen,), (seen,)]


def test_upgrade_keeps_highlights_and_never_gives_an_id_again(tmp_path, db, migrations):
    upgraded_to(tmp_path, db, migrations, "0079_listed_at_lowered.sql")
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'a', 'x', 'user', '2026-11-01T10:00:00Z')"
    )
    db.writer.execute(
        "INSERT INTO items (id, url, url_key, title, first_seen_at, listed_at)"
        " VALUES (7, 'https://e.com/7', 'e.com/7', 'T',"
        " '2026-11-01T10:00:00Z', '2026-11-01T10:00:00Z')"
    )
    add = (
        "INSERT INTO highlights (user_id, item_id, quote, prefix, suffix, start, note,"
        " created_at, updated_at) VALUES (1, 7, 'q', 'p', 's', 3, 'n',"
        " '2026-12-13T10:00:00Z', '2026-12-14T10:00:00Z') RETURNING *"
    )
    before = [db.writer.execute(add).fetchone() for _ in range(2)]

    migrate(db.writer, tmp_path / "backups")

    assert db.writer.execute("SELECT * FROM highlights ORDER BY id").fetchall() == (
        before
    )
    db.writer.execute("DELETE FROM highlights WHERE id = 2")
    assert db.writer.execute(add).fetchone()[0] == 3
    assert {
        name
        for [name] in db.writer.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type = 'index' AND tbl_name = 'highlights'"
        )
    } == {"highlights_item", "highlights_user"}


BUILT_IN = "edf4f9d4bf79ee3fdfb146f4793e87e9c65f4856ef607af1df9764aba593aeee"


@pytest.mark.parametrize(("stored", "kept"), [(BUILT_IN, False), ("another", True)])
def test_upgrade_replaces_the_built_in_models_fingerprint_only(
    tmp_path, db, migrations, stored, kept
):
    upgraded_to(tmp_path, db, migrations, "0080_highlight_ids.sql")
    db.writer.execute(
        "INSERT INTO settings (user_id, key, value_json)"
        " VALUES (NULL, 'embedding_fingerprint', ?)",
        (json.dumps(stored),),
    )

    migrate(db.writer, tmp_path / "backups")

    [[value]] = db.writer.execute(
        "SELECT value_json FROM settings WHERE key = 'embedding_fingerprint'"
    )
    assert (json.loads(value) == stored) is kept


@pytest.mark.parametrize("topics", [0, 1])
def test_upgrade_records_the_threshold_topics_started_from(
    tmp_path, db, migrations, topics
):
    upgraded_to(tmp_path, db, migrations, "0080_highlight_ids.sql")
    db.writer.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'a', 'x', 'user', '2026-11-01T10:00:00Z')"
    )
    for _ in range(topics):
        db.writer.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'T', '', '', 0.25)"
        )

    migrate(db.writer, tmp_path / "backups")

    rows = db.writer.execute(
        "SELECT value_json FROM settings WHERE key = 'topic_threshold'"
    ).fetchall()
    assert rows == [("0.25",)] * topics
