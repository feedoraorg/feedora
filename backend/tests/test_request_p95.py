# SPDX-License-Identifier: AGPL-3.0-only

"""The time bound helper: a stalled round is measured again, a slow request
stays slow."""

import asyncio
from types import SimpleNamespace

import articles


def p95_of(monkeypatch, durations: list[float]) -> tuple[float, int]:
    """The helper's p95 of requests taking `durations` in turn, and how many
    it made."""
    clock = SimpleNamespace(now=0.0, made=0)
    monkeypatch.setattr(
        articles, "time", SimpleNamespace(perf_counter=lambda: clock.now)
    )

    async def request(_):
        clock.now += durations[clock.made]
        clock.made += 1

    return asyncio.run(articles.request_p95(request)), clock.made


def test_a_round_within_the_target_is_the_only_one(monkeypatch):
    p95, made = p95_of(monkeypatch, [0.01] * 60)
    assert (round(p95, 3), made) == (0.01, 20)


def test_a_stalled_round_is_measured_again(monkeypatch):
    p95, made = p95_of(monkeypatch, [0.2] * 20 + [0.15] * 20 + [0.01] * 20)
    assert (round(p95, 3), made) == (0.01, 60)


def test_a_slow_request_is_slow_in_every_round(monkeypatch):
    p95, made = p95_of(monkeypatch, [0.2] * 20 + [0.15] * 20 + [0.12] * 20)
    assert (round(p95, 3), made) == (0.12, 60)
