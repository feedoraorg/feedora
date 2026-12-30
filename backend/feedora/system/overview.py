# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /api/system`: what the System page shows besides the database, the
version and the notices, which come from `/api/database` and `/api/status`."""

import sqlite3
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora.ai.auto_summaries import LIMIT_PERIOD
from feedora.ai.tasks.articles import SUMMARY
from feedora.ai.usage import PromptVersion, prompt_versions
from feedora.core.db import db_time
from feedora.core.jobs import Job
from feedora.core.logging import recent_problems
from feedora.core.settings import AUTO_SUMMARY_JOB
from feedora.embeddings.download import license_notice
from feedora.embeddings.state import model_spec
from feedora.sources.kinds import SOURCE_ORDER

router = APIRouter()


class SourceFetches(BaseModel):
    """The fetch side of a source; the source list has its name, state and
    last error."""

    id: int
    # When the source was last fetched, successfully or not; null before its
    # first fetch.
    last_fetch_at: str | None
    # Its articles, hidden ones left out.
    articles: int
    # Whether its site is asked as a browser: one that refuses Feedora's name,
    # or one without a feed.
    as_browser: bool


class LoopError(BaseModel):
    at: datetime
    # The exception's type, e.g. `OperationalError`; its message is on stdout.
    error: str
    # What went wrong, in English, when Feedora can tell: why the embedding model
    # can't be used.
    detail: str | None


class Loop(BaseModel):
    name: str
    # When a pass last succeeded, even one that found nothing to do.
    last_run: datetime | None
    # Kept after later successful passes, with its time.
    last_error: LoopError | None
    # Whether the last pass failed.
    failing: bool
    # Items still to do, as of the last successful pass.
    backlog: int


class RecentProblem(BaseModel):
    time: datetime
    level: str
    module: str
    message: str
    fields: dict[str, str]
    error: str | None


class EmbeddingModel(BaseModel):
    name: str
    # The folder FEEDORA_EMBEDDING_MODEL names; null for the built-in model.
    folder: str | None
    # The built-in model's license notice, in English; null for another model.
    license: str | None
    # The articles with a vector.
    vectors: int


class AutoSummaryPause(BaseModel):
    # The provider's error that paused them, until the text model or its
    # provider changes, or Resume (automatic summaries only).
    code: str
    detail: str


class AutoSummaries(BaseModel):
    paused: AutoSummaryPause | None
    # When the daily limit lets the next call go, while it holds them.
    limited_until: datetime | None
    # The sources with Summarize new articles automatically on: none, off.
    sources: int
    # The summaries written in the last 24 hours, which the daily limit counts.
    written: int
    # The articles of the last 7 days of those sources the last pass left out,
    # per rule: read, failed (an answer cut short or empty), summarized,
    # same_story, too_short, too_long.
    skipped: dict[str, int]


class TopicSuggestionsJob(BaseModel):
    # The provider's error that paused automatic topic suggestions, until the
    # text model or its provider changes.
    paused: AutoSummaryPause | None


class SystemOverview(BaseModel):
    # In the source list's order: by name.
    sources: list[SourceFetches]
    loops: list[Loop]
    # The last WARNING+ records since Feedora started, newest first.
    problems: list[RecentProblem]
    # Each AI task's current prompt version.
    prompts: list[PromptVersion]
    embedding_model: EmbeddingModel
    auto_summaries: AutoSummaries
    topic_suggestions: TopicSuggestionsJob
    # When the server started: "Running since".
    started_at: datetime


@router.get("/system")
async def system_overview(request: Request) -> SystemOverview:
    # The article counts grow with the archive: on a read thread.
    rows = await request.app.state.db.reads.run_archive(_source_rows)
    return SystemOverview(
        sources=[
            SourceFetches(
                id=id,
                last_fetch_at=last_fetch_at,
                articles=articles,
                as_browser=bool(as_browser),
            )
            for id, last_fetch_at, as_browser, articles in rows
        ],
        loops=[_loop(job) for job in request.app.state.jobs.jobs],
        problems=[
            RecentProblem(
                time=p.time,
                level=p.level,
                module=p.module,
                message=p.message,
                fields=p.fields,
                error=p.error,
            )
            for p in reversed(recent_problems.problems())
        ],
        prompts=prompt_versions(request.app.state.db.reader),
        embedding_model=_embedding_model(request),
        auto_summaries=_auto_summaries(request),
        topic_suggestions=_topic_suggestions(request),
        started_at=request.app.state.started_at,
    )


def _source_rows(db: sqlite3.Connection) -> list[tuple]:
    return db.execute(
        "SELECT s.id, s.last_fetch_at, s.as_browser,"
        " (SELECT count(DISTINCT a.item_id) FROM item_sources a"
        "  JOIN items i ON i.id = a.item_id"
        "  WHERE a.source_id = s.id AND i.hidden_at IS NULL)"
        " FROM sources s"
        f" ORDER BY {SOURCE_ORDER}"
    ).fetchall()


def _embedding_model(request: Request) -> EmbeddingModel:
    config = request.app.state.config
    folder = config.embedding_model
    return EmbeddingModel(
        name=model_spec(config).name,
        folder=None if folder is None else str(folder),
        license=license_notice().strip() if folder is None else None,
        vectors=len(request.app.state.embeddings.vectors),
    )


def _auto_summaries(request: Request) -> AutoSummaries:
    loop = request.app.state.auto_summaries
    paused = loop.paused
    db = request.app.state.db.reader
    [sources] = db.execute(
        "SELECT count(*) FROM sources WHERE auto_summaries"
    ).fetchone()
    [written] = db.execute(
        "SELECT count(*) FROM llm_usage WHERE automatic AND task = ?"
        " AND created_at > ?",
        (SUMMARY.name, db_time(datetime.now(UTC) - LIMIT_PERIOD)),
    ).fetchone()
    return AutoSummaries(
        paused=None
        if paused is None
        else AutoSummaryPause(code=paused.code, detail=paused.detail),
        limited_until=loop.limited_until,
        sources=sources,
        written=written,
        skipped=loop.skipped,
    )


@router.post("/system/auto-summaries/resume", status_code=204)
async def resume_auto_summaries(request: Request) -> None:
    """Resume on the System page: a pause of automatic summaries ends, as
    after a topped-up credit, and the articles left out are tried again."""
    request.app.state.auto_summaries.resume()
    request.app.state.jobs.wake(AUTO_SUMMARY_JOB)


def _topic_suggestions(request: Request) -> TopicSuggestionsJob:
    paused = request.app.state.topic_suggest.paused
    return TopicSuggestionsJob(
        paused=None
        if paused is None
        else AutoSummaryPause(code=paused.code, detail=paused.detail)
    )


def _loop(job: Job) -> Loop:
    error = job.last_error
    return Loop(
        name=job.name,
        last_run=job.last_run,
        last_error=LoopError(at=error.at, error=error.error, detail=error.detail)
        if error
        else None,
        failing=job.failing,
        backlog=job.backlog,
    )
