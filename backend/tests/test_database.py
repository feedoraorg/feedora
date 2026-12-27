# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import gzip
import json
import sqlite3
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from articles import add_item, add_source

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import FILE_NAME, transaction
from feedora.system import database


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
        "TZ": "Pacific/Kiritimati",
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


def test_download_is_the_whole_database_gzipped(run, asgi_get, app, tmp_path):
    async def body(db, headers):
        source_id = add_source(db, title="Kept")
        add_item(db, source_id, 1)
        # Already gzip-compressed: the middleware leaves it as it is.
        headers = {**headers, "accept-encoding": "gzip"}
        return await asgi_get(app, "/api/database/download", headers)

    # The date of the app's time zone, a day ahead of UTC's for half the day;
    # midnight there may come during the request.
    def today():
        return datetime.now(ZoneInfo("Pacific/Kiritimati")).date().isoformat()

    before = today()
    reply = run(body)
    after = today()

    assert reply.status == 200
    assert reply.headers["content-type"] == "application/gzip"
    assert reply.headers["content-disposition"] in {
        f'attachment; filename="feedora-{day}.db.gz"' for day in (before, after)
    }
    assert "content-encoding" not in reply.headers
    copy = tmp_path / "copy.db"
    copy.write_bytes(gzip.decompress(reply.body))
    connection = sqlite3.connect(copy)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT title FROM sources").fetchall() == [("Kept",)]
        assert connection.execute("SELECT count(*) FROM items").fetchone() == (1,)
        [[version]] = connection.execute("PRAGMA user_version").fetchall()
    finally:
        connection.close()
    original = sqlite3.connect(tmp_path / FILE_NAME)
    try:
        assert original.execute("PRAGMA user_version").fetchone() == (version,)
    finally:
        original.close()
    # The copy was deleted once sent.
    assert list((tmp_path / "tmp").iterdir()) == []


def test_download_spans_several_chunks(run, asgi_get, app, monkeypatch):
    monkeypatch.setattr(database, "CHUNK_BYTES", 4096)

    async def body(db, headers):
        with transaction(db):
            db.execute("CREATE TABLE padding (data BLOB)")
            db.executemany("INSERT INTO padding VALUES (randomblob(1000))", [()] * 200)
        return await asgi_get(app, "/api/database/download", headers)

    reply = run(body)

    data = gzip.decompress(reply.body)
    assert data.startswith(b"SQLite format 3\0")
    assert len(data) > 200_000


def test_download_needs_a_session(app, asgi_get):
    async def body():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/api/database/download")

    assert asyncio.run(body()).status == 401


def test_startup_deletes_copies_left_by_a_crash(app, asgi_get, tmp_path):
    left = tmp_path / "tmp" / "tmpabcd.db"
    left.parent.mkdir()
    left.write_bytes(b"partial")

    async def body():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(body())
    assert not left.exists()


def test_compact_gives_back_the_free_pages(run, asgi_get, app, tmp_path):
    async def body(db, headers):
        with transaction(db):
            db.execute("CREATE TABLE padding (data BLOB)")
            db.executemany("INSERT INTO padding VALUES (randomblob(1000))", [()] * 1000)
        with transaction(db):
            db.execute("DELETE FROM padding")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = await asgi_get(app, "/api/database", headers)
        compacted = await asgi_get(app, "/api/database/compact", headers, method="POST")
        return json.loads(before.body), compacted

    before, reply = run(body)

    assert reply.status == 200
    after = json.loads(reply.body)
    assert before["unused"] > 900_000
    assert after["unused"] == 0
    assert after["free"] > 0
    assert after["size"] < before["size"] - 900_000
    # The file itself shrank, the WAL folded in.
    assert (tmp_path / FILE_NAME).stat().st_size == after["size"]


def test_compact_refuses_other_sites(run, asgi_get, app):
    async def body(db, headers):
        headers = {**headers, "origin": "https://elsewhere.example.com"}
        return await asgi_get(app, "/api/database/compact", headers, method="POST")

    assert run(body).status == 403


def test_compact_waits_for_a_download_copy(run, asgi_get, app, monkeypatch):
    # A copy holds a read transaction, which would stall Compact's checkpoint.
    copying, release = threading.Event(), threading.Event()
    copy = database._copy

    def slow_copy(data_dir):
        copying.set()
        release.wait(5)
        return copy(data_dir)

    monkeypatch.setattr(database, "_copy", slow_copy)

    async def body(db, headers):
        download = asyncio.create_task(asgi_get(app, "/api/database/download", headers))
        await asyncio.to_thread(copying.wait, 5)
        compact = asyncio.create_task(
            asgi_get(app, "/api/database/compact", headers, method="POST")
        )
        await asyncio.sleep(0.1)
        waited = not compact.done()
        release.set()
        return waited, await download, await compact

    waited, downloaded, compacted = run(body)

    assert waited
    assert downloaded.status == compacted.status == 200
    assert gzip.decompress(downloaded.body).startswith(b"SQLite format 3\0")
