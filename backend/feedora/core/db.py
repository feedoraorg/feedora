# SPDX-License-Identifier: AGPL-3.0-only

"""The SQLite database: one writer connection and one read connection.

Both connections run in autocommit mode: each read sees the latest committed
snapshot, unless a `snapshot` block groups reads, and writes open their
transactions explicitly. They stay on the event loop's thread
(`check_same_thread`). The request reads that grow with the archive run on
`ReadThreads` instead, each thread with a read-only connection of its own, so
a slow count delays only its request (architecture §2).

The schema is built by the numbered SQL files in `migrations/`, forward only:
the first makes the whole schema of a new database, whatever its number, and the
others change it. `PRAGMA user_version` holds the number of the last one applied.
Each file runs inside a transaction, so it cannot hold BEGIN, COMMIT or VACUUM.
"""

import asyncio
import logging
import math
import os
import queue
import re
import shutil
import sqlite3
from collections.abc import AsyncGenerator, Callable, Generator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from secrets import randbelow
from typing import Concatenate

FILE_NAME = "feedora.db"
BUSY_TIMEOUT_MS = 5000
# The read threads: the reference chip has 4 cores, and the embedding and
# parsing threads take their share.
READ_THREADS = 2
MIGRATIONS_DIR = Path(__file__).parent / "migrations"
BACKUPS_DIR_NAME = "backups"
# Free space asked beyond the copy's own size, for its journal and the rest.
COPY_MARGIN = 64 * 1024 * 1024
_MIGRATION_NAME = re.compile(r"(\d{4})_\w+\.sql")

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    """The database cannot be opened the way Feedora needs it."""


