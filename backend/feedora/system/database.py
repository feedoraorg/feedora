# SPDX-License-Identifier: AGPL-3.0-only

"""The database file: its size, Compact database and Download database."""

import asyncio
import logging
import os
import sqlite3
import zlib
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path
from tempfile import mkstemp
from typing import BinaryIO

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from feedora.core.db import FILE_NAME
from feedora.core.disk import free_bytes
from feedora.core.settings import app_time_zone

log = logging.getLogger(__name__)
router = APIRouter(prefix="/database")

TMP_DIR_NAME = "tmp"
CHUNK_BYTES = 1024 * 1024
# zlib's window size, plus 16 for a gzip header and trailer.
_GZIP_WBITS = 16 + zlib.MAX_WBITS


class DatabaseSize(BaseModel):
    # The database file's size in bytes, once the WAL is folded into it.
    size: int
    # The bytes of free pages in it, which Compact database gives back.
    unused: int
    # What is free on its disk; null when the file system doesn't say.
    free: int | None


@router.get("")
async def database_size(request: Request) -> DatabaseSize:
    return _size(request.app.state.db.reader, request.app.state.config.data_dir)


@router.post("/compact")
async def compact(request: Request) -> DatabaseSize:
    """Rebuild the database without its free pages and fragmentation. It runs
    on the writer, on the event loop, so nothing else runs until it is done:
    seconds for the database of years of reading.

    It waits for a download's copy and for the read threads' reads, whose
    read transactions would hold up the checkpoint below on the event loop
    for the whole busy timeout."""
    db = request.app.state.db
    writer = db.writer
    data_dir = request.app.state.config.data_dir
    async with request.app.state.database_lock, db.reads.paused():
        before = _size(writer, data_dir)
        writer.execute("VACUUM")
        # VACUUM writes the new database to the WAL: folding it in shrinks the file.
        [busy, _, _] = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        after = _size(writer, data_dir)
    if busy:
        log.warning("Compacted database not checkpointed: a reader is still open")
    log.info(
        "Database compacted",
        extra={"fields": {"before": before.size, "after": after.size}},
    )
    return after


@router.get(
    "/download",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/gzip": {}}}},
)
async def download(request: Request) -> StreamingResponse:
    """A consistent copy of the whole database, gzip-compressed. Provider keys
    and mail passwords stay encrypted with FEEDORA_SECRET_KEY."""
    config = request.app.state.config
    # One copy at a time, and none during Compact database.
    async with request.app.state.database_lock:
        copy = await asyncio.to_thread(_copy, config.data_dir)
    tz = app_time_zone(request.app.state.db.reader, config)
    date = datetime.now(tz).date().isoformat()
    return StreamingResponse(
        _gzipped(copy),
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="feedora-{date}.db.gz"'},
    )


def start(data_dir: Path) -> asyncio.Lock:
    """At startup: delete the copies a crash left behind, and return the lock
    that downloads and Compact database share."""
    _clear_tmp(data_dir)
    return asyncio.Lock()


def _clear_tmp(data_dir: Path) -> None:
    for path in (data_dir / TMP_DIR_NAME).glob("*.db"):
        try:
            path.unlink()
        except OSError as e:
            log.warning(
                "Database copy not deleted",
                extra={"fields": {"path": path, "error": e}},
            )


def _size(db: sqlite3.Connection, data_dir: Path) -> DatabaseSize:
    [page_size] = db.execute("PRAGMA page_size").fetchone()
    [pages] = db.execute("PRAGMA page_count").fetchone()
    [free] = db.execute("PRAGMA freelist_count").fetchone()
    return DatabaseSize(
        size=pages * page_size, unused=free * page_size, free=free_bytes(data_dir)
    )


def _copy(data_dir: Path) -> BinaryIO:
    """Copy the database into tmp/ and return the copy opened. Its name is
    already gone, so the space comes back when it is closed, whatever happens.

    It runs on a worker thread, on a read-only connection of its own: a read
    transaction, so the loop's writes carry on meanwhile.
    """
    tmp_dir = data_dir / TMP_DIR_NAME
    tmp_dir.mkdir(exist_ok=True)
    source = (data_dir / FILE_NAME).resolve()
    # An empty file, which VACUUM INTO fills.
    fd, name = mkstemp(dir=tmp_dir, suffix=".db")
    os.close(fd)
    path = Path(name)
    try:
        connection = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
        try:
            connection.execute("VACUUM INTO ?", (str(path),))
        finally:
            connection.close()
        copy = path.open("rb")
    finally:
        path.unlink(missing_ok=True)
    return copy


async def _gzipped(copy: BinaryIO) -> AsyncGenerator[bytes]:
    """The copy's bytes as one gzip stream, compressed on a worker thread."""
    compressor = zlib.compressobj(wbits=_GZIP_WBITS)
    try:
        while chunk := await asyncio.to_thread(_compress, copy, compressor):
            yield chunk
        yield compressor.flush()
    finally:
        copy.close()


def _compress(copy: BinaryIO, compressor: "zlib._Compress") -> bytes:
    """The next compressed bytes, empty at the end of the copy. A chunk can
    compress to nothing yet, so this reads on until there is output."""
    while data := copy.read(CHUNK_BYTES):
        if out := compressor.compress(data):
            return out
    return b""
