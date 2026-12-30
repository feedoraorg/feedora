# SPDX-License-Identifier: AGPL-3.0-only

"""`feedora restore`: put a copy of the database in place, while Feedora is
stopped (architecture §17). The copy is checked before anything changes, and
what it replaces is kept in a folder of its own under backups/.
"""

import gzip
import io
import os
import shutil
import sqlite3
import sys
import zlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from feedora.ai.speech import AUDIO_DIR_NAME
from feedora.audio.formats import SUFFIXES
from feedora.core.config import Config
from feedora.core.db import (
    BACKUPS_DIR_NAME,
    FILE_NAME,
    DatabaseError,
    check_version,
)

STDIN = "-"
STAGED_NAME = "restore.partial"
KEPT_PREFIX = "before-restore-"
_GZIP_MAGIC = b"\x1f\x8b"
_SQLITE_MAGIC = b"SQLite format 3\0"
# Some of the tables every Feedora database has.
_TABLES = {"users", "settings", "sources", "items"}


class RestoreError(Exception):
    """The copy can't be restored. Nothing changed."""


def restore(config: Config, file: str, now: datetime | None = None) -> int:
    """Restore the copy `file`, or standard input for "-". The exit status: 0
    once it is in place, else 1, with the current database unchanged."""
    data_dir = config.data_dir
    staged = data_dir / STAGED_NAME
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        try:
            # 0 is standard input's descriptor.
            with open(0 if file == STDIN else file, "rb") as copy:
                _stage(copy, staged)
            articles = _check(staged)
            kept = _replace(data_dir, staged, now or datetime.now(UTC))
        finally:
            staged.unlink(missing_ok=True)
        if file != STDIN:
            _bring_audio_back(Path(file).parent / AUDIO_DIR_NAME, data_dir)
    except (RestoreError, OSError) as e:
        print(f"feedora: {e}", file=sys.stderr)
        return 1
    print(f"The copy is in place ({articles}). Start Feedora.")
    if kept:
        print(
            f"What it replaces is in {kept}. Once all is well, delete that folder."
            f" To go back to it: feedora restore {kept / FILE_NAME}"
        )
    return 0


def _stage(copy: io.BufferedReader, staged: Path) -> None:
    """Write the copy, decompressed, beside the database. The command's umask
    makes it readable by its own user only."""
    staged.unlink(missing_ok=True)
    # Standard input can't go back to its start: look without reading.
    start = copy.peek(2)[:2]
    try:
        with staged.open("xb") as target:
            if start == _GZIP_MAGIC:
                with gzip.open(copy) as unzipped:
                    shutil.copyfileobj(unzipped, target, 1024 * 1024)
            else:
                shutil.copyfileobj(copy, target, 1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
    # An OSError too: caught before the disk's own errors.
    except (EOFError, gzip.BadGzipFile, zlib.error) as e:
        raise RestoreError(f"This compressed file is cut or damaged: {e}") from None


def _check(staged: Path) -> str:
    """Refuse what isn't a whole Feedora database with an account that this
    version can open. What the copy holds, in a few words."""
    if not _is_database(staged):
        raise RestoreError("This file isn't a database")
    try:
        # Immutable: a copy in WAL mode is read without files beside it.
        uri = f"{staged.resolve().as_uri()}?immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            [version] = db.execute("PRAGMA user_version").fetchone()
            tables = {
                name
                for [name] in db.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table'"
                )
            }
            if version == 0 or not tables >= _TABLES:
                raise RestoreError("This file isn't a Feedora database")
            check_version(version)
            [found] = db.execute("PRAGMA quick_check(1)").fetchone()
            if found != "ok":
                raise RestoreError(f"This database is damaged: {found}")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RestoreError("This database is damaged: rows are missing")
            if not db.execute("SELECT 1 FROM users").fetchone():
                raise RestoreError("This database has no account: nothing to restore")
            [articles, newest] = db.execute(
                "SELECT count(*), max(first_seen_at) FROM items"
            ).fetchone()
    except DatabaseError as e:
        raise RestoreError(str(e)) from None
    except sqlite3.Error as e:
        raise RestoreError(f"This database is damaged: {e}") from None
    return f"articles: {articles}" + (f", the newest from {newest}" if newest else "")


