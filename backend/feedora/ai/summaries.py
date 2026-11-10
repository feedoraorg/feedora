"""`POST /api/items/{id}/summary`: the article's summary, streamed as it is
written and stored when it ends (architecture §11.5). Regenerate is the same
call and replaces the stored one; a summary left before its end is not kept.

The answer is a `text/event-stream` of `delta` events (`{"text"}`), then one
`done` (tokens, cost and the stored summary) or one `error` (a problem's
`code` and `detail`). What fails before the provider is called, such as no
text model, is an ordinary problem response."""

import logging
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from feedora import prompts
from feedora.ai.calls import call
from feedora.ai.client import Client, ProviderError, Target, Usage
from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.tasks import SUMMARY, Language, LimitTooSmall, Prompt
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.sse import EventStream, event
from feedora.items.listing import MAX_ID
from feedora.items.storage import decompress

log = logging.getLogger(__name__)

router = APIRouter()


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
    # The article's text changed since.
    text_changed: bool
    # The article's middle was left out to fit the model's limit.
    shortened: bool


class SummaryDone(BaseModel):
    """The `done` event's data."""

    tokens_in: int
    tokens_out: int
    # USD; null when unknown.
    cost: float | None
    summary: ArticleSummary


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
) -> EventStream:
    state = request.app.state
    db = state.db.writer
    row = db.execute(
        "SELECT title, content_md_z, text_hash FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    title, text_z, text_hash = row
    target, setting = read_target(db, state.secrets, SUMMARY.model)
    language = output_language(db, session.user_id)
    try:
        prompt = SUMMARY.prompt(
            title=title,
            article=decompress(text_z) if text_z is not None else "",
            language=language,
            extra_instructions=setting.extra_instructions,
            max_input_tokens=setting.max_input_tokens,
        )
    except LimitTooSmall:
        raise Problem(
            409,
            "ai_limit_too_small",
            "The model's max input tokens leave no room for the article.",
        ) from None
    with transaction(db):
        # A ranking signal, whatever the call's outcome.
        db.execute(
            "INSERT INTO item_state (user_id, item_id, ai_action_at) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET ai_action_at = excluded.ai_action_at",
            (session.user_id, item_id, db_time(datetime.now(UTC))),
        )
    written = _Written(
        item_id=item_id,
        language=language,
        prompt=prompt,
        prompt_hash=prompts.prompt_hash(SUMMARY.template, setting.extra_instructions),
        text_hash=text_hash,
    )
    return EventStream(_stream(state.ai_client, db, target, written))


@dataclass(frozen=True)
class _Written:
    """What the summary is made from, stored with it."""

    item_id: int
    language: Language
    prompt: Prompt
    prompt_hash: str
    text_hash: str | None


async def _stream(
    client: Client, db: sqlite3.Connection, target: Target, written: _Written
) -> AsyncGenerator[str]:
    usage, parts = Usage(), []
    messages = [{"role": "user", "content": written.prompt.text}]
    try:
        async with aclosing(
            call(
                client,
                db,
                SUMMARY,
                target,
                messages,
                usage=usage,
                item_id=written.item_id,
            )
        ) as deltas:
            async for delta in deltas:
                parts.append(delta)
                yield event("delta", {"text": delta})
        text = "".join(parts).strip()
        if not text:
            raise ProviderError("ai_bad_response", "The model wrote nothing.")
    except Problem as error:
        yield event("error", {"code": error.code, "detail": error.detail})
        return
    try:
        summary = _store(db, target, written, text)
    except sqlite3.Error as error:
        log.error(
            "Summary not stored",
            extra={"fields": {"item_id": written.item_id, "error": error}},
        )
        yield event("error", {"code": "internal_error", "detail": "Not saved."})
        return
    done = SummaryDone(
        tokens_in=usage.tokens_in,
        tokens_out=usage.tokens_out,
        cost=usage.cost,
        summary=summary,
    )
    yield event("done", done.model_dump(mode="json"))


def _store(
    db: sqlite3.Connection, target: Target, written: _Written, text: str
) -> ArticleSummary:
    # As stored, to the second.
    created_at = datetime.now(UTC).replace(microsecond=0)
    with transaction(db):
        db.execute(
            "INSERT OR REPLACE INTO summaries (item_id, kind, lang, text, model,"
            " prompt_hash, text_hash, shortened, created_at)"
            " VALUES (?, 'article', ?, ?, ?, ?, ?, ?, ?)",
            (
                written.item_id,
                written.language.tag,
                text,
                target.model,
                written.prompt_hash,
                written.text_hash,
                written.prompt.shortened,
                db_time(created_at),
            ),
        )
    return _summary(
        text,
        written.language.tag,
        target.model,
        created_at,
        other_language=False,
        text_changed=False,
        shortened=written.prompt.shortened,
    )


def article_summary(
    db: sqlite3.Connection, item_id: int, text_hash: str | None, language: Language
) -> ArticleSummary | None:
    """The stored summary, flagged against the article's current text hash and
    the current output language."""
    row = db.execute(
        "SELECT text, lang, model, created_at, text_hash, shortened FROM summaries"
        " WHERE item_id = ? AND kind = 'article'",
        (item_id,),
    ).fetchone()
    if row is None:
        return None
    text, lang, model, created_at, made_from, shortened = row
    return _summary(
        text,
        lang,
        model,
        datetime.fromisoformat(created_at),
        other_language=lang != language.tag,
        text_changed=made_from != text_hash,
        shortened=bool(shortened),
    )


def _summary(
    text: str,
    lang: str,
    model: str,
    created_at: datetime,
    *,
    other_language: bool,
    text_changed: bool,
    shortened: bool,
) -> ArticleSummary:
    parsed = SUMMARY.parse(text)
    return ArticleSummary(
        tldr=parsed.tldr,
        points=list(parsed.points),
        lang=lang,
        model=model,
        created_at=created_at,
        other_language=other_language,
        text_changed=text_changed,
        shortened=shortened,
    )
