# SPDX-License-Identifier: AGPL-3.0-only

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
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import State

from feedora.ai.models import read_target
from feedora.ai.summaries import Confirm
from feedora.ai.tasks.discovery import FEED_DISCOVERY
from feedora.auth.sessions import SignedIn
from feedora.browser.webdriver import Availability
from feedora.core.db import db_time, transaction
from feedora.core.http import MASK, mask_url
from feedora.core.ids import RowId
from feedora.core.problems import CallError, Problem, internal_error
from feedora.core.secrets import Secrets
from feedora.items.storage import one_line
from feedora.items.urls import url_key
from feedora.sources.analysis import (
    Found,
    KnownSource,
    ProposedFeed,
    Step,
    analyze,
    shown,
)
from feedora.sources.kinds import is_web, with_scheme
from feedora.sources.registry import refuse_turned_off, turned_off
from feedora.sources.routes import MAX_TITLE_LENGTH, Source, load_sources
from feedora.sources.rules import RuleError, rules_from
from feedora.sources.web import (
    NAME,
    WEB,
    Origin,
    replace_rules,
    store_web_source,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/sources/discover")

MAX_URL = 2_000
KEPT = timedelta(hours=24)
"""How long a proposal waits for its user."""

_running: dict[int, "_Run"] = {}
"""Each user's analysis under way."""


class _Run:
    def __init__(self, proposal_id: int) -> None:
        self.proposal_id = proposal_id
        self.task: asyncio.Task | None = None
        self.step: Step = "fetching"


class ToDiscover(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: Annotated[str, Field(max_length=MAX_URL)] = ""
    # In place of `url`: the address of this proposal again, to agree to its
    # size or to try again. Its address may hold a password the API hides.
    proposal_id: RowId | None = None
    # Analyze again: the `web` source whose rules the analysis is to replace.
    # Its own page is analyzed, or the one at `url`, its new address.
    source_id: RowId | None = None
    # The user agreed to the size a `confirm` proposal gave.
    confirmed: bool = False
    # Read the page through the signed-in browser (architecture §7.6). A
    # proposal or a source read through it is read through it again.
    via_browser: bool = False


class Proposal(BaseModel):
    id: int
    # As typed, with its scheme; a password or a key in it hidden.
    url: str
    # The `web` source whose rules a feed of it replaces, for Analyze again.
    source_id: int | None
    # The page is read through the signed-in browser.
    via_browser: bool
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


class ToAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The feed's `id`.
    feed: Annotated[str, Field(max_length=64)]
    # The source's name: the proposed one, or the user's. A source analyzed
    # again keeps its own.
    name: Annotated[str, Field(max_length=MAX_TITLE_LENGTH)] = ""


class SentTo(BaseModel):
    provider: str
    model: str


class Latest(BaseModel):
    # The user's latest proposal; null before the first, or once dismissed.
    proposal: Proposal | None
    # Where an analysis sends a page's outline; null until a model is set up.
    sent_to: SentTo | None


@router.get("")
async def latest(request: Request, session: SignedIn) -> Latest:
    state = request.app.state
    db = state.db.reader
    return Latest(
        proposal=_latest(db, session.user_id), sent_to=_sent_to(db, state.secrets)
    )


def _sent_to(db: sqlite3.Connection, secrets: Secrets) -> SentTo | None:
    try:
        target, _ = read_target(db, secrets, FEED_DISCOVERY.model)
    except Problem:
        return None
    [name] = db.execute(
        "SELECT name FROM providers WHERE id = ?", (target.provider_id,)
    ).fetchone()
    return SentTo(provider=name, model=target.model)


@router.post("", status_code=202)
async def discover(
    body: ToDiscover,
    request: Request,
    session: SignedIn,
) -> Proposal:
    """Starts the analysis of the page at `url`, after the checks that need
    no fetch, and answers it running: `GET` then says how it goes. It
    replaces the user's earlier proposal."""
    if not WEB.enabled:
        raise Problem(422, "site_turned_off", turned_off(WEB.site))
    state = request.app.state
    user_id = session.user_id
    db = state.db.writer
    source_id = body.source_id
    via_browser = body.via_browser
    if body.proposal_id is not None:
        row = db.execute(
            "SELECT url, source_id, via_browser FROM feed_proposals"
            " WHERE id = ? AND user_id = ?",
            (body.proposal_id, user_id),
        ).fetchone()
        if row is None:
            raise _gone()
        url, source_id, stored = row
        via_browser = via_browser or bool(stored)
    elif source_id is not None and not body.url.strip():
        url = _page_of(db, source_id)
    else:
        if source_id is not None:
            _page_of(db, source_id)
            if MASK in body.url:
                # Saving it would lose the credentials it hides.
                raise Problem(
                    422, "masked_url", "Type the full URL again, with its credentials."
                )
        url = with_scheme(body.url.strip())
        try:
            url_key(url)
        except ValueError:
            url = ""
        if not is_web(url):
            raise Problem(422, "unsupported_url", "Paste the address of a web page.")
    refuse_turned_off(url)
    if source_id is not None:
        via_browser = via_browser or _via_browser(db, source_id)
    read_target(db, state.secrets, FEED_DISCOVERY.model)
    if via_browser and state.browser.availability is not Availability.READY:
        raise Problem(
            503, "browser_unreachable", "The signed-in browser isn't reachable."
        )
    if user_id in _running:
        raise Problem(409, "feed_discovery_busy", "A page is already being analyzed.")
    with transaction(db):
        db.execute("DELETE FROM feed_proposals WHERE user_id = ?", (user_id,))
        [proposal_id] = db.execute(
            "INSERT INTO feed_proposals (user_id, url, source_id, via_browser,"
            " status, created_at) VALUES (?, ?, ?, ?, 'running', ?) RETURNING id",
            (user_id, url, source_id, via_browser, db_time(datetime.now(UTC))),
        ).fetchone()
    run = _Run(proposal_id)
    _running[user_id] = run
    run.task = asyncio.create_task(
        _run(state, user_id, proposal_id, url, body.confirmed, via_browser, run),
        name="feed-discovery",
    )
    found = _latest(db, user_id)
    assert found is not None
    return found


@router.post("/{proposal_id}/add", status_code=201)
async def add(
    proposal_id: RowId,
    body: ToAdd,
    request: Request,
    session: SignedIn,
) -> Source:
    """Stores one feed of a ready proposal as a `web` source, due at once, and
    takes it off the proposal, which ends with its last feed. For a source
    analyzed again, the feed's rules replace the source's, and the proposal
    ends. The rules are checked again as they are read."""
    state = request.app.state
    db = state.db.writer
    name = one_line(body.name)
    found, source_id = _ready(db, session.user_id, proposal_id)
    index = _feed_index(found, body.feed)
    if not name and source_id is None:
        raise Problem(422, "invalid_name", "Give the source a name.")
    feed = found.feeds[index]
    try:
        read = rules_from(feed.rules)
    except RuleError as error:
        raise Problem(422, "invalid_rules", str(error)) from error
    if _known(db, feed, source_id) is not None:
        raise Problem(409, "source_exists", "This is already a source.")
    origin = Origin(feed.pattern, found.model, found.prompt_hash, feed.count)
    with transaction(db):
        if source_id is None:
            source_id = store_web_source(
                db, found.url, name, read, origin, found.as_browser, found.via_browser
            )
            _take_off(db, proposal_id, found, index)
        else:
            replace_rules(
                db,
                source_id,
                found.url,
                read,
                origin,
                found.as_browser,
                found.via_browser,
            )
            db.execute("DELETE FROM feed_proposals WHERE id = ?", (proposal_id,))
            log.info("Source analyzed again", extra={"fields": {"source": source_id}})
    state.fetch_job.wake()
    state.icon_job.wake()
    [source] = load_sources(db, session.user_id, source_id)
    return source


@router.delete("/{proposal_id}", status_code=204)
async def dismiss(
    proposal_id: RowId,
    request: Request,
    session: SignedIn,
    feed: Annotated[str | None, Query(max_length=64)] = None,
) -> None:
    """Forgets a proposal, and stops its analysis if it is under way; with
    `feed`, a feed's `id`, only that feed of a ready one."""
    user_id = session.user_id
    db = request.app.state.db.writer
    if feed is not None:
        found, _ = _ready(db, user_id, proposal_id)
        index = _feed_index(found, feed)
        with transaction(db):
            _take_off(db, proposal_id, found, index)
        return
    db.execute(
        "DELETE FROM feed_proposals WHERE id = ? AND user_id = ?",
        (proposal_id, user_id),
    )
    run = _running.get(user_id)
    if run is not None and run.proposal_id == proposal_id:
        del _running[user_id]
        if run.task is not None:
            run.task.cancel()


def _ready(
    db: sqlite3.Connection, user_id: int, proposal_id: int
) -> tuple[Found, int | None]:
    """What a ready proposal found, and the source it analyzed again, if any."""
    row = db.execute(
        "SELECT result_json, source_id FROM feed_proposals"
        " WHERE id = ? AND user_id = ? AND status = 'ready'",
        (proposal_id, user_id),
    ).fetchone()
    if row is None:
        raise _gone()
    return Found(**json.loads(row[0])), row[1]


def _take_off(
    db: sqlite3.Connection, proposal_id: int, found: Found, feed: int
) -> None:
    """Removes a feed from a proposal, and the proposal with its last one;
    the caller holds the transaction."""
    left = [kept for index, kept in enumerate(found.feeds) if index != feed]
    if not left:
        db.execute("DELETE FROM feed_proposals WHERE id = ?", (proposal_id,))
        return
    db.execute(
        "UPDATE feed_proposals SET result_json = ? WHERE id = ?",
        (found.model_copy(update={"feeds": left}).model_dump_json(), proposal_id),
    )


def _feed_index(found: Found, feed: str) -> int:
    """The place of the feed of this `id` in the proposal."""
    for index, proposed in enumerate(found.feeds):
        if proposed.id == feed:
            return index
    raise Problem(404, "not_found", "This list is no longer proposed.")


def _page_of(db: sqlite3.Connection, source_id: int) -> str:
    """The address of a `web` source, the only kind analyzed again."""
    row = db.execute(
        "SELECT url FROM sources WHERE id = ? AND kind = ?", (source_id, NAME)
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This source doesn't exist.")
    return row[0]


def _via_browser(db: sqlite3.Connection, source_id: int) -> bool:
    row = db.execute(
        "SELECT via_browser FROM source_rules WHERE source_id = ?", (source_id,)
    ).fetchone()
    return bool(row and row[0])


def _gone() -> Problem:
    return Problem(404, "not_found", "This proposal doesn't exist.")


def interrupt(db: sqlite3.Connection) -> None:
    """At start: an analysis the last run left under way has failed."""
    error = CallError(
        code="feed_discovery_interrupted",
        detail="The analysis was interrupted.",
    )
    db.execute(
        "UPDATE feed_proposals SET status = 'failed', error_json = ?"
        " WHERE status = 'running'",
        (error.model_dump_json(),),
    )


async def end_all() -> None:
    """Cancels every analysis under way, as Feedora is reset: once it returns,
    none writes to the database."""
    tasks = [run.task for run in _running.values() if run.task is not None]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    # One cancelled before it first ran never took itself off.
    _running.clear()


def purge_proposals(db: sqlite3.Connection, now: datetime) -> int:
    """Deletes the proposals older than `KEPT`. How many were deleted."""
    return db.execute(
        "DELETE FROM feed_proposals WHERE created_at <= ?", (db_time(now - KEPT),)
    ).rowcount


async def _run(
    state: State,
    user_id: int,
    proposal_id: int,
    url: str,
    confirmed: bool,
    via_browser: bool,
    run: _Run,
) -> None:
    def on_step(step: Step) -> None:
        run.step = step

    status, result, error = "failed", None, None
    try:
        found = await analyze(state, url, confirmed, on_step, via_browser)
    except Problem as problem:
        error = problem
    except asyncio.CancelledError:
        error = Problem(
            503, "feed_discovery_interrupted", "The analysis was interrupted."
        )
        raise
    except Exception as unexpected:
        log.exception("Feed discovery failed")
        error = internal_error(unexpected)
    else:
        status = "confirm" if isinstance(found, Confirm) else "ready"
        result = found.model_dump_json()
    finally:
        # Unless dismissed, with another already under way.
        if _running.get(user_id) is run:
            del _running[user_id]
        # A proposal dismissed or replaced meanwhile is gone: nothing is kept.
        # At shutdown the database may be closed already.
        with contextlib.suppress(sqlite3.ProgrammingError):
            state.db.writer.execute(
                "UPDATE feed_proposals SET status = ?, result_json = ?,"
                " error_json = ? WHERE id = ? AND user_id = ? AND status = 'running'",
                (
                    status,
                    result,
                    None if error is None else CallError.of(error).model_dump_json(),
                    proposal_id,
                    user_id,
                ),
            )


def _latest(db: sqlite3.Connection, user_id: int) -> Proposal | None:
    row = db.execute(
        "SELECT id, url, source_id, via_browser, status, result_json, error_json,"
        " created_at FROM feed_proposals WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    proposal_id, url, source_id, via_browser, status, result, error, created_at = row
    run = _running.get(user_id)
    return Proposal(
        id=proposal_id,
        url=mask_url(url),
        source_id=source_id,
        via_browser=bool(via_browser),
        status=status,
        step=run.step if status == "running" and run is not None else None,
        confirm=Confirm(**json.loads(result)) if status == "confirm" else None,
        result=shown(_with_sources(db, Found(**json.loads(result)), source_id))
        if status == "ready"
        else None,
        error=CallError(**json.loads(error)) if error else None,
        created_at=datetime.fromisoformat(created_at),
    )


def _with_sources(db: sqlite3.Connection, found: Found, source_id: int | None) -> Found:
    """The proposal with the `web` source, other than `source_id`, that reads
    each of its lists already: Add would refuse it."""
    feeds = []
    for feed in found.feeds:
        known = _known(db, feed, source_id)
        source = None
        if known is not None:
            [title] = db.execute(
                "SELECT coalesce(custom_title, title) FROM sources WHERE id = ?",
                (known,),
            ).fetchone()
            source = KnownSource(id=known, title=title)
        feeds.append(feed.model_copy(update={"source": source}))
    return found.model_copy(update={"feeds": feeds})


def _known(
    db: sqlite3.Connection, feed: ProposedFeed, source_id: int | None
) -> int | None:
    """The `web` source, other than `source_id`, that reads the list already:
    the first of those the analysis found that is still there."""
    for known in feed.same_as:
        row = db.execute(
            "SELECT 1 FROM sources WHERE id = ? AND kind = ?", (known, NAME)
        ).fetchone()
        if known != source_id and row is not None:
            return known
    return None
