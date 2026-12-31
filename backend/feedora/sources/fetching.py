# SPDX-License-Identifier: AGPL-3.0-only

"""The fetch loop: each active source is fetched when due, and its new entries
stored as articles.

A source is due at its `next_fetch_at`. After a fetch that got an answer, the
next one comes one interval later, ±10%, and never before the server's
`Cache-Control: max-age` or `Retry-After` allows (`not_before`). Requests are
conditional, so an unchanged feed costs a 304. A failure backs off: the interval
doubles with each failure in a row, up to one try every 12 hours. Server hints
are bounded by the same 12 hours, so no answer can stop a source. A permanent
redirect (301, 308) rewrites the source's URL; a 410 marks it gone, which ends
its polling, unless a temporary redirect led to it. Add stores what its own
answer gave as a first fetch would (`added`).

A 429 that names a wait holds for every source of that host: one asks, and the
others wait too (`_host_busy`). At most MAX_PER_HOST of one host are asked at
once, so the ones behind them see it.

A source whose site refuses Feedora's identity and answers a browser's is
marked `as_browser`, at Add or at the fetch that finds it out: its feed is then
asked as a browser, and so are its articles' pages on the same site.

A source read through the signed-in browser (architecture §7.6) is fetched by
its own loop, one at a time, so that it holds up no other source: at most
hourly, and never while its site is paused after a bot check. So is one whose
site's page comes empty (`needs_browser`, X in §7.2), which that loop asks for
plainly first, and gives back once it holds its data again.

Refresh all and Fetch now make sources due at once, except those fetched in the
last 2 minutes and those whose site answered 429 or 503 with a `Retry-After`,
until that time; one read through the browser comes an hour after its last
fetch at the earliest, and after its site's pause. At startup, the overdue
sources are spread over the first 5 minutes rather than all fetched together.

A clock that was ahead, then corrected, leaves fetches in the future: their
times move back with them (`_after_clock_change`), within an hour, or at the
next wake.
"""

import asyncio
import logging
import random
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from starlette.datastructures import State

from feedora.browser.pages import Check, shown_page
from feedora.browser.webdriver import Availability, BrowserError
from feedora.core.db import db_time, transaction
from feedora.core.http import (
    MAX_PER_HOST,
    FetchError,
    check_public_url,
    mask_url,
    retry_after,
)
from feedora.core.jobs import Pass, seconds_until
from feedora.filters.rules import source_filters
from feedora.items.storage import Outcome, oldest_first, store_entries
from feedora.sources import web
from feedora.sources.kinds import (
    Feed,
    FetchedKind,
    NeedsBrowser,
    Polled,
    SourceError,
    SourceKind,
    SourceUnreachable,
    key_of,
)
from feedora.sources.mail import full_address
from feedora.sources.registry import BY_NAME, turned_off_sources

JITTER = 0.1
MAX_DELAY = timedelta(hours=12)
STARTUP_SPREAD = timedelta(minutes=5)
RECENT = timedelta(minutes=2)
# A source read through the signed-in browser (architecture §7.6) is fetched at
# most hourly, with up to 10 minutes of chance added; a bot check leaves its
# site alone an hour, doubling up to a day.
BROWSER_FLOOR = timedelta(hours=1)
BROWSER_JITTER = timedelta(minutes=10)
BOT_CHECK_PAUSE = timedelta(hours=1)
MAX_BOT_CHECK_PAUSE = timedelta(hours=24)
# A pass checks the wall clock at least this often.
MAX_WAIT = timedelta(hours=1)
# The loop of the sources read through the signed-in browser.
BROWSER_FETCH_JOB = "browser-fetch"
# Sources fetched in one pass; the Fetcher's own limits set how many at once.
# A longer backlog goes on in the next pass, at once.
PER_PASS = 50

log = logging.getLogger(__name__)

