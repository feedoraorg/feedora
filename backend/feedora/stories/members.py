"""The articles of an article's story, as the reader shows them: its lead,
then the articles that joined it."""

import sqlite3

from pydantic import BaseModel


class StorySource(BaseModel):
    id: int
    title: str


class StoryMember(BaseModel):
    id: int
    title: str
    first_seen_at: str
    read: bool
    # The article the story was asked for.
    current: bool
    # Its appearances, in the order the sources brought it.
    sources: list[StorySource]


def story_members(
    db: sqlite3.Connection, user_id: int, item_id: int
) -> list[StoryMember]:
    """The story's visible articles, the article itself included: its first
    member leads, or the earliest visible one when it is hidden, then the
    others first seen first. Empty for an article alone in its story."""
    members = db.execute(
        "SELECT m.id, m.title, m.first_seen_at, s.read_at IS NOT NULL"
        " FROM items i JOIN items m ON m.cluster_id = i.cluster_id"
        " LEFT JOIN item_state s ON s.item_id = m.id AND s.user_id = ?"
        " WHERE i.id = ? AND (m.hidden_at IS NULL OR m.id = i.id)"
        " ORDER BY m.id != m.cluster_id, m.first_seen_at, m.id",
        (user_id, item_id),
    ).fetchall()
    if len(members) < 2:
        return []
    return [
        StoryMember(
            id=member_id,
            title=title,
            first_seen_at=first_seen_at,
            read=bool(read),
            current=member_id == item_id,
            sources=_sources(db, member_id),
        )
        for member_id, title, first_seen_at, read in members
    ]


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
