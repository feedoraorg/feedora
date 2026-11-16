"""Teaching topics: the user adds a topic to an article or removes one in the
reader, and the topic editor previews a draft's best matches.

Each choice is an example (architecture §10.3): an added topic is a user tag
and a positive example, a removed one a negative example. Either leaves the
topic waiting for the retag loop, which computes its prototype and, from 5
examples on, its threshold again.
"""

import logging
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
from feedora.items.listing import MAX_ID
from feedora.items.reader import ItemId
from feedora.items.state import check_item
from feedora.stories.members import StorySource, sources
from feedora.topics.loop import RETAG_JOB
from feedora.topics.routes import Description, Keywords, Name
from feedora.topics.tagging import definition, set_example

log = logging.getLogger(__name__)

router = APIRouter()

# The preview's articles: the best matches first seen this recently.
PREVIEW_ROWS = 20
PREVIEW_WINDOW = timedelta(days=30)


class ItemTopic(BaseModel):
    id: int
    name: str
    # Added by the user, or tagged by the model.
    by_user: bool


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


class PreviewRow(BaseModel):
    id: int
    title: str
    first_seen_at: str
    sources: list[StorySource]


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
    return [
        ItemTopic(id=topic_id, name=name, by_user=source == "user")
        for topic_id, name, source in db.execute(
            "SELECT t.id, t.name, it.source FROM item_topics it"
            " JOIN topics t ON t.id = it.topic_id"
            " WHERE it.item_id = ? AND t.user_id = ? ORDER BY t.name COLLATE NOCASE",
            (item_id, session.user_id),
        )
    ]


@router.post("/topics/preview")
async def preview(
    body: Draft,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> list[PreviewRow]:
    """The visible articles first seen in the last 30 days that best match the
    draft's definition, best first."""
    embeddings: Embeddings = request.app.state.embeddings
    embedder = embeddings.embedder
    if embedder is None or embeddings.paused:
        raise Problem(
            409, "model_not_ready", "The embedding model isn't ready for previews."
        )
    text = definition(body.name, body.description, body.keywords)
    try:
        [vector] = await on_embedding_thread(embedder.embed_batch, [(text, None)])
    except Exception as error:
        log.error("Topic preview not embedded", exc_info=error)
        raise Problem(
            503, "embedding_failed", "The draft couldn't be embedded."
        ) from error
    db = request.app.state.db.reader
    since = db_time(datetime.now(UTC) - PREVIEW_WINDOW)
    recent = np.fromiter(
        (
            item_id
            for [item_id] in db.execute(
                # A stored vector: the matrix may still hold a deleted
                # article's, or one made before a new text.
                "SELECT id FROM items WHERE hidden_at IS NULL AND first_seen_at >= ?"
                " AND id IN (SELECT item_id FROM embeddings)",
                (since,),
            )
        ),
        np.int64,
    )
    vectors = embeddings.vectors
    cosines = np.where(np.isin(vectors.ids, recent), vectors.matrix @ vector, -np.inf)
    count = min(PREVIEW_ROWS, len(recent), len(cosines))
    top = np.argpartition(-cosines, count - 1)[:count] if count else []
    best = sorted(
        (int(row) for row in top if np.isfinite(cosines[row])),
        key=lambda row: -cosines[row],
    )
    found = []
    for item_id in (int(vectors.ids[row]) for row in best):
        row = db.execute(
            "SELECT title, first_seen_at FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is not None:
            found.append(
                PreviewRow(
                    id=item_id,
                    title=row[0],
                    first_seen_at=row[1],
                    sources=sources(db, item_id),
                )
            )
    return found
