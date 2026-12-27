# SPDX-License-Identifier: AGPL-3.0-only

"""The topic-suggest loop (architecture §8, §11.8): Suggest new topics
automatically.

It runs once a scored fetch cycle ends, and when the setting is switched on.
For each user with it on, while a text model is set up, it makes one call when
the last topic suggestions call, manual or automatic, is at least 7 days old
and at least 30 stories first seen since then have no topic. A quiet week
makes no call. Its suggestions only raise the sidebar count.

A permanent provider error pauses it until the text model or its provider
changes, or the setting is switched off and on, as for automatic summaries. A
temporary error fails the pass: it tries again after an hour, then twice as
long each time, up to a day, also when a fetch cycle wakes it sooner. A call
the provider answered, usable or not, starts the 7 days. The calls go behind
the reader's own and are never a ranking signal.
"""

import logging
import sqlite3
from datetime import UTC, datetime, timedelta

from starlette.datastructures import State

from feedora.ai.auto_summaries import PERMANENT, Paused, text_setting
from feedora.ai.limits import Priority
from feedora.ai.tasks.topics import TOPIC_SUGGESTIONS
from feedora.core.jobs import Pass
from feedora.core.problems import Problem
from feedora.core.settings import read_settings
from feedora.topics.suggestion_routes import suggest
from feedora.topics.suggestions import RECENT, uncovered

log = logging.getLogger(__name__)

EVERY = timedelta(days=7)
"""The least time between two calls."""
NEW_STORIES = 30
"""The uncovered stories first seen since the last call that make one."""
RETRY_AFTER_ERROR = 3_600.0
MAX_RETRY_AFTER_ERROR = 86_400.0

# What a call refuses before it goes out: nothing to do for that user.
_NOTHING_TO_DO = frozenset(
    {"topic_suggestions_busy", "topic_suggestions_none_uncovered"}
)


class TopicSuggestLoop:
    """The pass of the `topic-suggest` job, on the app's writer connection. Its
    `paused` is for the System page."""

    def __init__(self, state: State) -> None:
        self._state = state
        self.paused: Paused | None = None
        # The job's wait after a failed pass, kept here too: a fetch cycle's
        # wake doesn't cut it short. A new text model or provider does.
        self._failures = 0
        self._retry_at: datetime | None = None
        self._failed_setting: tuple | None = None

    async def run_pass(self) -> Pass:
        db: sqlite3.Connection = self._state.db.writer
        users = [
            user_id
            for [user_id] in db.execute("SELECT id FROM users ORDER BY id").fetchall()
            if read_settings(db, user_id).topic_suggestions_auto
        ]
        if not users:
            return Pass()
        setting = text_setting(db)
        if setting is None:
            # No text model: the next fetch cycle after it is set up wakes it.
            return Pass()
        if self.paused is not None:
            if self.paused.setting == setting:
                return Pass()
            self.paused = None
        now = _now()
        if self._retry_at is not None:
            # A fetch cycle may wake it sooner than the job's own wait.
            if self._failed_setting == setting and now < self._retry_at:
                wait = (self._retry_at - now).total_seconds()
                return Pass(next_check=wait, ran=False)
            self._retry_at = None
        try:
            await self._suggest(db, users, setting, now)
        except Exception:
            self._failures += 1
            delay = RETRY_AFTER_ERROR * 2 ** min(self._failures - 1, 32)
            self._retry_at = now + timedelta(seconds=min(delay, MAX_RETRY_AFTER_ERROR))
            self._failed_setting = setting
            raise
        self._failures = 0
        return Pass()

    async def _suggest(
        self, db: sqlite3.Connection, users: list[int], setting: tuple, now: datetime
    ) -> None:
        """At most one call for each user due one; a permanent error pauses
        the loop, another one raises."""
        last = last_call(db)
        if last is not None and now - last < EVERY:
            return
        since = now - RECENT if last is None else max(last, now - RECENT)
        for user_id in users:
            if len(uncovered(db, user_id, since, now - RECENT)) < NEW_STORIES:
                continue
            try:
                await suggest(
                    self._state,
                    user_id,
                    automatic=True,
                    priority=Priority.BACKGROUND,
                )
            except Problem as error:
                if error.code in _NOTHING_TO_DO:
                    continue
                if error.code in PERMANENT:
                    self.paused = Paused(error.code, error.detail, setting)
                    log.warning(
                        "Automatic topic suggestions paused",
                        extra={"fields": {"code": error.code}},
                    )
                    return
                raise

    def resume(self) -> None:
        """Switched off and on: a pause ends, as the user may have fixed the
        cause."""
        self.paused = None
        self._failures = 0
        self._retry_at = None


def _now() -> datetime:
    return datetime.now(UTC)


def last_call(db: sqlite3.Connection) -> datetime | None:
    """When the last topic suggestions call went, manual or automatic."""
    row = db.execute(
        "SELECT max(created_at) FROM llm_usage WHERE task = ?",
        (TOPIC_SUGGESTIONS.name,),
    ).fetchone()
    return None if row[0] is None else datetime.fromisoformat(row[0])
