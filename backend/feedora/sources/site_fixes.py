"""Site fixes: the new layout of X's or Facebook's page, without a new version
(architecture §7.7).

When no layout this version has reads a page, the layouts file is downloaded
from feedora.org, at most once in 6 hours for the whole instance, and the page
is read again. The file says only where values are in a page (layouts.py). It
is kept in `settings`, under a key that is no setting. With Fix sites
automatically off, nothing is downloaded, and what was isn't used.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, TypeAdapter
from starlette.datastructures import State

from feedora.core import settings
from feedora.core.db import db_time
from feedora.core.http import Fetcher, FetchError, Purpose
from feedora.core.version import VERSION
from feedora.sources.kinds import PageChanged
from feedora.sources.layouts import Sites, parse_layouts, use_downloaded

# `1` is the file's format: a version that needs another one asks for another
# file, and this one stays for the versions that read it.
URL = "https://feedora.org/layouts/1.json"
EVERY = timedelta(hours=6)
KEY = "site_layouts"

log = logging.getLogger(__name__)


async def download(fetcher: Fetcher) -> bytes:
    """The layouts file of feedora.org, told Feedora's version alone. Raises
    FetchError."""
    fetched = await fetcher.fetch(
        URL, Purpose.LAYOUTS, {"User-Agent": f"Feedora/{VERSION}"}
    )
    if fetched.status != 200:
        raise FetchError(f"HTTP {fetched.status}")
    return fetched.body


@dataclass(frozen=True)
class _Stored:
    tried_at: AwareDatetime | None = None
    file: str | None = None
    """The last file that fit, as downloaded."""


_STORED = TypeAdapter(_Stored)


class SiteFixes:
    """On the app's writer connection and shared fetcher; `on_due` is called
    when sources became due, `now` is the clock."""

    def __init__(
        self,
        state: State,
        on_due: Callable[[], None] = lambda: None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._state = state
        self._on_due = on_due
        self._now = now
        # One download at a time: the sources of a site break together.
        self._lock = asyncio.Lock()
        # The file in use, to read it again only once it is another.
        self._file: str | None = None

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    async def read[T](self, reading: Callable[[], Awaitable[T]]) -> T:
        """What `reading` a site's page gives, once more with newer layouts
        when it raises PageChanged and there are some."""
        self._use_stored()
        before = self._file
        try:
            return await reading()
        except PageChanged:
            if not settings.site_fixes(self._db):
                raise
            await self._update()
            self._use_stored()
            if self._file is None or self._file == before:
                raise
        return await reading()

    async def _update(self) -> None:
        async with self._lock:
            stored, now = self._stored(), self._now()
            if (
                stored.tried_at is not None
                and timedelta() <= now - stored.tried_at < EVERY
            ):
                return
            # Before it is asked for, so that no failure asks again sooner.
            self._store(_Stored(now, stored.file))
            try:
                content = await download(self._state.fetcher)
                parse_layouts(content)
            except FetchError as error:
                log.warning(
                    "Site fixes not downloaded", extra={"fields": {"error": str(error)}}
                )
            except ValueError:
                log.warning("Site fixes not used: the file isn't one of layouts")
            else:
                file = content.decode()
                self._store(_Stored(now, file))
                log.info("Site fixes downloaded")
                if file != stored.file:
                    self._fetch_failing(now)

    def _fetch_failing(self, now: datetime) -> None:
        """The other sources a new file may fix wait for up to 12 hours after
        their failures: they are due now."""
        due = self._db.execute(
            "UPDATE sources SET next_fetch_at = ? WHERE status = 'active'"
            " AND error_count > 0 AND kind IN (SELECT value FROM json_each(?))",
            (db_time(now), json.dumps(list(Sites.model_fields))),
        )
        if due.rowcount:
            self._on_due()

    def _use_stored(self) -> None:
        file = self._stored().file if settings.site_fixes(self._db) else None
        if file == self._file:
            return
        self._file = file
        try:
            use_downloaded(parse_layouts(file.encode()) if file else None)
        except ValueError:
            # Downloaded by a version that read another format.
            use_downloaded(None)

    def _stored(self) -> _Stored:
        row = self._db.execute(
            "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?", (KEY,)
        ).fetchone()
        try:
            return _STORED.validate_json(row[0]) if row else _Stored()
        except ValueError:
            # Another version's, or damaged: the next download replaces it.
            return _Stored()

    def _store(self, stored: _Stored) -> None:
        self._db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)"
            " ON CONFLICT (ifnull(user_id, 0), key)"
            " DO UPDATE SET value_json = excluded.value_json",
            (KEY, _STORED.dump_json(stored).decode()),
        )
