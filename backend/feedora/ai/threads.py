# SPDX-License-Identifier: AGPL-3.0-only

"""What a discussion site of `ai/thread_sites.py` is made of: its comments, what
its fetches reach, and the problems a fetch raises."""

import html
import re
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from starlette.datastructures import State

from feedora.ai.tasks.base import neutralized
from feedora.browser.webdriver import Browser
from feedora.core.http import Fetcher
from feedora.core.problems import Problem
from feedora.items.storage import Entry, whole_characters

POST = -1
"""The depth of a thread's post, its own text above the comments (Ask and
Show HN, a Reddit text post), which every comment of the thread follows."""

_BREAK = re.compile(r"<(?:p|br|pre)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")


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
        return neutralized(whole_characters(f"[{mark}] {self.author}: {self.text}"))


@dataclass(frozen=True)
class Reach:
    """What a site's fetches may use: the fetcher, and the signed-in browser
    with the writer its sessions are recorded on."""

    fetcher: Fetcher
    browser: Browser
    writer: sqlite3.Connection

    @classmethod
    def of(cls, state: State) -> "Reach":
        return cls(state.fetcher, state.browser, state.db.writer)


@dataclass(frozen=True)
class Site:
    """A discussion site: its name, for errors, the thread a comments link
    points to, if it is one of its own, whether a link is one of its thread
    addresses at all, valid or not, the fetch of a thread's comments, in
    thread order, or None when the site no longer has the thread, and that of
    its post as a feed entry, which Saved pages store (pages/saving.py), None
    when the site has no such post. A link to an item of a thread that is no
    post, such as a comment, gives the post it belongs to. A fetch that fails
    raises a Problem, `unreachable(site)` unless another says more.
    `enabled` is False when this version turns the site off (§7.7): its
    threads are then no discussion, and its links plain pages, unless `owns`
    says the address is on the site: then nothing of it is read."""

    name: str
    thread: Callable[[str], str | None]
    is_thread_address: Callable[[str], bool]
    fetch: Callable[[Reach, "Site", str], Awaitable[list[Comment] | None]]
    post: Callable[[Reach, "Site", str], Awaitable[Entry | None]]
    enabled: bool = True
    owns: Callable[[str], bool] = lambda _url: False


def plain(text: str) -> str:
    """A comment's HTML as one line of plain text."""
    text = html.unescape(_TAG.sub("", _BREAK.sub(" ", text)))
    return " ".join(text.split())


def no_discussion(detail: str) -> Problem:
    return Problem(409, "no_discussion", detail)


def unreachable(site: Site) -> Problem:
    return Problem(
        502, "discussion_unreachable", f"{site.name} didn't answer: try again."
    )
