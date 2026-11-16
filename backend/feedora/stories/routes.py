"""A story's other members, and "Not the same story" to split a wrong match."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.items.reader import ItemId
from feedora.items.state import check_item
from feedora.stories.matching import leave_story

router = APIRouter()


class StorySource(BaseModel):
    id: int
    title: str


class StoryMember(BaseModel):
    id: int
    title: str
    first_seen_at: str
    read: bool
    # Its appearances, in the order the sources brought it.
    sources: list[StorySource]


class Story(BaseModel):
    # The story's other visible members, first seen first; empty for an
    # article alone in its story.
    members: list[StoryMember]


class LeftStory(BaseModel):
    # False when it was read only because its story was opened.
    read: bool


@router.get("/items/{item_id}/story")
async def get_story(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Story:
    """The other articles of the article's story, with their sources."""
    db = request.app.state.db.reader
    check_item(db, item_id)
    members = db.execute(
        "SELECT m.id, m.title, m.first_seen_at, s.read_at IS NOT NULL"
        " FROM items i JOIN items m ON m.cluster_id = i.cluster_id"
        " LEFT JOIN item_state s ON s.item_id = m.id AND s.user_id = ?"
        " WHERE i.id = ? AND m.id != i.id AND m.hidden_at IS NULL"
        " ORDER BY m.first_seen_at, m.id",
        (session.user_id, item_id),
    ).fetchall()
    return Story(
        members=[
            StoryMember(
                id=member_id,
                title=title,
                first_seen_at=first_seen_at,
                read=bool(read),
                sources=_sources(db, member_id),
            )
            for member_id, title, first_seen_at, read in members
        ]
    )


@router.post("/items/{item_id}/not-same-story")
async def not_same_story(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> LeftStory:
    """Gives the article a story of its own. If it was read only because its
    story was opened, it becomes unread again."""
    db = request.app.state.db.writer
    with transaction(db):
        check_item(db, item_id)
        leave_story(db, item_id)
        db.execute(
            "UPDATE item_state SET read_at = NULL, read_via = NULL"
            " WHERE user_id = ? AND item_id = ? AND read_via = 'cluster'",
            (session.user_id, item_id),
        )
        [read] = db.execute(
            "SELECT EXISTS (SELECT 1 FROM item_state WHERE user_id = ?"
            " AND item_id = ? AND read_at IS NOT NULL)",
            (session.user_id, item_id),
        ).fetchone()
    return LeftStory(read=bool(read))


def _sources(db: sqlite3.Connection, item_id: int) -> list[StorySource]:
    return [
        StorySource(id=source_id, title=title)
        for source_id, title in db.execute(
            "SELECT s.id, coalesce(s.custom_title, s.title)"
            " FROM item_sources a JOIN sources s ON s.id = a.source_id"
            " WHERE a.item_id = ? ORDER BY a.first_seen_at, s.id",
            (item_id,),
        )
    ]
