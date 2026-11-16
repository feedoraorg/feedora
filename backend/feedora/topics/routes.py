"""`/api/topics`: the user's topics. Saving one leaves it waiting for the retag
loop, which computes its prototype and tags the archive; deleting one removes
its tags and examples only.

A name equal to another topic's, case and accents aside, is refused. A topic
whose prototype would be very close to another's (cosine ≥ 0.85) is saved, and
the answer names that topic, for a warning. The check needs the model: until
the embed loop has loaded it, there is no warning. It compares with the topics
that have a prototype, so not with one still waiting for the retag loop.
"""

import logging
import sqlite3
import unicodedata
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.core.problems import Problem
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.items.listing import MAX_ID
from feedora.topics.loop import RETAG_JOB
from feedora.topics.tagging import (
    DEFAULT_THRESHOLD,
    definition,
    from_blob,
    positive_vectors,
    prototype,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/topics")
TopicId = Annotated[int, Path(ge=1, le=MAX_ID)]

# A prototype this close to another topic's shows a warning.
NEAR_DUPLICATE = 0.85

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Keywords = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]

_FIELDS = ("name", "description", "keywords")


class Topic(BaseModel):
    id: int
    name: str
    description: str
    keywords: str


class TopicRef(BaseModel):
    id: int
    name: str


class SavedTopic(BaseModel):
    topic: Topic
    # The topic this one is very close to, for a warning; null when none is,
    # or before the model is loaded.
    similar_to: TopicRef | None


class NewTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Description = ""
    keywords: Keywords = ""


class TopicChange(BaseModel):
    """The fields to change; the others, left out, stay as they are."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: Description | None = None
    keywords: Keywords | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> "TopicChange":
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field}: null is not allowed")
        return self


def name_key(name: str) -> str:
    """The name as compared with others: case, accents and repeated spaces
    aside."""
    decomposed = unicodedata.normalize("NFKD", name)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(bare.casefold().split())


@router.get("")
async def list_topics(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[Topic]:
    """The user's topics, by name."""
    rows = request.app.state.db.reader.execute(
        "SELECT id, name, description, keywords FROM topics WHERE user_id = ?"
        " ORDER BY name COLLATE NOCASE, id",
        (session.user_id,),
    )
    return [Topic(id=r[0], name=r[1], description=r[2], keywords=r[3]) for r in rows]


@router.post("", status_code=201)
async def create(
    body: NewTopic,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedTopic:
    db = request.app.state.db.writer
    _check_name(db, session.user_id, body.name, None)
    similar = await _similar(request, session.user_id, None, body.model_dump())
    with transaction(db):
        # Checked again: another request may have saved it meanwhile.
        _check_name(db, session.user_id, body.name, None)
        [topic_id] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (?, ?, ?, ?, ?) RETURNING id",
            (
                session.user_id,
                body.name,
                body.description,
                body.keywords,
                DEFAULT_THRESHOLD,
            ),
        ).fetchone()
    request.app.state.jobs.wake(RETAG_JOB)
    return SavedTopic(topic=Topic(id=topic_id, **body.model_dump()), similar_to=similar)


@router.patch("/{topic_id}")
async def change(
    topic_id: TopicId,
    body: TopicChange,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedTopic:
    """Changes the name, description or keywords; the topic then retags the
    archive."""
    db = request.app.state.db.writer
    sent = body.model_dump(exclude_unset=True)
    changed = {**_get(db, session.user_id, topic_id), **sent}
    _check_name(db, session.user_id, changed["name"], topic_id)
    similar = await _similar(request, session.user_id, topic_id, changed)
    with transaction(db):
        # Read again: another edit may have saved other fields meanwhile.
        changed = {**_get(db, session.user_id, topic_id), **sent}
        _check_name(db, session.user_id, changed["name"], topic_id)
        row = db.execute(
            "UPDATE topics SET name = :name, description = :description,"
            " keywords = :keywords, prototype = CASE WHEN name = :name"
            " AND description = :description AND keywords = :keywords"
            " THEN prototype END WHERE id = :id AND user_id = :user RETURNING id",
            {**changed, "id": topic_id, "user": session.user_id},
        ).fetchone()
    if row is None:
        raise _not_found()
    request.app.state.jobs.wake(RETAG_JOB)
    return SavedTopic(topic=Topic(id=topic_id, **changed), similar_to=similar)


@router.delete("/{topic_id}", status_code=204)
async def delete(
    topic_id: TopicId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Deletes the topic with its tags and examples: the articles stay."""
    db = request.app.state.db.writer
    with transaction(db):
        row = db.execute(
            "DELETE FROM topics WHERE id = ? AND user_id = ? RETURNING id",
            (topic_id, session.user_id),
        ).fetchone()
    if row is None:
        raise _not_found()
    return Response(status_code=204)


def _get(db: sqlite3.Connection, user_id: int, topic_id: int) -> dict[str, str]:
    row = db.execute(
        "SELECT name, description, keywords FROM topics WHERE id = ? AND user_id = ?",
        (topic_id, user_id),
    ).fetchone()
    if row is None:
        raise _not_found()
    return dict(zip(_FIELDS, row, strict=True))


def _check_name(
    db: sqlite3.Connection, user_id: int, name: str, topic_id: int | None
) -> None:
    key = name_key(name)
    others = db.execute(
        "SELECT name FROM topics WHERE user_id = ? AND id IS NOT ?",
        (user_id, topic_id),
    )
    if any(name_key(other) == key for [other] in others):
        raise Problem(409, "topic_name_taken", "Another topic has this name.")


async def _similar(
    request: Request, user_id: int, topic_id: int | None, fields: dict[str, str]
) -> TopicRef | None:
    """The other topic whose prototype is closest to this one's, if it reaches
    NEAR_DUPLICATE. None while the model isn't loaded or is paused."""
    embeddings: Embeddings = request.app.state.embeddings
    embedder = embeddings.embedder
    if embedder is None or embeddings.paused:
        return None
    text = definition(fields["name"], fields["description"], fields["keywords"])
    try:
        [vector] = await on_embedding_thread(embedder.embed_batch, [(text, None)])
    except Exception as error:
        # Only the warning is lost: the topic is saved all the same.
        log.error("Topic definition not embedded", exc_info=error)
        return None
    db = request.app.state.db.writer
    examples = (
        [] if topic_id is None else positive_vectors(db, embeddings.vectors, topic_id)
    )
    proto = prototype(vector, examples)
    best: tuple[float, TopicRef] | None = None
    others = db.execute(
        "SELECT id, name, prototype FROM topics WHERE user_id = ? AND id IS NOT ?"
        " AND prototype IS NOT NULL",
        (user_id, topic_id),
    )
    for other_id, name, blob in others:
        other = from_blob(blob, embeddings.vectors.dimension)
        if other is None:
            continue
        cosine = float(np.dot(proto, other))
        if cosine >= NEAR_DUPLICATE and (best is None or cosine > best[0]):
            best = (cosine, TopicRef(id=other_id, name=name))
    return None if best is None else best[1]


def _not_found() -> Problem:
    return Problem(404, "not_found", "This topic doesn't exist.")
