"""`GET /api/status`, polled by the frontend every 60 s. Notices join it with
their features."""

from datetime import datetime
from importlib.metadata import version
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from feedora.ai.secrets import secret_changed_at
from feedora.auth.sessions import Session, require_session
from feedora.core.db import snapshot
from feedora.core.settings import app_time_zone
from feedora.items import counts
from feedora.items.listing import decode_key, newest_marker

router = APIRouter()
VERSION = version("feedora")


class JobProgress(BaseModel):
    name: str
    # Items the loop still has to do, as of its last pass.
    backlog: int
    # Whether its last pass failed: the System link then shows a dot.
    failing: bool


class Status(BaseModel):
    # The frontend compares it with its own to offer a reload after an update.
    version: str
    # An IANA name, e.g. Europe/Paris; the server never formats dates itself.
    time_zone: str
    # Whether TZ sets it, so the Time zone setting can't change it.
    time_zone_from_env: bool
    unread: counts.Counts
    # Every starred article, read or not, as the Starred view lists them.
    starred: int
    # Marks the newest article, null before the first one; the list pages carry
    # it too. A list passes back the one it was loaded with as `since`.
    newest: str | None
    # The articles newer than `since`, for the "N new" banner; null without it.
    new: counts.Counts | None
    jobs: list[JobProgress]
    # When Feedora found that its secret key changed, so the AI provider keys
    # stored before must be entered again; null while they can be read.
    secret_changed_at: datetime | None
    # Whether the embedding model differs from the one that made the stored
    # vectors: vector features wait for `feedora reset-embeddings`.
    embedding_model_changed: bool


@router.get("/status")
async def status(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    since: Annotated[str | None, Query(max_length=200)] = None,
) -> Status:
    db = request.app.state.db.reader
    after = decode_key(since, "since") if since else None
    with snapshot(db):
        unread = counts.unread_counts(db, session.user_id)
        starred = counts.starred_count(db, session.user_id)
        newest = newest_marker(db)
        new = counts.new_counts(db, session.user_id, after) if after else None
        changed = secret_changed_at(db)
    return Status(
        version=VERSION,
        time_zone=app_time_zone(db, request.app.state.config).key,
        time_zone_from_env=request.app.state.config.tz is not None,
        unread=unread,
        starred=starred,
        newest=newest,
        new=new,
        jobs=[
            JobProgress(name=job.name, backlog=job.backlog, failing=job.failing)
            for job in request.app.state.jobs.jobs
        ],
        secret_changed_at=changed,
        embedding_model_changed=request.app.state.embeddings.paused,
    )
