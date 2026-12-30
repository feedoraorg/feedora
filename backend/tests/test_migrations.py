# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import re
import shutil
import sqlite3
from pathlib import Path
from typing import cast

import pytest
from articles import add_item, add_source

from feedora.app import create_app
from feedora.core.config import ConfigError, load_config
from feedora.core.db import (
    MIGRATIONS_DIR,
    DatabaseError,
    migrate,
    open_database,
    start_database,
)
from feedora.core.secrets import SecretError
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
        last = max(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
        assert version(db.writer) == int(last[:4])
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


def test_a_new_database_starts_at_the_first_file_s_number(tmp_path, db, migrations):
    add(migrations, "0083_schema.sql", "CREATE TABLE a (x);")
    add(migrations, "0084_next.sql", "CREATE TABLE b (y);")

    migrate(db.writer, tmp_path / "backups", migrations)

    assert version(db.writer) == 84
    assert tables(db.writer) == {"a", "b"}


def test_a_database_at_the_first_file_s_number_takes_only_the_later_ones(
    tmp_path, db, migrations
):
    add(migrations, "0083_schema.sql", "CREATE TABLE a (x);")
    db.writer.execute("CREATE TABLE a (x)")
    db.writer.execute("INSERT INTO a VALUES (1)")
    db.writer.execute("PRAGMA user_version = 83")
    migrate(db.writer, tmp_path / "backups", migrations)
    assert not (tmp_path / "backups").exists()

    add(migrations, "0084_next.sql", "CREATE TABLE b (y);")
    migrate(db.writer, tmp_path / "backups", migrations)

    assert version(db.writer) == 84
    assert db.writer.execute("SELECT x FROM a").fetchall() == [(1,)]
    assert [p.name for p in (tmp_path / "backups").iterdir()] == ["pre-0084.db"]


def test_a_database_older_than_the_first_file_is_refused_unchanged(
    tmp_path, db, migrations
):
    add(migrations, "0083_schema.sql", "CREATE TABLE a (x);")
    db.writer.execute("CREATE TABLE old (x)")
    db.writer.execute("PRAGMA user_version = 82")

    with pytest.raises(DatabaseError, match=r"with the last Feedora 0\.9"):
        migrate(db.writer, tmp_path / "backups", migrations)

    assert version(db.writer) == 82
    assert tables(db.writer) == {"old"}
    assert not (tmp_path / "backups").exists()


def test_a_folder_without_migrations_is_refused(tmp_path, db, migrations):
    with pytest.raises(DatabaseError, match="No migrations"):
        migrate(db.writer, tmp_path / "backups", migrations)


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


def test_a_database_that_cant_be_opened_stops_with_one_clear_line(tmp_path):
    (tmp_path / "feedora.db").mkdir()
    with pytest.raises(
        DatabaseError, match=r"feedora\.db can't be opened: .*runs as user \d+"
    ):
        start_database(tmp_path)


@pytest.mark.parametrize(
    "stopped_by",
    [{"HTTPS_PROXY": "http://proxy.example.com:bad"}, {"secret.key": "short"}],
)
def test_a_start_that_cant_work_leaves_the_database_as_it_was(tmp_path, stopped_by):
    # At the version of the first file: later ones are pending.
    first = min(int(path.name[:4]) for path in MIGRATIONS_DIR.glob("*.sql"))
    folder = tmp_path / "first"
    folder.mkdir()
    [schema] = MIGRATIONS_DIR.glob(f"{first:04d}_*.sql")
    shutil.copy(schema, folder)
    data = tmp_path / "data"
    old = open_database(data)
    migrate(old.writer, data / "backups", folder)
    old.close()
    if content := stopped_by.pop("secret.key", None):
        (data / "secret.key").write_text(content)

    async def run():
        app = create_app(load_config({"FEEDORA_DATA_DIR": str(data), **stopped_by}))
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises((ConfigError, SecretError)):
        asyncio.run(run())

    db = sqlite3.connect(data / "feedora.db")
    assert version(db) == first
    db.close()
    assert not (data / "backups").exists()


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


def test_a_copy_of_another_database_is_not_taken_for_this_one_s(
    tmp_path, db, migrations
):
    backups = tmp_path / "backups"
    add(migrations, "0001_first.sql", "CREATE TABLE a (x);")
    migrate(db.writer, backups, migrations)
    add(migrations, "0002_second.sql", "CREATE TABLE b (y);")
    add(migrations, "0003_third.sql", "CREATE TABLE c (z);")
    migrate(db.writer, backups, migrations)
    # Another database, at a version in between, is put in its place by hand.
    other = open_database(tmp_path / "other")
    try:
        other.writer.execute("CREATE TABLE a (x)")
        other.writer.execute("CREATE TABLE b (y)")
        other.writer.execute("INSERT INTO a VALUES ('other')")
        other.writer.execute("PRAGMA user_version = 2")
        migrate(other.writer, backups, migrations)
    finally:
        other.close()

    copy = sqlite3.connect(backups / "pre-0003.db")
    assert version(copy) == 2
    assert copy.execute("SELECT x FROM a").fetchall() == [("other",)]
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


def test_a_new_database_has_no_filter_rule(tmp_path):
    db = start_database(tmp_path)
    try:
        rules = db.reader.execute("SELECT * FROM filter_rules").fetchall()
    finally:
        db.close()
    assert rules == []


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
        match=r"The copy before migrating needs 68 MB free in .*backups,"
        r" which has 67 MB",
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


def test_the_kinds_table_holds_every_source_kind(tmp_path, db):
    migrate(db.writer, tmp_path / "backups")

    stored = {name for [name] in db.writer.execute("SELECT name FROM source_kinds")}

    assert stored == {*BY_NAME, PAGES_KIND}


def test_an_upgraded_database_never_gives_a_deleted_row_s_id_again(
    tmp_path, db, migrations
):
    """0084, on a database of the last 0.9 with its newest article deleted
    right after the upgrade."""
    shutil.copy(MIGRATIONS_DIR / "0083_schema.sql", migrations)
    migrate(db.writer, tmp_path / "backups", migrations)
    source_id = add_source(db.writer)
    add_item(db.writer, source_id, 1)
    newest = add_item(db.writer, source_id, 2)

    migrate(db.writer, tmp_path / "backups")

    db.writer.execute("DELETE FROM items WHERE id = ?", (newest,))
    assert add_item(db.writer, source_id, 3) > newest
    # The rows, indexes and triggers are as they were.
    assert db.writer.execute("SELECT id FROM items").fetchall() == [
        (1,),
        (newest + 1,),
    ]
    assert db.writer.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_only_ids_no_request_names_may_be_given_again(tmp_path, db):
    migrate(db.writer, tmp_path / "backups")

    again = {
        name
        for name, sql in db.writer.execute(
            "SELECT name, sql FROM sqlite_schema WHERE type = 'table'"
        )
        if re.search(r"^\s*id INTEGER PRIMARY KEY(?! AUTOINCREMENT)", sql or "", re.M)
    }

    # Users can't be deleted, and nothing names a usage row.
    assert again == {"users", "llm_usage"}


def test_reading_time_counted_until_now_goes_on_teaching(tmp_path, db, migrations):
    """0086: all of it without a reset, else that of the articles opened since."""
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name < "0086":
            shutil.copy(path, migrations)
    migrate(db.writer, tmp_path / "backups", migrations)
    writer = db.writer
    for user in ("one", "two"):
        writer.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES (?, 'hash', 'admin', '2026-11-01T00:00:00Z')",
            (user,),
        )
    source = add_source(writer)
    before, since, unread = (add_item(writer, source, n) for n in (1, 2, 3))
    writer.execute(
        "INSERT INTO settings (user_id, key, value_json)"
        " VALUES (2, 'implicit_since', '\"2026-11-02T00:00:00Z\"')"
    )
    writer.executemany(
        "INSERT INTO item_state (user_id, item_id, read_at, read_seconds,"
        " read_seconds_at) VALUES (?, ?, ?, ?, '2026-11-03T00:00:00Z')",
        [
            (1, before, "2026-11-01T00:00:00Z", 40),
            (2, before, "2026-11-01T00:00:00Z", 41),
            (2, since, "2026-11-03T00:00:00Z", 42),
            (2, unread, None, 43),
        ],
    )

    migrate(writer, tmp_path / "backups")

    assert writer.execute(
        "SELECT user_id, item_id, learned_seconds FROM item_state"
        " ORDER BY user_id, item_id"
    ).fetchall() == [
        (1, before, 40),
        (2, before, None),
        (2, since, 42),
        (2, unread, 43),
    ]
