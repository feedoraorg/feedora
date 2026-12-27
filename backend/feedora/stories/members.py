# SPDX-License-Identifier: AGPL-3.0-only

"""The other articles of an article's story, as the reader lists them: the
most similar to it first."""

import sqlite3

import numpy as np
from pydantic import BaseModel

from feedora.embeddings.vectors import Vectors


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


def story_members(
    db: sqlite3.Connection, user_id: int, item_id: int, vectors: Vectors
) -> list[StoryMember]:
    """The story's other visible articles, by cosine to the article, highest
    first; those without a vector last, first seen first. Empty for an article
    alone in its story."""
    members = db.execute(
        "SELECT m.id, m.title, m.first_seen_at, s.read_at IS NOT NULL"
        " FROM items i JOIN items m ON m.cluster_id = i.cluster_id"
        " LEFT JOIN item_state s ON s.item_id = m.id AND s.user_id = ?"
        " WHERE i.id = ? AND m.id != i.id AND m.hidden_at IS NULL"
        " ORDER BY m.first_seen_at, m.id",
        (user_id, item_id),
    ).fetchall()
    vector = vectors.get(item_id)

    def cosine(member_id: int) -> float:
        other = vectors.get(member_id)
        if vector is None or other is None:
            return -np.inf
        return float(other @ vector)

    # Stable: equal cosines, and the members without one, stay first seen first.
    members.sort(key=lambda member: -cosine(member[0]))
    return [
        StoryMember(
            id=member_id,
            title=title,
            first_seen_at=first_seen_at,
            read=bool(read),
            sources=sources(db, member_id),
        )
        for member_id, title, first_seen_at, read in members
    ]


def sources(db: sqlite3.Connection, item_id: int) -> list[StorySource]:
    return [
        StorySource(id=source_id, title=title)
        for source_id, title in db.execute(
            "SELECT s.id, coalesce(s.custom_title, s.title)"
            " FROM item_sources a JOIN sources s ON s.id = a.source_id"
            # Once each: a feed can list one article under two entries.
            " WHERE a.item_id = ? GROUP BY s.id ORDER BY min(a.first_seen_at), s.id",
            (item_id,),
        )
    ]
