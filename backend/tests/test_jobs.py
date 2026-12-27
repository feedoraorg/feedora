# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import errno
import logging
import threading

import pytest

from feedora.app import create_app
from feedora.core import db as db_module
from feedora.core.config import load_config
from feedora.core.jobs import ExplainedError, Pass, Runner
from feedora.core.threads import on_embedding_thread, on_parsing_thread


class FakePass:
    """A pass that returns or raises what each test queues, and records its calls."""

    def __init__(self, *outcomes: Pass | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.called = asyncio.Event()
        self.release: asyncio.Event | None = None

    async def __call__(self) -> Pass:
        self.calls += 1
        self.called.set()
        if self.release:
            await self.release.wait()
        outcome = self.outcomes.pop(0) if self.outcomes else Pass()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def next_call(self) -> None:
        self.called.clear()
        async with asyncio.timeout(1):
            await self.called.wait()


async def settle() -> None:
    """Let the loops run until they wait again."""
    for _ in range(10):
        await asyncio.sleep(0)


def run(test):
    """Runs a test with a runner, stopped at the end."""

    async def body():
        runner = Runner()
        try:
            await test(runner)
        finally:
            await runner.stop()

    asyncio.run(body())


def test_a_loop_runs_a_pass_at_start_and_records_it():
    async def test(runner):
        fake = FakePass(Pass(backlog=3))
        job = runner.add("fake", fake)
        assert (job.last_run, job.last_error, job.backlog) == (None, None, 0)
        runner.start()
        await fake.next_call()
        await settle()
        assert fake.calls == 1
        assert job.last_run is not None
        assert job.last_run.tzinfo is not None
        assert job.backlog == 3
        assert job.last_error is None

    run(test)


def test_a_pass_that_only_waits_for_its_time_is_not_a_run():
    async def test(runner):
        fake = FakePass(Pass(next_check=None, ran=False), Pass(), Pass(ran=False))
        job = runner.add("fake", fake)
        runner.start()
        await fake.next_call()
        await settle()
        assert job.last_run is None
        job.wake()
        await fake.next_call()
        await settle()
        ran = job.last_run
        assert ran is not None
        job.wake()
        await fake.next_call()
        await settle()
        assert (fake.calls, job.last_run) == (3, ran)

    run(test)


def test_a_pass_that_only_waits_leaves_a_failure_shown():
    async def test(runner):
        fake = FakePass(RuntimeError(), Pass(ran=False), Pass())
        job = runner.add("fake", fake, retry_after_error=60)
        runner.start()
        await fake.next_call()
        await settle()
        job.wake()
        await fake.next_call()
        await settle()
        assert job.failing
        job.wake()
        await fake.next_call()
        await settle()
        assert not job.failing

    run(test)


def test_a_loop_sleeps_until_woken():
    async def test(runner):
        fake = FakePass(Pass(), Pass(backlog=1))
        job = runner.add("fake", fake)
        runner.start()
        await fake.next_call()
        await settle()
        assert fake.calls == 1
        job.wake()
        await fake.next_call()
        await settle()
        assert (fake.calls, job.backlog) == (2, 1)

    run(test)


def test_a_loop_checks_again_after_the_delay_its_pass_gives():
    async def test(runner):
        fake = FakePass(Pass(next_check=0.01), Pass(next_check=0), Pass())
        runner.add("fake", fake)
        runner.start()
        async with asyncio.timeout(1):
            while fake.calls < 3:
                await asyncio.sleep(0.005)
        await asyncio.sleep(0.05)
        assert fake.calls == 3

    run(test)


def test_a_wake_during_a_pass_runs_one_more_pass():
    async def test(runner):
        fake = FakePass()
        fake.release = asyncio.Event()
        job = runner.add("fake", fake)
        runner.start()
        await fake.next_call()
        job.wake()
        job.wake()
        fake.release.set()
        await fake.next_call()
        await settle()
        assert fake.calls == 2

    run(test)


def test_a_failed_pass_is_logged_and_recorded_and_the_loop_goes_on(caplog):
    async def test(runner):
        fake = FakePass(ValueError("feed unreachable"), Pass(backlog=2))
        job = runner.add("fake", fake, retry_after_error=0.01)
        runner.start()
        await fake.next_call()
        await fake.next_call()
        await settle()
        assert fake.calls == 2
        assert job.last_error is not None
        # Only the type: the message may hold an unmasked URL.
        assert job.last_error.error == "ValueError"
        assert job.last_error.detail is None
        # Only the last pass counts.
        assert not job.failing
        # A later success keeps the error, with its time, and updates the rest.
        assert job.last_run is not None
        assert job.last_run >= job.last_error.at
        assert job.backlog == 2

    with caplog.at_level(logging.ERROR, logger="feedora.core.jobs"):
        run(test)
    [record] = caplog.records
    assert record.getMessage() == "Job pass failed"
    assert record.fields == {"job": "fake"}
    assert record.exc_info is not None


def test_an_error_explained_by_feedora_keeps_its_message():
    async def test(runner):
        fake = FakePass(ExplainedError("the model has no such output"), Pass())
        job = runner.add("fake", fake, retry_after_error=60)
        runner.start()
        await fake.next_call()
        await settle()
        assert job.last_error is not None
        assert job.last_error.error == "ExplainedError"
        assert job.last_error.detail == "the model has no such output"

    run(test)


def test_a_pass_stopped_by_a_full_disk_says_so():
    async def test(runner):
        fake = FakePass(OSError(errno.ENOSPC, "No space left on device"), Pass())
        job = runner.add("fake", fake, retry_after_error=60)
        runner.start()
        await fake.next_call()
        await settle()
        assert job.last_error is not None
        assert job.last_error.detail == "The disk is full."

    run(test)


def test_a_failed_pass_waits_before_retrying_unless_woken():
    async def test(runner):
        fake = FakePass(RuntimeError(), Pass())
        job = runner.add("fake", fake, retry_after_error=60)
        runner.start()
        await fake.next_call()
        await settle()
        assert fake.calls == 1
        assert job.last_error is not None
        assert job.last_error.error == "RuntimeError"
        assert job.failing
        job.wake()
        await fake.next_call()
        await settle()
        assert not job.failing

    run(test)


def test_stop_cancels_a_pass_that_is_running_and_ends_every_loop():
    async def test(runner):
        busy = FakePass()
        busy.release = asyncio.Event()
        idle = FakePass()
        runner.add("busy", busy)
        runner.add("idle", idle)
        runner.start()
        await busy.next_call()
        await settle()
        await runner.stop()
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("job-")]
        assert busy.calls == idle.calls == 1

    run(test)


