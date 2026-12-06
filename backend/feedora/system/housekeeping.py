"""Housekeeping: once a day, at 04:00 in the app time zone, delete what Feedora
no longer needs and tidy the database.

Each run purges the articles hidden more than 30 days ago, removes the text of
old read articles when Keep article text says so (items/retention.py), the
audio digests' old MP3s as Keep audio files says (audio/retention.py) and
deletes the expired sessions, then runs `PRAGMA optimize` (fresher statistics
for the query planner) and `PRAGMA incremental_vacuum` (free pages handed back
to the file system).
Sunday's run also merges the search index's segments, which every write adds to.

The next run is stored in the instance settings as UTC, so a run missed while
Feedora was stopped happens at the next start. Between runs the loop's passes
only wait, which don't count as runs on the System page.
"""

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

from starlette.datastructures import State

from feedora.audio.files import audio_dir
from feedora.audio.retention import remove_old_audio
from feedora.auth.sessions import delete_expired_sessions
from feedora.core.db import db_time
from feedora.core.jobs import Pass
from feedora.core.settings import app_time_zone, audio_keep_days, keep_text_days
from feedora.filters.hidden import purge_hidden
from feedora.items.retention import remove_old_texts
from feedora.sources.discovery_routes import purge_proposals

# The local time of the daily run, when nobody reads.
RUN_AT = time(4)
# The run on this weekday (Sunday) also merges the search index.
MERGE_INDEX_WEEKDAY = 6
# A failed run is tried again after an hour: the cause rarely goes in a minute.
RETRY_AFTER_ERROR_SECONDS = 3600.0
# A pass checks the wall clock at least this often, so a clock that is set or a
# machine that slept delays a run by an hour at most.
MAX_WAIT_SECONDS = 3600.0
# The instance setting that holds the next run.
NEXT_RUN_KEY = "housekeeping_next_run"

# Just before a planned run, to check that it is one.
_TICK = timedelta(microseconds=1)

log = logging.getLogger(__name__)


def next_run(after: datetime, tz: ZoneInfo, at: time = RUN_AT) -> datetime:
    """The first time `at` in `tz` strictly after `after`, in UTC.

    On a day whose clock change skips `at`, the run comes as long after the
    change as `at` lies after its start; on a day that repeats `at`, at its first
    occurrence (zoneinfo's reading of such times).
    """
    day = after.astimezone(tz).date()
    while True:
        # Compared in UTC: aware times in one zone compare by their wall clock.
        candidate = datetime.combine(day, at, tz).astimezone(UTC)
        if candidate > after:
            return candidate
        day += timedelta(days=1)


def planned_run(db: sqlite3.Connection) -> datetime | None:
    """The next run as stored, None before the loop's first pass or if the stored
    value isn't a time in UTC."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?",
        (NEXT_RUN_KEY,),
    ).fetchone()
    if row is None:
        return None
    try:
        at = datetime.fromisoformat(json.loads(row[0]))
    except (TypeError, ValueError):
        return None
    return at if at.utcoffset() == timedelta(0) else None


def _plan_run(db: sqlite3.Connection, at: datetime) -> None:
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)"
        " ON CONFLICT (ifnull(user_id, 0), key)"
        " DO UPDATE SET value_json = excluded.value_json",
        (NEXT_RUN_KEY, json.dumps(db_time(at))),
    )


def housekeep(
    db: sqlite3.Connection, audio_dir: Path, now: datetime, merge_index: bool
) -> None:
    """One run, on the writer connection; `audio_dir` holds the audio digests."""
    start = perf_counter()
    articles = purge_hidden(db, now)
    texts = remove_old_texts(db, now, keep_text_days(db))
    audio = remove_old_audio(db, audio_dir, now, audio_keep_days(db))
    sessions = delete_expired_sessions(db, now)
    proposals = purge_proposals(db, now)
    if merge_index:
        db.execute("INSERT INTO items_fts (items_fts) VALUES ('optimize')")
    db.execute("PRAGMA optimize")
    # Each step frees one page, so the statement runs to its end.
    db.execute("PRAGMA incremental_vacuum").fetchall()
    fields = {
        "purged_articles": articles,
        "removed_texts": texts,
        "removed_audio": audio,
        "expired_sessions": sessions,
        "old_proposals": proposals,
        "merged_index": merge_index,
        "ms": round((perf_counter() - start) * 1000),
    }
    log.info("Housekeeping done", extra={"fields": fields})


class HousekeepingLoop:
    """The pass of the `housekeeping` job, on the app's writer connection and in
    its time zone. `now` is the clock."""

    def __init__(
        self, state: State, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._state = state
        self._now = now

    async def run_pass(self) -> Pass:
        db = self._state.db.writer
        tz = app_time_zone(db, self._state.config)
        now = self._now()
        due = planned_run(db)
        upcoming = next_run(now, tz)
        # Also when planned beyond the next 04:00, such as by a clock that was
        # wrong, or, while still ahead, when it isn't a 04:00 of this time zone:
        # the zone changed. A run already due still happens.
        if (
            due is None
            or due > upcoming
            or (now < due and due != next_run(due - _TICK, tz))
        ):
            due = upcoming
            _plan_run(db, due)
        if now < due:
            return Pass(next_check=_wait(due - now), ran=False)
        # The weekday of the run as planned, so a late run is still Sunday's.
        housekeep(
            db,
            audio_dir(self._state.config.data_dir),
            now,
            merge_index=due.astimezone(tz).weekday() == MERGE_INDEX_WEEKDAY,
        )
        upcoming = next_run(now, tz)
        _plan_run(db, upcoming)
        return Pass(next_check=_wait(upcoming - now))


def _wait(left: timedelta) -> float:
    return min(left.total_seconds(), MAX_WAIT_SECONDS)