# Whether the source `s`, with its rules `r`, is read through the browser.
_VIA_BROWSER = "(s.needs_browser OR coalesce(r.via_browser, 0))"
# The sources of a site this version turned off are never due (§7.7): they
# keep their time, so a version that turns it on again reads them at once.
_TURNED_ON = " AND id NOT IN (SELECT value FROM json_each(?))"
# The active sources of one of the two loops, bound with whether it is the
# browser's and `turned_off_sources()`.
_OF_LOOP = (
    " FROM sources s LEFT JOIN source_rules r ON r.source_id = s.id"
    f" WHERE status = 'active' AND {_VIA_BROWSER} = ?{_TURNED_ON}"
)


# What a fetch reads of a source: the fields of `_Due` but the last.
_COLUMNS = "id, kind, url, etag, last_modified, error_count, as_browser, password_enc"


@dataclass(frozen=True)
class _Due:
    id: int
    kind: FetchedKind
    url: str
    etag: str | None
    last_modified: str | None
    error_count: int
    as_browser: bool
    password_enc: bytes | None
    via_browser: bool


class FetchLoop:
    """The pass of the `fetch` job, on the app's writer connection and shared
    fetcher. `interval` gives the global fetch interval as currently set,
    `on_new` is called when a source's fetch stored new articles, `now` and
    `rng` are the clock and the jitter. Its `run_browser_pass` is the pass of
    the `browser-fetch` job, which the fetch job's passes wake."""

    def __init__(
        self,
        state: State,
        interval: Callable[[], timedelta],
        on_new: Callable[[], None] = lambda: None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        rng: random.Random | None = None,
        check: Check = check_public_url,
        wake_browser: Callable[[], None] = lambda: None,
    ) -> None:
        self._state = state
        # Wakes the `browser-fetch` job, whose sources the fetch job leaves.
        self._wake_browser = wake_browser
        # The SSRF guard for the addresses the browser opens.
        self._check = check
        self._interval = interval
        self._on_new = on_new
        self._now = now
        self._rng = rng or random.Random()
        # The interval the last pass saw, to notice a change.
        self._seen: timedelta | None = None

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    def spread_overdue(self) -> None:
        """Make the sources overdue at startup due over the next 5 minutes."""
        now = self._now()
        with transaction(self._db):
            overdue = self._db.execute(
                "SELECT id FROM sources WHERE status = 'active' AND next_fetch_at <= ?"
                + _TURNED_ON,
                (db_time(now), turned_off_sources(self._db)),
            ).fetchall()
            for [source_id] in overdue:
                at = now + self._rng.random() * STARTUP_SPREAD
                self._db.execute(
                    "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
                    (db_time(at), source_id),
                )

    async def run_pass(self) -> Pass:
        self._after_clock_change()
        interval = self._interval()
        if self._seen is not None and interval != self._seen:
            self._reschedule(self._seen, interval)
        self._seen = interval
        # A wake of this job may be for a source read through the browser, and
        # a changed interval may have moved one.
        if self._db.execute(
            "SELECT 1 FROM source_rules WHERE via_browser"
            " UNION ALL SELECT 1 FROM sources WHERE needs_browser LIMIT 1"
        ).fetchone():
            self._wake_browser()
        due = self._due(via_browser=False, limit=PER_PASS + 1)
        hosts: dict[str, asyncio.Semaphore] = {}
        async with asyncio.TaskGroup() as group:
            for source in due[:PER_PASS]:
                turn = hosts.setdefault(
                    _host(source.url), asyncio.Semaphore(MAX_PER_HOST)
                )
                group.create_task(self._fetch_in_turn(source, turn))
        if len(due) > PER_PASS:
            return Pass(backlog=self._backlog(via_browser=False), next_check=0)
        return Pass(next_check=self._until_next(via_browser=False))

    def _after_clock_change(self) -> None:
        """A source last fetched in the future was fetched while the clock was
        ahead: it counts as fetched now, and keeps the waits it had, for its
        interval, its errors or its server. Left alone, it would wait until the
        clock got there again, Refresh all included."""
        now = self._now()
        rows = self._db.execute(
            "SELECT s.id, s.last_fetch_at, s.next_fetch_at, s.not_before,"
            " r.paused_until"
            " FROM sources s LEFT JOIN source_rules r ON r.source_id = s.id"
            " WHERE s.status = 'active' AND s.last_fetch_at > ?",
            (db_time(now),),
        ).fetchall()
        if not rows:
            return
        with transaction(self._db):
            for source_id, last_at, *times in rows:
                ahead = datetime.fromisoformat(last_at) - now
                next_at, not_before, paused = (
                    at and db_time(datetime.fromisoformat(at) - ahead) for at in times
                )
                self._db.execute(
                    "UPDATE sources SET last_fetch_at = ?, next_fetch_at = ?,"
                    " not_before = ? WHERE id = ?",
                    (db_time(now), next_at, not_before, source_id),
                )
                self._db.execute(
                    "UPDATE source_rules SET paused_until = ? WHERE source_id = ?",
                    (paused, source_id),
                )
        log.info(
            "Fetch times moved back after a clock change",
            extra={"fields": {"sources": len(rows)}},
        )

    async def run_browser_pass(self) -> Pass:
        """The due sources read through the signed-in browser, one at a time:
        it opens one page at a time, and a sign-in may hold it. Each is chosen
        when its turn comes, so a site paused by a bot check during the pass
        isn't opened again."""
        for _ in range(PER_PASS):
            due = self._due(via_browser=True, limit=1)
            if not due:
                return Pass(next_check=self._until_next(via_browser=True))
            await self._fetch(due[0])
        return Pass(backlog=self._backlog(via_browser=True), next_check=0)

    def _due(self, via_browser: bool, limit: int) -> list[_Due]:
        rows = self._db.execute(
            f"SELECT {_COLUMNS}, {_VIA_BROWSER}{_OF_LOOP}"
            " AND next_fetch_at <= ? ORDER BY next_fetch_at, id LIMIT ?",
            (via_browser, turned_off_sources(self._db), db_time(self._now()), limit),
        ).fetchall()
        return [_Due(*row) for row in rows]

    def _backlog(self, via_browser: bool) -> int:
        [backlog] = self._db.execute(
            f"SELECT count(*){_OF_LOOP} AND next_fetch_at <= ?",
            (via_browser, turned_off_sources(self._db), db_time(self._now())),
        ).fetchone()
        return backlog

    def _reschedule(self, before: timedelta, after: timedelta) -> None:
        """Apply a changed interval at once to the sources whose next fetch came
        from the interval alone: no error in a row, and due no later than the old
        interval plus jitter after their last fetch. A server's hint or error
        backoff keeps its time."""
        now = self._now()
        rows = self._db.execute(
            f"SELECT id, last_fetch_at, next_fetch_at, {_VIA_BROWSER},"
            " r.paused_until, s.not_before"
            " FROM sources s LEFT JOIN source_rules r ON r.source_id = s.id"
            " WHERE status = 'active' AND error_count = 0"
            " AND last_fetch_at IS NOT NULL AND next_fetch_at IS NOT NULL"
        ).fetchall()
        with transaction(self._db):
            for source_id, last_at, next_at, via_browser, *floors in rows:
                old, new = before, after
                if via_browser:
                    # The floor holds whatever the interval.
                    old, new = max(old, BROWSER_FLOOR), max(new, BROWSER_FLOOR)
                    if old == new:
                        continue
                last = datetime.fromisoformat(last_at)
                slack = BROWSER_JITTER if via_browser else timedelta()
                if datetime.fromisoformat(next_at) - last > old * (1 + JITTER) + slack:
                    continue
                delay = self._jittered(new)
                if via_browser:
                    delay = max(delay, self._browser_floor())
                at = max(last + delay, now)
                for floor in floors:
                    # A changed interval never ends a site's pause, nor the
                    # time its server set.
                    if floor is not None:
                        at = max(at, datetime.fromisoformat(floor))
                self._db.execute(
                    "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
                    (db_time(at), source_id),
                )

    def _until_next(self, via_browser: bool) -> float | None:
        [next_at] = self._db.execute(
            f"SELECT min(next_fetch_at){_OF_LOOP}",
            (via_browser, turned_off_sources(self._db)),
        ).fetchone()
        if next_at is None:
            return None
        wait = seconds_until(datetime.fromisoformat(next_at), self._now())
        return min(wait, MAX_WAIT.total_seconds())

    def added(self, source_id: int, feed: Feed) -> None:
        """Stores what the answer checked by Add gave for a new source, as its
        first fetch would. A feed that keeps no answer, or a failure to store
        it, leaves the source due at once."""
        if feed.answer is None:
            return
        [row] = self._db.execute(
            f"SELECT {_COLUMNS}, 0 FROM sources WHERE id = ?", (source_id,)
        ).fetchall()
        polled = Polled(feed.answer, feed, moved_to=feed.answer.moved_to)
        try:
            self._answered(_Due(*row), polled)
        except Exception as error:
            log.error(
                "First articles not stored",
                exc_info=error,
                extra={"fields": {"source": source_id}},
            )

    async def _fetch_in_turn(self, source: _Due, turn: asyncio.Semaphore) -> None:
        """Fetches the source at its host's turn, unless meanwhile an answer to
        another source of that host has put it off, or it was paused or
        deleted."""
        async with turn:
            if self._db.execute(
                "SELECT 1 FROM sources WHERE id = ? AND status = 'active'"
                " AND next_fetch_at <= ?",
                (source.id, db_time(self._now())),
            ).fetchone():
                await self._fetch(source)

    async def _fetch(self, source: _Due) -> None:
        """One source's fetch, whose failure is the source's own: it is recorded
        on the source and never ends the pass."""
        headers = {}
        if source.etag:
            headers["If-None-Match"] = source.etag
        if source.last_modified:
            headers["If-Modified-Since"] = source.last_modified
        rules = self._rules(source)
        try:
            polled = await self._poll(source, headers)
            if self._unchanged(source, rules):
                self._answered(source, polled)
        except Exception as error:
            if not isinstance(error, (FetchError, SourceError)):
                # A bug, such as a parser crash on one feed: the other sources
                # go on. Its message may hold anything, so only the log has it.
                log.error(
                    "Source fetch failed",
                    exc_info=error,
                    extra={"fields": {"source": source.id}},
                )
            if self._unchanged(source, rules):
                self._not_read(source, error)

    def _not_read(self, source: _Due, error: Exception) -> None:
        match error:
            case NeedsBrowser():
                self._needs_browser(source, str(error))
            case web.SignedOut():
                self._signed_out(source)
            case web.BotCheck():
                self._bot_check(source, str(error))
            case FetchError() | SourceError():
                self._failed(source, None, _masked(str(error)))
            case _:
                self._failed(source, None, "Unexpected error while reading the feed")

    async def _poll(self, source: _Due, headers: dict[str, str]) -> Polled:
        fetcher, as_browser = self._state.fetcher, bool(source.as_browser)
        if source.kind != web.NAME:
            kind, url = BY_NAME[source.kind], source.url
            if source.password_enc is not None:
                url = full_address(url, source.password_enc, self._state.secrets)
            try:
                return await kind.fetch(fetcher, url, headers, as_browser)
            except NeedsBrowser as error:
                browser, browse = self._state.browser, error.browse
                if not source.via_browser or browser.availability is not (
                    Availability.READY
                ):
                    raise
            try:
                feed = await browse(browser, self._db, None)
            except BrowserError as error:
                raise SourceUnreachable(str(error)) from error
            return Polled(shown_page(source.url, b""), feed, needs_browser=True)
        if source.via_browser:
            browser = self._state.browser
            if browser.availability is not Availability.READY:
                raise SourceUnreachable("The signed-in browser isn't reachable")
            try:
                return await web.poll_browser(
                    browser,
                    self._db,
                    source.url,
                    web.stored_rules(self._db, source.id),
                    self._check,
                    self._signed_in_seen(source),
                )
            except BrowserError as error:
                raise SourceUnreachable(str(error)) from error
        return await web.poll(
            fetcher,
            source.url,
            web.stored_rules(self._db, source.id),
            web.known_of(self._db, source.id),
            headers,
        )

    def _signed_in_seen(self, source: _Due) -> bool:
        row = self._db.execute(
            "SELECT signed_in_seen FROM source_rules WHERE source_id = ?",
            (source.id,),
        ).fetchone()
        return bool(row and row[0])

    def _rules(self, source: _Due) -> tuple[str, int] | None:
        """The rules a `web` source is read with, as stored, and whether
        through the browser."""
        row = self._db.execute(
            "SELECT rules_json, via_browser FROM source_rules WHERE source_id = ?",
            (source.id,),
        ).fetchone()
        return row and (row[0], row[1])

    def _unchanged(self, source: _Due, rules: tuple[str, int] | None) -> bool:
        """Whether the source still reads the URL fetched, with the rules it
        had: while it was fetched, it may have been deleted, its id given to
        a new source, its URL or password changed or its page analyzed again. The answer
        then belongs to no source."""
        return bool(
            self._db.execute(
                "SELECT 1 FROM sources WHERE id = ? AND url = ? AND password_enc IS ?",
                (source.id, source.url, source.password_enc),
            ).fetchone()
        ) and rules == self._rules(source)

    def _needs_browser(self, source: _Due, error: str) -> None:
        """The site's page came empty. With the browser ready, the source is
        its loop's from now on, due at once, and nothing failed."""
        ready = self._state.browser.availability is Availability.READY
        if source.via_browser or not ready:
            self._failed(source, None, error)
            return
        self._db.execute(
            "UPDATE sources SET needs_browser = 1 WHERE id = ?", (source.id,)
        )
        log.info(
            "Source read through the browser from now on",
            extra={"fields": {"source": source.id}},
        )
        self._wake_browser()

    def _answered(self, source: _Due, polled: Polled) -> None:
        fetched = polled.fetched
        status = fetched.status
        answered = fetched.ok or status == 304
        # Only once the new URL answers: a move to an error page is a mistake
        # that the publisher may undo.
        if polled.moved_to and answered:
            kind = BY_NAME[source.kind]
            other = same_source(self._db, kind, polled.moved_to, source.id)
            if other is not None:
                # A feed stays one source; the user can delete one of the two.
                log.warning(
                    "Source moved onto another source",
                    extra={"fields": {"source": source.id, "other": other}},
                )
            else:
                self._db.execute(
                    "UPDATE sources SET url = ?, source_key = ? WHERE id = ?",
                    (polled.moved_to, key_of(kind, polled.moved_to), source.id),
                )
                log.info(
                    "Source moved",
                    extra={
                        "fields": {
                            "source": source.id,
                            "url": mask_url(polled.moved_to),
                        }
                    },
                )
        if status == 410 and not fetched.temporary:
            self._failed(source, polled, f"Gone: the feed answered {status}")
            return
        if not answered or (status != 304 and polled.feed is None):
            self._failed(source, polled, f"The feed answered {status}")
            return
        if fetched.as_browser and not source.as_browser:
            self._db.execute(
                "UPDATE sources SET as_browser = 1 WHERE id = ?", (source.id,)
            )
            log.info(
                "Source read as a browser from now on",
                extra={"fields": {"source": source.id}},
            )
        now = self._now()
        outcomes = Counter[Outcome]()
        if polled.feed is not None:
            filters = source_filters(self._db, source.id)
            outcomes = store_entries(
                self._db,
                source.id,
                oldest_first(polled.feed.entries),
                now,
                filters.hiding_rule,
                listed_now=polled.feed.by_arrival,
            )
            if source.kind == web.NAME:
                web.record(self._db, source.id, len(polled.feed.entries), now)
            if source.via_browser:
                # The page answered without asking to sign in: signed in again,
                # and seen signed in when it showed no link to sign in.
                self._db.execute(
                    "UPDATE source_rules SET signed_out_since = NULL,"
                    " signed_in_seen = signed_in_seen OR ? WHERE source_id = ?",
                    (polled.signed_in, source.id),
                )
        headers = fetched.headers
        etag = _validator(headers.get("ETag"))
        last_modified = _validator(headers.get("Last-Modified"))
        if status == 304:
            etag = etag or source.etag
            last_modified = last_modified or source.last_modified
        self._db.execute(
            "UPDATE sources SET etag = ?, last_modified = ?, last_fetch_at = ?,"
            " next_fetch_at = ?, not_before = ?, error_count = 0, error_since = NULL,"
            " last_error = NULL, needs_browser = ? WHERE id = ?",
            (
                etag,
                last_modified,
                db_time(now),
                self._next_fetch(source, self._interval(), polled, now),
                _not_before(polled, now),
                polled.needs_browser,
                source.id,
            ),
        )
        if new := outcomes[Outcome.NEW]:
            log.info(
                "Source fetched", extra={"fields": {"source": source.id, "new": new}}
            )
        if new or outcomes[Outcome.FILLED]:
            self._on_new()

    def _failed(self, source: _Due, polled: Polled | None, error: str) -> None:
        now = self._now()
        errors = source.error_count + 1
        interval = self._interval()
        if source.via_browser:
            interval = max(interval, BROWSER_FLOOR)
        backoff = interval * 2 ** min(errors - 1, 16)
        # A 410 behind a temporary redirect is not the feed's own.
        gone = (
            polled is not None
            and polled.fetched.status == 410
            and not polled.fetched.temporary
        )
        refused = polled is not None and polled.fetched.status in (429, 503)
        self._db.execute(
            "UPDATE sources SET status = CASE WHEN ? THEN 'gone' ELSE status END,"
            " last_fetch_at = ?, next_fetch_at = CASE WHEN ? THEN NULL ELSE ? END,"
            " not_before = ?,"
            " error_count = ?, error_since = coalesce(error_since, ?),"
            " last_error = ? WHERE id = ?",
            (
                gone,
                db_time(now),
                gone,
                self._next_fetch(source, backoff, polled, now),
                _not_before(polled, now) if refused else None,
                errors,
                db_time(now),
                error,
                source.id,
            ),
        )
        log.info(
            "Source fetch failed",
            extra={"fields": {"source": source.id, "error": error, "errors": errors}},
        )
        if polled is not None and polled.fetched.status == 429:
            self._host_busy(source, _not_before(polled, now))

    def _host_busy(self, source: _Due, until: str | None) -> None:
        """Puts off the other sources of the host to the time its 429 named, if
        any: its limit is on Feedora, not on one address. Refresh all may ask
        one of them sooner, whose answer then puts the others off again."""
        host = _host(source.url)
        if until is None or not host:
            return
        rows = self._db.execute(
            "SELECT id, url FROM sources WHERE status = 'active' AND id != ?"
            " AND next_fetch_at < ?",
            (source.id, until),
        ).fetchall()
        with transaction(self._db):
            for other, url in rows:
                if _host(url) == host:
                    self._db.execute(
                        "UPDATE sources SET next_fetch_at = ? WHERE id = ?",
                        (until, other),
                    )

    def _signed_out(self, source: _Due) -> None:
        """A page read through the browser asked to sign in again: the source
        says so from the first time, stores nothing, and isn't an empty fetch
        nor a failure: an earlier failure ends, so the notice to sign in
        shows. It is fetched again at its usual interval, and at once after a
        sign-in to its site (browser/sign_in.py)."""
        now = self._now()
        with transaction(self._db):
            self._db.execute(
                "UPDATE source_rules SET signed_out_since ="
                " coalesce(signed_out_since, ?) WHERE source_id = ?",
                (db_time(now), source.id),
            )
            self._db.execute(
                "UPDATE sources SET last_fetch_at = ?, next_fetch_at = ?,"
                " error_count = 0, error_since = NULL, last_error = NULL"
                " WHERE id = ?",
                (
                    db_time(now),
                    self._next_fetch(source, self._interval(), None, now),
                    source.id,
                ),
            )
        log.info("Source signed out", extra={"fields": {"source": source.id}})

    def _bot_check(self, source: _Due, error: str) -> None:
        """Counts the failure, then leaves every source of the site read
        through the browser alone for the pause: an hour, doubling with each
        failure of this source in a row, a day at most. Refresh all and Fetch
        now keep it."""
        self._failed(source, None, error)
        errors = source.error_count + 1
        pause = min(BOT_CHECK_PAUSE * 2 ** min(errors - 1, 16), MAX_BOT_CHECK_PAUSE)
        until = db_time(self._now() + pause)
        host = urlsplit(source.url).hostname
        rows = self._db.execute(
            "SELECT s.id, s.url FROM sources s JOIN source_rules r"
            " ON r.source_id = s.id WHERE r.via_browser AND s.status = 'active'"
        ).fetchall()
        for source_id, url in rows:
            if urlsplit(url).hostname == host:
                self._db.execute(
                    "UPDATE sources SET next_fetch_at ="
                    " max(coalesce(next_fetch_at, :until), :until) WHERE id = :id",
                    {"until": until, "id": source_id},
                )
                self._db.execute(
                    "UPDATE source_rules SET paused_until ="
                    " max(coalesce(paused_until, :until), :until)"
                    " WHERE source_id = :id",
                    {"until": until, "id": source_id},
                )
        log.info(
            "Site paused after a bot check",
            extra={"fields": {"source": source.id, "until": until}},
        )

    def _next_fetch(
        self, source: _Due, delay: timedelta, polled: Polled | None, now: datetime
    ) -> str:
        """When a source fetched `now` is next: after `delay`, with some chance,
        or the longer time its server or the browser's floor asks."""
        delay = max(self._jittered(delay), _server_delay(polled, now))
        if source.via_browser:
            delay = max(delay, self._browser_floor())
        return db_time(now + min(delay, MAX_DELAY))

    def _browser_floor(self) -> timedelta:
        return BROWSER_FLOOR + BROWSER_JITTER * self._rng.random()

    def _jittered(self, delay: timedelta) -> timedelta:
        return delay * self._rng.uniform(1 - JITTER, 1 + JITTER)


