# SPDX-License-Identifier: AGPL-3.0-only

"""Reset Feedora: delete every piece of data and return to first launch. The
signed-in browser, whose cookies Feedora doesn't hold, is signed out of every
site first."""

import asyncio
import logging
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.datastructures import State

from feedora.ai.speech import AUDIO_DIR_NAME
from feedora.auth import passwords
from feedora.auth.account import check_current_password
from feedora.auth.accounts import get_account
from feedora.auth.sessions import (
    SignedIn,
    clear_session_cookie,
)
from feedora.auth.setup import issue_setup_code
from feedora.browser.sign_in import sign_out_all
from feedora.browser.webdriver import Availability, BrowserError, keep_open_session
from feedora.core.db import BACKUPS_DIR_NAME, empty_database
from feedora.core.problems import Problem
from feedora.sources import discovery_routes
from feedora.topics import suggestion_routes

log = logging.getLogger(__name__)
router = APIRouter()

# How long a reset waits for the other requests to end: longer than a fetch.
WAIT_SECONDS = 35.0

# How long signing the browser out may take, so that one that hangs doesn't hold
# the reset: longer than opening its session on a slow server.
BROWSER_SECONDS = 30.0
# Holds the tasks until they end, as the event loop alone doesn't.
_signing_out: set[asyncio.Task[None]] = set()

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
    session: SignedIn,
    request: Request,
    response: Response,
) -> None:
    """Delete everything: articles, sources, settings, providers and their keys,
    the browser's sign-ins, the account and its sessions. Needs the password. A
    new setup code is logged, and the app opens setup."""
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
            # Nor what goes on without the request that started it.
            await state.digest_jobs.close()
            await discovery_routes.end_all()
            await suggestion_routes.end_all()
            _delete_dirs(state.config.data_dir)
            await _sign_browser_out(state)
            async with state.db.reads.paused():
                _empty(state)
        finally:
            # With no record of earlier passes, or going on after a failure.
            state.jobs.resume()
            state.database_lock.release()
    finally:
        requests.resetting = False
    clear_session_cookie(request, response)


async def _sign_browser_out(state: State) -> None:
    """Before the database is emptied: the sources say which sites' storage to
    clear. Never raises, nor waits longer than `BROWSER_SECONDS`: a browser
    that fails must not keep the data from being deleted."""
    signing_out = asyncio.create_task(_sign_out(state))
    _signing_out.add(signing_out)
    signing_out.add_done_callback(_signing_out.discard)
    await asyncio.wait({signing_out}, timeout=BROWSER_SECONDS)
    if not signing_out.done():
        # Not waited for: it still ends the session that is opening.
        signing_out.cancel()
        error = "TimeoutError"
    elif failure := signing_out.exception():
        error = type(failure).__name__
    else:
        return
    log.warning(
        "The signed-in browser wasn't signed out: its sign-ins stay until its"
        " volume is deleted",
        extra={"fields": {"error": error}},
    )


async def _sign_out(state: State) -> None:
    db = state.db.writer
    availability = await state.browser.check()
    if availability is not Availability.READY:
        [is_used] = db.execute(
            "SELECT EXISTS (SELECT 1 FROM source_rules WHERE via_browser)"
        ).fetchone()
        if availability is Availability.ABSENT and not is_used:
            return
        raise BrowserError("The browser isn't reachable")
    await state.sign_ins.end()
    await sign_out_all(state.browser, db)


def _empty(state: State) -> None:
    """With nothing else running: no await, so no request sees the database
    half replaced."""
    try:
        with keep_open_session(state.db.writer):
            empty_database(state.db)
        log.warning("Feedora reset: every piece of data was deleted")
    finally:
        # Even after a failure part way: the vectors in memory are dropped
        # only through the log of deleted ones, which the copy replaced.
        if not state.db.writer.execute("SELECT 1 FROM embeddings LIMIT 1").fetchone():
            state.embeddings.forget()
        # Whatever failed, setup can follow once the account is gone.
        if state.setup_code is None:
            state.setup_code = issue_setup_code(state.db, state.config.public_url)


def _resetting() -> Problem:
    return Problem(503, "resetting", "Feedora is being reset.")


def _delete_dirs(data_dir: Path) -> None:
    """Before the database is emptied: a copy of it that can't be deleted stops
    the reset, which then never says that everything is gone when it isn't."""
    for name in DELETED_DIRS:
        try:
            shutil.rmtree(data_dir / name)
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning(
                "Reset stopped: a folder can't be deleted",
                extra={"fields": {"path": data_dir / name, "error": e}},
            )
            raise Problem(
                500,
                "reset_folder_left",
                "A folder of backups or audio couldn't be deleted, so the reset"
                " stopped: your account and articles are still here. Feedora's log"
                " names the folder. Let Feedora write to it, then try again.",
            ) from None
