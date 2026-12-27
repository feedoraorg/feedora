# SPDX-License-Identifier: AGPL-3.0-only

"""How the app's loops wake one another (architecture §7.1): new articles are
extracted, then embedded, and scoring wakes the loops that read the scores."""

import asyncio
from typing import ClassVar

import pytest

from feedora import app as app_module
from feedora.core import settings
from feedora.core.jobs import Pass, Runner
from feedora.embeddings.loop import EMBED_JOB
from feedora.items.extraction import EXTRACT_JOB
from feedora.topics.loop import RETAG_JOB
from feedora.trends.loop import TRENDS_JOB


class _Recorded:
    """The embed loop, idle, keeping the callbacks the app gave it."""

    callbacks: ClassVar[dict] = {}

    def __init__(self, state, **callbacks) -> None:
        type(self).callbacks = callbacks

    async def run_pass(self) -> Pass:
        return Pass()


class _Extracted:
    def __init__(self, state) -> None:
        self.passes = 0

    async def run_pass(self) -> Pass:
        self.passes += 1
        return Pass(ran=True)


@pytest.fixture
def woken(monkeypatch):
    """The names of the loops woken, in order."""
    names: list[str] = []
    wake = Runner.wake

    def recorded(self, name):
        names.append(name)
        wake(self, name)

    monkeypatch.setattr(Runner, "wake", recorded)
    monkeypatch.setattr(app_module, "EmbedLoop", _Recorded)
    monkeypatch.setattr(app_module, "ExtractLoop", _Extracted)
    return names


def run_started(app, body):
    async def started():
        async with app.router.lifespan_context(app):
            return await body()

    return asyncio.run(started())


def test_an_extraction_pass_wakes_the_embed_and_picture_loops(app, woken):
    async def body():
        [job] = [j for j in app.state.jobs.jobs if j.name == EXTRACT_JOB]
        woken.clear()
        done = await job._run_pass()
        return done, list(woken)

    done, names = run_started(app, body)
    assert done.ran
    assert names == [EMBED_JOB, settings.PICTURE_JOB]


def test_scoring_wakes_the_auto_summaries_topic_suggestions_and_trends(app, woken):
    async def body():
        woken.clear()
        _Recorded.callbacks["on_scored"]()
        return list(woken)

    assert run_started(app, body) == [
        settings.AUTO_SUMMARY_JOB,
        settings.TOPIC_SUGGEST_JOB,
        TRENDS_JOB,
    ]


def test_changed_topics_wake_the_retagging_and_labels_the_retrain(app, woken):
    async def body():
        woken.clear()
        _Recorded.callbacks["on_topics_changed"]()
        return list(woken), _Recorded.callbacks["on_labels_embedded"]

    names, on_labels = run_started(app, body)
    assert names == [RETAG_JOB]
    assert on_labels == app.state.retrain.now