def same_source(
    db: sqlite3.Connection, kind: SourceKind, url: str, source_id: int | None
) -> int | None:
    """The source of this kind, other than `source_id`, that reads the same
    source as `url`, if any: one indexed lookup of the stored keys. A source
    without a stored key (before startup fills it, or a URL that maps to no
    source) has its key computed here."""
    key = kind.source_key(url)
    rows = db.execute(
        "SELECT id, url, source_key FROM sources WHERE kind = ? AND id IS NOT ?"
        " AND (source_key = ? OR source_key IS NULL) ORDER BY id",
        (kind.name, source_id, key),
    )
    for other, stored, stored_key in rows:
        if (stored_key or key_of(kind, stored)) == key:
            return other
    return None


def fill_source_keys(db: sqlite3.Connection) -> None:
    """Startup: stores the key of each source that has none, as after a
    migration that cleared a kind's keys because its key function changed. A
    URL that maps to no source keeps none."""
    rows = db.execute(
        "SELECT id, kind, url FROM sources WHERE source_key IS NULL"
    ).fetchall()
    with transaction(db):
        for source_id, kind_name, url in rows:
            kind = BY_NAME.get(kind_name)
            if kind is not None and (key := key_of(kind, url)) is not None:
                db.execute(
                    "UPDATE sources SET source_key = ? WHERE id = ?", (key, source_id)
                )


