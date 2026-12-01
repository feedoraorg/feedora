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
from feedora.core.sse import event

log = logging.getLogger(__name__)

STOPPED = {"code": "digest_stopped", "detail": "The digest was stopped."}


@dataclass(frozen=True)
class Choice:
    """What the job writes a digest of: a view and its id, as the request
    named them."""

    view: str
    id: int | None


@dataclass
class DigestJob:
    choice: Choice
    events: list[str] = field(default_factory=list)
    ended: bool = False
    # Stop asked: no longer written, though its calls may still be ending.
    stopped: bool = False
    _changed: asyncio.Event = field(default_factory=asyncio.Event)
    _task: asyncio.Task[None] | None = None

    async def follow(self) -> AsyncGenerator[str]:
        """Its events from the first, then each as it comes, until it ends.
        A follower that leaves changes nothing for the job."""
        sent = 0
        while True:
            changed = self._changed
            while sent < len(self.events):
                yield self.events[sent]
                sent += 1
            if self.ended:
                return
            await changed.wait()

    def _add(self, text: str) -> None:
        self.events.append(text)
        self._changed.set()
        self._changed = asyncio.Event()

    def _end(self) -> None:
        self.ended = True
        self._changed.set()

    async def _run(self, events: AsyncGenerator[str]) -> None:
        try:
            async for text in events:
                self._add(text)
        except Exception:
            log.exception("Writing a digest failed")
            self._add(
                event("error", {"code": "internal_error", "detail": "Not saved."})
            )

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

    def last(self, user_id: int) -> DigestJob | None:
        return self._jobs.get(user_id)

    def running(self, user_id: int) -> Choice | None:
        job = self._jobs.get(user_id)
        return None if job is None or job.ended or job.stopped else job.choice

    def check(self, user_id: int) -> None:
        """Raises `digest_writing` while one is written."""
        if self.running(user_id) is not None:
            raise Problem(409, "digest_writing", "A digest is being written.")

    def start(
        self, user_id: int, choice: Choice, events: AsyncGenerator[str]
    ) -> DigestJob:
        """Writes the digest of `events` as the user's job; raises
        `digest_writing` while another is written."""
        self.check(user_id)
        job = DigestJob(choice)
        job._task = asyncio.create_task(job._run(events))
        job._task.add_done_callback(job._finished)
        self._jobs[user_id] = job
        return job

    def stop(self, user_id: int) -> None:
        """Stops the user's job while it is written; one that ended stays as
        it ended."""
        job = self._jobs.get(user_id)
        if job is not None and not job.ended and job._task is not None:
            job.stopped = True
            job._task.cancel()

    async def close(self) -> None:
        """Cancels every job, as Feedora stops."""
        tasks = [j._task for j in self._jobs.values() if j._task is not None]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
