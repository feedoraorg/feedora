"""Teaching topics: the user adds a topic to an article or removes one in the
reader, and the topic editor previews a draft's best matches.

Each choice is an example (architecture §10.3): an added topic is a user tag
and a positive example, a removed one a negative example. Either leaves the
topic waiting for the retag loop, which computes its prototype and, from 5
examples on, its threshold again.
"""

import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import centered_cosines
from feedora.items.listing import MAX_ID
from feedora.items.reader import ItemId
from feedora.items.state import check_item
from feedora.stories.members import StorySource, sources
from feedora.topics.article import ItemTopic, article_topics
from feedora.topics.loop import RETAG_JOB
from feedora.topics.routes import Description, Keywords, Name
from feedora.topics.tagging import (
    DEFAULT_THRESHOLD,
    ROUNDING,
    definition,
    learned_threshold,
    positive_vectors,
    prototype,
    reaches,
    set_example,
)

log = logging.getLogger(__name__)

router = APIRouter()

# The preview's articles: the best matches first seen this recently.
PREVIEW_ROWS = 20
PREVIEW_WINDOW = timedelta(days=30)
# The most articles a preview lists besides its best: a suggestion's examples.
MAX_INCLUDED = 8


class TopicChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_id: Annotated[int, Field(ge=1, le=MAX_ID)]
    # True adds the topic to the article, false removes it.
    belongs: bool


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Description = ""
    keywords: Keywords = ""
    # The topic being edited, whose threshold the count uses.
    topic_id: int | None = Field(default=None, ge=1, le=MAX_ID)
    # Articles listed too, at their place, even outside the best and the 30
    # days: a suggestion's examples (v0.5).
    include: Annotated[
        list[Annotated[int, Field(ge=1, le=MAX_ID)]], Field(max_length=MAX_INCLUDED)
    ] = []


class PreviewRow(BaseModel):
    id: int
    title: str
    # The publisher's date, null when the feed gives none.
    published_at: str | None
    first_seen_at: str
    # The date the row shows (ItemRow).
    listed_at: str
    sources: list[StorySource]
    # Whether the draft would tag it.
    tagged: bool


class TopicPreview(BaseModel):
    rows: list[PreviewRow]
    # How many of the recent articles the draft would tag, at `threshold`.
    tagged: int
    threshold: float


def recent_with_vectors(db: sqlite3.Connection) -> np.ndarray:
    """The visible articles listed in the last 30 days with a stored
    vector: the ones a topic's count looks at. The matrix may still hold a
    deleted article's vector, or one made before a new text."""
    since = db_time(datetime.now(UTC) - PREVIEW_WINDOW)
    return np.fromiter(
        (
            item_id
            for [item_id] in db.execute(
                "SELECT id FROM items WHERE hidden_at IS NULL AND listed_at >= ?"
                " AND id IN (SELECT item_id FROM embeddings)",
                (since,),
            )
        ),
        np.int64,
    )


@router.put("/items/{item_id}/topics")
async def choose_topic(
    item_id: ItemId,
    body: TopicChoice,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> list[ItemTopic]:
    """Adds a topic to the article or removes it, for good: the model never
    undoes it. Returns the article's topics."""
    db = request.app.state.db.writer
    with transaction(db):
        check_item(db, item_id)
        if not db.execute(
            "SELECT 1 FROM topics WHERE id = ? AND user_id = ?",
            (body.topic_id, session.user_id),
        ).fetchone():
            raise Problem(404, "not_found", "This topic doesn't exist.")
        set_example(db, body.topic_id, item_id, body.belongs)
    request.app.state.jobs.wake(RETAG_JOB)
    return article_topics(db, session.user_id, item_id)


@router.post("/topics/preview")
async def preview(
    body: Draft,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> TopicPreview:
    """The visible articles first seen in the last 30 days that best match the
    draft's definition, best first, and how many of them it would tag: at the
    starting threshold, or, for an edited topic, as its examples would once
    saved."""
    embeddings: Embeddings = request.app.state.embeddings
    embedder = embeddings.embedder
    if embedder is None or embeddings.paused:
        raise Problem(
            409, "model_not_ready", "The embedding model isn't ready for previews."
        )
    if body.topic_id is not None and (
        request.app.state.db.reader.execute(
            "SELECT 1 FROM topics WHERE id = ? AND user_id = ?",
            (body.topic_id, session.user_id),
        ).fetchone()
        is None
    ):
        raise Problem(404, "not_found", "This topic doesn't exist.")
    text = definition(body.name, body.description, body.keywords)
    try:
        [vector] = await on_embedding_thread(embedder.embed_batch, [(text, None)])
    except Exception as error:
        log.error("Topic preview not embedded", exc_info=error)
        raise Problem(
            503, "embedding_failed", "The draft couldn't be embedded."
        ) from error
    db = request.app.state.db.reader
    recent = recent_with_vectors(db)
    vectors = embeddings.vectors
    # An edited topic tags as it would once saved: its confirmed articles join
    # the definition, its examples set the threshold, its removed articles
    # are never tagged.
    proto, threshold, removed = vector, DEFAULT_THRESHOLD, set()
    if body.topic_id is not None:
        proto = prototype(vector, positive_vectors(db, vectors, body.topic_id))
        threshold = learned_threshold(db, vectors, body.topic_id, proto)
        removed = {
            item_id
            for [item_id] in db.execute(
                "SELECT item_id FROM topic_examples WHERE topic_id = ?"
                " AND positive = 0",
                (body.topic_id,),
            )
        }
    every = centered_cosines(vectors.matrix, vectors.center, proto)
    cosines = np.where(np.isin(vectors.ids, recent), every, -np.inf)
    taggable = ~np.isin(vectors.ids, np.fromiter(removed, np.int64, len(removed)))
    count = min(PREVIEW_ROWS, len(recent), len(cosines))
    top = np.argpartition(-cosines, count - 1)[:count] if count else []
    included = np.flatnonzero(np.isin(vectors.ids, body.include))
    best = sorted(
        {int(row) for row in top if np.isfinite(cosines[row])}
        | {int(row) for row in included if np.isfinite(every[row])},
        key=lambda row: -every[row],
    )
    listed = [(int(vectors.ids[row]), every[row]) for row in best]
    # An included article without a vector goes last, untagged.
    known = {item_id for item_id, _ in listed}
    listed += [
        (item_id, -np.inf)
        for item_id in dict.fromkeys(body.include)
        if item_id not in known
    ]
    found = []
    for item_id, cosine in listed:
        row = db.execute(
            # Visible only: an included example may be hidden since.
            "SELECT title, published_at, first_seen_at, listed_at FROM items"
            " WHERE id = ? AND hidden_at IS NULL",
            (item_id,),
        ).fetchone()
        if row is not None:
            found.append(
                PreviewRow(
                    id=item_id,
                    title=row[0],
                    published_at=row[1],
                    first_seen_at=row[2],
                    listed_at=row[3],
                    sources=sources(db, item_id),
                    tagged=item_id not in removed and reaches(cosine, threshold),
                )
            )
    return TopicPreview(
        rows=found,
        tagged=int(np.sum(taggable & (cosines >= threshold - ROUNDING))),
        threshold=threshold,
    )
