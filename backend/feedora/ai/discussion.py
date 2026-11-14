"""`POST /api/items/{id}/discussion-summary`: the main viewpoints and corrections
in the article's discussion threads, streamed like the article summary
(ai/summaries.py). Each call fetches the threads again, so Regenerate sees the
newest comments; only the summary is stored.

A big call asks first: when the prompt would cost more than `ASK_ABOVE_USD`, or,
with no prices set, send more than `ASK_ABOVE_TOKENS`, the stream's only event
is `confirm` with its size, and the provider is not called. The same request
with `confirmed` then runs it on the threads just fetched, kept for
`KEPT_SECONDS`, so the site is asked once.

A thread is an appearance's comments link on a site of `SITES`, in any source.
Hacker News is the only one; another site adds an entry that recognizes its
links and fetches a thread as comments, and nothing else changes."""

import html
import json
import re
import sqlite3
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Body, Depends, Path, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from feedora import prompts
from feedora.ai.calls import mark_ai_action
from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.summaries import Written, limit_too_small, stream_summary
from feedora.ai.tasks import BYTES_PER_TOKEN, DISCUSSION_SUMMARY, Prompt, neutralized
from feedora.auth.sessions import Session, require_session
from feedora.core.http import Fetcher, FetchError, Purpose
from feedora.core.problems import Problem
from feedora.core.sse import EventStream, event
from feedora.core.threads import on_parsing_thread
from feedora.items.listing import MAX_ID
from feedora.sources.hn import API, SITE

router = APIRouter()

ASK_ABOVE_USD = 0.05
ASK_ABOVE_TOKENS = 100_000
KEPT_SECONDS = 10 * 60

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


@dataclass(frozen=True)
class Site:
    """A discussion site: its name, for errors, the thread a comments link
    points to, if it is one of its own, and the fetch of a thread's comments,
    in thread order, none when the thread is gone. A fetch that fails raises
    `unreachable(site)`."""

    name: str
    thread: Callable[[str], str | None]
    fetch: Callable[[Fetcher, "Site", str], Awaitable[list[Comment]]]


class Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False


class Confirm(BaseModel):
    """The `confirm` event's data: the call's size, its output included."""

    tokens: int
    # USD, from the model setting's prices; null when they aren't set.
    cost: float | None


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
        raise _no_discussion("This article has no discussion thread.")
    target, setting = read_target(db, state.secrets, DISCUSSION_SUMMARY.model)
    language = output_language(db, session.user_id)
    threads = (confirmed and state.discussions.take(item_id)) or [
        await site.fetch(state.fetcher, site, key) for site, key in found
    ]
    if not any(threads):
        raise _no_discussion("Its discussion threads have no comments yet.")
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
    size = sized(setting, prompt.tokens)
    if not confirmed and asks(size):
        state.discussions.keep(item_id, threads)
        return EventStream(_ask(size))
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


def sized(setting: ModelSetting, tokens_in: int) -> Confirm:
    """The call's worst case: the prompt, and the most the answer may take."""
    tokens_out = DISCUSSION_SUMMARY.max_output_tokens
    cost = None
    if setting.price_in is not None and setting.price_out is not None:
        cost = (tokens_in * setting.price_in + tokens_out * setting.price_out) / 1e6
    return Confirm(tokens=tokens_in + tokens_out, cost=cost)


def asks(size: Confirm) -> bool:
    if size.cost is not None:
        return size.cost > ASK_ABOVE_USD
    return size.tokens > ASK_ABOVE_TOKENS


async def _ask(size: Confirm) -> AsyncGenerator[str]:
    yield event("confirm", size.model_dump())


def threads_of(db: sqlite3.Connection, item_id: int) -> list[tuple[Site, str]]:
    """The discussion threads of the article's appearances, each once, in the
    order it was seen in them: from any source whose comments link is a
    thread on a known site."""
    threads: list[tuple[Site, str]] = []
    for [url] in db.execute(
        "SELECT comments_url FROM item_sources"
        " WHERE item_id = ? AND comments_url IS NOT NULL"
        " ORDER BY first_seen_at, source_id",
        (item_id,),
    ):
        for site in SITES:
            key = site.thread(url)
            if key is not None and (site, key) not in threads:
                threads.append((site, key))
    return threads


STORY_ID_DIGITS = 12
"""Far more than HN's ids need; a longer one is no HN link."""


def _hn_story(url: str) -> str | None:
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
    return str(int(value))


async def _hn_fetch(fetcher: Fetcher, site: Site, story: str) -> list[Comment]:
    """The story's comments, through Algolia's items API; none when the story
    is gone (404)."""
    try:
        fetched = await fetcher.fetch(f"{API}/items/{story}", Purpose.FEED)
    except FetchError as error:
        raise unreachable(site) from error
    if fetched.status == 404:
        return []
    if not 200 <= fetched.status < 300:
        raise unreachable(site)
    try:
        answer = await on_parsing_thread(json.loads, fetched.body)
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise unreachable(site) from error
    if not isinstance(answer, dict):
        raise unreachable(site)
    return flattened(answer)


def flattened(story: dict[str, Any]) -> list[Comment]:
    """An Algolia story's comments in thread order, each answer after the comment it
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


def unreachable(site: Site) -> Problem:
    return Problem(
        502, "discussion_unreachable", f"{site.name} didn't answer: try again."
    )


SITES: tuple[Site, ...] = (Site("Hacker News", _hn_story, _hn_fetch),)
"""The discussion sites, tried in this order on each comments link."""
