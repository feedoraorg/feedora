# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /api/status`, polled by the frontend every 60 s. Notices join it with
their features."""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from feedora.auth.sessions import SignedIn
from feedora.browser.webdriver import Availability
from feedora.core.disk import low_free_bytes
from feedora.core.ids import RowId
from feedora.core.secrets import secret_changed_at
from feedora.core.settings import app_time_zone
from feedora.core.version import VERSION
from feedora.digests.jobs import DigestJobs
from feedora.digests.routes import DigestView, unread_digests
from feedora.highlights.routes import highlight_count
from feedora.items import counts
from feedora.items.listing import (
    View,
    decode_key,
    newest_marker,
    stream_scope,
    today_scope,
)
from feedora.trends.routes import unread_trends

router = APIRouter()


class JobProgress(BaseModel):
    name: str
    # Items the loop still has to do, as of its last pass.
    backlog: int
    # Whether its last pass failed: the System link then shows a dot.
    failing: bool


class WritingDigest(BaseModel):
    """The digest being written: the view and id it was asked for."""

    view: DigestView
    id: int | None
    # Its name, which Stop sends.
    job: str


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
    # Every picked article, read or not, as the Picked view lists them.
    picked: int
    # The user's highlights, as the Highlights view lists them.
    highlights: int
    # The digests with a visible article still unread, as their rows show.
    unread_digests: int
    # The current trends with a visible article still unread, for the
    # sidebar's Trending row.
    trending: int
    # Marks the newest article, null before the first one; the list pages carry
    # it too. A list passes back the one it was loaded with as `since`.
    newest: str | None
    # The articles newer than `since`, for the "N new" banner; null without it.
    new: counts.Counts | None
    # Of those, the unread ones of the shown list, `view` and `id`: Mark all as
    # read leaves them. Null without `since` or `view`, or once the list is gone.
    new_unread: int | None
    jobs: list[JobProgress]
    # When Feedora found that its secret key changed, so the AI provider keys
    # stored before must be entered again; null while they can be read.
    secret_changed_at: datetime | None
    # Whether the embedding model differs from the one that made the stored
    # vectors: vector features wait for `feedora reset-embeddings`.
    embedding_model_changed: bool
    # What is free on the disk of the data folder, when it is little; else null.
    low_disk_free: int | None
    # The pending topic suggestions, for the sidebar's Suggest topics row;
    # null while no text model is set up, which hides the row.
    topic_suggestions: int | None
    # The signed-in browser: absent hides it everywhere, unreachable is a
    # System page notice.
    browser: Availability
    # The digest being written, which a page opened meanwhile joins; null
    # while none is.
    writing_digest: WritingDigest | None


@router.get("/status")
async def status(
    request: Request,
    session: SignedIn,
    since: Annotated[str | None, Query(max_length=200)] = None,
    view: View | None = None,
    id: RowId | None = None,
) -> Status:
    after = decode_key(since, "since") if since else None
    # The counts grow with the archive: on a read thread.
    read = await request.app.state.db.reads.run_archive(
        _read, session.user_id, after, view, id
    )
    (
        unread,
        starred,
        picked,
        highlights,
        digests,
        trending,
        newest,
        new,
        new_unread,
        changed,
        suggestions,
    ) = read
    return Status(
        version=VERSION,
        time_zone=app_time_zone(
            request.app.state.db.reader, request.app.state.config
        ).key,
        time_zone_from_env=request.app.state.config.tz is not None,
        unread=unread,
        starred=starred,
        picked=picked,
        highlights=highlights,
        unread_digests=digests,
        trending=trending,
        newest=newest,
        new=new,
        new_unread=new_unread,
        jobs=[
            JobProgress(name=job.name, backlog=job.backlog, failing=job.failing)
            for job in request.app.state.jobs.jobs
        ],
        secret_changed_at=changed,
        embedding_model_changed=request.app.state.embeddings.paused,
        low_disk_free=low_free_bytes(request.app.state.config.data_dir),
        topic_suggestions=suggestions,
        browser=Availability.SIGNING_IN
        if request.app.state.sign_ins.open is not None
        else request.app.state.browser.availability,
        writing_digest=_writing(request.app.state.digest_jobs, session.user_id),
    )


def _writing(jobs: DigestJobs, user_id: int) -> WritingDigest | None:
    job = jobs.running(user_id)
    if job is None:
        return None
    return WritingDigest.model_validate(
        {"view": job.choice.view, "id": job.choice.id, "job": job.name}
    )


def _read(
    db: sqlite3.Connection,
    user_id: int,
    after: tuple[str, int] | None,
    view: View | None,
    view_id: int | None,
):
    today = stream_scope(db, today_scope(datetime.now(UTC)))
    return (
        counts.unread_counts(db, user_id, today),
        counts.starred_count(db, user_id),
        counts.picked_count(db, user_id),
        highlight_count(db, user_id),
        unread_digests(db, user_id),
        unread_trends(db, user_id),
        newest_marker(db),
        counts.new_counts(db, user_id, after, today) if after else None,
        counts.new_unread_count(db, user_id, after, view, view_id)
        if after and view
        else None,
        secret_changed_at(db),
        _pending_suggestions(db, user_id),
    )


def _pending_suggestions(db: sqlite3.Connection, user_id: int) -> int | None:
    has_model = db.execute(
        "SELECT 1 FROM ai_models m JOIN providers p ON p.id = m.provider_id"
        " WHERE m.kind = 'text' AND m.model IS NOT NULL"
    ).fetchone()
    if has_model is None:
        return None
    return db.execute(
        "SELECT count(*) FROM topic_suggestions"
        " WHERE user_id = ? AND status = 'pending'",
        (user_id,),
    ).fetchone()[0]