def schedule_now(
    db: sqlite3.Connection, now: datetime, source_id: int | None = None
) -> int:
    """Make the active sources due at once, or the one given, except those fetched
    in the last 2 minutes. Saved pages is never fetched. One whose site refused
    the last fetch and said until when is due then. A source read through
    the browser comes an hour after its last fetch at the earliest, and after
    its site's pause. Returns how many were moved earlier; the caller wakes
    the loop."""
    # Without an error, `not_before` is a max-age, which the user may pass over.
    allowed = (
        "CASE WHEN error_count THEN max(:now, coalesce(not_before, '')) ELSE :now END"
    )
    cursor = db.execute(
        f"UPDATE sources SET next_fetch_at = {allowed} WHERE status = 'active'"
        " AND kind != 'pages' AND (:id IS NULL OR id = :id)"
        " AND (last_fetch_at IS NULL OR last_fetch_at <= :recent)"
        f" AND (next_fetch_at IS NULL OR next_fetch_at > {allowed})"
        " AND NOT needs_browser"
        " AND id NOT IN (SELECT source_id FROM source_rules WHERE via_browser)",
        {"now": db_time(now), "recent": db_time(now - RECENT), "id": source_id},
    )
    # Architecture §7.6. One hour is BROWSER_FLOOR.
    earliest = (
        "max(:now, coalesce(strftime('%Y-%m-%dT%H:%M:%SZ', last_fetch_at,"
        " '+1 hour'), :now), coalesce((SELECT paused_until FROM source_rules"
        " WHERE source_id = sources.id), :now))"
    )
    browser = db.execute(
        f"UPDATE sources SET next_fetch_at = {earliest}"
        " WHERE status = 'active' AND (:id IS NULL OR id = :id)"
        " AND (needs_browser"
        " OR id IN (SELECT source_id FROM source_rules WHERE via_browser))"
        f" AND (next_fetch_at IS NULL OR next_fetch_at > {earliest})",
        {"now": db_time(now), "id": source_id},
    )
    return cursor.rowcount + browser.rowcount


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _not_before(polled: Polled | None, now: datetime) -> str | None:
    """The earliest next fetch its server allows, None when it asked nothing."""
    delay = min(_server_delay(polled, now), MAX_DELAY)
    return db_time(now + delay) if delay else None


