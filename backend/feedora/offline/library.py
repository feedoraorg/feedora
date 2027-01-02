# SPDX-License-Identifier: AGPL-3.0-only

"""What a device keeps to read without Feedora: `GET /api/offline`, the list of
the articles, and `GET /api/offline/articles`, their contents.

The list is always whole: the device replaces its own with it, then asks for
the articles it lacks or whose `version` changed.
"""

import asyncio
import hashlib
import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from feedora.ai.language import output_language
from feedora.auth.sessions import SignedIn
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.core.version import VERSION
from feedora.items.listing import (
    ROW_COLUMNS,
    ItemRow,
    item_row,
    newest_marker,
    score_join,
    sources_of,
    story_others_of,
)
from feedora.items.pictures import pictures_of
from feedora.items.reader import Feedback, Item, find_item

router = APIRouter()

# The newest articles kept, by the date lists sort by, read or not.
NEWEST = 500
# The last starred kept, and the last picked.
MARKED = 200
# The articles asked for at once.
MAX_ARTICLES = 50


class OfflineRow(ItemRow):
    """A list row, with what the device needs to list, sort and filter it."""

    # Its story, by the id of the story's first member; null while unmatched.
    story: int | None
    # Its place in Top, null for an article without a score.
    score: float | None
    topics: list[int]
    feedback: Feedback | None
    starred_at: str | None
    picked_at: str | None
    # Changes when what the reader shows of it does, but for its state.
    version: str


class OfflineList(BaseModel):
    # Newest first.
    items: list[OfflineRow]
    # The newest article, as a list's (ItemPage).
    newest: str | None


class OfflineArticles(BaseModel):
    """In the order asked for, without those that don't exist any more."""

    items: list[Item]


@router.get("/offline")
async def offline_list(request: Request, session: SignedIn) -> OfflineList:
    """The articles to keep: the newest, the last starred and the last picked."""
    return await request.app.state.db.reads.run(_kept, session.user_id)


def _kept(db: sqlite3.Connection, user_id: int) -> OfflineList:
    """`offline_list`'s reads, on a read thread."""
    rows = db.execute(
        "WITH kept (id) AS ("
        " SELECT id FROM (SELECT id FROM items WHERE hidden_at IS NULL"
        "  ORDER BY listed_at DESC, id DESC LIMIT :newest)"
        f" UNION {_last_marked('starred_at')} UNION {_last_marked('picked_at')})"
        f" SELECT {ROW_COLUMNS}, i.cluster_id, sc.score, s.feedback, s.starred_at,"
        " s.picked_at"
        " FROM kept JOIN items i ON i.id = kept.id"
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        f"{score_join()} ORDER BY i.listed_at DESC, i.id DESC",
        {"user": user_id, "newest": NEWEST, "marked": MARKED},
    ).fetchall()
    ids = [row[0] for row in rows]
    sources, more, pictures = (
        sources_of(db, ids),
        story_others_of(db, ids),
        pictures_of(db, ids),
    )
    topics = _topics_of(db, user_id, ids)
    versions = _versions_of(db, user_id, ids)
    items = []
    for row in rows:
        item_id = row[0]
        shown = item_row(
            row, sources.get(item_id, []), more.get(item_id, 0), pictures.get(item_id)
        )
        story, score, feedback, starred_at, picked_at = row[11:]
        items.append(
            OfflineRow(
                **dict(shown),
                story=story,
                score=score,
                topics=topics.get(item_id, []),
                feedback=feedback,
                starred_at=starred_at,
                picked_at=picked_at,
                version=versions[item_id],
            )
        )
    return OfflineList(items=items, newest=newest_marker(db))


def _last_marked(column: str) -> str:
    return (
        "SELECT item_id FROM (SELECT s.item_id FROM item_state s"
        " JOIN items i ON i.id = s.item_id"
        f" WHERE s.user_id = :user AND s.{column} IS NOT NULL AND i.hidden_at IS NULL"
        f" ORDER BY s.{column} DESC, s.item_id DESC LIMIT :marked)"
    )


def _topics_of(
    db: sqlite3.Connection, user_id: int, item_ids: list[int]
) -> dict[int, list[int]]:
    topics: dict[int, list[int]] = {}
    for item_id, topic_id in db.execute(
        "SELECT it.item_id, it.topic_id FROM item_topics it"
        " JOIN topics t ON t.id = it.topic_id AND t.user_id = ?"
        " WHERE it.item_id IN (SELECT value FROM json_each(?))"
        " ORDER BY it.item_id, it.topic_id",
        (user_id, json.dumps(item_ids)),
    ):
        topics.setdefault(item_id, []).append(topic_id)
    return topics


# The marks of what `find_item` reads, for one article `i`: a text's hash, a
# summary's time… rather than the contents, so that no text is read.
_MARKS = (
    "i.first_seen_at, i.title, i.url, i.author, i.published_at, i.listed_at,"
    " i.text_hash, i.content_from, i.text_removed_at, i.page_blocked, i.page_tries > 0,"
    " i.lang, i.media_url, i.media_type, i.media_seconds,"
    " (SELECT json_group_array(json_array(s.id, coalesce(s.custom_title, s.title),"
    "  s.text_from, a.comments_url)) FROM item_sources a"
    "  JOIN sources s ON s.id = a.source_id WHERE a.item_id = i.id),"
    " (SELECT json_group_array(json_array(kind, created_at)) FROM summaries"
    "  WHERE item_id = i.id),"
    " (SELECT json_group_array(json_array(lang, created_at)) FROM translations"
    "  WHERE item_id = i.id),"
    " (SELECT json_group_array(json_array(id, updated_at)) FROM highlights"
    "  WHERE item_id = i.id AND user_id = :user),"
    " (SELECT json_group_array(json_array(t.id, t.name, it.source))"
    "  FROM item_topics it JOIN topics t ON t.id = it.topic_id"
    "  WHERE it.item_id = i.id AND t.user_id = :user),"
    " (SELECT json_group_array(json_array(m.id, m.title)) FROM items m"
    "  WHERE m.cluster_id = i.cluster_id AND m.id != i.id AND m.hidden_at IS NULL)"
)


def _versions_of(
    db: sqlite3.Connection, user_id: int, item_ids: list[int]
) -> dict[int, str]:
    # A new Feedora may answer with other fields; the summaries are flagged by
    # the AI output language and the level of detail.
    common = [VERSION, output_language(db, user_id).tag, summary_detail(db)]
    rows = db.execute(
        f"SELECT i.id, {_MARKS} FROM items i"
        " WHERE i.id IN (SELECT value FROM json_each(:ids))",
        {"user": user_id, "ids": json.dumps(item_ids)},
    )
    return {
        item_id: hashlib.sha256(json.dumps([*common, *marks]).encode()).hexdigest()[:16]
        for item_id, *marks in rows
    }


@router.get("/offline/articles")
async def offline_articles(
    request: Request,
    session: SignedIn,
    ids: Annotated[
        str, Query(pattern=rf"^[0-9]{{1,18}}(,[0-9]{{1,18}}){{0,{MAX_ARTICLES - 1}}}$")
    ],
) -> OfflineArticles:
    """The articles with these ids, separated by commas, as the reader gets
    them one by one."""
    state = request.app.state
    items = []
    for item_id in map(int, ids.split(",")):
        try:
            items.append(
                find_item(
                    state.db.reader,
                    state.embeddings.vectors,
                    session.user_id,
                    item_id,
                )
            )
        except Problem:  # Deleted since the list was read.
            continue
        # Each takes as long as a request of its own: the others go between.
        await asyncio.sleep(0)
    return OfflineArticles(items=items)
