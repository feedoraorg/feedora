"""`/api/topics/suggestions` (architecture §11.8): the pending topic
suggestions, a new call for more, and Dismiss.

A call runs on the Text generation model, one per user at a time, in the
background: a request held open for a minute-long call is cut by reverse
proxies and sleeping phones while the call goes on. `GET` tells how the
user's last call went, and the dialog asks again while it runs. What it
suggests is stored with what the embedding model found then, how many recent
articles its definition would tag and the topic it is very close to, and
waits for the user: Add or Review save it as a topic (`POST /api/topics`),
Dismiss keeps only its name.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Sequence
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel
from starlette.datastructures import State

from feedora.ai.calls import call
from feedora.ai.client import Client, Target, Usage
from feedora.ai.language import output_language
from feedora.ai.limits import Priority
from feedora.ai.models import read_target
from feedora.ai.tasks import TOPIC_SUGGESTIONS, Headline, TopicText
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, centered_cosines
from feedora.items.listing import MAX_ID
from feedora.topics.examples import recent_with_vectors
from feedora.topics.routes import TopicRef, closest_topic, name_key
from feedora.topics.suggestions import (
    DISMISSED_KEPT,
    RECENT,
    Suggestion,
    kept,
    suggested_names,
    uncovered,
)
from feedora.topics.tagging import (
    MIN_EXAMPLES,
    ROUNDING,
    best_threshold,
    definition,
    prototype,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/topics/suggestions")
SuggestionId = Annotated[int, Path(ge=1, le=MAX_ID)]

PENDING_KEPT = 20
"""The most pending suggestions a user has: a call past it dismisses the
oldest."""

_running: set[int] = set()
"""The users whose call is under way."""

_calls: dict[int, "_Call"] = {}
"""Each user's last call from the dialog, since the start."""


class _Call:
    """A call from the dialog: its task, then how many it found or the
    problem it ended with."""

    def __init__(self) -> None:
        self.task: asyncio.Task | None = None
        self.found: int | None = None
        self.error: Problem | None = None


class SuggestionExample(BaseModel):
    item_id: int
    title: str
    # ✓ (true) or ✗ (false), as the model marked it.
    belongs: bool


class TopicSuggestion(BaseModel):
    id: int
    name: str
    description: str
    keywords: str
    # Its articles that still exist, ✓ first.
    examples: list[SuggestionExample]
    # How many of the last 30 days' articles it would tag, and the topic it
    # is very close to, as the embedding model found when it was suggested;
    # null without the model.
    tagged: int | None
    similar_to: TopicRef | None
    # Suggested by the automatic call, which no one asked for.
    automatic: bool
    created_at: datetime


class LastCall(BaseModel):
    # Input and output tokens.
    tokens: int
    # USD; null when unknown.
    cost: float | None
    at: datetime


class CallError(BaseModel):
    code: str
    detail: str
    # The provider's own words about it, if any.
    said: str | None = None


class SuggestCall(BaseModel):
    # A call of the user's is under way, from the dialog or automatic.
    running: bool
    # The last call from the dialog, once it ended: how many new suggestions
    # it stored, or the problem it ended with.
    found: int | None
    error: CallError | None


class TopicSuggestions(BaseModel):
    # Newest first; within one call, in the model's order.
    suggestions: list[TopicSuggestion]
    # The stories of the last 30 days that no topic covers.
    uncovered: int
    # The last call, manual or automatic; null before the first.
    last_call: LastCall | None
    call: SuggestCall


