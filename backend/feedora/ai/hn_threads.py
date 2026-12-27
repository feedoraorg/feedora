# SPDX-License-Identifier: AGPL-3.0-only

"""Hacker News as a discussion site (architecture §11.5): a story's comments,
through Algolia's items API, which needs no sign-in."""

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

from feedora.ai.threads import POST, Comment, Reach, Site, plain, unreachable
from feedora.core.http import FetchError, Purpose
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry
from feedora.sources.hn import API, SITE, item_entry

STORY_ID_DIGITS = 12
"""Far more than HN's ids need; a longer one is no HN link."""


def is_thread_address(url: str) -> bool:
    """Whether `url` is HN's item page, `https://news.ycombinator.com/item`,
    whatever its query."""
    parts = urlsplit(url)
    return (
        parts.scheme.lower() in ("http", "https")
        and parts.netloc.lower() == SITE
        and parts.path == "/item"
    )


def thread(url: str) -> str | None:
    """The item id of `https://news.ycombinator.com/item?id=…`, a story or a
    comment."""
    if not is_thread_address(url):
        return None
    value = parse_qs(urlsplit(url).query).get("id", [""])[0]
    if not (value.isascii() and value.isdigit() and len(value) <= STORY_ID_DIGITS):
        return None
    return str(int(value))


async def fetch(reach: Reach, site: Site, story: str) -> list[Comment] | None:
    """The story's comments, through Algolia's items API; None when HN no
    longer has the story."""
    item = await _item(reach, site, story)
    return None if item is None else flattened(item)


async def post(reach: Reach, site: Site, story: str) -> Entry | None:
    """The story as the HN source kind stores it: its link, else its own text
    (Ask HN), with the thread as its comments link. The id of a comment gives
    its story, Algolia's `story_id`."""
    item = await _item(reach, site, story)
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
    item = await _item(reach, site, str(of))
    return None if item is None else item_entry(item)


async def _item(reach: Reach, site: Site, story: str) -> dict[str, Any] | None:
    """The story with its comments, from Algolia's items API, which may be slow
    (one retry); None when HN no longer has the story (404: killed, deleted
    or never there)."""
    try:
        fetched = await reach.fetcher.fetch(
            f"{API}/items/{story}", Purpose.FEED, retry=True
        )
    except FetchError as error:
        raise unreachable(site) from error
    if fetched.status == 404:
        return None
    if not fetched.ok:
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
    words = plain(text) if isinstance(text, str) else ""
    if not (isinstance(author, str) and author and words):
        return None
    return Comment(depth, author, words, time, parent)


def _children(node: dict[str, Any]) -> list[object]:
    children = node.get("children")
    return children if isinstance(children, list) else []
