# SPDX-License-Identifier: AGPL-3.0-only

"""Digests written as server jobs (architecture §12, Writing): one per user,
held in memory with its events, so the page that started it can go (a
reload, a closed tab, a phone app put to sleep) and any page join it again,
from its first event."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import suppress
from dataclasses import dataclass, field

from feedora.core.problems import Problem
from feedora.core.sse import NOT_SAVED, event

log = logging.getLogger(__name__)

STOPPED = {"code": "digest_stopped", "detail": "The digest was stopped."}


@dataclass(frozen=True)
class Choice:
    """What the job writes a digest of: a view and its id, as the request
    named them."""

    view: str
    id: int | None


@dataclass(frozen=True)
class Draft:
    """The part of the digest being written, after the last one sent
    (architecture §11.5, `draft`): it replaces the one before."""

    text: str


def draft_event(shown: str, text: str) -> str:
    """The `draft` event that turns the draft `shown` into `text`: what they
    share kept, counted in UTF-16 code units as the page counts them, then
    the rest of `text`."""
    kept = next(
        (n for n, (a, b) in enumerate(zip(shown, text, strict=False)) if a != b),
        min(len(shown), len(text)),
    )
    keep = len(text[:kept].encode("utf-16-le")) // 2
    return event("draft", {"keep": keep, "text": text[kept:]})


@dataclass
class DigestJob:
    choice: Choice
    # Made by the page that asked for it: a stop meant for it reaches no other.
    name: str = ""
    events: list[str] = field(default_factory=list)
    # The part being written, after the last `delta`: only the latest.
    draft: str = ""
    ended: bool = False
    # Stop asked: no longer written, though its calls may still be ending.
    stopped: bool = False
    _changed: asyncio.Event = field(default_factory=asyncio.Event)
    _task: asyncio.Task[None] | None = None

    async def follow(self) -> AsyncGenerator[str]:
        """Its events from the first, then each as it comes, until it ends;
        its draft after them, as it changes. A follower that leaves changes
        nothing for the job."""
        sent, shown = 0, ""
        while True:
            changed = self._changed
            while sent < len(self.events):
                yield self.events[sent]
                sent += 1
                # A `delta` empties the page's draft.
                shown = ""
            if self.ended:
                return
            if self.draft != shown:
                yield draft_event(shown, self.draft)
                shown = self.draft
                continue
            await changed.wait()

    def _add(self, text: str) -> None:
        self.events.append(text)
        self.draft = ""
        self._changed_now()

    def _changed_now(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def _end(self) -> None:
        self.ended = True
        self._changed_now()

    async def _run(self, events: AsyncGenerator[str | Draft]) -> None:
        try:
            async for item in events:
                if isinstance(item, Draft):
                    self.draft = item.text
                    self._changed_now()
                else:
                    self._add(item)
        except Exception:
            log.exception("Writing a digest failed")
            self._add(NOT_SAVED)

    def _finished(self, task: asyncio.Task[None]) -> None:
        """Ends the job as its task ends, also when it was cancelled before
        it first ran: stopped, the writing's own end cancelled its calls, and
        nothing is stored."""
        if task.cancelled():
            self._add(event("error", STOPPED))
        self._end()


class DigestJobs:
    """Each user's last digest job: the one being written, or the one that
    ended last, kept with its events until the next one starts."""

    def __init__(self) -> None:
        self._jobs: dict[int, DigestJob] = {}

    def last(self, user_id: int, name: str | None = None) -> DigestJob | None:
        """The user's last job, only if it is `name`, when given."""
        job = self._jobs.get(user_id)
        return job if job is not None and name in (None, job.name) else None

    def running(self, user_id: int) -> DigestJob | None:
        job = self._jobs.get(user_id)
        return None if job is None or job.ended or job.stopped else job

    def check(self, user_id: int) -> None:
        """Raises `digest_writing` while one is written."""
        if self.running(user_id) is not None:
            raise Problem(409, "digest_writing", "A digest is being written.")

    def start(
        self,
        user_id: int,
        choice: Choice,
        events: AsyncGenerator[str | Draft],
        name: str = "",
    ) -> DigestJob:
        """Writes the digest of `events` as the user's job; raises
        `digest_writing` while another is written."""
        self.check(user_id)
        job = DigestJob(choice, name)
        job._task = asyncio.create_task(job._run(events))
        job._task.add_done_callback(job._finished)
        self._jobs[user_id] = job
        return job

    def stop(self, user_id: int, name: str | None = None) -> None:
        """Stops the user's job while it is written, only if it is `name`, when
        given; one that ended stays as it ended."""
        job = self.last(user_id, name)
        if job is not None and not job.ended and job._task is not None:
            job.stopped = True
            job._task.cancel()

    async def close(self) -> None:
        """Cancels every job and forgets them all, as Feedora stops or is
        reset: once it returns, none writes to the database."""
        tasks = [j._task for j in self._jobs.values() if j._task is not None]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        self._jobs.clear()
