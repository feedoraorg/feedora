"""`/api/sources/discover` (architecture §11.9): the analysis of a page that
has no feed, and what it proposed.

An analysis runs in the background, one per user at a time, as topic
suggestions do: it fetches a page and waits for a model, which a held
request wouldn't survive. `GET` gives the user's latest proposal, and the
dialog asks again while it runs.
"""

import asyncio
import contextlib
import json
import logging
import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import State

from feedora.ai.models import read_target
from feedora.ai.summaries import Confirm
from feedora.ai.tasks import FEED_DISCOVERY
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.http import mask_url
from feedora.core.problems import Problem
from feedora.items.urls import url_key
from feedora.sources.analysis import Found, Step, analyze, shown
from feedora.sources.kinds import is_web, with_scheme
from feedora.topics.suggestion_routes import CallError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/sources/discover")

MAX_URL = 2_000

_running: dict[int, "_Run"] = {}
"""Each user's analysis under way."""


class _Run:
    def __init__(self) -> None:
        self.task: asyncio.Task | None = None
        self.step: Step = "fetching"


class ToDiscover(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: Annotated[str, Field(min_length=1, max_length=MAX_URL)]
    # The user agreed to the size a `confirm` proposal gave.
    confirmed: bool = False


class Proposal(BaseModel):
    id: int
    # As typed, with its scheme; a password or a key in it hidden.
    url: str
    status: Literal["running", "confirm", "ready", "failed"]
    # While running.
    step: Step | None
    # `confirm`: the prompt's size, to agree to.
    confirm: Confirm | None
    # `ready`.
    result: Found | None
    # `failed`.
    error: CallError | None
    created_at: datetime


class Latest(BaseModel):
    # The user's latest proposal; null before the first, or once dismissed.
    proposal: Proposal | None


@router.get("")
async def latest(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> Latest:
    return Latest(proposal=_latest(request.app.state.db.reader, session.user_id))


@router.post("", status_code=202)
async def discover(
    body: ToDiscover,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Proposal:
    """Starts the analysis of the page at `url`, after the checks that need
    no fetch, and answers it running: `GET` then says how it goes. It
    replaces the user's earlier proposal."""
    state = request.app.state
    user_id = session.user_id
    db = state.db.writer
    url = with_scheme(body.url.strip())
    try:
        url_key(url)
    except ValueError:
        url = ""
    if not is_web(url):
        raise Problem(422, "unsupported_url", "Paste the address of a web page.")
    read_target(db, state.secrets, FEED_DISCOVERY.model)
    if user_id in _running:
        raise Problem(409, "feed_discovery_busy", "A page is already being analyzed.")
    with transaction(db):
        db.execute("DELETE FROM feed_proposals WHERE user_id = ?", (user_id,))
        [proposal_id] = db.execute(
            "INSERT INTO feed_proposals (user_id, url, status, created_at)"
            " VALUES (?, ?, 'running', ?) RETURNING id",
            (user_id, url, db_time(datetime.now(UTC))),
        ).fetchone()
    run = _Run()
    _running[user_id] = run
    run.task = asyncio.create_task(
        _run(state, user_id, proposal_id, url, body.confirmed, run),
        name="feed-discovery",
    )
    found = _latest(db, user_id)
    assert found is not None
    return found


async def _run(
    state: State, user_id: int, proposal_id: int, url: str, confirmed: bool, run: _Run
) -> None:
    def on_step(step: Step) -> None:
        run.step = step

    status, result, error = "failed", None, None
    try:
        found = await analyze(state, url, confirmed, on_step)
    except Problem as problem:
        error = problem
    except asyncio.CancelledError:
        error = Problem(
            503, "feed_discovery_interrupted", "The analysis was interrupted."
        )
        raise
    except Exception:
        log.exception("Feed discovery failed")
        error = Problem(
            500, "internal_error", "The server failed to handle this request."
        )
    else:
        status = "confirm" if isinstance(found, Confirm) else "ready"
        result = found.model_dump_json()
    finally:
        _running.pop(user_id, None)
        failed = None
        if error is not None:
            failed = CallError(code=error.code, detail=error.detail, said=error.said)
        # A proposal dismissed or replaced meanwhile is gone: nothing is kept.
        # At shutdown the database may be closed already.
        with contextlib.suppress(sqlite3.ProgrammingError):
            state.db.writer.execute(
                "UPDATE feed_proposals SET status = ?, result_json = ?,"
                " error_json = ? WHERE id = ? AND user_id = ? AND status = 'running'",
                (
                    status,
                    result,
                    None if failed is None else failed.model_dump_json(),
                    proposal_id,
                    user_id,
                ),
            )


def _latest(db: sqlite3.Connection, user_id: int) -> Proposal | None:
    row = db.execute(
        "SELECT id, url, status, result_json, error_json, created_at"
        " FROM feed_proposals WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    proposal_id, url, status, result, error, created_at = row
    run = _running.get(user_id)
    return Proposal(
        id=proposal_id,
        url=mask_url(url),
        status=status,
        step=run.step if status == "running" and run is not None else None,
        confirm=Confirm(**json.loads(result)) if status == "confirm" else None,
        result=shown(Found(**json.loads(result))) if status == "ready" else None,
        error=CallError(**json.loads(error)) if error else None,
        created_at=datetime.fromisoformat(created_at),
    )
