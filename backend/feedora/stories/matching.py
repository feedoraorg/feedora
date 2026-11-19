"""Story matching (architecture §10.2).

Once embedded, an article is compared with the articles of other sources first
seen and listed (`listed_at`, the publisher's date never later than the
arrival) within 3 days of it that have a vector: a feed's archive arrives at
once, and its old articles shouldn't match today's. It joins the story of the
best of them whose cosine reaches the story threshold, if it also reaches the
story floor against every visible member of that story: otherwise stories
grow link by link, as live blogs chain several events. Without such a story
it starts its own.
An article is matched once: its `cluster_id` is NULL until then, and a vector
made again (its text changed, `feedora reset-embeddings`) leaves its story as
it is, since stories never merge or split by themselves.
"""

import sqlite3
from datetime import UTC, datetime, timedelta

import numpy as np

from feedora.core.db import db_time
from feedora.embeddings.vectors import Vectors

# Set from the maintainer's own stories, where articles about different things
# of one niche reach 0.88 to 0.91, and from a general-news test, where
# different stories often reach 0.92. Real duplicates mostly score 0.93 and
# more.
STORY_THRESHOLD = 0.93
# What the article must reach against every member of the story it joins. At
# 0.91 a general-news test's largest story fell from 26 articles to 9, and 254
# of its 262 grouped articles stayed grouped.
STORY_FLOOR = 0.91
WINDOW = timedelta(days=3)
# The earliest date a window can start from: some feeds date an article 0001-01-01.
_EARLIEST = datetime.min.replace(tzinfo=UTC) + WINDOW

# The articles an article may share a story with: matched, visible, first seen
# and listed within the window and in none of its sources.
_CANDIDATES = (
    "SELECT i.id, i.cluster_id FROM items i"
    " WHERE i.cluster_id IS NOT NULL AND i.hidden_at IS NULL AND i.id != :item"
    " AND i.first_seen_at BETWEEN :start AND :end"
    " AND i.listed_at BETWEEN :listed_start AND :listed_end"
    " AND NOT EXISTS (SELECT 1 FROM item_sources a JOIN item_sources b"
    " ON b.source_id = a.source_id AND b.item_id = :item WHERE a.item_id = i.id)"
)


def join_story(db: sqlite3.Connection, vectors: Vectors, item_id: int) -> None:
    """Puts a newly embedded article in its story, in the caller's transaction.
    Does nothing for an article already matched or without a vector."""
    row = db.execute(
        "SELECT first_seen_at, listed_at FROM items"
        " WHERE id = ? AND cluster_id IS NULL",
        (item_id,),
    ).fetchone()
    vector = vectors.get(item_id)
    if row is None or vector is None:
        return
    seen, listed = (datetime.fromisoformat(value) for value in row)
    clusters = dict(
        db.execute(
            _CANDIDATES,
            {
                "item": item_id,
                "start": db_time(seen - WINDOW),
                "end": db_time(seen + WINDOW),
                "listed_start": db_time(max(listed, _EARLIEST) - WINDOW),
                "listed_end": db_time(listed + WINDOW),
            },
        ).fetchall()
    )
    cluster_id = item_id
    if clusters:
        ids = vectors.ids
        rows = np.flatnonzero(np.isin(ids, np.fromiter(clusters, np.int64)))
        if len(rows):
            cosines = vectors.matrix[rows] @ vector
            tried = set()
            for n in np.argsort(-cosines):
                if not cosines[n] >= STORY_THRESHOLD:
                    break
                story = clusters[int(ids[rows[n]])]
                if story not in tried:
                    tried.add(story)
                    if _close_to_every_member(db, vectors, vector, story):
                        cluster_id = story
                        break
    db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (cluster_id, item_id))


def _close_to_every_member(
    db: sqlite3.Connection, vectors: Vectors, vector: np.ndarray, story: int
) -> bool:
    """Whether the vector reaches STORY_FLOOR against every visible member
    of the story with a finite vector."""
    members = np.array(
        [
            item_id
            for [item_id] in db.execute(
                "SELECT id FROM items WHERE cluster_id = ? AND hidden_at IS NULL",
                (story,),
            )
        ],
        dtype=np.int64,
    )
    _, matrix = vectors.rows(members)
    cosines = matrix @ vector
    return bool((cosines[np.isfinite(cosines)] >= STORY_FLOOR).all())


def leave_story(db: sqlite3.Connection, item_id: int) -> None:
    """Gives the article a story of its own, in the caller's transaction. When
    it was the story's first member, the next one takes the story over."""
    [cluster_id] = db.execute(
        "SELECT cluster_id FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    if cluster_id != item_id:
        db.execute("UPDATE items SET cluster_id = id WHERE id = ?", (item_id,))
    else:
        db.execute(
            "UPDATE items SET cluster_id = (SELECT id FROM items"
            " WHERE cluster_id = :item AND id != :item"
            " ORDER BY first_seen_at, id LIMIT 1)"
            " WHERE cluster_id = :item AND id != :item",
            {"item": item_id},
        )