@router.get("")
async def list_suggestions(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> TopicSuggestions:
    db = request.app.state.db.reader
    since = datetime.now(UTC) - RECENT
    last = db.execute(
        "SELECT tokens_in + tokens_out, cost, created_at FROM llm_usage"
        " WHERE task = ? ORDER BY created_at DESC, id DESC LIMIT 1",
        (TOPIC_SUGGESTIONS.name,),
    ).fetchone()
    return TopicSuggestions(
        suggestions=pending(db, session.user_id),
        uncovered=len(uncovered(db, session.user_id, since)),
        last_call=None
        if last is None
        else LastCall(tokens=last[0], cost=last[1], at=datetime.fromisoformat(last[2])),
        call=_call_state(session.user_id),
    )


def _call_state(user_id: int) -> SuggestCall:
    if user_id in _running:
        return SuggestCall(running=True, found=None, error=None)
    last = _calls.get(user_id)
    error = None if last is None else last.error
    return SuggestCall(
        running=False,
        found=None if last is None else last.found,
        error=None
        if error is None
        else CallError(code=error.code, detail=error.detail, said=error.said),
    )


@router.post("", status_code=202)
async def suggest_topics(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> SuggestCall:
    """Starts one call for new suggestions, after the checks that need no
    call, and answers it running: `GET` then says how it goes."""
    state = request.app.state
    user_id = session.user_id
    db = state.db.writer
    read_target(db, state.secrets, TOPIC_SUGGESTIONS.model)
    _uncovered(db, user_id)
    _start(user_id)
    started = _Call()
    _calls[user_id] = started
    started.task = asyncio.create_task(
        _run(state, user_id, started), name="topic-suggestions"
    )
    return _call_state(user_id)


async def _run(state: State, user_id: int, started: _Call) -> None:
    try:
        found = await _suggest(state, user_id, False, Priority.USER)
    except Problem as problem:
        started.error = problem
    except Exception:
        log.exception("Topic suggestions failed")
        started.error = Problem(
            500, "internal_error", "The server failed to handle this request."
        )
    else:
        started.found = len(found)
    finally:
        _running.discard(user_id)
        started.task = None


@router.delete("/{suggestion_id}", status_code=204)
async def dismiss(
    suggestion_id: SuggestionId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Dismisses a pending suggestion: its name is kept, so it isn't
    suggested again. The dismissed are ordered by when they were dismissed
    (their `created_at`), the oldest past `DISMISSED_KEPT` deleted."""
    db = request.app.state.db.writer
    with transaction(db):
        row = db.execute(
            # Only its name is kept, and when it was dismissed, as its time.
            "UPDATE topic_suggestions SET status = 'dismissed', created_at = ?,"
            " examples_json = '[]', tagged = NULL, similar_to = NULL"
            " WHERE id = ? AND user_id = ? AND status = 'pending' RETURNING id",
            (db_time(datetime.now(UTC)), suggestion_id, session.user_id),
        ).fetchone()
        forget_dismissed(db, session.user_id)
    if row is None:
        raise Problem(404, "not_found", "This suggestion doesn't exist.")
    return Response(status_code=204)


async def suggest(
    state: State,
    user_id: int,
    *,
    automatic: bool = False,
    priority: Priority = Priority.USER,
) -> list[int]:
    """Runs one call on the app's `state` and stores what it suggests; the
    ids stored. Refused while another call of the user's runs, and without
    an uncovered story."""
    _start(user_id)
    try:
        return await _suggest(state, user_id, automatic, priority)
    finally:
        _running.discard(user_id)


def _start(user_id: int) -> None:
    if user_id in _running:
        raise Problem(
            409, "topic_suggestions_busy", "Topics are already being suggested."
        )
    _running.add(user_id)


def _uncovered(db: sqlite3.Connection, user_id: int) -> list[Headline]:
    """The uncovered headlines; refused without one."""
    found = uncovered(db, user_id, datetime.now(UTC) - RECENT)
    if not found:
        raise Problem(
            409,
            "topic_suggestions_none_uncovered",
            "Every recent story has a topic.",
        )
    return found


async def _suggest(
    state: State, user_id: int, automatic: bool, priority: Priority
) -> list[int]:
    db: sqlite3.Connection = state.db.writer
    target, setting = read_target(db, state.secrets, TOPIC_SUGGESTIONS.model)
    found = _uncovered(db, user_id)
    taken = suggested_names(db, user_id)
    prompt = TOPIC_SUGGESTIONS.prompt(
        headlines=found,
        topics=_topics(db, user_id),
        taken=taken,
        language=output_language(db, user_id),
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
    output = await _answer(
        state.ai_client, db, target, prompt.text, automatic, priority
    )
    entries = TOPIC_SUGGESTIONS.parse(output)
    new = kept(entries, prompt.headlines, _taken(db, user_id))
    checked = await _checks(state.embeddings, db, user_id, new)
    # Read again, with no wait before storing: a topic or a suggestion may
    # have been saved during the call or the checks.
    taken = {name_key(name) for name in _taken(db, user_id)}
    fresh = [
        (suggestion, check)
        for suggestion, check in zip(new, checked, strict=True)
        if name_key(suggestion.name) not in taken
    ]
    return _store(db, user_id, [s for s, _ in fresh], [c for _, c in fresh], automatic)


def _taken(db: sqlite3.Connection, user_id: int) -> list[str]:
    names = [topic.name for topic in _topics(db, user_id)]
    return [*names, *suggested_names(db, user_id)]


async def _answer(
    client: Client,
    db: sqlite3.Connection,
    target: Target,
    text: str,
    automatic: bool,
    priority: Priority,
) -> str:
    parts = []
    async with aclosing(
        call(
            client,
            db,
            TOPIC_SUGGESTIONS,
            target,
            [{"role": "user", "content": text}],
            usage=Usage(),
            priority=priority,
            automatic=automatic,
        )
    ) as deltas:
        async for delta in deltas:
            parts.append(delta)
    return "".join(parts)


def _topics(db: sqlite3.Connection, user_id: int) -> list[TopicText]:
    return [
        TopicText(name, description, keywords)
        for name, description, keywords in db.execute(
            "SELECT name, description, keywords FROM topics WHERE user_id = ?"
            " ORDER BY name COLLATE NOCASE, id",
            (user_id,),
        )
    ]


Checked = tuple[int | None, int | None]
"""A suggestion's `tagged` and `similar_to` topic id."""


async def _checks(
    embeddings: Embeddings,
    db: sqlite3.Connection,
    user_id: int,
    found: Sequence[Suggestion],
) -> list[Checked]:
    """Each suggestion's count, as the editor's preview counts a new topic's
    (its definition alone, at the starting threshold), and the topic its
    prototype is very close to, as saving it would warn. None of either
    without the model, or when the embedding fails."""
    none: list[Checked] = [(None, None)] * len(found)
    embedder = embeddings.embedder
    if embedder is None or embeddings.paused or not found:
        return none
    texts = [(definition(s.name, s.description, s.keywords), None) for s in found]
    try:
        definitions = await on_embedding_thread(embedder.embed_batch, texts)
    except Exception as error:
        # Only the checks are lost: the suggestions are stored all the same.
        log.error("Topic suggestions not embedded", exc_info=error)
        return none
    recent = np.isin(embeddings.vectors.ids, recent_with_vectors(db))
    checked = []
    for suggestion, vector in zip(found, definitions, strict=True):
        positives = {item_id for item_id, belongs in suggestion.examples if belongs}
        tagged = _tagged(embeddings.vectors, recent, vector, positives)
        similar = closest_topic(db, embeddings, user_id, None, vector, positives)
        checked.append((tagged, None if similar is None else similar.id))
    return checked


def forget_dismissed(db: sqlite3.Connection, user_id: int) -> None:
    """Keeps the last `DISMISSED_KEPT` dismissed names, in the caller's
    transaction."""
    db.execute(
        "DELETE FROM topic_suggestions WHERE user_id = :user"
        " AND status = 'dismissed' AND id NOT IN (SELECT id FROM"
        " topic_suggestions WHERE user_id = :user AND status = 'dismissed'"
        " ORDER BY created_at DESC, id DESC LIMIT :kept)",
        {"user": user_id, "kept": DISMISSED_KEPT},
    )


def _tagged(
    vectors: Vectors, recent: np.ndarray, vector: np.ndarray, positives: set[int]
) -> int:
    """How many recent articles Add would tag: the prototype of the definition
    and the ✓ articles, at the threshold they give, and the ✓ articles
    themselves (the model's ✗ start unticked, so Add doesn't save them)."""
    found = [vectors.get(item_id) for item_id in sorted(positives)]
    examples = [v for v in found if v is not None]
    proto = prototype(vector, examples)
    threshold = (
        best_threshold(
            [
                float(c)
                for c in centered_cosines(np.array(examples), vectors.center, proto)
            ],
            [],
            vectors.thresholds.topic,
        )
        if len(examples) >= MIN_EXAMPLES
        else vectors.thresholds.topic
    )
    cosines = centered_cosines(vectors.matrix, vectors.center, proto)
    tags = (cosines >= threshold - ROUNDING) | np.isin(vectors.ids, list(positives))
    return int(np.sum(recent & tags))


def _store(
    db: sqlite3.Connection,
    user_id: int,
    found: Sequence[Suggestion],
    checked: Sequence[Checked],
    automatic: bool,
) -> list[int]:
    """Stored as pending, the oldest past `PENDING_KEPT` dismissed."""
    created_at = db_time(datetime.now(UTC))
    with transaction(db):
        ids = []
        for suggestion, (tagged, similar) in zip(found, checked, strict=True):
            examples = [
                {"item_id": item_id, "positive": belongs}
                for item_id, belongs in suggestion.examples
            ]
            [suggestion_id] = db.execute(
                "INSERT INTO topic_suggestions (user_id, name, description,"
                " keywords, examples_json, status, tagged, similar_to, automatic,"
                " created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?,"
                # The topic may have been deleted since.
                " (SELECT id FROM topics WHERE id = ? AND user_id = ?), ?, ?)"
                " RETURNING id",
                (
                    user_id,
                    suggestion.name,
                    suggestion.description,
                    suggestion.keywords,
                    json.dumps(examples),
                    tagged,
                    similar,
                    user_id,
                    automatic,
                    created_at,
                ),
            ).fetchone()
            ids.append(suggestion_id)
        # Pushed out unseen, they are remembered as dismissed: suggested
        # again, they would come back with nobody having chosen them.
        db.execute(
            f"UPDATE topic_suggestions SET status = 'dismissed', created_at = :now,"
            f" examples_json = '[]', tagged = NULL, similar_to = NULL"
            f" WHERE user_id = :user AND status = 'pending' AND id NOT IN"
            f" (SELECT id FROM topic_suggestions WHERE user_id = :user"
            f" AND status = 'pending' ORDER BY {_NEWEST} LIMIT :kept)",
            {"user": user_id, "kept": PENDING_KEPT, "now": created_at},
        )
        forget_dismissed(db, user_id)
    return ids


_NEWEST = "created_at DESC, id"
"""Newest first; within one call, in the model's order (as `pending`)."""


def pending(db: sqlite3.Connection, user_id: int) -> list[TopicSuggestion]:
    """The user's pending suggestions, their examples whose article is gone
    left out."""
    rows = db.execute(
        "SELECT s.id, s.name, s.description, s.keywords, s.examples_json,"
        " s.tagged, s.similar_to, t.name, s.automatic, s.created_at"
        " FROM topic_suggestions s LEFT JOIN topics t ON t.id = s.similar_to"
        " WHERE s.user_id = ? AND s.status = 'pending'"
        " ORDER BY s.created_at DESC, s.id",
        (user_id,),
    ).fetchall()
    examples = [json.loads(row[4]) for row in rows]
    ids = sorted({e["item_id"] for each in examples for e in each})
    titles = dict(
        db.execute(
            "SELECT id, title FROM items WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        ).fetchall()
    )
    return [
        TopicSuggestion(
            id=row[0],
            name=row[1],
            description=row[2],
            keywords=row[3],
            examples=[
                SuggestionExample(
                    item_id=e["item_id"],
                    title=titles[e["item_id"]],
                    belongs=e["positive"],
                )
                for e in each
                if e["item_id"] in titles
            ],
            tagged=row[5],
            similar_to=None if row[6] is None else TopicRef(id=row[6], name=row[7]),
            automatic=bool(row[8]),
            created_at=datetime.fromisoformat(row[9]),
        )
        for row, each in zip(rows, examples, strict=True)
    ]
