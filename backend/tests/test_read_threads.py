# SPDX-License-Identifier: AGPL-3.0-only

"""The read threads (architecture §2): request reads that grow with the
archive run off the event loop, each on a read-only connection and one
snapshot."""

import asyncio
import importlib
import sqlite3
import threading
import time

import pytest
from test_digests import set_up_model

from feedora.core.db import start_database


@pytest.fixture
def database(tmp_path):
    database = start_database(tmp_path)
    database.writer.execute("CREATE TABLE t (n INTEGER) STRICT")
    yield database
    database.close()


def test_a_slow_read_leaves_the_loop_free(database):
    def slow(db):
        db.execute("SELECT 1").fetchone()
        time.sleep(0.3)
        return threading.current_thread().name

    async def body():
        ticks = 0

        async def tick():
            nonlocal ticks
            while True:
                ticks += 1
                await asyncio.sleep(0.01)

        ticking = asyncio.create_task(tick())
        name = await database.reads.run(slow)
        ticking.cancel()
        return name, ticks

    name, ticks = asyncio.run(body())

    assert name.startswith("read")
    assert ticks > 10


def test_the_reads_of_one_call_share_a_snapshot(database, tmp_path):
    def twice(db):
        first = db.execute("SELECT count(*) FROM t").fetchone()
        # Committed between the two reads, as the loop's writer may.
        other = sqlite3.connect(tmp_path / "feedora.db", autocommit=True)
        try:
            other.execute("INSERT INTO t VALUES (1)")
        finally:
            other.close()
        return first, db.execute("SELECT count(*) FROM t").fetchone()

    first, second = asyncio.run(database.reads.run(twice))

    assert first == second == (0,)
    assert database.reader.execute("SELECT count(*) FROM t").fetchone() == (1,)


def test_a_pause_waits_for_the_reads_under_way_and_holds_new_ones(database):
    events = []

    def read(db, name):
        events.append(f"{name} starts")
        time.sleep(0.2)
        events.append(f"{name} ends")

    async def body():
        before = asyncio.create_task(database.reads.run(read, "before"))
        await asyncio.sleep(0.05)
        async with database.reads.paused():
            events.append("paused")
            during = asyncio.create_task(database.reads.run(read, "during"))
            await asyncio.sleep(0.3)
            events.append("resumed")
        await asyncio.gather(before, during)

    asyncio.run(body())

    assert events == [
        "before starts",
        "before ends",
        "paused",
        "resumed",
        "during starts",
        "during ends",
    ]


def test_a_pause_waits_for_a_read_whose_request_went(database):
    events = []

    def read(db):
        time.sleep(0.2)
        events.append("read ends")

    async def body():
        request = asyncio.create_task(database.reads.run(read))
        await asyncio.sleep(0.05)
        request.cancel()
        async with database.reads.paused():
            events.append("paused")

    asyncio.run(body())

    assert events == ["read ends", "paused"]


def test_the_connections_only_read(database):
    def write(db):
        db.execute("INSERT INTO t VALUES (1)")

    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        asyncio.run(database.reads.run(write))


@pytest.mark.timing
def test_two_slow_reads_run_side_by_side(database):
    def slow(db):
        time.sleep(0.3)

    async def both():
        started = time.perf_counter()
        await asyncio.gather(database.reads.run(slow), database.reads.run(slow))
        return time.perf_counter() - started

    assert asyncio.run(both()) < 0.55


def test_a_list_never_waits_behind_reads_of_the_whole_archive(database):
    ended = []

    def slow(db):
        time.sleep(0.2)
        ended.append("archive")

    def page(db):
        ended.append("list")

    async def body():
        async with asyncio.TaskGroup() as group:
            for _ in range(3):
                group.create_task(database.reads.run_archive(slow))
            await asyncio.sleep(0.02)
            group.create_task(database.reads.run(page))

    asyncio.run(body())

    assert ended == ["list", "archive", "archive", "archive"]


@pytest.mark.parametrize(
    ("path", "module", "function"),
    [
        ("/api/status", "feedora.system.status", "_read"),
        ("/api/items?view=stream", "feedora.items.listing", "find_page"),
        ("/api/search?q=word", "feedora.items.search", "find_page"),
        ("/api/search?q=word&order=latest", "feedora.items.search", "find_page"),
        ("/api/sources", "feedora.sources.routes", "load_sources"),
        ("/api/system", "feedora.system.overview", "_source_rows"),
        ("/api/sources/stats", "feedora.sources.stats", "_read"),
        ("/api/digests/estimate", "feedora.digests.routes", "select"),
        (
            "/api/settings/text-removal?days=182",
            "feedora.items.retention",
            "text_removal",
        ),
    ],
)
def test_the_archive_sized_reads_run_on_a_read_thread(
    app, run, asgi_get, monkeypatch, path, module, function
):
    target = importlib.import_module(module)
    original = getattr(target, function)
    threads = []

    def recorded(*args, **kwargs):
        threads.append(threading.current_thread().name)
        return original(*args, **kwargs)

    monkeypatch.setattr(target, function, recorded)

    async def body(db, headers):
        # Which the estimate asks for.
        set_up_model(app, lambda request: None)
        return (await asgi_get(app, path, headers)).status

    assert run(body) == 200
    assert len(threads) == 1
    assert threads[0].startswith("read")