def _server_delay(polled: Polled | None, now: datetime) -> timedelta:
    """How long the server asked not to be fetched again: `Retry-After` on a 429
    or 503, else `Cache-Control: max-age`. Zero when it asked nothing."""
    if polled is None:
        return timedelta()
    headers = polled.fetched.headers
    if polled.fetched.status in (429, 503):
        return retry_after(headers, now) or timedelta()
    cache = headers.get("Cache-Control", "")
    if age := re.search(r"(?:^|[,\s])max-age\s*=\s*\"?([0-9]+)", cache, re.I):
        return _seconds(age[1])
    return timedelta()


def _seconds(digits: str) -> timedelta:
    """A delay in seconds, at most MAX_DELAY, however many digits it has."""
    limit = int(MAX_DELAY.total_seconds())
    return timedelta(seconds=limit if len(digits) > 6 else min(int(digits), limit))


def _validator(value: str | None) -> str | None:
    """An ETag or Last-Modified fit to send back: printable ASCII, else none."""
    if value and re.fullmatch(r"[\x20-\x7e]{1,1024}", value):
        return value
    return None


def _masked(message: str) -> str:
    """An error message with the URLs in it masked, as `last_error` is shown."""
    return re.sub(r"https?://[^\s'\"<>]+", lambda m: mask_url(m[0]), message)
