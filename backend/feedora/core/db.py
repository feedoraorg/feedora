"""The SQLite database: one writer connection and one read connection.

Both connections run in autocommit mode: each read sees the latest committed
snapshot, and writes open their transactions explicitly. They stay on the event
loop's thread (`check_same_thread`), since threads never touch the database.
"""

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

FILE_NAME = "feedora.db"
BUSY_TIMEOUT_MS = 5000

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    """The database cannot be opened the way Feedora needs it."""


@dataclass(frozen=True)
class Database:
    writer: sqlite3.Connection
    reader: sqlite3.Connection

    def close(self) -> None:
        """Fold the WAL into the database file, so a stopped database is one file."""
        self.reader.close()
        [busy, _, _] = self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy:
            log.warning("Database WAL not checkpointed: another connection is open")
        self.writer.close()


def open_database(data_dir: Path) -> Database:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = (data_dir / FILE_NAME).resolve()
    writer = _connect(path.as_uri())
    try:
        # Takes effect only on a new database, before its first table.
        writer.execute("PRAGMA auto_vacuum = INCREMENTAL")
        [mode] = writer.execute("PRAGMA journal_mode = WAL").fetchone()
        if mode != "wal":
            raise DatabaseError(f"{path} cannot use WAL mode (got {mode!r})")
        writer.execute("PRAGMA synchronous = NORMAL")
        writer.execute("PRAGMA foreign_keys = ON")
        reader = _connect(f"{path.as_uri()}?mode=ro")
    except BaseException:
        writer.close()
        raise
    return Database(writer=writer, reader=reader)


def _connect(database: str) -> sqlite3.Connection:
    connection = sqlite3.connect(database, autocommit=True, uri=True)
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection
