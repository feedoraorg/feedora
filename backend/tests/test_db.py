# SPDX-License-Identifier: AGPL-3.0-only

import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from feedora.core import db as db_module
from feedora.core.db import (
    DatabaseError,
    db_time,
    open_database,
    snapshot,
    transaction,
)


@pytest.fixture
def db(tmp_path):
    db = open_database(tmp_path / "data")
    yield db
    db.close()


def pragma(connection: sqlite3.Connection, name: str):
    return connection.execute(f"PRAGMA {name}").fetchone()[0]


def test_creates_the_database_in_wal_mode(tmp_path, db):
    assert (tmp_path / "data" / "feedora.db").is_file()
    assert pragma(db.writer, "journal_mode") == "wal"
    assert pragma(db.writer, "auto_vacuum") == 2  # INCREMENTAL
    assert pragma(db.writer, "synchronous") == 1  # NORMAL
    assert pragma(db.writer, "foreign_keys") == 1
    assert pragma(db.writer, "busy_timeout") == pragma(db.reader, "busy_timeout") > 0


def test_reader_sees_committed_writes_and_cannot_write(db):
    db.writer.execute("CREATE TABLE t (x)")
    db.writer.execute("INSERT INTO t VALUES (1)")
    assert db.reader.execute("SELECT x FROM t").fetchall() == [(1,)]
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.reader.execute("INSERT INTO t VALUES (2)")


def test_reopens_an_existing_database(tmp_path):
    first = open_database(tmp_path)
    first.writer.execute("CREATE TABLE t (x)")
    first.close()
    second = open_database(tmp_path)
    assert second.reader.execute("SELECT count(*) FROM t").fetchone() == (0,)
    second.close()


def test_close_checkpoints_the_wal_and_closes_both_connections(tmp_path):
    db = open_database(tmp_path)
    db.writer.execute("CREATE TABLE t (x)")
    db.writer.execute("INSERT INTO t VALUES (1)")
    # Another connection keeps SQLite from deleting the WAL after Feedora's close.
    other = sqlite3.connect(tmp_path / "feedora.db", autocommit=True)
    other.execute("SELECT 1 FROM t")
    wal = tmp_path / "feedora.db-wal"
    assert wal.stat().st_size > 0
    db.close()
    assert wal.stat().st_size == 0
    for connection in (db.writer, db.reader):
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
    other.close()


def test_close_warns_when_another_reader_blocks_the_checkpoint(tmp_path, caplog):
    db = open_database(tmp_path)
    db.writer.execute("CREATE TABLE t (x)")
    db.writer.execute("PRAGMA busy_timeout = 0")
    other = sqlite3.connect(tmp_path / "feedora.db", autocommit=True)
    other.execute("BEGIN")
    other.execute("SELECT * FROM t").fetchall()
    db.close()
    assert "Database WAL not checkpointed" in caplog.text
    other.close()


def test_refuses_a_journal_mode_other_than_wal(tmp_path, monkeypatch):
    # An in-memory database cannot use WAL, like a file system without shared memory.
    writer = sqlite3.connect(":memory:", autocommit=True)
    monkeypatch.setattr(db_module, "_connect", lambda database: writer)
    with pytest.raises(DatabaseError, match="cannot use WAL mode"):
        open_database(tmp_path)
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        writer.execute("SELECT 1")


def test_a_transaction_commits_its_writes(db):
    db.writer.execute("CREATE TABLE t (x)")
    with transaction(db.writer):
        db.writer.execute("INSERT INTO t VALUES (1)")
        db.writer.execute("INSERT INTO t VALUES (2)")
    assert not db.writer.in_transaction
    assert db.reader.execute("SELECT count(*) FROM t").fetchone() == (2,)


def test_a_failed_transaction_rolls_back_and_reraises(db):
    db.writer.execute("CREATE TABLE t (x UNIQUE)")
    with pytest.raises(sqlite3.IntegrityError), transaction(db.writer):
        db.writer.execute("INSERT INTO t VALUES (1)")
        db.writer.execute("INSERT INTO t VALUES (1)")
    assert not db.writer.in_transaction
    assert db.reader.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_stored_times_are_utc_to_the_second():
    paris = timezone(timedelta(hours=1))
    assert db_time(datetime(2026, 11, 1, 11, 0, 5, 999, tzinfo=paris)) == (
        "2026-11-01T10:00:05Z"
    )
    assert db_time(datetime(2026, 11, 1, tzinfo=UTC)) == "2026-11-01T00:00:00Z"
    with pytest.raises(ValueError):
        db_time(datetime(2026, 11, 1))


def test_a_failed_commit_leaves_no_transaction_open(db):
    db.writer.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.writer.execute(
        "CREATE TABLE c (p REFERENCES p (id) DEFERRABLE INITIALLY DEFERRED)"
    )
    with pytest.raises(sqlite3.IntegrityError), transaction(db.writer):
        db.writer.execute("INSERT INTO c VALUES (1)")
    assert not db.writer.in_transaction
    assert db.reader.execute("SELECT count(*) FROM c").fetchone() == (0,)


def test_a_snapshot_sees_no_write_committed_during_it(db):
    db.writer.execute("CREATE TABLE t (x INTEGER)")
    with snapshot(db.reader):
        [before] = db.reader.execute("SELECT count(*) FROM t").fetchone()
        db.writer.execute("INSERT INTO t VALUES (1)")
        [during] = db.reader.execute("SELECT count(*) FROM t").fetchone()
    [after] = db.reader.execute("SELECT count(*) FROM t").fetchone()
    assert (before, during, after) == (0, 0, 1)
    assert not db.reader.in_transaction


def test_a_snapshot_ends_when_its_block_fails(db):
    with pytest.raises(RuntimeError), snapshot(db.reader):
        db.reader.execute("SELECT 1").fetchone()
        raise RuntimeError
    assert not db.reader.in_transaction
