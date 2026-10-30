import sqlite3

import pytest

from feedora.core import db as db_module
from feedora.core.db import DatabaseError, open_database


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
