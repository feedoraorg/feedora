# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import logging
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from articles import add_item, add_source, add_too_old_rule
from starlette.datastructures import State

from feedora.auth.sessions import create_session
from feedora.core.config import load_config
from feedora.core.db import db_time, start_database
from feedora.core.jobs import Pass
from feedora.core.settings import store_time_zone
from feedora.system.housekeeping import (
    HousekeepingLoop,
    housekeep,
    next_run,
    planned_run,
)

PARIS = ZoneInfo("Europe/Paris")
# A Saturday; the clocks of Paris go forward on Sunday 29 March at 02:00.
BEFORE_SPRING = datetime(2026, 3, 28, 12, tzinfo=UTC)
HOUR = 3600.0


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text)


@pytest.mark.parametrize(
    ("after", "zone", "expected"),
    [
        # Before 04:00 the run is the same day, at 04:00 and after the next.
        ("2026-11-05T02:59:59Z", "Europe/Paris", "2026-11-05T03:00:00Z"),
        ("2026-11-05T03:00:00Z", "Europe/Paris", "2026-11-06T03:00:00Z"),
        ("2026-11-05T10:00:00Z", "UTC", "2026-11-06T04:00:00Z"),
        # The local date, not the UTC one, picks the day.
        ("2026-11-05T23:30:00Z", "Asia/Tokyo", "2026-11-06T19:00:00Z"),
        ("2026-11-05T10:00:00Z", "America/New_York", "2026-11-06T09:00:00Z"),
        # Across the clock changes, 04:00 stays 04:00: 23 h, then 25 h.
        ("2026-03-28T03:00:00Z", "Europe/Paris", "2026-03-29T02:00:00Z"),
        ("2026-10-24T02:00:00Z", "Europe/Paris", "2026-10-25T03:00:00Z"),
        ("2026-03-07T09:00:00Z", "America/New_York", "2026-03-08T08:00:00Z"),
        ("2026-10-31T08:00:00Z", "America/New_York", "2026-11-01T09:00:00Z"),
    ],
)
def test_the_next_run_is_the_next_0400_in_the_app_zone(after, zone, expected):
    assert next_run(utc(after), ZoneInfo(zone)) == utc(expected)


def test_a_time_the_clock_change_skips_or_repeats_still_runs_once():
    # 02:30 doesn't exist on 29 March in Paris: the run is at 03:30 CEST.
    skipped = next_run(utc("2026-03-28T12:00:00Z"), PARIS, at=time(2, 30))
    assert skipped == utc("2026-03-29T01:30:00Z")
    # 02:30 happens twice on 25 October: the run is at the first.
    repeated = next_run(utc("2026-10-24T12:00:00Z"), PARIS, at=time(2, 30))
    assert repeated == utc("2026-10-25T00:30:00Z")
    assert next_run(repeated, PARIS, at=time(2, 30)) == utc("2026-10-26T01:30:00Z")


class World:
    """A database, the app state the loop reads, and a fake clock."""

    def __init__(self, tmp_path, zone="Europe/Paris") -> None:
        self.database = start_database(tmp_path)
        self.db = self.database.writer
        self.state = State()
        self.state.db = self.database
        self.state.config = load_config(
            {
                "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
                "FEEDORA_DATA_DIR": str(tmp_path),
                "TZ": zone,
            }
        )
        self.audio_dir = tmp_path / "audio"
        self.now = BEFORE_SPRING
        self.loop = HousekeepingLoop(self.state, now=lambda: self.now)
        self.statements: list[str] = []
        self.db.set_trace_callback(self.statements.append)

    def run(self) -> Pass:
        self.statements.clear()
        return asyncio.run(self.loop.run_pass())

    def wait(self, done: Pass) -> None:
        """Move the clock to the check the pass asked for."""
        assert done.next_check is not None
        self.now += timedelta(seconds=done.next_check)

    def run_until_ran(self) -> Pass:
        """Run passes, each at the check the last one asked for, until one runs."""
        for _ in range(30):
            done = self.run()
            if done.ran:
                assert self.ran
                return done
            assert not self.ran
            self.wait(done)
        raise AssertionError("No run in 30 passes")

    @property
    def merged_index(self) -> bool:
        return any("'optimize'" in statement for statement in self.statements)

    @property
    def ran(self) -> bool:
        return "PRAGMA optimize" in self.statements


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path)
    yield world
    world.database.close()


def test_the_first_pass_plans_the_next_0400_and_only_waits(world):
    done = world.run()
    # 14 h to go, checked again in an hour.
    assert done == Pass(next_check=HOUR, ran=False)
    assert planned_run(world.db) == utc("2026-03-29T02:00:00Z")
    assert not world.ran


