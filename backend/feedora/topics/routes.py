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
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.core.problems import Problem
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import centered_cosines
from feedora.items.listing import MAX_ID
from feedora.items.state import check_item
from feedora.topics.loop import RETAG_JOB
from feedora.topics.tagging import (
    DEFAULT_THRESHOLD,
    definition,
    from_blob,
    prototype,
    set_example,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/topics")
TopicId = Annotated[int, Path(ge=1, le=MAX_ID)]

# A prototype this close to another topic's, centered as tagging compares
# them, shows a warning. Plain cosines put any two prototypes close together.
NEAR_DUPLICATE = 0.5

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Keywords = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]

_FIELDS = ("name", "description", "keywords")
# More than the editor's preview ever marks.
MAX_EXAMPLES = 100


class Example(BaseModel):
    """An article the user marked in the preview: it belongs to the topic or
    not."""

    model_config = ConfigDict(extra="forbid")

    item_id: Annotated[int, Field(ge=1, le=MAX_ID)]
    belongs: bool


def _one_choice_each(examples: list[Example]) -> list[Example]:
    if len({e.item_id for e in examples}) < len(examples):
        raise ValueError("examples: an article appears twice")
    return examples


Examples = Annotated[
    list[Example], Field(max_length=MAX_EXAMPLES), AfterValidator(_one_choice_each)
]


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
    examples: Examples = []
    # The suggestion it is made from (v0.5): deleted once the topic is saved.
    suggestion_id: int | None = Field(default=None, ge=1, le=MAX_ID)


class TopicChange(BaseModel):
    """The fields to change; the others, left out, stay as they are."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: Description | None = None
    keywords: Keywords | None = None
    examples: Examples | None = None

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
    fields = body.model_dump(include=set(_FIELDS))
    _check_name(db, session.user_id, body.name, None)
    _check_suggestion(db, session.user_id, body.suggestion_id)
    similar = await _similar(request, session.user_id, None, fields, body.examples)
    with transaction(db):
        # Checked again: another request may have saved it meanwhile.
        _check_name(db, session.user_id, body.name, None)
        _check_suggestion(db, session.user_id, body.suggestion_id, take=True)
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
        _save_examples(db, topic_id, body.examples)
    request.app.state.jobs.wake(RETAG_JOB)
    return SavedTopic(topic=Topic(id=topic_id, **fields), similar_to=similar)


@router.patch("/{topic_id}")
async def change(
    topic_id: TopicId,
    body: TopicChange,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedTopic:
    """Changes the name, description or keywords, or adds examples; the topic
    then retags the archive."""
    db = request.app.state.db.writer
    sent = body.model_dump(exclude_unset=True, include=set(_FIELDS))
    examples = body.examples or []
    changed = {**_get(db, session.user_id, topic_id), **sent}
    _check_name(db, session.user_id, changed["name"], topic_id)
    similar = await _similar(request, session.user_id, topic_id, changed, examples)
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
        _save_examples(db, topic_id, examples)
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
    # The model loses that topic's feature; cold start, maybe its best topic.
    request.app.state.retrain.now(session.user_id)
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


def _check_suggestion(
    db: sqlite3.Connection,
    user_id: int,
    suggestion_id: int | None,
    *,
    take: bool = False,
) -> None:
    """A topic made from a suggestion needs it still pending: Add or Review
    once, and not after Dismiss. `take` deletes it, in the caller's
    transaction."""
    if suggestion_id is None:
        return
    where = "WHERE id = ? AND user_id = ? AND status = 'pending'"
    sql = (
        f"DELETE FROM topic_suggestions {where} RETURNING id"
        if take
        else f"SELECT id FROM topic_suggestions {where}"
    )
    row = db.execute(sql, (suggestion_id, user_id)).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This suggestion doesn't exist.")


def _save_examples(
    db: sqlite3.Connection, topic_id: int, examples: list[Example]
) -> None:
    """In the caller's transaction; an unknown article refuses the save."""
    for example in examples:
        check_item(db, example.item_id)
        set_example(db, topic_id, example.item_id, example.belongs)


async def _similar(
    request: Request,
    user_id: int,
    topic_id: int | None,
    fields: dict[str, str],
    examples: list[Example],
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
    positives = {
        item_id
        for [item_id] in db.execute(
            "SELECT item_id FROM topic_examples WHERE topic_id IS ? AND positive = 1",
            (topic_id,),
        )
    }
    positives |= {e.item_id for e in examples if e.belongs}
    positives -= {e.item_id for e in examples if not e.belongs}
    return closest_topic(db, embeddings, user_id, topic_id, vector, positives)


def closest_topic(
    db: sqlite3.Connection,
    embeddings: Embeddings,
    user_id: int,
    topic_id: int | None,
    vector: np.ndarray,
    positives: set[int],
) -> TopicRef | None:
    """The user's other topic whose prototype is closest to the one made from
    the definition's `vector` and the `positives`, if it reaches
    NEAR_DUPLICATE."""
    found = (embeddings.vectors.get(item_id) for item_id in sorted(positives))
    proto = prototype(vector, [v for v in found if v is not None])
    vectors = embeddings.vectors
    best: tuple[float, TopicRef] | None = None
    others = db.execute(
        "SELECT id, name, prototype FROM topics WHERE user_id = ? AND id IS NOT ?"
        " AND prototype IS NOT NULL",
        (user_id, topic_id),
    )
    for other_id, name, blob in others:
        other = from_blob(blob, vectors.dimension)
        if other is None:
            continue
        cosine = float(centered_cosines(other[None, :], vectors.center, proto)[0])
        if cosine >= NEAR_DUPLICATE and (best is None or cosine > best[0]):
            best = (cosine, TopicRef(id=other_id, name=name))
    return None if best is None else best[1]


def _not_found() -> Problem:
    return Problem(404, "not_found", "This topic doesn't exist.")
