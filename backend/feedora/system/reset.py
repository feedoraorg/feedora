"""Reset Feedora: delete every piece of data and return to first launch."""

import asyncio
import logging
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from starlette.datastructures import State

from feedora.ai.speech import AUDIO_DIR_NAME
from feedora.auth import passwords
from feedora.auth.account import check_current_password
from feedora.auth.accounts import get_account
from feedora.auth.sessions import Session, clear_session_cookie, require_session
from feedora.auth.setup import issue_setup_code
from feedora.core.db import BACKUPS_DIR_NAME, empty_database
from feedora.core.problems import Problem

log = logging.getLogger(__name__)
router = APIRouter()

# How long a reset waits for the other requests to end: longer than a fetch.
WAIT_SECONDS = 35.0

# The folders of /data deleted with the database: everything there but models/,
# a cache of downloads, and tmp/, which holds nothing once a download ends.
DELETED_DIRS = (BACKUPS_DIR_NAME, AUDIO_DIR_NAME)


class Requests:
    """The signed-in requests running. A reset waits until it is the only one,
    so that none paused at an await writes old data into the new database, and
    refuses new ones meanwhile."""

    def __init__(self) -> None:
        self.running = 0
        self.resetting = False
        self._changed = asyncio.Condition()

    async def ended(self) -> None:
        async with self._changed:
            self.running -= 1
            self._changed.notify_all()

    async def wait_alone(self) -> None:
        async with self._changed:
            await self._changed.wait_for(lambda: self.running <= 1)


async def count_request(request: Request) -> AsyncGenerator[None]:
    """The dependency of every signed-in route, after the session's."""
    requests: Requests = request.app.state.requests
    if requests.resetting:
        raise _resetting()
    requests.running += 1
    try:
        yield
    finally:
        await requests.ended()


class Reset(BaseModel):
    password: str = Field(max_length=4 * passwords.MAX_LENGTH)


@router.post("/reset", status_code=204)
async def reset(
    body: Reset,
    session: Annotated[Session, Depends(require_session)],
    request: Request,
    response: Response,
) -> None:
    """Delete everything: articles, sources, settings, providers and their keys,
    the account and its sessions. Needs the password. A new setup code is logged,
    and the app opens setup."""
    state = request.app.state
    _, password_hash = get_account(state.db.reader, session.user_id)
    await check_current_password(state, body.password, password_hash)
    requests: Requests = state.requests
    if requests.resetting:
        raise _resetting()
    requests.resetting = True
    try:
        try:
            async with asyncio.timeout(WAIT_SECONDS):
                await requests.wait_alone()
                # A download's copy is read from the database file until it is
                # complete.
                await state.database_lock.acquire()
        except TimeoutError:
            raise Problem(
                503,
                "reset_waited",
                "Other requests are still running. Nothing was deleted: try again.",
            ) from None
        try:
            # No pass that started before may write to the new database, and
            # no read of a request that went is still reading the old one.
            await state.jobs.pause()
            async with state.db.reads.paused():
                _empty(state)
        finally:
            state.database_lock.release()
    finally:
        requests.resetting = False
    clear_session_cookie(request, response)


def _empty(state: State) -> None:
    """With nothing else running: no await, so no request sees the database
    half replaced."""
    try:
        empty_database(state.db)
        log.warning("Feedora reset: every piece of data was deleted")
        _delete_dirs(state.config.data_dir)
    finally:
        # Even after a failure part way: the vectors in memory are dropped
        # only through the log of deleted ones, which the copy replaced.
        if not state.db.writer.execute("SELECT 1 FROM embeddings LIMIT 1").fetchone():
            state.embeddings.forget()
        # Whatever failed, setup can follow once the account is gone.
        if state.setup_code is None:
            state.setup_code = issue_setup_code(state.db, state.config.public_url)
        state.jobs.resume()


def _resetting() -> Problem:
    return Problem(503, "resetting", "Feedora is being reset.")


def _delete_dirs(data_dir: Path) -> None:
    for name in DELETED_DIRS:
        try:
            shutil.rmtree(data_dir / name)
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning(
                "Folder not deleted at reset",
                extra={"fields": {"path": data_dir / name, "error": e}},
            )
