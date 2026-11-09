"""`/api/sources/stats`: what each source brought in the last 30 days, and what
became of it.

Every figure is about the articles that arrived from the source in the window,
not about what was done in it. An article counts as opened once it has reading
time: read state says little, since Mark all as read marks articles read
unopened and Mark as unread clears how they were read. An article present in
several sources counts for each. Computed on each request: one grouped query,
a few milliseconds at this volume.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, snapshot

router = APIRouter(prefix="/sources")
# The same window as Recently hidden: older hidden articles are purged.
WINDOW_DAYS = 30
# The figures in the query's order.
_FIGURES = (
    "arrived",
    "hidden",
    "opened",
    "read_seconds",
    "liked",
    "disliked",
    "starred",
)
# Only fixed fragments are joined into the SQL.
_SHOWN = "i.hidden_at IS NULL"


class SourceStats(BaseModel):
    id: int
    # The articles that arrived in the window, hidden ones included.
    arrived: int
    # Of these, the ones a filter hid; the figures below count the others.
    hidden: int
    opened: int
    # Their total reading time.
    read_seconds: int
    liked: int
    disliked: int
    starred: int


def now() -> datetime:
    return datetime.now(UTC)


@router.get("/stats")
async def source_stats(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[SourceStats]:
    """Every source's figures for the last 30 days, by id."""
    db = request.app.state.db.reader
    with snapshot(db):
        ids = [id for [id] in db.execute("SELECT id FROM sources ORDER BY id")]
        rows = db.execute(
            "SELECT r.source_id, count(*), count(i.hidden_at),"
            f" count(CASE WHEN {_SHOWN} AND st.read_seconds > 0 THEN 1 END),"
            f" coalesce(sum(CASE WHEN {_SHOWN} THEN st.read_seconds END), 0),"
            f" count(CASE WHEN {_SHOWN} AND st.feedback = 1 THEN 1 END),"
            f" count(CASE WHEN {_SHOWN} AND st.feedback = -1 THEN 1 END),"
            f" count(CASE WHEN {_SHOWN} AND st.starred_at IS NOT NULL THEN 1 END)"
            # An article under two guids in one source is one article.
            " FROM (SELECT DISTINCT source_id, item_id FROM item_sources"
            "  WHERE first_seen_at >= :cutoff) r"
            " JOIN items i ON i.id = r.item_id"
            " LEFT JOIN item_state st ON st.user_id = :user AND st.item_id = r.item_id"
            " GROUP BY r.source_id",
            {
                "cutoff": db_time(now() - timedelta(days=WINDOW_DAYS)),
                "user": session.user_id,
            },
        ).fetchall()
    figures = {source_id: figures for source_id, *figures in rows}
    nothing = [0] * len(_FIGURES)
    return [
        SourceStats(id=id, **dict(zip(_FIGURES, figures.get(id, nothing), strict=True)))
        for id in ids
    ]