def test_resume_starts_paused_loops_again_with_no_record_of_earlier_passes():
    async def test(runner):
        busy = FakePass(RuntimeError("Before the pause"))
        busy.release = asyncio.Event()
        job = runner.add("busy", busy)
        runner.start()
        await busy.next_call()
        await runner.pause()
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("job-")]
        # The pass cancelled while it ran recorded nothing.
        assert job.last_run is None
        job.backlog = 3
        busy.release.set()
        runner.resume()
        await busy.next_call()
        await settle()
        # The queued failure belongs to the second pass: the first never ended.
        assert busy.calls == 2
        assert job.last_error is not None
        assert job.last_error.error == "RuntimeError"
        assert job.backlog == 0

    run(test)


def test_a_cancellation_from_inside_a_pass_is_a_failure_not_the_end():
    async def test(runner):
        async def cancelled_inside():
            inner = asyncio.create_task(asyncio.sleep(1))
            inner.cancel()
            await inner

        fake = FakePass(Pass(backlog=1))
        calls = 0

        async def run_pass():
            nonlocal calls
            calls += 1
            if calls == 1:
                await cancelled_inside()
            return await fake()

        job = runner.add("fake", run_pass, retry_after_error=0.01)
        runner.start()
        await fake.next_call()
        await settle()
        assert job.last_error is not None
        assert job.last_error.error == "CancelledError"
        assert job.backlog == 1

    run(test)


def test_loops_start_once():
    async def test(runner):
        runner.start()
        with pytest.raises(RuntimeError, match="already started"):
            runner.start()

    run(test)


def test_loops_cannot_be_added_once_started():
    async def test(runner):
        runner.start()
        with pytest.raises(RuntimeError, match="late"):
            runner.add("late", FakePass())

    run(test)


def test_parsing_runs_in_its_own_single_thread():
    def thread_name(_):
        return threading.current_thread().name

    async def test():
        return {await on_parsing_thread(thread_name, n) for n in "ab"}

    [parsing] = asyncio.run(test())
    assert parsing.startswith("parsing")
    assert threading.current_thread().name != parsing


def test_embedding_runs_in_its_own_single_thread():
    def thread_name(_):
        return threading.current_thread().name

    async def test():
        embedding = {await on_embedding_thread(thread_name, n) for n in "ab"}
        return embedding, await on_parsing_thread(thread_name, "c")

    [embedding], parsing = asyncio.run(test())
    assert embedding.startswith("embedding")
    assert embedding != parsing


def test_the_app_stops_its_loops_before_the_wal_checkpoint(tmp_path, monkeypatch):
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    config = load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)})
    app = create_app(config, static_dir=tmp_path / "no-build")
    steps = []
    start, stop, close = Runner.start, Runner.stop, db_module.Database.close

    def recording_start(runner):
        steps.append("start loops")
        start(runner)

    async def recording_stop(runner):
        steps.append("stop loops")
        await stop(runner)

    def recording_close(db):
        steps.append("checkpoint")
        close(db)

    monkeypatch.setattr(Runner, "start", recording_start)
    monkeypatch.setattr(Runner, "stop", recording_stop)
    monkeypatch.setattr(db_module.Database, "close", recording_close)

    async def lifespan():
        async with app.router.lifespan_context(app):
            # After the setup code, the last startup step so far.
            assert app.state.setup_code
            steps.append("serving")

    asyncio.run(lifespan())
    assert steps == ["start loops", "serving", "stop loops", "checkpoint"]


def test_the_runner_wakes_a_loop_by_name_and_ignores_unknown_names():
    async def test(runner):
        fetch, other = FakePass(), FakePass()
        runner.add("fetch", fetch)
        runner.add("other", other)
        runner.start()
        await fetch.next_call()
        await settle()
        runner.wake("fetch")
        runner.wake("no such loop")
        await fetch.next_call()
        await settle()
        assert (fetch.calls, other.calls) == (2, 1)

    run(test)


def test_a_loop_with_a_backoff_waits_twice_as_long_after_each_failure_in_a_row():
    async def test(runner):
        fake = FakePass(*[OSError()] * 4, Pass(), OSError())
        job = runner.add("fake", fake, retry_after_error=60, max_retry_after_error=300)
        delays = [await job._one_pass() for _ in range(6)]
        # A success starts the count again.
        assert delays == [60, 120, 240, 300, None, 60]

    run(test)


def test_a_loop_without_a_backoff_waits_the_same_after_every_failure():
    async def test(runner):
        fake = FakePass(OSError(), OSError())
        job = runner.add("fake", fake, retry_after_error=60)
        assert [await job._one_pass() for _ in range(2)] == [60, 60]

    run(test)
