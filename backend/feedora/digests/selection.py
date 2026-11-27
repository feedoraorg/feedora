"""What a digest covers: the user's unread, visible articles of the Stream or
one source, listed (the date their rows show) in the last days, one per story,
in Top order, the best `DIGEST_STORIES`."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from feedora.ai.tasks import DIGEST_STORIES, DigestStory
from feedora.core.db import db_time
from feedora.items.listing import Scope, View, score_join, sources_of, view_sql
from feedora.items.storage import decompress


@dataclass(frozen=True)
class Selection:
    articles: int
    """The unread articles found, several in a story counted each."""
    stories: list[DigestStory]
    """The best `DIGEST_STORIES` stories they make, in Top order, with their
    texts."""
    found: int
    """The stories they make, those past `DIGEST_STORIES` counted too."""


def select(
    db: sqlite3.Connection,
    user_id: int,
    source_id: int | None,
    days: int,
    now: datetime,
) -> Selection:
    """Each story is its best-ranked article found: scored before unscored,
    then by (score, id), the unscored by (listed_at, id), as Top orders them."""
    view, scope = View.STREAM, Scope(source=source_id)
    if source_id is not None:
        view = View.SOURCE
    _, _, join, where = view_sql(view, scope, unread=True)
    where.append("i.listed_at >= :since")
    rows = db.execute(
        "SELECT i.id, i.title, coalesce(i.cluster_id, i.id),"
        " coalesce(i.published_at, i.first_seen_at)"
        f" FROM items i {join}{score_join()} WHERE {' AND '.join(where)}"
        " ORDER BY sc.score IS NULL, sc.score DESC,"
        " CASE WHEN sc.score IS NULL THEN i.listed_at END DESC, i.id DESC",
        {
            "user": user_id,
            **scope.bound(),
            "since": db_time(now - timedelta(days=days)),
        },
    ).fetchall()
    best: dict[int, tuple] = {}
    for row in rows:
        best.setdefault(row[2], row)
    picked = list(best.values())[:DIGEST_STORIES]
    ids = [row[0] for row in picked]
    sources = sources_of(db, ids)
    texts = dict(
        db.execute(
            "SELECT item_id, content_md_z FROM item_texts"
            f" WHERE item_id IN ({','.join('?' * len(ids))})"
            " AND content_md_z IS NOT NULL",
            ids,
        )
    )
    stories = [
        DigestStory(
            item_id=item_id,
            title=title,
            sources=[source.title for source in sources.get(item_id, [])],
            date=date[:10],
            text=decompress(texts[item_id]) if item_id in texts else None,
        )
        for item_id, title, _, date in picked
    ]
    return Selection(len(rows), stories, len(best))
