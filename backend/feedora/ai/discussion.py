"""`POST /api/items/{id}/discussion-summary`: the main viewpoints and corrections
in the article's discussion threads, streamed like the article summary
(ai/summaries.py). Each call fetches the threads again, so Regenerate sees the
newest comments; only the summary is stored.

The stream opens before the threads are fetched, with a `step` event, so the
reader sees progress while a slow site answers; what fails from then on comes
as an `error` event. A big call asks first, as an article's does
(ai/summaries.py); the confirmed request runs it on the threads just fetched,
kept for `KEPT_SECONDS`, so the site is asked once.

A thread is an appearance's comments link on a site of `SITES`, in any source.
Hacker News is the only one; another site adds an entry that recognizes its
links and fetches a thread as comments, and nothing else changes."""

import html
import json
import re
import sqlite3
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import parse_qs, urlsplit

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
    neutralized,
)
from feedora.auth.sessions import Session, require_session
from feedora.core.http import Fetcher, FetchError, Purpose
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.core.sse import EventStream, event
from feedora.core.threads import on_parsing_thread
from feedora.items.listing import MAX_ID
from feedora.items.storage import Entry
from feedora.sources.hn import API, SITE, item_entry

router = APIRouter()

KEPT_SECONDS = 10 * 60

_BREAK = re.compile(r"<(?:p|br|pre)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")


POST = -1
"""The depth of a thread's post, its own text above the comments (Ask and
Show HN), which every comment of the thread follows."""


@dataclass(frozen=True)
class Comment:
    depth: int
    """0 answers the article itself; `POST` is the thread's post."""
    author: str
    text: str
    created: int
    """Its Unix time, which orders the comments of one level when not all
    fit; one without its own has that of the comment it answers."""
    parent: int | None
    """The index in its thread of the comment it answers, if that one is
    listed."""

    def line(self) -> str:
        """As the prompt lists it, one per line, unable to close its block."""
        mark = "post" if self.depth == POST else self.depth
        return neutralized(f"[{mark}] {self.author}: {self.text}")


@dataclass(frozen=True)
class Site:
    """A discussion site: its name, for errors, the thread a comments link
    points to, if it is one of its own, whether a link is one of its thread
    addresses at all, valid or not, the fetch of a thread's comments, in
    thread order, or None when the site no longer has the thread, and that of
    its post as a feed entry, which Saved pages store (pages/saving.py), None
    when the site has no such post. A link to an item of a thread that is no
    post, such as a comment, gives the post it belongs to. A fetch that fails
    raises `unreachable(site)`."""

    name: str
    thread: Callable[[str], str | None]
    is_thread_address: Callable[[str], bool]
    fetch: Callable[[Fetcher, "Site", str], Awaitable[list[Comment] | None]]
    post: Callable[[Fetcher, "Site", str], Awaitable[Entry | None]]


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
            threads = await _fetched(state.fetcher, asked.threads)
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
    fetcher: Fetcher, threads: list[tuple["Site", str]]
) -> list[list[Comment]]:
    """The comments of the threads the sites still have. Raises the problem
    for none left: removed, or without comments."""
    fetched = [(site, await site.fetch(fetcher, site, key)) for site, key in threads]
    kept = [comments for _, comments in fetched if comments is not None]
    if not kept:
        site = fetched[0][0]
        raise Problem(
            409,
            "discussion_removed",
            f"This discussion was removed from {site.name}.",
        )
    if not any(c.depth != POST for comments in kept for c in comments):
        raise _no_discussion("Its discussion threads have no comments yet.")
    return kept


def _error(problem: Problem) -> str:
    return event("error", problem.fields())


class NoPost(Exception):
    """A discussion site has no post at this address. The message can be shown
    to the user."""


def thread_at(url: str) -> tuple[Site, str] | None:
    """The discussion site and thread a link is, if it is one. Raises NoPost
    for one of a site's thread addresses that names no thread, such as
    `item?id=abc`: it is no page of its own either."""
    for site in SITES:
        if (key := site.thread(url)) is not None:
            return site, key
        if site.is_thread_address(url):
            raise NoPost(f"This {site.name} address names no post.")
    return None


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


def site_of(url: str) -> str | None:
    """The name of the discussion site a comments link is a thread on, if
    any."""
    return next((site.name for site in SITES if site.thread(url) is not None), None)


