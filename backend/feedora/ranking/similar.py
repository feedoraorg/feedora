"""`GET /api/items/{id}/similar` (architecture §10.4): More like this, the
visible articles nearest an article by cosine across the archive, most similar
first, one per story and none of its own story. Exploration only: it is never a
ranking signal.
"""

import json
import sqlite3
from collections.abc import Iterator
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import snapshot
from feedora.core.problems import Problem
from feedora.embeddings.vectors import Vectors
from feedora.items.listing import MAX_ID, ItemRow, item_row, sources_of, story_others_of
from feedora.items.pictures import pictures_of

router = APIRouter()
SIMILAR = 20
# The nearest candidates looked at in one query: more than SIMILAR, since
# hidden articles and other members of a story are skipped.
BATCH = 200
# The candidates looked at, at most: past them, the articles are too far to be
# alike, and the request would hold the server.
MAX_BATCHES = 50


class Similar(BaseModel):
    """Empty `items` when the article has no vector or vector features are
    paused."""

    items: list[ItemRow]


@router.get("/items/{item_id}/similar")
async def similar(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
) -> Similar:
    db = request.app.state.db.reader
    embeddings = request.app.state.embeddings
    with snapshot(db):
        found = db.execute(
            "SELECT coalesce(cluster_id, id) FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if found is None:
            raise Problem(404, "not_found", "This article doesn't exist.")
        vector = embeddings.vectors.get(item_id)
        if embeddings.paused or vector is None or not np.isfinite(vector).all():
            return Similar(items=[])
        ids = _nearest(db, embeddings.vectors, vector, story=found[0])
        return Similar(items=_rows(db, session.user_id, ids))


def _nearest(
    db: sqlite3.Connection, vectors: Vectors, vector: np.ndarray, *, story: int
) -> list[int]:
    """The ids of the SIMILAR visible articles nearest `vector`, the nearest of
    each story, leaving out `story`."""
    cosines = vectors.matrix @ vector
    ids = vectors.ids
    finite = np.isfinite(cosines)
    cosines, ids = cosines[finite], ids[finite]
    chosen: list[int] = []
    seen = {story}
    for batch in _batches(cosines, ids):
        visible = dict(
            db.execute(
                "SELECT id, coalesce(cluster_id, id) FROM items"
                " WHERE id IN (SELECT value FROM json_each(?))"
                " AND hidden_at IS NULL",
                (json.dumps(batch),),
            ).fetchall()
        )
        for other in batch:
            if other not in visible or visible[other] in seen:
                continue
            seen.add(visible[other])
            chosen.append(other)
            if len(chosen) == SIMILAR:
                return chosen
    return chosen


def _batches(cosines: np.ndarray, ids: np.ndarray) -> Iterator[list[int]]:
    """The ids by cosine, highest first and equal ones by id, BATCH at a time,
    at most MAX_BATCHES. The first batch is found without sorting the archive,
    which the next ones need: they are rarely asked for."""

    def ordered(rows: np.ndarray) -> list[int]:
        return [int(i) for i in ids[rows[np.lexsort((ids[rows], -cosines[rows]))]]]

    if len(ids) <= BATCH:
        yield ordered(np.arange(len(ids)))
        return
    # The BATCH highest, ties at the edge included, then cut to BATCH.
    edge = np.partition(cosines, len(ids) - BATCH)[len(ids) - BATCH]
    first = ordered(np.flatnonzero(cosines >= edge))[:BATCH]
    yield first
    given = set(first)
    rest = [i for i in ordered(np.arange(len(ids))) if i not in given]
    for start in range(0, min(len(rest), (MAX_BATCHES - 1) * BATCH), BATCH):
        yield rest[start : start + BATCH]


def _rows(db: sqlite3.Connection, user_id: int, ids: list[int]) -> list[ItemRow]:
    """The list rows of `ids`, in that order."""
    rows = {
        row[0]: row
        for row in db.execute(
            "SELECT i.id, i.title, i.url, i.published_at, i.first_seen_at,"
            " i.listed_at, i.content_from, s.read_at IS NOT NULL,"
            " s.starred_at IS NOT NULL,"
            " s.picked_at IS NOT NULL"
            " FROM items i LEFT JOIN item_state s"
            " ON s.item_id = i.id AND s.user_id = ?"
            " WHERE i.id IN (SELECT value FROM json_each(?))",
            (user_id, json.dumps(ids)),
        )
    }
    sources, more = sources_of(db, ids), story_others_of(db, ids)
    pictures = pictures_of(db, ids)
    return [
        item_row(rows[i], sources.get(i, []), more.get(i, 0), pictures.get(i))
        for i in ids
        if i in rows
    ]
