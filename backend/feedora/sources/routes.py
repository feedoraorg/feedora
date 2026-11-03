"""`/api/sources`: preview a pasted URL, add it as a source, list the sources,
and fetch them now.

Preview and add run the same kind detection and one fetch. Nothing is stored
before Add, and Add stores no articles: the fetch loop takes a new source first,
and its first fetch imports what the feed holds then, through the filters.
"""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time
from feedora.core.http import mask_url
from feedora.core.problems import Problem
from feedora.items.storage import Entry
from feedora.sources.fetching import schedule_now
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    SourceError,
    SourceKind,
    SourceUnreachable,
    UnsupportedUrl,
)
from feedora.sources.registry import kind_for

router = APIRouter(prefix="/sources")
HEADLINES = 5
# Longer than any feed address; a bound on what is read.
MAX_URL_LENGTH = 4096

SourceStatus = Literal["active", "paused", "gone"]


class Pasted(BaseModel):
    url: str = Field(max_length=MAX_URL_LENGTH)


class Headline(BaseModel):
    title: str
    url: str
    published_at: str | None


class SourcePreview(BaseModel):
    kind: Kind
    # The URL to add: the feed found, which for a page differs from the one
    # pasted. Unmasked, as it echoes the user's own input.
    url: str
    title: str
    # The feed's own icon, else null: the frontend shows `default_icon`.
    icon_url: str | None
    default_icon: str
    # The newest entries, newest first.
    headlines: list[Headline]


class FeedChoice(BaseModel):
    url: str
    title: str | None


class Preview(BaseModel):
    # One of the two is set: the source, or the feeds of a page that links to
    # several, to pick from and preview in turn.
    source: SourcePreview | None
    feeds: list[FeedChoice]


class Source(BaseModel):
    id: int
    kind: Kind
    # Masked: credentials in the URL are never sent back.
    url: str
    # The custom name if set, else the feed's title.
    title: str
    status: SourceStatus
    unread: int
    # Since when every fetch has failed, and the last failure.
    error_since: str | None
    last_error: str | None


@router.post("/preview")
async def preview(
    body: Pasted, request: Request, _: Annotated[Session, Depends(require_session)]
) -> Preview:
    """What adding the pasted URL would give. Stores nothing."""
    found = await _discover(request, body.url.strip())
    if isinstance(found, list):
        return Preview(
            source=None, feeds=[FeedChoice(url=f.url, title=f.title) for f in found]
        )
    kind, feed = found
    return Preview(
        source=SourcePreview(
            kind=kind.name,
            url=feed.url,
            title=feed.title,
            icon_url=feed.icon_url,
            default_icon=kind.default_icon,
            headlines=[_headline(e) for e in _newest(feed.entries)],
        ),
        feeds=[],
    )


@router.post("", status_code=201)
async def add(
    body: Pasted,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Source:
    """Add the URL as a source, checked again by the same fetch as preview."""
    found = await _discover(request, body.url.strip())
    if isinstance(found, list):
        raise Problem(
            422, "several_feeds", "This page links to several feeds: pick one."
        )
    kind, feed = found
    db = request.app.state.db.writer
    now = db_time(datetime.now(UTC))
    # No await since `_discover` checked the feed is no source yet, so no other
    # request can add it in between.
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, next_fetch_at, created_at)"
        " VALUES (?, ?, ?, ?, ?) RETURNING id",
        (kind.name, feed.url, feed.title, now, now),
    ).fetchone()
    request.app.state.fetch_job.wake()
    [source] = _sources(db, session.user_id, source_id)
    return source


@router.post("/refresh", status_code=204)
async def refresh(request: Request) -> None:
    """Refresh all: fetch every active source now, except those fetched in the
    last 2 minutes."""
    schedule_now(request.app.state.db.writer, datetime.now(UTC))
    request.app.state.fetch_job.wake()


@router.post("/{source_id}/fetch", status_code=204)
async def fetch_now(source_id: int, request: Request) -> None:
    """Fetch now: the source is fetched at once, unless it is paused or gone, or
    was fetched in the last 2 minutes."""
    db = request.app.state.db.writer
    if not db.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone():
        raise Problem(404, "not_found", "This source doesn't exist.")
    schedule_now(db, datetime.now(UTC), source_id)
    request.app.state.fetch_job.wake()


@router.get("")
async def list_sources(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[Source]:
    """Every source, by name."""
    return _sources(request.app.state.db.reader, session.user_id)


async def _discover(
    request: Request, url: str
) -> tuple[SourceKind, Feed] | list[FeedLink]:
    """The source a pasted URL leads to, or the feeds to pick from. Raises the
    problem the frontend shows."""
    db = request.app.state.db.reader
    try:
        kind = kind_for(url)
        # Before fetching: a source already added needs no fetch to be refused.
        _refuse_existing(db, kind, url)
        found = await kind.discover(request.app.state.fetcher, url)
        if isinstance(found, Feed):
            _refuse_existing(db, kind, found.url)
            return kind, found
    except UnsupportedUrl as error:
        raise Problem(422, "unsupported_url", str(error)) from error
    except SourceUnreachable as error:
        raise Problem(502, "source_unreachable", str(error)) from error
    except SourceError as error:  # NoFeedFound, NotAFeed
        raise Problem(422, "no_feed_found", str(error)) from error
    return found


def _refuse_existing(db: sqlite3.Connection, kind: SourceKind, url: str) -> None:
    """Raises `source_exists` when a source of this kind reads the same source.
    Sources are few, so each stored URL's key is computed here."""
    key = kind.source_key(url)
    rows = db.execute("SELECT url FROM sources WHERE kind = ?", (kind.name,))
    for [stored] in rows:
        try:
            same = kind.source_key(stored) == key
        except SourceError:
            # A stored URL that no longer maps to a source, after an update.
            continue
        if same:
            raise Problem(409, "source_exists", "This is already a source.")


def _newest(entries: tuple[Entry, ...]) -> list[Entry]:
    """Newest first; undated entries keep their place in the feed, after them."""
    undated = datetime.min.replace(tzinfo=UTC)
    dated = sorted(entries, key=lambda e: e.published_at or undated, reverse=True)
    return dated[:HEADLINES]


def _headline(entry: Entry) -> Headline:
    published = entry.published_at
    return Headline(
        title=entry.title,
        url=entry.url,
        published_at=db_time(published) if published else None,
    )


def _sources(
    db: sqlite3.Connection, user_id: int, source_id: int | None = None
) -> list[Source]:
    rows = db.execute(
        "SELECT s.id, s.kind, s.url, coalesce(s.custom_title, s.title), s.status,"
        " (SELECT count(DISTINCT a.item_id) FROM item_sources a"
        "  LEFT JOIN item_state st ON st.item_id = a.item_id AND st.user_id = :user"
        "  WHERE a.source_id = s.id AND st.read_at IS NULL"
        "  AND a.item_id NOT IN (SELECT id FROM items WHERE hidden_at IS NOT NULL)),"
        " s.error_since, s.last_error"
        " FROM sources s WHERE :id IS NULL OR s.id = :id"
        " ORDER BY coalesce(s.custom_title, s.title) COLLATE NOCASE, s.id",
        {"user": user_id, "id": source_id},
    )
    return [
        Source(
            id=id,
            kind=kind,
            url=mask_url(url),
            title=title,
            status=status,
            unread=unread,
            error_since=error_since,
            last_error=last_error,
        )
        for id, kind, url, title, status, unread, error_since, last_error in rows
    ]
