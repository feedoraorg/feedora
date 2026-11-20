"""The digests API (architecture §12): what a digest would cover and cost."""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.summaries import asks, sized
from feedora.ai.tasks import DIGEST, DigestPrompt, Language, neutralized, unlinked
from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem
from feedora.digests.selection import Selection, select
from feedora.items.listing import MAX_ID

router = APIRouter(prefix="/digests")

SourceId = Annotated[int | None, Query(ge=1, le=MAX_ID)]
Days = Annotated[int, Query(ge=1, le=30)]


class Estimate(BaseModel):
    # The unread articles found, then the stories they make, one article each.
    articles: int
    stories: int
    # Of those, the stories with a text passed as their headline only (past
    # the best 50, or the room left), and those left out, past the model's
    # max input tokens.
    headlines: int
    left_out: int
    # The prompt's size, and its cost in USD at the input price; null when it
    # isn't set.
    tokens: int
    cost: float | None
    # Writing it asks first (a `confirm` event), as a long summary does.
    asks: bool


@router.get("/estimate")
async def estimate_digest(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    source: SourceId = None,
    days: Days = 1,
) -> Estimate:
    state = request.app.state
    db = state.db.reader
    _, setting = read_target(db, state.secrets, DIGEST.model)
    language = output_language(db, session.user_id)
    found, prompt = _prepared(db, session.user_id, source, days, setting, language)
    if prompt is None:
        return Estimate(
            articles=0,
            stories=0,
            headlines=0,
            left_out=0,
            tokens=0,
            cost=None,
            asks=False,
        )
    size = sized(setting, prompt.tokens)
    return Estimate(
        articles=found.articles,
        stories=len(found.stories),
        headlines=prompt.headlines,
        left_out=len(found.stories) - len(prompt.covered),
        tokens=size.tokens,
        cost=size.cost,
        asks=asks(size),
    )


def _prepared(
    db: sqlite3.Connection,
    user_id: int,
    source: int | None,
    days: int,
    setting: ModelSetting,
    language: Language,
) -> tuple[Selection, DigestPrompt | None]:
    """The selection and its prompt, none when it found nothing. Too small a
    limit for one headline: LimitTooSmall, a 409."""
    scope = "the Stream, every source"
    if source is not None:
        row = db.execute(
            "SELECT coalesce(custom_title, title) FROM sources WHERE id = ?", (source,)
        ).fetchone()
        if row is None:
            raise Problem(404, "not_found", "This source doesn't exist.")
        scope = f"the source “{unlinked(neutralized(' '.join(row[0].split())))}”"
    found = select(db, user_id, source, days, datetime.now(UTC))
    if not found.stories:
        return found, None
    prompt = DIGEST.prompt(
        scope=scope,
        days=days,
        stories=found.stories,
        language=language,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
    return found, prompt