STORY_ID_DIGITS = 12
"""Far more than HN's ids need; a longer one is no HN link."""


def _hn_item_address(url: str) -> bool:
    """Whether `url` is HN's item page, `https://news.ycombinator.com/item`,
    whatever its query."""
    parts = urlsplit(url)
    return (
        parts.scheme.lower() in ("http", "https")
        and parts.netloc.lower() == SITE
        and parts.path == "/item"
    )


def _hn_story(url: str) -> str | None:
    """The item id of `https://news.ycombinator.com/item?id=…`, a story or a
    comment."""
    if not _hn_item_address(url):
        return None
    value = parse_qs(urlsplit(url).query).get("id", [""])[0]
    if not (value.isascii() and value.isdigit() and len(value) <= STORY_ID_DIGITS):
        return None
    return str(int(value))


async def _hn_fetch(fetcher: Fetcher, site: Site, story: str) -> list[Comment] | None:
    """The story's comments, through Algolia's items API; None when HN no
    longer has the story."""
    item = await _hn_item(fetcher, site, story)
    return None if item is None else flattened(item)


async def _hn_post(fetcher: Fetcher, site: Site, story: str) -> Entry | None:
    """The story as the HN source kind stores it: its link, else its own text
    (Ask HN), with the thread as its comments link. The id of a comment gives
    its story, Algolia's `story_id`."""
    item = await _hn_item(fetcher, site, story)
    if item is None:
        return None
    if (entry := item_entry(item)) is not None:
        return entry
    of = item.get("story_id")
    if (
        not isinstance(of, int)
        or isinstance(of, bool)
        or not 0 < of < 10**STORY_ID_DIGITS
        or str(of) == story
    ):
        return None
    item = await _hn_item(fetcher, site, str(of))
    return None if item is None else item_entry(item)


async def _hn_item(fetcher: Fetcher, site: Site, story: str) -> dict[str, Any] | None:
    """The story with its comments, from Algolia's items API, which may be slow
    (one retry); None when HN no longer has the story (404: killed, deleted
    or never there)."""
    try:
        fetched = await fetcher.fetch(f"{API}/items/{story}", Purpose.FEED, retry=True)
    except FetchError as error:
        raise unreachable(site) from error
    if fetched.status == 404:
        return None
    if not 200 <= fetched.status < 300:
        raise unreachable(site)
    try:
        answer = await on_parsing_thread(json.loads, fetched.body)
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise unreachable(site) from error
    if not isinstance(answer, dict):
        raise unreachable(site)
    return answer


def flattened(story: dict[str, Any]) -> list[Comment]:
    """An Algolia story's post, when it has its own text, then its comments in
    thread order, each answer after the comment it answers. A deleted or
    flagged comment, which has no author or no text, is left out, and its
    answers are kept. Walked without recursion, however deep the thread."""
    comments: list[Comment] = []
    created = story.get("created_at_i")
    post = _comment(story, POST, None, created if type(created) is int else 0)
    if post is not None:
        comments.append(post)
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
        if (comment := _comment(node, depth, parent, time)) is not None:
            comments.append(comment)
            parent = len(comments) - 1
        stack.extend(
            (child, depth + 1, parent, time) for child in reversed(_children(node))
        )
    return comments


def _comment(
    node: dict[str, Any], depth: int, parent: int | None, time: int
) -> Comment | None:
    """The node as a comment, or None without an author or a text."""
    author, text = node.get("author"), node.get("text")
    plain = _plain(text) if isinstance(text, str) else ""
    if not (isinstance(author, str) and author and plain):
        return None
    return Comment(depth, author, plain, time, parent)


def _children(node: dict[str, Any]) -> list[object]:
    children = node.get("children")
    return children if isinstance(children, list) else []


def _plain(text: str) -> str:
    """A comment's HTML as one line of plain text."""
    text = html.unescape(_TAG.sub("", _BREAK.sub(" ", text)))
    return " ".join(text.split())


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


def _no_discussion(detail: str) -> Problem:
    return Problem(409, "no_discussion", detail)


def unreachable(site: Site) -> Problem:
    return Problem(
        502, "discussion_unreachable", f"{site.name} didn't answer: try again."
    )


SITES: tuple[Site, ...] = (
    Site("Hacker News", _hn_story, _hn_item_address, _hn_fetch, _hn_post),
)
"""The discussion sites, tried in this order on each comments link."""