class ReadThreads:
    """Threads that run request reads, each on a read-only connection of its
    own: `run` takes a function of a connection and runs it on a free thread,
    all its reads on one snapshot. SQLite releases the GIL while it works, so
    the event loop goes on meanwhile. Only reads: the connections are opened
    read-only."""

    def __init__(self, database: str, count: int = READ_THREADS) -> None:
        self._connections: list[sqlite3.Connection] = []
        try:
            for _ in range(count):
                self._connections.append(
                    _connect(f"{database}?mode=ro", check_same_thread=False)
                )
        except BaseException:
            self._close_connections()
            raise
        # As many as the threads, so a thread never waits for a connection.
        self._free: queue.SimpleQueue[sqlite3.Connection] = queue.SimpleQueue()
        for connection in self._connections:
            self._free.put(connection)
        self._threads = ThreadPoolExecutor(max_workers=count, thread_name_prefix="read")
        # The reads under way, until their thread is done, even when the
        # request that asked went; cleared while `paused`.
        self._running: set[Future] = set()
        self._open = asyncio.Event()
        self._open.set()
        # Held by the reads of the whole archive (`run_archive`).
        self._archive = asyncio.Semaphore(max(count - 1, 1))

    async def run[**P, T](
        self,
        function: Callable[Concatenate[sqlite3.Connection, P], T],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """`function(connection, *args, **kwargs)` on a read thread. It must
        not open a snapshot itself: it runs in one."""
        await self._open.wait()
        loop = asyncio.get_running_loop()
        future = self._threads.submit(self._call, function, *args, **kwargs)
        self._running.add(future)
        future.add_done_callback(
            lambda done: loop.call_soon_threadsafe(self._running.discard, done)
        )
        return await asyncio.wrap_future(future)

    async def run_archive[**P, T](
        self,
        function: Callable[Concatenate[sqlite3.Connection, P], T],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """`run` for a read of the whole archive, such as counts, which takes
        seconds on a large one: such reads leave one thread free, so a list
        never waits behind them."""
        async with self._archive:
            return await self.run(function, *args, **kwargs)

    @asynccontextmanager
    async def paused(self) -> AsyncGenerator[None]:
        """No read runs during the block: those under way end first, and new
        ones wait for its end. For what needs no reader on the database:
        Compact's checkpoint, Reset's new database."""
        self._open.clear()
        try:
            if self._running:
                await asyncio.wait([asyncio.wrap_future(f) for f in self._running])
            yield
        finally:
            self._open.set()

    def _call(self, function: Callable, *args, **kwargs):
        connection = self._free.get()
        try:
            with snapshot(connection):
                return function(connection, *args, **kwargs)
        finally:
            self._free.put(connection)

    def close(self) -> None:
        """Waits for the reads under way, then closes the connections."""
        self._threads.shutdown(wait=True)
        self._close_connections()

    def _close_connections(self) -> None:
        for connection in self._connections:
            connection.close()


@dataclass(frozen=True)
class Database:
    writer: sqlite3.Connection
    reader: sqlite3.Connection
    reads: ReadThreads

    def close(self) -> None:
        """Fold the WAL into the database file, so a stopped database is one file."""
        self.reads.close()
        self.reader.close()
        [busy, _, _] = self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy:
            log.warning("Database WAL not checkpointed: another connection is open")
        self.writer.close()


def start_database(data_dir: Path) -> Database:
    """Open the database and bring its schema up to date."""
    try:
        db = open_database(data_dir)
    except (sqlite3.Error, OSError) as e:
        raise DatabaseError(
            f"{data_dir / FILE_NAME} can't be opened: {e}. Feedora runs as user"
            f" {os.getuid()}, which needs to write to this file and its folder"
        ) from e
    try:
        migrate(db.writer, data_dir / BACKUPS_DIR_NAME)
    except BaseException:
        db.close()
        raise
    return db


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
    try:
        reads = ReadThreads(path.as_uri())
    except BaseException:
        reader.close()
        writer.close()
        raise
    return Database(writer=writer, reader=reader, reads=reads)


def open_existing(data_dir: Path) -> sqlite3.Connection:
    """A connection to the database, for a command run beside the server or while
    it is stopped. Never creates the database, and never migrates it: that is
    the server's job. Raises DatabaseError if there is no database yet."""
    path = (data_dir / FILE_NAME).resolve()
    try:
        connection = _connect(f"{path.as_uri()}?mode=rw")
    except sqlite3.OperationalError:
        raise DatabaseError(f"No database at {path}: start Feedora first") from None
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def empty_database(db: Database) -> None:
    """Replace the whole database with a new one, as at first launch: an empty
    schema, built by the migrations in memory, copied over every page.

    Other connections see the new database at their next statement, so this runs
    outside any transaction, with nothing else reading or writing meanwhile.
    """
    new = sqlite3.connect(":memory:", autocommit=True)
    try:
        # A backup into a WAL database can't change its page size.
        [page_size] = db.writer.execute("PRAGMA page_size").fetchone()
        new.execute(f"PRAGMA page_size = {int(page_size)}")
        new.execute("PRAGMA auto_vacuum = INCREMENTAL")
        # A new database has nothing to copy first.
        migrate(new, backups_dir=Path())
        new.backup(db.writer)
    finally:
        new.close()
    # The copy went to the WAL: folding it in leaves only the new pages in the file.
    [busy, _, _] = db.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if busy:
        log.warning("Emptied database not checkpointed: a reader is still open")


def _connect(database: str, check_same_thread: bool = True) -> sqlite3.Connection:
    connection = sqlite3.connect(
        database, autocommit=True, uri=True, check_same_thread=check_same_thread
    )
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Generator[None]:
    """Run the block's statements as one write transaction, rolled back on error.

    IMMEDIATE takes the write lock up front, so reads in the block see the data
    the writes then rely on. Never await inside the block: other requests' writes
    on the same connection would join the transaction.
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.execute("COMMIT")
    finally:
        # Left open by an error in the block or a failed COMMIT.
        if connection.in_transaction:
            connection.execute("ROLLBACK")


@contextmanager
def snapshot(connection: sqlite3.Connection) -> Generator[None]:
    """Run the block's reads on one snapshot, taken by the first of them, so a
    write committed after it shows in none of them.

    Never await inside the block: the connection is shared, so another request's
    reads would join the old snapshot, and its own block would fail to BEGIN.
    """
    connection.execute("BEGIN")
    try:
        yield
    finally:
        connection.execute("ROLLBACK")


def db_time(moment: datetime) -> str:
    """A time as stored: UTC ISO 8601 to the second, such as 2026-11-01T10:00:00Z."""
    if moment.tzinfo is None:
        raise ValueError("A stored time needs a time zone")
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def migrate(
    connection: sqlite3.Connection,
    backups_dir: Path,
    migrations_dir: Path = MIGRATIONS_DIR,
) -> None:
    """Apply the pending migrations, each in its own transaction.

    A copy of an existing database is taken first. It is the only copy kept once
    every migration succeeds, and it stays after a failure, for recovery.
    """
    migrations = _migrations(migrations_dir)
    [current] = connection.execute("PRAGMA user_version").fetchone()
    if current:
        check_version(current, migrations_dir)
    pending = {n: path for n, path in migrations.items() if n > current}
    if not pending:
        return
    # A new database has nothing to lose.
    backup = (
        _back_up(connection, backups_dir, current, max(migrations)) if current else None
    )
    # Off, as SQLite's procedure for rebuilding a table needs: dropping a table
    # with foreign keys on deletes the rows that reference it. Each migration is
    # checked for broken references before its commit instead. The pragma has
    # no effect inside a transaction, so it is set around them.
    [enforced] = connection.execute("PRAGMA foreign_keys").fetchone()
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        for number, path in pending.items():
            _apply(connection, number, path, backup)
            log.info("Database migrated", extra={"fields": {"migration": path.name}})
    finally:
        connection.execute(f"PRAGMA foreign_keys = {int(enforced)}")
    if backup:
        _delete_older_copies(backups_dir, keep=backup)


def check_version(version: int, migrations_dir: Path = MIGRATIONS_DIR) -> None:
    """Raises DatabaseError unless this Feedora can open, or upgrade, a database
    whose schema has this version."""
    migrations = _migrations(migrations_dir)
    first, latest = min(migrations), max(migrations)
    if version > latest:
        raise DatabaseError(
            f"The database schema is version {version}, newer than this Feedora's"
            f" {latest}: run a newer Feedora or restore an older copy"
        )
    if version < first:
        raise DatabaseError(
            f"The database schema is version {version}, from before Feedora 1.0"
            f" ({first}), which can't upgrade it: restore a newer copy"
        )


def _apply(
    connection: sqlite3.Connection, number: int, path: Path, backup: Path | None
) -> None:
    """One migration in its own transaction, rolled back if it fails or leaves a
    reference to a missing row."""
    try:
        script = path.read_text(encoding="utf-8")
        connection.execute("BEGIN")
        connection.executescript(script)
        if broken := connection.execute("PRAGMA foreign_key_check").fetchone():
            table, rowid, parent, _ = broken
            raise sqlite3.IntegrityError(
                f"row {rowid} of {table} references a missing row of {parent}"
            )
        connection.execute(f"PRAGMA user_version = {number}")
        connection.execute("COMMIT")
    except (sqlite3.Error, OSError, UnicodeError) as e:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        kept = f", the copy before migrating is {backup}" if backup else ""
        raise DatabaseError(f"Migration {path.name} failed: {e}{kept}") from e


def _migrations(migrations_dir: Path) -> dict[int, Path]:
    """The migration files by number, in order, checked to have no gap after the
    first."""
    paths = sorted(migrations_dir.glob("*.sql"))
    migrations: dict[int, Path] = {}
    for path in paths:
        match = _MIGRATION_NAME.fullmatch(path.name)
        if not match:
            raise DatabaseError(f"Migration {path.name} should be named NNNN_name.sql")
        number = int(match[1])
        if migrations and number != max(migrations) + 1:
            raise DatabaseError(
                f"Migration {path.name} should be numbered {max(migrations) + 1:04d}"
            )
        migrations[number] = path
    if not migrations:
        raise DatabaseError(f"No migrations in {migrations_dir}")
    return migrations


def _back_up(
    connection: sqlite3.Connection, backups_dir: Path, current: int, target: int
) -> Path:
    """Copy the database to `pre-<target>.db`, named after the schema version it is
    migrated to.

    An earlier attempt that failed after committing some migrations left a copy
    older than the database: that copy is kept, since it matches the previous
    Feedora. Any other copy under that name is replaced: a random number, stored
    in the database just before it is copied, tells one of another database, put
    in this one's place since.
    """
    path = backups_dir / f"pre-{target:04d}.db"
    [mark] = connection.execute("PRAGMA application_id").fetchone()
    version, copy_mark = _version_and_mark(path)
    if 0 < version < current and copy_mark == mark:
        log.info(
            "Keeping the earlier pre-migration copy", extra={"fields": {"path": path}}
        )
        return path
    # Under another name until complete, so a crash leaves no partial copy as `path`.
    partial = path.with_suffix(".partial")
    copied = False
    try:
        backups_dir.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        # Any copy left part way by an earlier attempt takes room this one needs.
        for left in [partial, *backups_dir.glob("pre-*.partial")]:
            _discard(left)
        _check_space(connection, backups_dir)
        connection.execute(f"PRAGMA application_id = {randbelow(2**31 - 1) + 1}")
        connection.execute("VACUUM INTO ?", (str(partial),))
        partial.rename(path)
        copied = True
    except (sqlite3.Error, OSError) as e:
        raise DatabaseError(f"Copy before migrating to {path} failed: {e}") from e
    finally:
        # A copy that stopped part way could fill the disk it ran short of.
        if not copied:
            _discard(partial)
    log.info("Database copied before migrating", extra={"fields": {"path": path}})
    return path


def _check_space(connection: sqlite3.Connection, backups_dir: Path) -> None:
    """Refuse when `backups_dir` has less room than the copy takes: the
    database's used pages, plus COPY_MARGIN."""
    [[pages]] = connection.execute("PRAGMA page_count").fetchall()
    [[unused]] = connection.execute("PRAGMA freelist_count").fetchall()
    [[size]] = connection.execute("PRAGMA page_size").fetchall()
    needed = (pages - unused) * size + COPY_MARGIN
    free = shutil.disk_usage(backups_dir).free
    if free < needed:
        raise DatabaseError(
            f"The copy before migrating needs {_size(needed, math.ceil)} free in"
            f" {backups_dir}, which has {_size(free, math.floor)}"
        )


def _size(count: int, rounded: Callable[[float], int]) -> str:
    """In MB under 1 GB. The need is rounded up and the free space down, so that
    a refusal never shows the same size twice."""
    if count < 1e9:
        return f"{rounded(count / 1e6)} MB"
    return f"{rounded(count / 1e8) / 10:.1f} GB"


def _discard(partial: Path) -> None:
    """Delete a partial copy and the journal SQLite keeps beside it."""
    for path in (partial, partial.with_name(f"{partial.name}-journal")):
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            log.warning(
                "Partial pre-migration copy not deleted",
                extra={"fields": {"path": path, "error": e}},
            )


def _version_and_mark(path: Path) -> tuple[int, int]:
    """The schema version of a database copy, and the number stored just before
    it was made; zeros if missing or unreadable."""
    if not path.is_file():
        return 0, 0
    try:
        copy = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            [version] = copy.execute("PRAGMA user_version").fetchone()
            [mark] = copy.execute("PRAGMA application_id").fetchone()
        finally:
            copy.close()
    except sqlite3.Error:
        return 0, 0
    return version, mark


def _delete_older_copies(backups_dir: Path, keep: Path) -> None:
    """Delete every pre-migration copy but `keep`, and partial ones. The migrations
    succeeded, so a file that cannot be deleted only earns a warning."""
    for path in [
        *backups_dir.glob("pre-*.db"),
        *backups_dir.glob("pre-*.partial"),
        *backups_dir.glob("pre-*.partial-journal"),
    ]:
        if path == keep:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            log.warning(
                "Older pre-migration copy not deleted",
                extra={"fields": {"path": path, "error": e}},
            )
