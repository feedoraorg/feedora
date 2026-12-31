# SPDX-License-Identifier: AGPL-3.0-only

"""Background loops, and the two threads that do their CPU-bound work.

A loop is an asyncio task that repeats one pass: the pass selects what is
missing in the database, does it, and says how much is left and when to check
again. Between passes the loop sleeps until that check or until something wakes
it, such as a new source or a changed setting. Each loop keeps its last run,
last error and backlog in memory for the System page.

CPU-bound work runs on the threads of `core/threads.py`. Threads never touch
the database: a pass reads their inputs and writes their results on the event
loop.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from feedora.core.disk import is_disk_full

# Until woken, a pass that failed is retried after this many seconds.
RETRY_AFTER_ERROR_SECONDS = 60.0

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Pass:
    """What a pass left: `backlog` items still to do, and the seconds until the
    next check (0 to go on at once, None to wait until woken). A pass that stops
    with work left, to keep each pass short, returns 0.

    A pass handles the failure of one item itself, such as one source: an
    exception means the whole pass failed, and the loop retries it later.
    """

    backlog: int = 0
    next_check: float | None = None
    # False for a pass of a scheduled loop that only found its time not come yet:
    # it isn't a run.
    ran: bool = True


def seconds_until(at: datetime, now: datetime) -> float:
    """A pass's `next_check` for something due at `at`, 0 once it is."""
    return max((at - now).total_seconds(), 0.0)


class Backoff:
    """A loop's wait after a failed pass, twice as long each time: kept beside
    the job's own, which a wake cuts short. Another setting ends it."""

    def __init__(self, first: float, longest: float) -> None:
        self._first, self._longest = first, longest
        self.clear()

    def clear(self) -> None:
        self._failures = 0
        self._until: datetime | None = None
        self._setting: tuple | None = None

    def failed(self, setting: tuple, now: datetime) -> None:
        delay = self._first * 2 ** min(self._failures, 32)
        self._failures += 1
        self._until = now + timedelta(seconds=min(delay, self._longest))
        self._setting = setting

    def left(self, setting: tuple, now: datetime) -> float | None:
        """The seconds still to wait, None when over."""
        if self._until is None or self._setting != setting or now >= self._until:
            return None
        return (self._until - now).total_seconds()


class ExplainedError(Exception):
    """A failure whose message is Feedora's own, with nothing private in it: the
    System page shows it."""


@dataclass(frozen=True)
class JobError:
    at: datetime
    # The exception's type, e.g. `OperationalError`. Its message may hold
    # anything, such as an unmasked URL, so only stdout has it.
    error: str
    # The message of an `ExplainedError`, or that the disk is full.
    detail: str | None = None


def _explained(error: BaseException) -> str | None:
    if isinstance(error, ExplainedError):
        return str(error)
    return "The disk is full." if is_disk_full(error) else None


class Job:
    """One loop. Its state is read by the System page and the status endpoint:
    `last_run` is when a pass last succeeded, even one that found nothing to do,
    except a scheduled loop's pass that only waits for its time.
    """

    def __init__(
        self,
        name: str,
        run_pass: Callable[[], Awaitable[Pass]],
        retry_after_error: float = RETRY_AFTER_ERROR_SECONDS,
        max_retry_after_error: float | None = None,
    ) -> None:
        self.name = name
        self.last_run: datetime | None = None
        self.last_error: JobError | None = None
        # Whether the last pass failed: the System link then shows a dot.
        self.failing = False
        self.backlog = 0
        self._run_pass = run_pass
        self._retry_after_error = retry_after_error
        self._max_retry_after_error = max_retry_after_error
        # Failed passes in a row, for the backoff.
        self._failures = 0
        self._woken = asyncio.Event()

    def wake(self) -> None:
        """Run a pass now, or right after the one running, which may have missed
        the change. Called on the event loop only."""
        self._woken.set()

    async def run(self) -> None:
        while True:
            next_check = await self._one_pass()
            try:
                async with asyncio.timeout(next_check):
                    await self._woken.wait()
            except TimeoutError:
                pass
            self._woken.clear()

    async def _one_pass(self) -> float | None:
        try:
            done = await self._run_pass()
        except asyncio.CancelledError as e:
            # Only `Runner.stop` ends a loop; a cancellation from inside the pass,
            # such as an inner task's, is one more failure.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            return self._failed(e)
        except Exception as e:
            return self._failed(e)
        # A pass that only waited leaves the last run, and a failure, as they were.
        if done.ran:
            self.last_run = datetime.now(UTC)
            self.failing = False
            self._failures = 0
        self.backlog = done.backlog
        return done.next_check

    def _failed(self, e: BaseException) -> float:
        # The error stays shown after later successful passes, with its time.
        self.last_error = JobError(
            datetime.now(UTC),
            type(e).__qualname__,
            _explained(e),
        )
        self.failing = True
        log.error("Job pass failed", exc_info=e, extra={"fields": {"job": self.name}})
        self._failures += 1
        if self._max_retry_after_error is None:
            return self._retry_after_error
        # Backoff: twice as long after each failure in a row, up to the max.
        delay = self._retry_after_error * 2 ** min(self._failures - 1, 32)
        return min(delay, self._max_retry_after_error)


class Runner:
    """The app's loops and threads. Features add their loops at startup, before
    `start`, which comes after every other startup step."""

    def __init__(self) -> None:
        self.jobs: list[Job] = []
        self._tasks: list[asyncio.Task[None]] = []
        self._started = False

    def add(
        self,
        name: str,
        run_pass: Callable[[], Awaitable[Pass]],
        retry_after_error: float = RETRY_AFTER_ERROR_SECONDS,
        max_retry_after_error: float | None = None,
    ) -> Job:
        if self._started:
            raise RuntimeError(f"Job {name} added after the loops started")
        job = Job(name, run_pass, retry_after_error, max_retry_after_error)
        self.jobs.append(job)
        return job

    def wake(self, name: str) -> None:
        """Wake the loop of this name, if this Feedora has one, after a change that
        may concern it, such as a setting."""
        for job in self.jobs:
            if job.name == name:
                job.wake()

    def start(self) -> None:
        if self._started:
            raise RuntimeError("The loops are already started")
        self._started = True
        self._run_loops()

    async def pause(self) -> None:
        """Cancel the loops and wait until they have ended, so nothing writes to
        the database after this returns. A pass must let the cancellation through.
        A call running in a thread finishes, and its result is dropped."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    def resume(self) -> None:
        """Start the paused loops again, with no record of earlier passes: after
        Reset Feedora, they describe a database that is gone."""
        for job in self.jobs:
            job.last_run = None
            job.last_error = None
            job.failing = False
            job._failures = 0
            job.backlog = 0
        self._run_loops()

    def _run_loops(self) -> None:
        self._tasks = [
            asyncio.create_task(job.run(), name=f"job-{job.name}") for job in self.jobs
        ]

    async def stop(self) -> None:
        """Pause the loops for good, as Feedora stops.

        Work queued for the threads is dropped. A call already running finishes,
        and the process exits after it, so each call stays short.
        """
        await self.pause()
