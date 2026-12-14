"""The list of trends and a trend's name (product §5 Trending, architecture
§10.6). A trend's articles are listed by `view=trend&id=N` of the item lists."""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time
from feedora.core.problems import Problem
from feedora.items.listing import MAX_ID

router = APIRouter()

NEW = timedelta(hours=24)
"""How long a trend is labelled New after it was first found."""

TrendId = Annotated[int, Path(ge=1, le=MAX_ID)]

# Its lead story's title, else its earliest article's (the lead was deleted).
_NAME = (
    "coalesce((SELECT title FROM items WHERE id = t.lead_item_id),"
    " (SELECT i.title FROM trend_items x JOIN items i ON i.id = x.item_id"
    " WHERE x.trend_id = t.id ORDER BY i.listed_at, i.id LIMIT 1), '')"
)

# One of its articles is visible and unread by :user.
_UNREAD = (
    "EXISTS (SELECT 1 FROM trend_items x JOIN items i ON i.id = x.item_id"
    " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
    " WHERE x.trend_id = t.id AND i.hidden_at IS NULL AND s.read_at IS NULL)"
)


class TrendRow(BaseModel):
    id: int
    # Its lead story's title.
    name: str
    articles: int
    sources: int
    # When its earliest article was listed, as rows show it; null without one.
    first_listed_at: str | None
    # First found in the last 24 hours.
    new: bool
    # One of its articles is visible and unread.
    unread: bool


class Trends(BaseModel):
    # False while vector features are paused or no article has a vector yet:
    # Trending then says it needs the local AI model.
    ready: bool
    # The current trends, strongest first.
    trends: list[TrendRow]


class Trend(BaseModel):
    id: int
    name: str
    # It left Trending; its list stays for 7 days.
    ended: bool


@router.get("/trends")
async def list_trends(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> Trends:
    embeddings = request.app.state.embeddings
    ready = not embeddings.paused and len(embeddings.vectors) > 0
    rows = await request.app.state.db.reads.run(
        current_trends, session.user_id, datetime.now(UTC)
    )
    return Trends(ready=ready, trends=rows)


def current_trends(
    db: sqlite3.Connection, user_id: int, now: datetime
) -> list[TrendRow]:
    rows = db.execute(
        f"SELECT t.id, {_NAME}, t.articles, t.sources,"
        " (SELECT min(i.listed_at) FROM trend_items x JOIN items i"
        " ON i.id = x.item_id WHERE x.trend_id = t.id),"
        f" t.first_seen_at >= :new, {_UNREAD}"
        " FROM trends t WHERE t.ended_at IS NULL ORDER BY t.score DESC, t.id",
        {"user": user_id, "new": db_time(now - NEW)},
    )
    return [
        TrendRow(
            id=trend_id,
            name=name,
            articles=articles,
            sources=sources,
            first_listed_at=first,
            new=bool(new),
            unread=bool(unread),
        )
        for trend_id, name, articles, sources, first, new, unread in rows
    ]


@router.get("/trends/{trend_id}")
async def get_trend(
    trend_id: TrendId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Trend:
    row = request.app.state.db.reader.execute(
        f"SELECT {_NAME}, t.ended_at IS NOT NULL FROM trends t WHERE t.id = ?",
        (trend_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This trend doesn't exist.")
    return Trend(id=trend_id, name=row[0], ended=bool(row[1]))


def unread_trends(db: sqlite3.Connection, user_id: int) -> int:
    """The current trends with an unread article, for the sidebar."""
    [count] = db.execute(
        f"SELECT count(*) FROM trends t WHERE t.ended_at IS NULL AND {_UNREAD}",
        {"user": user_id},
    ).fetchone()
    return count
