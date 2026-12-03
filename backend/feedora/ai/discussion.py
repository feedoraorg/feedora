"""`POST /api/items/{id}/discussion-summary`: the main viewpoints and corrections
in the article's discussion threads, streamed like the article summary
(ai/summaries.py). Each call fetches the threads again, so Regenerate sees the
newest comments; only the summary is stored.

The stream opens before the threads are fetched, with a `step` event, so the
reader sees progress while a slow site answers; what fails from then on comes
as an `error` event. A big call asks first, as an article's does
(ai/summaries.py); the confirmed request runs it on the threads just fetched,
kept for `KEPT_SECONDS`, so the site is asked once.

A thread is an appearance's comments link on a discussion site
(ai/thread_sites.py), in any source, or the article's own address on one for
an appearance without such a link."""

import sqlite3
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Request
from fastapi.responses import StreamingResponse

from feedora import prompts
from feedora.ai.calls import mark_ai_action
from feedora.ai.client import Target
from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.summaries import (
    Asked,
    Written,
    ask,
    asks,
    limit_too_small,
    sized,
    stream_summary,
)
from feedora.ai.tasks import (
    BYTES_PER_TOKEN,
    DISCUSSION_SUMMARY,
    Detail,
    Language,
    Prompt,
)
from feedora.ai.thread_sites import threads_of
from feedora.ai.threads import (
    POST,
    Comment,
    Reach,
    Site,
    no_discussion,
)
from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.core.sse import EventStream, event
from feedora.items.listing import MAX_ID

router = APIRouter()

KEPT_SECONDS = 10 * 60


class Fetched:
    """The threads of the articles last asked about, for the confirmed request
    that follows a `confirm`."""

    def __init__(self) -> None:
        self._kept: dict[int, tuple[float, list[list[Comment]]]] = {}

    def keep(self, item_id: int, threads: list[list[Comment]]) -> None:
        now = time.monotonic()
        self._kept = {key: kept for key, kept in self._kept.items() if kept[0] > now}
        self._kept[item_id] = (now + KEPT_SECONDS, threads)

    def take(self, item_id: int) -> list[list[Comment]] | None:
        until, threads = self._kept.pop(item_id, (0.0, None))
        return threads if until > time.monotonic() else None


@router.post(
    "/items/{item_id}/discussion-summary",
    # Its base class: FastAPI reads the documented status from the signature.
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def summarize_discussion(
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    asked: Annotated[Asked | None, Body()] = None,
) -> EventStream:
    state = request.app.state
    confirmed = asked is not None and asked.confirmed
    db = state.db.writer
    row = db.execute("SELECT title FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    found = threads_of(db, item_id)
    if not found:
        raise no_discussion("This article has no discussion thread.")
    target, setting = read_target(db, state.secrets, DISCUSSION_SUMMARY.model)
    wanted = Wanted(
        item_id=item_id,
        user_id=session.user_id,
        title=row[0],
        threads=found,
        target=target,
        setting=setting,
        language=output_language(db, session.user_id),
        detail=summary_detail(db),
        confirmed=confirmed,
    )
    return EventStream(_summary_events(state, db, wanted))


@dataclass(frozen=True)
class Wanted:
    """A discussion summary asked for, once the checks that need no fetch
    passed."""

    item_id: int
    user_id: int
    title: str
    threads: list[tuple["Site", str]]
    target: Target
    setting: ModelSetting
    language: Language
    detail: Detail
    confirmed: bool


async def _summary_events(
    state: Any, db: sqlite3.Connection, asked: Wanted
) -> AsyncGenerator[str]:
    """The stream: the threads fetched, unless kept for a confirmation, then
    the question or the summary as it is written."""
    threads = asked.confirmed and state.discussions.take(asked.item_id)
    if not threads:
        yield event("step", {"step": "fetching"})
        try:
            threads = await _fetched(Reach.of(state), asked.threads)
        except Problem as error:
            yield _error(error)
            return
    setting = asked.setting
    variables = {
        "title": asked.title,
        "language": asked.language,
        "detail": asked.detail,
        "extra_instructions": setting.extra_instructions,
    }
    empty = DISCUSSION_SUMMARY.prompt(discussion="", **variables)
    room = setting.max_input_tokens - DISCUSSION_SUMMARY.output_room(asked.detail)
    discussion, shortened = trimmed(threads, room - empty.tokens)
    if not discussion:
        yield _error(limit_too_small("comments"))
        return
    prompt = DISCUSSION_SUMMARY.prompt(discussion=discussion, **variables)
    size = sized(setting, prompt.tokens)
    if not asked.confirmed and asks(size):
        state.discussions.keep(asked.item_id, threads)
        async for question in ask(size):
            yield question
        return
    yield event("step", {"step": "writing"})
    # Once the reader is still there to have it written.
    if mark_ai_action(db, asked.user_id, asked.item_id):
        state.retrain.soon(asked.user_id)
    written = Written(
        kind="discussion",
        task=DISCUSSION_SUMMARY,
        item_id=asked.item_id,
        language=asked.language,
        detail=asked.detail,
        prompt=Prompt(prompt.text, prompt.tokens, shortened),
        prompt_hash=prompts.prompt_hash(
            DISCUSSION_SUMMARY.template, setting.extra_instructions
        ),
        text_hash=None,
    )
    async with aclosing(
        stream_summary(state.ai_client, db, asked.target, written)
    ) as events:
        async for summary_event in events:
            yield summary_event


async def _fetched(
    reach: Reach, threads: list[tuple[Site, str]]
) -> list[list[Comment]]:
    """The comments of the threads the sites still have. Raises the problem
    for none left: removed, or without comments."""
    fetched = [(site, await site.fetch(reach, site, key)) for site, key in threads]
    kept = [comments for _, comments in fetched if comments is not None]
    if not kept:
        site = fetched[0][0]
        raise Problem(
            409,
            "discussion_removed",
            f"This discussion was removed from {site.name}.",
        )
    if not any(c.depth != POST for comments in kept for c in comments):
        raise no_discussion("Its discussion threads have no comments yet.")
    return kept


def _error(problem: Problem) -> str:
    return event("error", problem.fields())


def trimmed(threads: list[list[Comment]], room: int) -> tuple[str, bool]:
    """The threads' comments that fit `room` tokens, each thread in thread
    order and the threads apart, and whether some were left out. They are
    taken breadth first: every top-level comment, then their answers, one
    level at a time, the earliest first within a level, so a big thread is
    read across its whole discussion, not only its first hours. A comment too
    long for what is left is skipped, and so are its answers, which would read
    without what they answer. The posts, a level above, come first, and
    nothing when no comment fits beside them."""
    size = room * BYTES_PER_TOKEN
    order = sorted(
        (comment.depth, comment.created, n, i)
        for n, comments in enumerate(threads)
        for i, comment in enumerate(comments)
    )
    kept: set[tuple[int, int]] = set()
    started: set[int] = set()
    # The blank line between two threads is counted with a thread's first line.
    used = -2
    for *_, n, i in order:
        comment = threads[n][i]
        if comment.parent is not None and (n, comment.parent) not in kept:
            continue
        cost = len(comment.line().encode()) + 1 + (0 if n in started else 2)
        if used + cost > size:
            continue
        kept.add((n, i))
        started.add(n)
        used += cost
    if all(threads[n][i].depth == POST for n, i in kept):
        return "", True
    blocks = [
        "\n".join(c.line() for i, c in enumerate(comments) if (n, i) in kept)
        for n, comments in enumerate(threads)
    ]
    text = "\n\n".join(block for block in blocks if block)
    return text, len(kept) < len(order)