def _is_database(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(len(_SQLITE_MAGIC)) == _SQLITE_MAGIC


def _replace(data_dir: Path, staged: Path, now: datetime) -> Path | None:
    """Keep the current database and what goes with it, then put the staged one
    in its place. The folder of what was kept, None without a database."""
    current = data_dir / FILE_NAME
    if not current.exists():
        _put(data_dir, staged)
        return None
    lock = _lock(current)
    try:
        kept = _keep(data_dir, now)
        _put(data_dir, staged)
    finally:
        if lock:
            lock.close()
    # They belong to the database replaced, whose folder has them too.
    for copy in (data_dir / BACKUPS_DIR_NAME).glob("pre-*.db"):
        copy.unlink(missing_ok=True)
    return kept


def _lock(current: Path) -> sqlite3.Connection | None:
    """Fold the WAL into the current database, so that one file holds it all,
    and hold it so that no Feedora starts on it meanwhile. None if it is too
    damaged for that. Raises if Feedora has it open."""
    # SQLite would delete the WAL of a file it doesn't know, perhaps all that
    # is left of the last changes.
    if not _is_database(current):
        return None
    db = None
    try:
        db = sqlite3.connect(current, autocommit=True)
        # Needs every other connection closed.
        db.execute("PRAGMA journal_mode = DELETE").fetchone()
        db.execute("BEGIN EXCLUSIVE")
    except sqlite3.Error as e:
        if db:
            db.close()
        # The primary code, without the extension's bits.
        if e.sqlite_errorcode & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise RestoreError("Feedora is running: stop it first") from None
        return None
    return db


def _keep(data_dir: Path, now: datetime) -> Path:
    """The current database, the copies made before upgrades and the digests'
    audio, in a new folder that gets its name once complete."""
    backups = data_dir / BACKUPS_DIR_NAME
    partial = backups / f"{KEPT_PREFIX}partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    # Beside a damaged database, its WAL may still be there.
    for path in data_dir.glob(f"{FILE_NAME}*"):
        _link(path, partial / path.name)
    for path in backups.glob("pre-*.db"):
        _link(path, partial / path.name)
    _link_audio(data_dir / AUDIO_DIR_NAME, partial / AUDIO_DIR_NAME)
    kept = backups / f"{KEPT_PREFIX}{now.astimezone(UTC):%Y%m%dT%H%M%SZ}"
    partial.rename(kept)
    _sync(backups)
    return kept


def _put(data_dir: Path, staged: Path) -> None:
    # A WAL left beside the new database would be applied to it.
    for suffix in ("-wal", "-shm", "-journal"):
        (data_dir / f"{FILE_NAME}{suffix}").unlink(missing_ok=True)
    staged.replace(data_dir / FILE_NAME)
    _sync(data_dir)


def _sync(folder: Path) -> None:
    """Make the folder's new names survive a power cut."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _bring_audio_back(source: Path, data_dir: Path) -> None:
    """The audio kept beside a copy by an earlier restore."""
    audio = data_dir / AUDIO_DIR_NAME
    if source.resolve() != audio.resolve():
        _link_audio(source, audio)


def _link_audio(source: Path, target: Path) -> None:
    """The digests' audio files that `target` lacks. Not the speech previews,
    which stay where they are."""
    for path in source.glob("*"):
        if path.suffix in SUFFIXES and not (target / path.name).exists():
            target.mkdir(parents=True, exist_ok=True)
            _link(path, target / path.name)


def _link(source: Path, target: Path) -> None:
    """A second name for the file, or a copy on a disk without hard links."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
