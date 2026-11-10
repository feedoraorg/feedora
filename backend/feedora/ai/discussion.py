"""`POST /api/items/{id}/discussion-summary`: the main viewpoints and corrections
in the article's Hacker News threads, streamed like the article summary
(ai/summaries.py). Each call fetches the threads again through Algolia's items
API, so Regenerate sees the newest comments; only the summary is stored."""

import html
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import StreamingResponse

from feedora import prompts
from feedora.ai.calls import mark_ai_action
from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.summaries import Written, limit_too_small, stream_summary
from feedora.ai.tasks import BYTES_PER_TOKEN, DISCUSSION_SUMMARY, Prompt, neutralized
from feedora.auth.sessions import Session, require_session
from feedora.core.http import Fetcher, FetchError, Purpose
from feedora.core.problems import Problem
from feedora.core.sse import EventStream
from feedora.core.threads import on_parsing_thread
from feedora.items.listing import MAX_ID
from feedora.sources.hn import API, SITE

router = APIRouter()

_BREAK = re.compile(r"<(?:p|br|pre)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")


@dataclass(frozen=True)
class Comment:
    depth: int
    """0 answers the article itself."""
    author: str
    text: str
    created: int
    """Its Unix time, which picks the comments kept when not all fit; one
    without its own has that of the comment it answers."""
    parent: int | None
    """The index in its thread of the comment it answers, if that one is
    listed."""

    def line(self) -> str:
        """As the prompt lists it, one per line, unable to close its block."""
        return neutralized(f"[{self.depth}] {self.author}: {self.text}")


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
) -> EventStream:
    state = request.app.state
    db = state.db.writer
    row = db.execute("SELECT title FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    stories = thread_ids(db, item_id)
    if not stories:
        raise _no_discussion("This article has no Hacker News thread.")
    target, setting = read_target(db, state.secrets, DISCUSSION_SUMMARY.model)
    language = output_language(db, session.user_id)
    threads = [await _fetch(state.fetcher, story) for story in stories]
    if not any(threads):
        raise _no_discussion("Its Hacker News threads have no comments yet.")
    variables = {
        "title": row[0],
        "language": language,
        "extra_instructions": setting.extra_instructions,
    }
    empty = DISCUSSION_SUMMARY.prompt(discussion="", **variables)
    room = setting.max_input_tokens - DISCUSSION_SUMMARY.max_output_tokens
    discussion, shortened = trimmed(threads, room - empty.tokens)
    if not discussion:
        raise limit_too_small("comments")
    prompt = DISCUSSION_SUMMARY.prompt(discussion=discussion, **variables)
    mark_ai_action(db, session.user_id, item_id)
    written = Written(
        kind="discussion",
        task=DISCUSSION_SUMMARY,
        item_id=item_id,
        language=language,
        prompt=Prompt(prompt.text, prompt.tokens, shortened),
        prompt_hash=prompts.prompt_hash(
            DISCUSSION_SUMMARY.template, setting.extra_instructions
        ),
        text_hash=None,
    )
    return EventStream(stream_summary(state.ai_client, db, target, written))


def thread_ids(db: sqlite3.Connection, item_id: int) -> list[int]:
    """The HN stories the article appeared as, in the order it was seen in
    them: from HN sources, or from feeds whose comments link to HN."""
    ids = []
    for [url] in db.execute(
        "SELECT comments_url FROM item_sources"
        " WHERE item_id = ? AND comments_url IS NOT NULL"
        " ORDER BY first_seen_at, source_id",
        (item_id,),
    ):
        story = _story(url)
        if story is not None and story not in ids:
            ids.append(story)
    return ids


STORY_ID_DIGITS = 12
"""Far more than HN's ids need; a longer one is no HN link."""


def _story(url: str) -> int | None:
    """The story id of `https://news.ycombinator.com/item?id=…`."""
    parts = urlsplit(url)
    if (
        parts.scheme.lower() not in ("http", "https")
        or parts.netloc.lower() != SITE
        or parts.path != "/item"
    ):
        return None
    value = parse_qs(parts.query).get("id", [""])[0]
    if not (value.isascii() and value.isdigit() and len(value) <= STORY_ID_DIGITS):
        return None
    return int(value)


async def _fetch(fetcher: Fetcher, story: int) -> list[Comment]:
    """The thread's comments; none when the story is gone (404)."""
    try:
        fetched = await fetcher.fetch(f"{API}/items/{story}", Purpose.FEED)
    except FetchError as error:
        raise _unreachable() from error
    if fetched.status == 404:
        return []
    if not 200 <= fetched.status < 300:
        raise _unreachable()
    try:
        answer = await on_parsing_thread(json.loads, fetched.body)
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise _unreachable() from error
    if not isinstance(answer, dict):
        raise _unreachable()
    return flattened(answer)


def flattened(story: dict[str, Any]) -> list[Comment]:
    """The thread's comments in thread order, each answer after the comment it
    answers. A deleted or flagged comment, which has no author or no text, is
    left out, and its answers are kept. Walked without recursion, however deep
    the thread."""
    comments: list[Comment] = []
    # (node, depth, the listed comment it answers, the time it inherits)
    stack: list[tuple[object, int, int | None, int]] = [
        (child, 0, None, 0) for child in reversed(_children(story))
    ]
    while stack:
        node, depth, parent, time = stack.pop()
        if not isinstance(node, dict):
            continue
        created = node.get("created_at_i")
        if type(created) is int:
            time = created
        author, text = node.get("author"), node.get("text")
        plain = _plain(text) if isinstance(text, str) else ""
        if isinstance(author, str) and author and plain:
            comments.append(Comment(depth, author, plain, time, parent))
            parent = len(comments) - 1
        stack.extend(
            (child, depth + 1, parent, time) for child in reversed(_children(node))
        )
    return comments


def _children(node: dict[str, Any]) -> list[object]:
    children = node.get("children")
    return children if isinstance(children, list) else []


def _plain(text: str) -> str:
    """A comment's HTML as one line of plain text."""
    text = html.unescape(_TAG.sub("", _BREAK.sub(" ", text)))
    return " ".join(text.split())


def trimmed(threads: list[list[Comment]], room: int) -> tuple[str, bool]:
    """The threads' comments that fit `room` tokens, the earliest first, each
    thread in thread order and the threads apart, and whether some were left
    out. A comment too long for what is left is skipped, and so are its
    answers, which would read without what they answer."""
    size = room * BYTES_PER_TOKEN
    order = sorted(
        (comment.created, n, i)
        for n, comments in enumerate(threads)
        for i, comment in enumerate(comments)
    )
    kept: set[tuple[int, int]] = set()
    started: set[int] = set()
    # The blank line between two threads is counted with a thread's first line.
    used = -2
    for _, n, i in order:
        comment = threads[n][i]
        if comment.parent is not None and (n, comment.parent) not in kept:
            continue
        cost = len(comment.line().encode()) + 1 + (0 if n in started else 2)
        if used + cost > size:
            continue
        kept.add((n, i))
        started.add(n)
        used += cost
    blocks = [
        "\n".join(c.line() for i, c in enumerate(comments) if (n, i) in kept)
        for n, comments in enumerate(threads)
    ]
    text = "\n\n".join(block for block in blocks if block)
    return text, len(kept) < len(order)


def _no_discussion(detail: str) -> Problem:
    return Problem(409, "no_discussion", detail)


def _unreachable() -> Problem:
    return Problem(
        502, "discussion_unreachable", "Hacker News didn't answer: try again."
    )
