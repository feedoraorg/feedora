"""The picture loop and the served pictures (architecture §7.4).

While Article pictures is on, the loop downloads the pictures of the last 7
days' articles once each and stores them shrunk (`pictures.shrink`) in
`item_pictures`. A picture that can't be had is stored as none and never asked
again: a picture is a bonus, not worth retries.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Path, Request
from fastapi.responses import Response
from starlette.datastructures import State

from feedora.core.db import db_time, transaction
from feedora.core.http import MAX_PER_HOST, FetchError, HostPaused, Purpose
from feedora.core.jobs import Pass
from feedora.core.problems import Problem
from feedora.core.settings import article_pictures
from feedora.core.threads import on_parsing_thread
from feedora.items.listing import MAX_ID
from feedora.items.pictures import shrink
from feedora.sources.routes import ICON_POLICY

router = APIRouter()
log = logging.getLogger(__name__)

# How far back the loop looks, newest first.
RECENT = timedelta(days=7)
# Pictures downloaded at once, and the articles looked at to choose them.
PER_PASS = 8
WINDOW = 40
# When every picture chosen waits for its host to be asked again.
PAUSED_RECHECK = 300.0

ItemId = Annotated[int, Path(ge=1, le=MAX_ID)]


class PictureLoop:
    """The pass of the `pictures` job, on the app's writer connection and
    shared fetcher; `now` is the clock."""

    def __init__(
        self, state: State, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._state = state
        self._now = now

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    # Visible articles of the last RECENT that keep their text and have a
    # picture to get, through the `first_seen_at` index.
    _WAITING = (
        "first_seen_at >= :since AND picture_url IS NOT NULL"
        " AND hidden_at IS NULL AND text_removed_at IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM item_pictures p WHERE p.item_id = items.id)"
    )

    async def run_pass(self) -> Pass:
        """Off, it waits until woken: turning the setting on wakes it."""
        if not article_pictures(self._db):
            return Pass()
        since = db_time(self._now() - RECENT)
        waiting = self._db.execute(
            f"SELECT id, picture_url FROM items WHERE {self._WAITING}"
            " ORDER BY first_seen_at DESC, id DESC LIMIT :limit",
            {"since": since, "limit": WINDOW + 1},
        ).fetchall()
        chosen = _spread(waiting[:WINDOW])
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(self._get(i, url)) for i, url in chosen]
        done = sum(task.result() for task in tasks)
        if done < len(waiting):
            [backlog] = self._db.execute(
                f"SELECT count(*) FROM items WHERE {self._WAITING}", {"since": since}
            ).fetchone()
            # Only pictures of hosts left alone for now: asked again later.
            return Pass(backlog=backlog, next_check=0 if done else PAUSED_RECHECK)
        return Pass()

    async def _get(self, item_id: int, url: str) -> bool:
        """One article's picture, whose failure is its own: it is stored as
        none rather than ending the pass, which would ask it forever. False
        when its host is left alone for now: it is asked at a later pass."""
        try:
            fetched = await self._state.fetcher.fetch(
                url, Purpose.PICTURE, in_bulk=True
            )
            ok = 200 <= fetched.status < 300
            picture = await on_parsing_thread(shrink, fetched.body) if ok else None
        except HostPaused:
            return False
        except FetchError:
            picture = None
        except Exception as error:
            log.error(
                "Article picture failed",
                exc_info=error,
                extra={"fields": {"item": item_id}},
            )
            picture = None
        with transaction(self._db):
            # Deleted, or its text removed, while it was fetched: nothing to keep.
            self._db.execute(
                "INSERT INTO item_pictures (item_id, picture, fetched_at)"
                " SELECT id, ?, ? FROM items"
                " WHERE id = ? AND text_removed_at IS NULL"
                " ON CONFLICT (item_id) DO NOTHING",
                (picture, db_time(self._now()), item_id),
            )
        return True


def _spread(waiting: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """At most PER_PASS of the waiting pictures, in their order, with no more
    of one host than the fetcher asks at once."""
    taken: dict[str, int] = {}
    chosen = []
    for item_id, url in waiting:
        host = (urlsplit(url).hostname or "").lower()
        if taken.get(host, 0) >= MAX_PER_HOST:
            continue
        taken[host] = taken.get(host, 0) + 1
        chosen.append((item_id, url))
        if len(chosen) == PER_PASS:
            break
    return chosen


@router.get(
    "/items/{item_id}/picture",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}, "description": "The article's picture."},
    },
)
async def picture(item_id: ItemId, request: Request) -> Response:
    """The article's list picture, for `<img>` only. Not found when it has
    none. A stored picture never changes, so the browser keeps it."""
    row = request.app.state.db.reader.execute(
        "SELECT picture FROM item_pictures WHERE item_id = ? AND picture IS NOT NULL",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article has no picture.")
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "Content-Security-Policy": ICON_POLICY,
    }
    return Response(row[0], media_type="image/webp", headers=headers)
