# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/items/{id}/chat`: one saved conversation per article (architecture
§11.4, §11.5). Each request asks a new question, regenerates the last answer or
edits the last question, and streams the answer like a summary: `delta`
events, then `done` (the answer's index, tokens, cost and the answer) or
`error`. The question and its answer are stored together when the stream ends,
or when the client leaves (Stop), the answer then marked `stopped`. A call
that fails stores nothing, so the question can be sent again.

A big request asks first, as a summary does (ai/summaries.py), once per
conversation: when it is over the limit and the conversation's last request
wasn't, the stream's only event is `confirm` with its size."""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from feedora.ai.calls import call, mark_ai_action
from feedora.ai.client import Client, ProviderError, Target, Usage
from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.summaries import ask, asks, sized, summary_text
from feedora.ai.tasks.answers import answer_text
from feedora.ai.tasks.articles import CHAT, STORY_ARTICLES, StoryArticle
from feedora.ai.tasks.base import LimitTooSmall, estimate_tokens
from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.core.sse import NOT_SAVED, EventStream, event, event_route
from feedora.embeddings.vectors import Vectors
from feedora.items.storage import check_item, decompress, item_text
from feedora.stories.members import story_members

log = logging.getLogger(__name__)

router = APIRouter(prefix="/items/{item_id}/chat")


_answering: set[tuple[int, int]] = set()
"""The (user, article) conversations with a question being answered, so a
second question, from another tab, isn't paid for and then dropped as
`chat_changed`."""
Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8_000)
]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    # An answer cut short by Stop is `stopped`.
    status: Literal["done", "stopped"]
    # The answer's model and cost in USD (null when unknown); null for questions.
    model: str | None = None
    cost: float | None = None
    created_at: datetime
    # The oldest turns were left out of this answer's request, to fit the limit.
    trimmed: bool = False
    # The estimated size of this answer's request; null for questions and for
    # answers from before it was kept.
    request_tokens: int | None = None
    # The language the answer was asked in; null for questions and for answers
    # from before it was kept.
    lang: str | None = None


_MESSAGES = TypeAdapter(list[ChatMessage])


class Chat(BaseModel):
    messages: list[ChatMessage]
    # The article's text changed since the conversation started.
    text_changed: bool


class Turn(BaseModel):
    """The turn an edit or a regeneration replaces, as the page shows it."""

    model_config = ConfigDict(extra="forbid")

    # The question's place in the conversation's messages, and its text.
    index: Annotated[int, Field(ge=0)]
    question: Question


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Ask a new question, regenerate the last answer, or edit the last question.
    action: Literal["ask", "regenerate", "edit"]
    # For ask and edit.
    question: Question | None = None
    # For regenerate and edit.
    replaces: Turn | None = None
    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False

    @model_validator(mode="after")
    def _check(self) -> "ChatRequest":
        if (self.question is None) != (self.action == "regenerate"):
            raise ValueError("question: needed to ask or edit, and only then")
        if (self.replaces is None) != (self.action == "ask"):
            raise ValueError("replaces: needed to regenerate or edit, and only then")
        return self


class ChatDone(BaseModel):
    """The `done` event's data."""

    # The answer's place in the conversation's messages.
    index: int
    tokens_in: int
    tokens_out: int
    cost: float | None
    message: ChatMessage


@router.get("")
async def get_chat(
    item_id: RowId,
    request: Request,
    session: SignedIn,
) -> Chat:
    db = request.app.state.db.reader
    text_hash = item_text(db, item_id).text_hash
    messages, started_with, _ = _conversation(db, session.user_id, item_id)
    return Chat(
        messages=messages, text_changed=bool(messages) and started_with != text_hash
    )


@router.delete("", status_code=204)
async def clear_chat(
    item_id: RowId,
    request: Request,
    session: SignedIn,
) -> Response:
    db = request.app.state.db.writer
    check_item(db, item_id)
    with transaction(db):
        db.execute(
            "DELETE FROM chats WHERE user_id = ? AND item_id = ?",
            (session.user_id, item_id),
        )
    return Response(status_code=204)


@event_route(router.post, "")
async def post_chat(
    item_id: RowId,
    body: ChatRequest,
    request: Request,
    session: SignedIn,
) -> EventStream:
    state = request.app.state
    db = state.db.writer
    article = item_text(db, item_id)
    key = (session.user_id, item_id)
    if key in _answering:
        raise Problem(409, "chat_busy", "A question on this article is being answered.")
    messages, started_with, stored = _conversation(db, session.user_id, item_id)
    last_request, last_answer = messages[:-1], messages[-1:]
    # Asking and editing always bring a question (ChatRequest).
    last_question = ""
    if body.action != "ask":
        # The conversation always ends with an answer.
        if not messages:
            raise Problem(409, "chat_empty", "There is no answer to replace yet.")
        last_question = messages[-2].content
        messages = messages[:-2]
        # Another page may have asked since: its turn isn't this one's to drop.
        if body.replaces != Turn(index=len(messages), question=last_question):
            raise _Changed
    question = body.question or last_question
    target, setting = read_target(db, state.secrets, CHAT.model)
    language = output_language(db, session.user_id)
    prompt = CHAT.prompt(
        title=article.title,
        article=article.text,
        summary=summary_text(db, item_id),
        **setting.prompt_options(language),
        story=_story(db, session.user_id, item_id, state.embeddings.vectors),
    )
    asked = ChatMessage(role="user", content=question, status="done", created_at=_now())
    kept = [*messages, asked]
    room = setting.max_input_tokens - CHAT.max_output_tokens - prompt.tokens
    if estimate_tokens(question) > room:
        raise LimitTooSmall
    turns = _fitted(kept, room)
    size = sized(setting, prompt.tokens + _tokens(turns))
    if not body.confirmed and asks(size):
        # The answer to a request as big was agreed to already.
        before = last_answer[0].request_tokens if last_answer else None
        if before is None:
            before = prompt.tokens + _tokens(_fitted(last_request, room))
        if not last_request or not asks(sized(setting, before)):
            return EventStream(ask(size))
    mark_ai_action(state, session.user_id, item_id)
    conversation = _Conversation(
        user_id=session.user_id,
        item_id=item_id,
        # A conversation started again notes the text it starts from.
        text_hash=started_with if messages else article.text_hash,
        kept=kept,
        trimmed=len(turns) < len(kept),
        request_tokens=size.tokens,
        lang=language.tag,
        stored=stored,
    )
    sent = [
        {"role": "system", "content": prompt.text},
        *({"role": m.role, "content": m.content} for m in turns),
    ]
    _answering.add(key)
    return EventStream(
        _stream(state.ai_client, db, target, sent, conversation),
        ended=lambda: _answering.discard(key),
    )


class _Conversation(BaseModel):
    """What the answer is stored with."""

    user_id: int
    item_id: int
    text_hash: str | None
    # The messages up to the question answered.
    kept: list[ChatMessage]
    trimmed: bool
    request_tokens: int
    lang: str
    # The conversation as read when the question came, None when there was none.
    stored: str | None


async def _stream(
    client: Client,
    db: sqlite3.Connection,
    target: Target,
    sent: list[dict[str, str]],
    conversation: _Conversation,
) -> AsyncGenerator[str]:
    usage, parts = Usage(), []
    try:
        async with aclosing(
            call(
                client,
                db,
                CHAT,
                target,
                sent,
                usage=usage,
                item_id=conversation.item_id,
            )
        ) as deltas:
            async for delta in deltas:
                parts.append(delta)
                yield event("delta", {"text": delta})
        if not answer_text("".join(parts)):
            raise ProviderError("ai_bad_response", "The model wrote nothing.")
    except Problem as error:
        yield event("error", error.fields())
        return
    except (asyncio.CancelledError, GeneratorExit):
        # Stopped: the client left. Kept once the provider took the call and
        # wrote something, since an empty answer can't be sent back.
        if usage.accepted and answer_text("".join(parts)):
            _save_quietly(db, conversation, parts, usage)
        raise
    answer = _answer(conversation, parts, usage, "done")
    try:
        _save(db, conversation, answer)
    except _Changed as error:
        yield event("error", error.fields())
        return
    except sqlite3.Error as error:
        log.error("Chat answer not stored", extra={"fields": {"error": error}})
        yield NOT_SAVED
        return
    done = ChatDone(
        index=len(conversation.kept),
        tokens_in=usage.tokens_in,
        tokens_out=usage.tokens_out,
        cost=usage.cost,
        message=answer,
    )
    yield event("done", done.model_dump(mode="json"))


def _answer(
    conversation: _Conversation,
    parts: list[str],
    usage: Usage,
    status: Literal["done", "stopped"],
) -> ChatMessage:
    return ChatMessage(
        role="assistant",
        content=answer_text("".join(parts)),
        status=status,
        model=usage.model,
        cost=usage.cost,
        created_at=_now(),
        trimmed=conversation.trimmed,
        request_tokens=conversation.request_tokens,
        lang=conversation.lang,
    )


def _save_quietly(
    db: sqlite3.Connection,
    conversation: _Conversation,
    parts: list[str],
    usage: Usage,
) -> None:
    try:
        _save(db, conversation, _answer(conversation, parts, usage, "stopped"))
    except _Changed:
        pass
    except sqlite3.Error as error:
        # The stop must go on.
        log.error("Chat answer not stored", extra={"fields": {"error": error}})


def _save(
    db: sqlite3.Connection, conversation: _Conversation, answer: ChatMessage
) -> None:
    data = _MESSAGES.dump_json([*conversation.kept, answer]).decode()
    with transaction(db):
        row = db.execute(
            "SELECT messages_json FROM chats WHERE user_id = ? AND item_id = ?",
            (conversation.user_id, conversation.item_id),
        ).fetchone()
        if (row[0] if row else None) != conversation.stored:
            raise _Changed
        db.execute(
            "INSERT INTO chats (user_id, item_id, messages_json, text_hash, updated_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, item_id) DO UPDATE SET"
            " messages_json = excluded.messages_json,"
            " text_hash = excluded.text_hash, updated_at = excluded.updated_at",
            (
                conversation.user_id,
                conversation.item_id,
                data,
                conversation.text_hash,
                db_time(answer.created_at),
            ),
        )


class _Changed(Problem):
    """Another question was answered, or the conversation cleared, meanwhile:
    this answer or edit would overwrite it."""

    def __init__(self) -> None:
        super().__init__(
            409, "chat_changed", "The conversation changed meanwhile: reload it."
        )


def _fitted(turns: list[ChatMessage], room: int) -> list[ChatMessage]:
    """The latest turns that fit `room` tokens, dropped oldest first a question
    and its answer at a time; the question being asked always stays."""
    while len(turns) > 1 and _tokens(turns) > room:
        turns = turns[2:]
    return turns


def _tokens(turns: list[ChatMessage]) -> int:
    return sum(estimate_tokens(turn.content) for turn in turns)


def _story(
    db: sqlite3.Connection, user_id: int, item_id: int, vectors: Vectors
) -> list[StoryArticle]:
    """The story's other visible articles that have a text, closest first, as
    many as chat reads."""
    members = story_members(db, user_id, item_id, vectors)
    texts = dict(
        db.execute(
            "SELECT item_id, content_md_z FROM item_texts"
            f" WHERE item_id IN ({','.join('?' * len(members))})"
            " AND content_md_z IS NOT NULL",
            [member.id for member in members],
        )
    )
    kept = [member for member in members if member.id in texts][:STORY_ARTICLES]
    return [
        StoryArticle(
            member.title,
            [source.title for source in member.sources],
            decompress(texts[member.id]),
        )
        for member in kept
    ]


def _conversation(
    db: sqlite3.Connection, user_id: int, item_id: int
) -> tuple[list[ChatMessage], str | None, str | None]:
    """The stored messages, the text hash the conversation started from, and
    the stored JSON, which an answer checks before replacing it."""
    row = db.execute(
        "SELECT messages_json, text_hash FROM chats WHERE user_id = ? AND item_id = ?",
        (user_id, item_id),
    ).fetchone()
    if row is None:
        return [], None, None
    return _MESSAGES.validate_json(row[0]), row[1], row[0]


def _now() -> datetime:
    # As stored, to the second.
    return datetime.now(UTC).replace(microsecond=0)
