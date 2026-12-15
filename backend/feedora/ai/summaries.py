"""`POST /api/items/{id}/summary`: the article's summary, streamed as it is
written and stored when it ends (architecture §11.5). Regenerate is the same
call and replaces the stored one; a summary left before its end is not kept.

The answer is a `text/event-stream` of `delta` events (`{"text"}`), then one
`done` (tokens, cost and the stored summary) or one `error` (a problem's
`code` and `detail`). What fails before the provider is called, such as no
text model, is an ordinary problem response.

A big call asks first, for an article as for a discussion (ai/discussion.py):
when the prompt is over `ASK_ABOVE_TOKENS`, whatever the model's prices, the
stream's only event is `confirm` with its size, and the provider is not
called. The same request with `confirmed` then runs it."""

import logging
import sqlite3
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Path, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from feedora import prompts
from feedora.ai.calls import call, mark_ai_action
from feedora.ai.client import Client, ProviderError, Target, Usage
from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.secrets import Secrets
from feedora.ai.tasks import (
    DISCUSSION_SUMMARY,
    SUMMARY,
    Detail,
    Language,
    LlmTask,
    Prompt,
    answer_text,
)
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.core.sse import EventStream, event
from feedora.items.listing import MAX_ID
from feedora.items.storage import decompress

log = logging.getLogger(__name__)

router = APIRouter()

ASK_ABOVE_TOKENS = 50_000


class Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False


class Confirm(BaseModel):
    """The `confirm` event's data: the prompt's size, or for a digest its
    estimate, the expected answer included."""

    tokens: int
    # USD, at the model setting's prices; null when one isn't set.
    cost: float | None


class ArticleSummary(BaseModel):
    tldr: str
    # Without their "- "; empty when the output had another shape, then kept
    # whole as the TL;DR.
    points: list[str]
    # The output language's tag it was written in.
    lang: str
    model: str
    created_at: datetime
    # Written in another language than the current output language.
    other_language: bool
    # The detail level it was written at, and whether it isn't the current one.
    detail: Detail
    other_detail: bool
    # The article's text changed since.
    text_changed: bool
    # The article's middle was left out to fit the model's limit.
    shortened: bool
    # What the call that wrote it used, input and output, and cost in USD;
    # null when unknown.
    tokens: int | None = None
    cost: float | None = None


class DiscussionSummary(BaseModel):
    """The summary of the article's HN threads, as the model wrote it."""

    text: str
    lang: str
    model: str
    created_at: datetime
    other_language: bool
    detail: Detail
    other_detail: bool
    # Only the earliest comments fitted the model's limit.
    shortened: bool
    # What the call that wrote it used, input and output, and cost in USD;
    # null when unknown.
    tokens: int | None = None
    cost: float | None = None


class SummaryDone(BaseModel):
    """The `done` event's data."""

    tokens_in: int
    tokens_out: int
    # USD; null when unknown.
    cost: float | None
    summary: ArticleSummary | DiscussionSummary


