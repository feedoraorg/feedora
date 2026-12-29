# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /api/items/{id}/why` (architecture §10.4): the top 3 reasons of an
article's rank, typed, never the score.

With a trained model, each reason is a group of the model's columns, weighted
by how far the article's value is from the archive's mean: the content (the
vector part), each of the article's topics, each of its sources, title-only.
The content is explained by the nearest labeled articles of its sign. In cold
start, the reasons are the terms of the score: the best of the article's
topics, the nearest 👍 and the nearest 👎 article; else its content.

Only true reasons are named: a topic the article isn't tagged with never, a
labeled article only when it is close enough (the model's `similar`).
"""

import json
import sqlite3
from datetime import UTC, datetime
from itertools import batched
from typing import Literal

import numpy as np
from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora.auth.sessions import SignedIn
from feedora.core.db import snapshot
from feedora.core.ids import RowId
from feedora.core.settings import read_settings
from feedora.embeddings.vectors import Vectors, centered_cosines
from feedora.items.listing import Neighbor, RowSource
from feedora.items.storage import check_item
from feedora.ranking.labels import ranking_labels
from feedora.ranking.model import Model, baseline, design, load_model
from feedora.topics.routes import TopicRef
from feedora.topics.tagging import ROUNDING, from_blob

router = APIRouter()
REASONS = 3
# The labeled articles that explain the content.
EXAMPLES = 3
# The near articles whose label is looked up at once, and at most.
CHECKED = 10
MOST_CHECKED = 100

Kind = Literal["topic", "source", "title_only", "content", "liked", "disliked"]


class Reason(BaseModel):
    """topic: matches `topic`; source: from `source`; title_only: no readable
    text; content: like `articles`, labeled articles (👍, read or asked about
    when it raises the rank, 👎 when it lowers it); liked and disliked (cold start):
    near `articles`, rated 👍 or 👎."""

    kind: Kind
    # Whether it raises the rank, else lowers it.
    raises: bool
    topic: TopicRef | None = None
    source: RowSource | None = None
    articles: list[Neighbor] = []


class Why(BaseModel):
    """Empty `reasons` when the article has no score."""

    # Whether the reasons come from a trained model, else cold start.
    trained: bool
    reasons: list[Reason]


@router.get("/items/{item_id}/why")
async def explain(
    request: Request,
    session: SignedIn,
    item_id: RowId,
) -> Why:
    db = request.app.state.db.reader
    embeddings = request.app.state.embeddings
    with snapshot(db):
        check_item(db, item_id)
        vectors = embeddings.vectors
        model = load_model(db, session.user_id, vectors.dimension)
        vector = vectors.get(item_id)
        scored = db.execute(
            "SELECT 1 FROM item_scores WHERE user_id = ? AND item_id = ?",
            (session.user_id, item_id),
        ).fetchone()
        if (
            embeddings.paused
            or vector is None
            or not np.isfinite(vector).all()
            or not scored
        ):
            return Why(trained=model is not None, reasons=[])
        if model is not None:
            return Why(
                trained=True,
                reasons=_trained(db, vectors, model, session.user_id, item_id, vector),
            )
        return Why(
            trained=False,
            reasons=_cold_start(db, vectors, session.user_id, item_id, vector),
        )


def _trained(
    db: sqlite3.Connection,
    vectors: Vectors,
    model: Model,
    user_id: int,
    item_id: int,
    vector: np.ndarray,
) -> list[Reason]:
    """The groups of columns with the largest contributions against the
    archive's mean article."""
    dimension = len(vector)
    columns = model.columns
    weights = model.weights.astype(np.float64)
    row = design(db, columns, np.array([item_id]), vector[None, :], vectors.center)[0]
    # Stored at training; computed now for a model stored before.
    mean = (
        model.baseline if model.baseline is not None else baseline(db, vectors, columns)
    )
    sources_at = dimension + len(columns.topics)
    effect = weights * (row - mean)

    found: list[tuple[float, Reason]] = []
    content = float(effect[:dimension].sum())
    names = _topic_names(db, columns.topics, item_id)
    for n, topic_id in enumerate(columns.topics):
        value = float(effect[dimension + n])
        if topic_id in names:
            topic = TopicRef(id=topic_id, name=names[topic_id])
            found.append((value, Reason(kind="topic", raises=value > 0, topic=topic)))
        else:
            # A topic it doesn't have is never named; its cosine is its
            # content's, so it counts there.
            content += value
    found.append((content, Reason(kind="content", raises=content > 0)))
    titles = _source_titles(db, item_id)
    for n, source_id in enumerate(columns.sources):
        value = float(effect[sources_at + n])
        if source_id in titles:
            source = RowSource(id=source_id, title=titles[source_id])
            found.append(
                (value, Reason(kind="source", raises=value > 0, source=source))
            )
    if row[-2]:
        value = float(effect[-2])
        found.append((value, Reason(kind="title_only", raises=value > 0)))

    # Float noise is no reason.
    found = [(value, reason) for value, reason in found if abs(value) > 1e-9]
    found.sort(key=lambda pair: -abs(pair[0]))
    reasons = [reason for _, reason in found[:REASONS]]
    for reason in reasons:
        if reason.kind == "content":
            reason.articles = _named(
                db,
                _nearest_labels(
                    db, vectors, user_id, item_id, vector, liked=reason.raises
                ),
            )
    return reasons


def _cold_start(
    db: sqlite3.Connection,
    vectors: Vectors,
    user_id: int,
    item_id: int,
    vector: np.ndarray,
) -> list[Reason]:
    """The best of the article's topics, the nearest 👍 and the nearest 👎
    article; without any, its content when a topic lifts it."""
    reasons = []
    best = None
    fits = False
    for topic_id, name, blob, tagged in db.execute(
        "SELECT t.id, t.name, t.prototype, a.item_id IS NOT NULL FROM topics t"
        " LEFT JOIN item_topics a ON a.topic_id = t.id AND a.item_id = ?"
        " WHERE t.user_id = ? AND t.prototype IS NOT NULL ORDER BY t.id",
        (item_id, user_id),
    ):
        prototype = from_blob(blob, len(vector))
        if prototype is None:
            continue
        cosine = float(centered_cosines(vector[None, :], vectors.center, prototype)[0])
        fits |= cosine > 0
        if tagged and np.isfinite(cosine) and (best is None or cosine > best[0]):
            best = (cosine, TopicRef(id=topic_id, name=name))
    if best is not None:
        reasons.append(Reason(kind="topic", raises=True, topic=best[1]))
    for feedback, kind in ((1, "liked"), (-1, "disliked")):
        rated = _rated(db, user_id, item_id, feedback)
        articles = _named(db, _near(vectors, vector, rated)[:1])
        if articles:
            reasons.append(Reason(kind=kind, raises=feedback > 0, articles=articles))
    if not reasons and fits:
        # Too far from every topic for a tag, yet a topic places it.
        reasons.append(Reason(kind="content", raises=True))
    return reasons


def _nearest_labels(
    db: sqlite3.Connection,
    vectors: Vectors,
    user_id: int,
    item_id: int,
    vector: np.ndarray,
    *,
    liked: bool,
) -> list[int]:
    """The labeled articles of that sign nearest the article, but itself."""
    if not liked:
        # Only a 👎 gives a label of 0.
        return _near(vectors, vector, _rated(db, user_id, item_id, -1))[:EXAMPLES]
    may_teach = [
        other
        for [other] in db.execute(
            "SELECT item_id FROM item_state WHERE user_id = ? AND item_id != ?"
            " AND (feedback = 1 OR ? AND feedback IS NULL"
            " AND (ai_action_at IS NOT NULL OR learned_seconds >= 20))",
            (user_id, item_id, read_settings(db, user_id).use_reading_activity),
        )
    ]
    found: list[int] = []
    now = datetime.now(UTC)
    # A few at a time, nearest first: whether an article was read takes its text.
    for some in batched(
        _near(vectors, vector, may_teach)[:MOST_CHECKED], CHECKED, strict=False
    ):
        labels = {label.item_id for label in ranking_labels(db, user_id, now, some)}
        found += [other for other in some if other in labels]
        if len(found) >= EXAMPLES:
            break
    return found[:EXAMPLES]


def _rated(
    db: sqlite3.Connection, user_id: int, item_id: int, feedback: int
) -> list[int]:
    """The articles the user gave this 👍 or 👎, but this one."""
    return [
        other
        for [other] in db.execute(
            "SELECT item_id FROM item_state"
            " WHERE user_id = ? AND feedback = ? AND item_id != ?",
            (user_id, feedback, item_id),
        )
    ]


def _near(vectors: Vectors, vector: np.ndarray, ids: list[int]) -> list[int]:
    """Those of `ids` with a vector at a cosine of at least the model's
    `similar`, the nearest first: the nearest of unrelated articles is still
    unrelated."""
    present, matrix = vectors.rows(np.array(sorted(ids), dtype=np.int64))
    cosines = matrix @ vector
    # False for a vector that isn't finite.
    close = cosines >= vectors.thresholds.similar - ROUNDING
    present, cosines = present[close], cosines[close]
    return present[np.lexsort((present, -cosines))].tolist()


def _named(db: sqlite3.Connection, ids: list[int]) -> list[Neighbor]:
    """The articles with their titles, in the order given."""
    titles = dict(
        db.execute(
            "SELECT id, title FROM items WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        ).fetchall()
    )
    return [Neighbor(id=item, title=titles[item]) for item in ids if item in titles]


def _topic_names(
    db: sqlite3.Connection, topic_ids: list[int], item_id: int
) -> dict[int, str]:
    """The names of the topics that still exist and tag the article."""
    return dict(
        db.execute(
            "SELECT t.id, t.name FROM topics t"
            " JOIN item_topics a ON a.topic_id = t.id AND a.item_id = ?"
            " WHERE t.id IN (SELECT value FROM json_each(?))",
            (item_id, json.dumps(topic_ids)),
        ).fetchall()
    )


def _source_titles(db: sqlite3.Connection, item_id: int) -> dict[int, str]:
    """The article's sources, by their shown title."""
    return dict(
        db.execute(
            "SELECT s.id, coalesce(s.custom_title, s.title) FROM item_sources a"
            " JOIN sources s ON s.id = a.source_id WHERE a.item_id = ?",
            (item_id,),
        ).fetchall()
    )