def test_runs_follow_daily_at_0400_across_both_clock_changes(world):
    runs = []
    while world.now < utc("2026-11-01T00:00:00Z"):
        done = world.run_until_ran()
        runs.append(world.now.astimezone(PARIS))
        world.wait(done)
    assert {run.time() for run in runs} == {time(4)}
    assert [run.date() for run in runs] == [
        runs[0].date() + timedelta(days=n) for n in range(len(runs))
    ]
    assert runs[0].isoformat() == "2026-03-29T04:00:00+02:00"
    assert runs[-1].isoformat() == "2026-11-01T04:00:00+01:00"


def test_a_pass_woken_before_the_time_waits_for_what_is_left(world):
    world.run()
    world.now = utc("2026-03-29T01:30:00Z")
    assert world.run() == Pass(next_check=HOUR / 2, ran=False)
    assert not world.ran


def test_a_run_missed_while_stopped_happens_at_once_and_the_next_follows(world):
    world.run()
    # Started again on Tuesday at 09:00, two runs late.
    world.now = utc("2026-03-31T07:00:00Z")
    done = world.run()
    assert world.ran
    assert done == Pass(next_check=HOUR)
    assert planned_run(world.db) == utc("2026-04-01T02:00:00Z")


def test_the_search_index_is_merged_on_sundays_only(world):
    merged = []
    for _ in range(14):
        world.wait(world.run_until_ran())
        merged.append(world.merged_index)
    # The first run is on Sunday 29 March.
    assert merged == [True, *[False] * 6, True, *[False] * 6]


def test_a_late_sunday_run_still_merges_the_index(world):
    world.run()
    world.now = utc("2026-03-30T10:00:00Z")
    world.run()
    assert world.merged_index
    world.now = utc("2026-03-31T10:00:00Z")
    world.run()
    assert not world.merged_index


def test_a_failed_run_is_planned_again_until_it_succeeds(world, monkeypatch):
    world.run()
    world.now = utc("2026-03-29T02:00:00Z")

    def fail(db, at):
        raise OSError("disk I/O error")

    monkeypatch.setattr("feedora.system.housekeeping.purge_hidden", fail)
    with pytest.raises(OSError):
        world.run()
    assert planned_run(world.db) == utc("2026-03-29T02:00:00Z")
    monkeypatch.undo()
    world.run()
    assert planned_run(world.db) == utc("2026-03-30T02:00:00Z")


def plan(db, value: str) -> None:
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
        ("housekeeping_next_run", value),
    )


@pytest.mark.parametrize(
    "stored",
    [
        # Planned by a clock that was a year ahead.
        '"2027-03-29T02:00:00Z"',
        '"not a time"',
        '"2026-03-29T04:00:00"',
        "42",
    ],
)
def test_a_stored_run_beyond_the_next_0400_or_not_valid_is_planned_again(world, stored):
    plan(world.db, stored)
    assert world.run() == Pass(next_check=HOUR, ran=False)
    assert planned_run(world.db) == utc("2026-03-29T02:00:00Z")


def test_a_new_time_zone_setting_plans_the_run_again(tmp_path):
    world = World(tmp_path, zone="")
    try:
        store_time_zone(world.db, "Europe/Paris")
        world.run()
        assert planned_run(world.db) == utc("2026-03-29T02:00:00Z")
        # Earlier than the planned run, and later: both are planned again.
        store_time_zone(world.db, "Asia/Tokyo")
        world.run()
        assert planned_run(world.db) == utc("2026-03-28T19:00:00Z")
        store_time_zone(world.db, "America/New_York")
        world.run()
        assert planned_run(world.db) == utc("2026-03-29T08:00:00Z")
    finally:
        world.database.close()


def test_a_run_already_due_still_runs_after_a_time_zone_change(tmp_path):
    world = World(tmp_path, zone="")
    try:
        world.run()
        assert planned_run(world.db) == utc("2026-03-29T04:00:00Z")
        # Stopped overnight; the zone changed meanwhile.
        store_time_zone(world.db, "Europe/Paris")
        world.now = utc("2026-03-29T07:00:00Z")
        world.run()
        assert world.ran
        assert planned_run(world.db) == utc("2026-03-30T02:00:00Z")
    finally:
        world.database.close()


def test_without_tz_or_setting_the_run_is_at_0400_utc(tmp_path):
    world = World(tmp_path, zone="")
    try:
        world.run()
        assert planned_run(world.db) == utc("2026-03-29T04:00:00Z")
    finally:
        world.database.close()


def hidden_at(db, item_id, at: datetime) -> None:
    add_too_old_rule(db)
    db.execute(
        "UPDATE items SET hidden_by_rule_id = 1, hidden_at = ? WHERE id = ?",
        (db_time(at), item_id),
    )


