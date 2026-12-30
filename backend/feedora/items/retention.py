# SPDX-License-Identifier: AGPL-3.0-only

"""Keep article text: housekeeping removes the text of old read articles, with
everything made from it, after the period the setting gives.

An article is removed once first seen before the period, read by every user,
starred, picked or highlighted by none, out of Saved pages and not hidden (the
hidden purge deletes those). Its text, feed copy, search text, summaries,
translations, chats, vector, model tags and scores go; the row stays, with its
title, link, appearances and state, so that a feed still listing it finds it
known rather than new, and title search still finds it. `content_from` stays,
so the extract loop never picks it up again. Re-fetch article brings the text back
(items/extraction.py `write_text` clears `text_removed_at`).
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, BeforeValidator

from feedora.auth.sessions import require_session
from feedora.core.db import db_time, transaction
from feedora.core.settings import KeepTextDays
from feedora.items.search_index import index_text

router = APIRouter(dependencies=[Depends(require_session)])

# The ids of the articles whose text goes, given the cutoff time.
_REMOVABLE = (
    "SELECT i.id FROM items i"
    " WHERE i.first_seen_at < ? AND i.text_removed_at IS NULL"
    " AND i.content_from IS NOT NULL AND i.hidden_at IS NULL"
    # Unread, starred or picked by any user: kept.
    " AND NOT EXISTS (SELECT 1 FROM users u"
    "  LEFT JOIN item_state s ON s.user_id = u.id AND s.item_id = i.id"
    "  WHERE s.read_at IS NULL OR s.starred_at IS NOT NULL"
    "  OR s.picked_at IS NOT NULL)"
    # Highlighted by any user: kept, as starred.
    " AND NOT EXISTS (SELECT 1 FROM highlights h WHERE h.item_id = i.id)"
    " AND NOT EXISTS (SELECT 1 FROM item_sources a"
    "  JOIN sources src ON src.id = a.source_id"
    "  WHERE a.item_id = i.id AND src.kind = 'pages')"
)


class TextRemoval(BaseModel):
    """What a period would remove now."""

    articles: int
    summaries: int
    translations: int
    chats: int


def cutoff(now: datetime, days: int) -> str:
    return db_time(now - timedelta(days=days))


def text_removal(db: sqlite3.Connection, now: datetime, days: int) -> TextRemoval:
    """What removing the text older than `days` would remove now."""
    # Listed once for the four counts: each article takes several lookups.
    articles, summaries, translations, chats = db.execute(
        f"WITH removable (id) AS MATERIALIZED ({_REMOVABLE})"
        " SELECT (SELECT count(*) FROM removable), "
        + ", ".join(
            f"(SELECT count(*) FROM {table}"
            " WHERE item_id IN (SELECT id FROM removable))"
            for table in ("summaries", "translations", "chats")
        ),
        (cutoff(now, days),),
    ).fetchone()
    return TextRemoval(
        articles=articles, summaries=summaries, translations=translations, chats=chats
    )


def remove_old_texts(db: sqlite3.Connection, now: datetime, days: int) -> int:
    """Remove the text older than `days`, with its search text, summaries,
    translations, chats, list picture, vector, scores and model topic tags, in one
    transaction on the writer. How many articles lost theirs."""
    if not days:
        return 0
    with transaction(db):
        # Listed once for every statement below; a failure rolls it back too.
        db.execute("CREATE TEMP TABLE removable (id INTEGER PRIMARY KEY)")
        count = db.execute(
            f"INSERT INTO removable {_REMOVABLE}", (cutoff(now, days),)
        ).rowcount
        if count:
            _remove_texts(db, now)
        db.execute("DROP TABLE removable")
    return count


def _remove_texts(db: sqlite3.Connection, now: datetime) -> None:
    """Removes the texts of the articles in `removable`."""
    listed = "(SELECT id FROM removable)"
    # The scores were made from the vector.
    for table in (
        "summaries",
        "translations",
        "chats",
        "item_pictures",
        "embeddings",
        "item_scores",
    ):
        db.execute(f"DELETE FROM {table} WHERE item_id IN {listed}")
    # The user's own tags stay, as labels.
    db.execute(
        f"DELETE FROM item_topics WHERE source = 'model' AND item_id IN {listed}"
    )
    # A contentless-delete table updates all its columns at once.
    titles = db.execute(f"SELECT title, id FROM items WHERE id IN {listed}").fetchall()
    db.executemany(
        "UPDATE items_fts SET title = ?, content = '' WHERE rowid = ?",
        ((index_text(title), item_id) for title, item_id in titles),
    )
    db.execute(f"DELETE FROM item_texts WHERE item_id IN {listed}")
    db.execute(
        # No text, no length: the ranking's title-only flag reads it.
        "UPDATE items SET text_removed_at = ?, content_len = NULL"
        f" WHERE id IN {listed}",
        (db_time(now),),
    )


@router.get("/settings/text-removal")
async def get_text_removal(
    # A query string is text, which a Literal of numbers takes only as a number.
    days: Annotated[KeepTextDays, Query(), BeforeValidator(int)],
    request: Request,
) -> TextRemoval:
    """What Keep article text set to `days` would remove tonight, for the
    confirmation; nothing for Forever (0)."""
    if not days:
        return TextRemoval(articles=0, summaries=0, translations=0, chats=0)
    return await request.app.state.db.reads.run_archive(
        text_removal, datetime.now(UTC), days
    )