@router.post(
    "/items/{item_id}/summary",
    # Its base class: FastAPI reads the documented status from the signature.
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def summarize(
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    asked: Annotated[Asked | None, Body()] = None,
) -> EventStream:
    state = request.app.state
    db = state.db.writer
    p = _prompt(db, state.secrets, session, item_id)
    size = sized(p.setting, p.prompt.tokens)
    if not (asked and asked.confirmed) and asks(size):
        return EventStream(ask(size))
    if mark_ai_action(db, session.user_id, item_id):
        request.app.state.retrain.soon(session.user_id)
    written = Written(
        kind="article",
        task=SUMMARY,
        item_id=item_id,
        language=p.language,
        detail=p.detail,
        prompt=p.prompt,
        prompt_hash=prompts.prompt_hash(SUMMARY.template, p.setting.extra_instructions),
        text_hash=p.text_hash,
    )
    return EventStream(stream_summary(state.ai_client, db, p.target, written))


@router.get("/items/{item_id}/summary/size")
async def summary_size(
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Confirm:
    """What Summarize would send now, shown before it: no model is called."""
    state = request.app.state
    p = _prompt(state.db.reader, state.secrets, session, item_id)
    return sized(p.setting, p.prompt.tokens)


@dataclass(frozen=True)
class _ArticlePrompt:
    target: Target
    setting: ModelSetting
    language: Language
    detail: Detail
    prompt: Prompt
    text_hash: str | None


def _prompt(
    db: sqlite3.Connection, secrets: Secrets, session: Session, item_id: int
) -> _ArticlePrompt:
    """The summary prompt of article `item_id`, as it would be sent now."""
    row = db.execute(
        "SELECT i.title, t.content_md_z, i.text_hash"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    title, text_z, text_hash = row
    target, setting = read_target(db, secrets, SUMMARY.model)
    language = output_language(db, session.user_id)
    detail = summary_detail(db)
    # Too long for the limit: LimitTooSmall, a 409.
    prompt = SUMMARY.prompt(
        title=title,
        article=decompress(text_z) if text_z is not None else "",
        language=language,
        detail=detail,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
    return _ArticlePrompt(target, setting, language, detail, prompt, text_hash)


def sized(setting: ModelSetting, tokens_in: int) -> Confirm:
    """The prompt's size: the answer's length isn't known before it's written."""
    cost = None if setting.price_in is None else tokens_in * setting.price_in / 1e6
    return Confirm(tokens=tokens_in, cost=cost)


def asks(size: Confirm) -> bool:
    return size.tokens > ASK_ABOVE_TOKENS


async def ask(size: Confirm) -> AsyncGenerator[str]:
    yield event("confirm", size.model_dump())


def limit_too_small(what: str) -> Problem:
    """`LimitTooSmall` for what isn't an article."""
    return Problem(
        409,
        "ai_limit_too_small",
        f"The model's max input tokens leave no room for the {what}.",
    )


@dataclass(frozen=True)
class Written:
    """What a summary is made from, stored with it."""

    kind: Literal["article", "discussion"]
    task: LlmTask
    item_id: int
    language: Language
    detail: Detail
    prompt: Prompt
    prompt_hash: str
    # The article text's; none for a discussion.
    text_hash: str | None


async def stream_summary(
    client: Client, db: sqlite3.Connection, target: Target, written: Written
) -> AsyncGenerator[str]:
    """The summary's events: it is stored, replacing the earlier one, only when
    the answer ends."""

    def done(usage: Usage, text: str) -> SummaryDone:
        return SummaryDone(
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            cost=usage.cost,
            summary=store_summary(db, usage, written, text),
        )

    async with aclosing(
        stream_answer(
            client,
            db,
            written.task,
            target,
            written.prompt.text,
            done,
            item_id=written.item_id,
        )
    ) as events:
        async for each in events:
            yield each


async def stream_answer(
    client: Client,
    db: sqlite3.Connection,
    task: LlmTask,
    target: Target,
    prompt: str,
    done: Callable[[Usage, str], BaseModel],
    item_id: int | None = None,
) -> AsyncGenerator[str]:
    """A one-message call's events: a `delta` for each piece of the answer,
    then `done` with what `done` stores from the whole answer, or `error`.
    Nothing is stored when the call fails or the reader leaves before its
    end."""
    usage, parts = Usage(), []
    messages = [{"role": "user", "content": prompt}]
    try:
        async with aclosing(
            call(client, db, task, target, messages, usage=usage, item_id=item_id)
        ) as deltas:
            async for delta in deltas:
                parts.append(delta)
                yield event("delta", {"text": delta})
        text = answer_text("".join(parts))
        if not text:
            raise ProviderError("ai_bad_response", "The model wrote nothing.")
    except Problem as error:
        yield event("error", error.fields())
        return
    try:
        stored = done(usage, text)
    except sqlite3.Error as error:
        log.error(
            "Answer not stored",
            extra={"fields": {"task": task.name, "item_id": item_id, "error": error}},
        )
        yield event("error", {"code": "internal_error", "detail": "Not saved."})
        return
    yield event("done", stored.model_dump(mode="json"))


def store_summary(
    db: sqlite3.Connection, usage: Usage, written: Written, text: str
) -> ArticleSummary | DiscussionSummary:
    """Stored with the model that answered, set once the call ended."""
    assert usage.model is not None
    # As stored, to the second.
    created_at = datetime.now(UTC).replace(microsecond=0)
    with transaction(db):
        db.execute(
            "INSERT OR REPLACE INTO summaries (item_id, kind, lang, detail, text,"
            " model, prompt_hash, text_hash, shortened, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                written.item_id,
                written.kind,
                written.language.tag,
                written.detail,
                text,
                usage.model,
                written.prompt_hash,
                written.text_hash,
                written.prompt.shortened,
                db_time(created_at),
            ),
        )
    if written.kind == "discussion":
        return DiscussionSummary(
            text=text,
            lang=written.language.tag,
            model=usage.model,
            created_at=created_at,
            other_language=False,
            detail=written.detail,
            other_detail=False,
            shortened=written.prompt.shortened,
            tokens=usage.tokens_in + usage.tokens_out,
            cost=usage.cost,
        )
    return _summary(
        text,
        written.language.tag,
        usage.model,
        created_at,
        other_language=False,
        detail=written.detail,
        other_detail=False,
        text_changed=False,
        shortened=written.prompt.shortened,
        used=(usage.tokens_in + usage.tokens_out, usage.cost),
    )


def article_summary(
    db: sqlite3.Connection,
    item_id: int,
    text_hash: str | None,
    language: Language,
    detail: Detail,
) -> ArticleSummary | None:
    """The stored summary, flagged against the article's current text hash,
    the current output language and the current detail level."""
    row = db.execute(
        "SELECT text, lang, detail, model, created_at, text_hash, shortened"
        " FROM summaries WHERE item_id = ? AND kind = 'article'",
        (item_id,),
    ).fetchone()
    if row is None:
        return None
    text, lang, written_at, model, created_at, made_from, shortened = row
    return _summary(
        text,
        lang,
        model,
        datetime.fromisoformat(created_at),
        other_language=lang != language.tag,
        detail=written_at,
        other_detail=written_at != detail,
        text_changed=made_from != text_hash,
        shortened=bool(shortened),
        used=_used(db, item_id, SUMMARY, created_at),
    )


def discussion_summary(
    db: sqlite3.Connection, item_id: int, language: Language, detail: Detail
) -> DiscussionSummary | None:
    """The stored discussion summary, flagged against the current output
    language and detail level."""
    row = db.execute(
        "SELECT text, lang, detail, model, created_at, shortened FROM summaries"
        " WHERE item_id = ? AND kind = 'discussion'",
        (item_id,),
    ).fetchone()
    if row is None:
        return None
    text, lang, written_at, model, created_at, shortened = row
    tokens, cost = _used(db, item_id, DISCUSSION_SUMMARY, created_at)
    return DiscussionSummary(
        text=text,
        lang=lang,
        model=model,
        created_at=datetime.fromisoformat(created_at),
        other_language=lang != language.tag,
        detail=written_at,
        other_detail=written_at != detail,
        shortened=bool(shortened),
        tokens=tokens,
        cost=cost,
    )


def _used(
    db: sqlite3.Connection, item_id: int, task: LlmTask, created_at: str
) -> tuple[int | None, float | None]:
    """The tokens and cost of the call that wrote a summary stored at
    `created_at`: it ended just before it was stored, and a later call that
    failed wrote no summary."""
    row = db.execute(
        "SELECT tokens_in + tokens_out, cost FROM llm_usage"
        " WHERE item_id = ? AND task = ? AND created_at <= ?"
        " ORDER BY created_at DESC, id DESC LIMIT 1",
        (item_id, task.name, created_at),
    ).fetchone()
    return row or (None, None)


def _summary(
    text: str,
    lang: str,
    model: str,
    created_at: datetime,
    *,
    other_language: bool,
    detail: Detail,
    other_detail: bool,
    text_changed: bool,
    shortened: bool,
    used: tuple[int | None, float | None],
) -> ArticleSummary:
    parsed = SUMMARY.parse(text)
    return ArticleSummary(
        tldr=parsed.tldr,
        points=list(parsed.points),
        lang=lang,
        model=model,
        created_at=created_at,
        other_language=other_language,
        detail=detail,
        other_detail=other_detail,
        text_changed=text_changed,
        shortened=shortened,
        tokens=used[0],
        cost=used[1],
    )


def summary_text(db: sqlite3.Connection, item_id: int) -> str | None:
    """The stored summary as the model wrote it, for the chat's context."""
    row = db.execute(
        "SELECT text FROM summaries WHERE item_id = ? AND kind = 'article'",
        (item_id,),
    ).fetchone()
    return row[0] if row else None