def test_a_run_purges_hidden_articles_and_expired_sessions(world, caplog):
    db = world.db
    now = utc("2026-11-06T03:00:00Z")
    source = add_source(db)
    old = add_item(db, source, 1, seen=now - timedelta(days=40))
    hidden_at(db, old, now - timedelta(days=30, seconds=1))
    recent = add_item(db, source, 2, seen=now - timedelta(days=40))
    hidden_at(db, recent, now - timedelta(days=30))
    visible = add_item(db, source, 3, seen=now - timedelta(days=400))
    db.execute(
        "INSERT INTO users (username, password_hash, role, created_at)"
        " VALUES ('reader', 'x', 'admin', '2026-01-01T00:00:00Z')"
    )
    create_session(db, 1, now - timedelta(days=30))
    create_session(db, 1, now - timedelta(days=30, seconds=-1))
    for item in (old, recent):
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at) VALUES (1, ?, ?)",
            (item, db_time(now)),
        )
    with caplog.at_level(logging.INFO, logger="feedora.system.housekeeping"):
        asyncio.run(housekeep(db, world.audio_dir, now, merge_index=True))

    assert db.execute("SELECT id FROM items ORDER BY id").fetchall() == [
        (recent,),
        (visible,),
    ]
    appearances = db.execute("SELECT item_id FROM item_sources").fetchall()
    assert sorted(appearances) == [(recent,), (visible,)]
    assert db.execute("SELECT item_id FROM item_state").fetchall() == [(recent,)]
    assert db.execute("SELECT rowid FROM items_fts ORDER BY rowid").fetchall() == [
        (recent,),
        (visible,),
    ]
    assert db.execute("SELECT count(*) FROM sessions").fetchone() == (1,)
    [record] = [r for r in caplog.records if r.message == "Housekeeping done"]
    fields = record.__dict__["fields"]
    assert (fields["purged_articles"], fields["expired_sessions"]) == (1, 1)


def test_a_run_removes_old_texts_as_keep_article_text_says(world, caplog):
    db = world.db
    now = utc("2026-11-06T03:00:00Z")
    db.execute(
        "INSERT INTO users (username, password_hash, role, created_at)"
        " VALUES ('reader', 'x', 'admin', '2026-01-01T00:00:00Z')"
    )
    item = add_item(db, add_source(db), 1, seen=now - timedelta(days=400))
    db.execute("UPDATE items SET content_from = 'page' WHERE id = ?", (item,))
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at) VALUES (1, ?, ?)",
        (item, db_time(now)),
    )
    asyncio.run(housekeep(db, world.audio_dir, now, merge_index=False))
    assert db.execute("SELECT text_removed_at FROM items").fetchone() == (None,)

    db.execute(
        "INSERT INTO settings (key, value_json) VALUES ('keep_text_days', '365')"
    )
    with caplog.at_level(logging.INFO, logger="feedora.system.housekeeping"):
        asyncio.run(housekeep(db, world.audio_dir, now, merge_index=False))

    assert db.execute("SELECT text_removed_at FROM items").fetchone() == (db_time(now),)
    [record] = [r for r in caplog.records if r.message == "Housekeeping done"]
    assert record.__dict__["fields"]["removed_texts"] == 1


def test_a_run_hands_every_free_page_back(world):
    db = world.db
    source = add_source(db)
    now = utc("2026-11-06T03:00:00Z")
    for n in range(300):
        item = add_item(db, source, n, seen=now - timedelta(days=40))
        db.execute(
            "INSERT INTO item_texts (item_id, feed_content_z)"
            " VALUES (?, randomblob(4000))",
            (item,),
        )
        hidden_at(db, item, now - timedelta(days=31))
    [pages] = db.execute("PRAGMA page_count").fetchone()
    asyncio.run(housekeep(db, world.audio_dir, now, merge_index=False))
    assert db.execute("PRAGMA freelist_count").fetchone() == (0,)
    [left] = db.execute("PRAGMA page_count").fetchone()
    assert left < pages / 2


def test_other_work_runs_while_free_pages_are_handed_back(world, monkeypatch):
    monkeypatch.setattr("feedora.system.housekeeping._VACUUM_PAGES", 10)
    db = world.db
    db.execute("CREATE TABLE big (x)")
    db.executemany("INSERT INTO big VALUES (zeroblob(4000))", [()] * 100)
    db.execute("DROP TABLE big")
    now = utc("2026-11-06T03:00:00Z")
    free = []

    async def body():
        run = asyncio.create_task(housekeep(db, world.audio_dir, now, False))
        while not run.done():
            free.append(db.execute("PRAGMA freelist_count").fetchone()[0])
            await asyncio.sleep(0)

    asyncio.run(body())
    assert len(set(free)) >= 10
    assert db.execute("PRAGMA freelist_count").fetchone() == (0,)
