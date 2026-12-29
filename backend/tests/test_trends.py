# SPDX-License-Identifier: AGPL-3.0-only

"""Trending on fake vectors (architecture §10.6): what trends, what doesn't,
and how a trend keeps its id, ends and goes."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from articles import NOW, add_item, add_source, hide

from feedora.core.db import db_time, start_database
from feedora.embeddings import vectors as stored
from feedora.embeddings.vectors import Vectors
from feedora.trends import detect
from feedora.trends.loop import EVERY, SOONEST, TrendsLoop

DIM = 32
# Subjects lie along the first axes; the background along the others, so
# subjects stand apart from it once the center is taken out.
EVENT, BUSY, ROUTINE = 0, 1, 2
BACKGROUND = range(8, DIM)


@pytest.fixture
def world(tmp_path):
    database = start_database(tmp_path)
    db = database.writer
    vectors = Vectors(DIM)
    state = SimpleNamespace(
        db=database, embeddings=SimpleNamespace(paused=False, vectors=vectors)
    )
    world = SimpleNamespace(db=db, vectors=vectors, state=state, n=0)
    world.sources = [add_source(db, f"S{n}") for n in range(5)]
    # Quiet days: a background article a day from each source, a month back.
    for day in range(1, 40):
        for s, source in enumerate(world.sources):
            axis = BACKGROUND[(day * 5 + s) % len(BACKGROUND)]
            article(world, [source], axis, NOW - timedelta(days=day))
    yield world
    database.close()


def article(world, sources, axis, seen, noise=0.0) -> int:
    """One article in those sources (the same address: one article, one
    appearance in each), along `axis`."""
    world.n += 1
    url = f"https://example.com/{world.n}"
    [item_id] = {
        add_item(world.db, source, f"{world.n}-{source}", seen=seen, url=url)
        for source in sources
    }
    vector = np.zeros(DIM, np.float32)
    vector[axis] = 1.0
    vector[(axis + 3) % DIM] = noise
    vector /= np.linalg.norm(vector)
    stored.store(world.db, item_id, vector)
    world.vectors.add(item_id, vector)
    return item_id


def run(world, now=NOW) -> list[dict]:
    asyncio.run(TrendsLoop(world.state).run(now))
    return current(world)


def current(world) -> list[dict]:
    rows = world.db.execute(
        "SELECT id, lead_item_id, articles, sources, first_seen_at, last_seen_at"
        " FROM trends WHERE ended_at IS NULL ORDER BY score DESC"
    )
    keys = ("id", "lead", "articles", "sources", "first_seen", "last_seen")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def items_of(world, trend_id) -> list[int]:
    return [
        item_id
        for [item_id] in world.db.execute(
            "SELECT item_id FROM trend_items WHERE trend_id = ? ORDER BY item_id",
            (trend_id,),
        )
    ]


def test_a_story_without_its_first_vector_is_represented_by_the_next(world):
    s0, s1, s2, *_ = world.sources
    first = article(world, [s0], EVENT, NOW)
    world.vectors.remove(first)
    article(world, [s1], EVENT, NOW - timedelta(hours=4))
    article(world, [s2], EVENT, NOW - timedelta(hours=3))
    world.db.execute("UPDATE items SET cluster_id = ? WHERE id >= ?", (first, first))
    [trend] = run(world)
    assert (trend["articles"], trend["sources"]) == (3, 3)


def test_nothing_is_stored_when_vectors_pause_during_a_run(world, monkeypatch):
    s0, s1, s2, *_ = world.sources
    for hour, source in ((5, s0), (4, s1), (3, s2)):
        article(world, [source], EVENT, NOW - timedelta(hours=hour))
    counts = detect.baseline_counts

    def pausing(*args):
        world.state.embeddings.paused = True
        return counts(*args)

    monkeypatch.setattr(detect, "baseline_counts", pausing)
    assert run(world) == []


def test_an_event_three_sources_cover_trends(world):
    s0, s1, s2, *_ = world.sources
    first = article(world, [s0], EVENT, NOW - timedelta(hours=5))
    second = article(world, [s1], EVENT, NOW - timedelta(hours=4), noise=0.1)
    third = article(world, [s2], EVENT, NOW - timedelta(hours=3), noise=0.2)
    [trend] = run(world)
    assert trend["articles"] == 3
    assert trend["sources"] == 3
    assert trend["lead"] == first
    assert items_of(world, trend["id"]) == [first, second, third]


def test_an_article_counts_for_each_of_its_sources(world):
    s0, s1, s2, *_ = world.sources
    article(world, [s0, s1], EVENT, NOW - timedelta(hours=5))
    article(world, [s2], EVENT, NOW - timedelta(hours=4))
    article(world, [s0], EVENT, NOW - timedelta(hours=3))
    [trend] = run(world)
    assert (trend["articles"], trend["sources"]) == (3, 3)


def test_two_sources_are_not_enough(world):
    s0, s1, *_ = world.sources
    for hour in range(1, 6):
        article(world, [(s0, s1)[hour % 2]], EVENT, NOW - timedelta(hours=hour))
    assert run(world) == []


def test_one_busy_source_doesnt_trend(world):
    s0, s1, s2, *_ = world.sources
    for hour in range(1, 6):
        article(world, [s0], BUSY, NOW - timedelta(hours=hour))
    article(world, [s1], BUSY, NOW - timedelta(hours=7))
    article(world, [s2], BUSY, NOW - timedelta(hours=8))
    # 5 of 7 articles from one source: above the 70% share.
    assert run(world) == []


def test_a_flood_from_one_source_doesnt_push_an_event_out(world, monkeypatch):
    monkeypatch.setattr(detect, "MOST_STORIES", 20)
    s0, s1, s2, flood, _ = world.sources
    for hour, source in ((20, s0), (19, s1), (18, s2)):
        article(world, [source], EVENT, NOW - timedelta(hours=hour))
    for n in range(40):
        article(world, [flood], BUSY, NOW - timedelta(minutes=n))

    [trend] = run(world)

    assert (trend["articles"], trend["sources"]) == (3, 3)


def test_a_subject_covered_every_day_doesnt_trend(world):
    s0, s1, s2, *_ = world.sources
    for day in range(3, 28):
        article(world, [world.sources[day % 3]], ROUTINE, NOW - timedelta(days=day))
    for hour, source in ((2, s0), (3, s1), (4, s2)):
        article(world, [source], ROUTINE, NOW - timedelta(hours=hour))
    assert run(world) == []


def test_sources_out_of_stream_and_hidden_articles_dont_count(world):
    s0, s1, s2, s3, _ = world.sources
    world.db.execute("UPDATE sources SET in_stream = 0 WHERE id = ?", (s2,))
    article(world, [s0], EVENT, NOW - timedelta(hours=5))
    article(world, [s1], EVENT, NOW - timedelta(hours=4))
    article(world, [s2], EVENT, NOW - timedelta(hours=3))
    hide(world.db, article(world, [s3], EVENT, NOW - timedelta(hours=2)))
    assert run(world) == []


def test_a_trend_keeps_its_id_then_ends_and_goes(world):
    s0, s1, s2, s3, _ = world.sources
    for hour, source in ((5, s0), (4, s1), (3, s2)):
        article(world, [source], EVENT, NOW - timedelta(hours=hour))
    [first] = run(world)
    later = NOW + timedelta(hours=1)
    article(world, [s3], EVENT, later - timedelta(minutes=10))
    [again] = run(world, later)
    assert again["id"] == first["id"]
    assert again["first_seen"] == db_time(NOW)
    assert again["last_seen"] == db_time(later)
    assert (again["articles"], again["sources"]) == (4, 4)
    # Out of the 48 hours: ended, its articles kept for its link.
    ended = NOW + timedelta(days=3)
    assert run(world, ended) == []
    assert world.db.execute("SELECT ended_at FROM trends").fetchall() == [
        (db_time(ended),)
    ]
    assert len(items_of(world, first["id"])) == 4
    run(world, ended + timedelta(days=8))
    assert world.db.execute("SELECT count(*) FROM trends").fetchone() == (0,)
    assert world.db.execute("SELECT count(*) FROM trend_items").fetchone() == (0,)


def test_at_most_eight_trends_the_strongest_first(world):
    three = world.sources[:3]
    for axis in range(9):
        count = 3 + (axis == 4)
        for n in range(count):
            article(
                world, [three[n % 3]], axis, NOW - timedelta(hours=n + 1), noise=0.05
            )
    trends = run(world)
    assert len(trends) == detect.MOST_TRENDS
    assert trends[0]["articles"] == 4


def test_a_deleted_lead_leaves_its_trend_without_one(world):
    s0, s1, s2, *_ = world.sources
    lead = article(world, [s0], EVENT, NOW - timedelta(hours=5))
    article(world, [s1], EVENT, NOW - timedelta(hours=4))
    article(world, [s2], EVENT, NOW - timedelta(hours=3))
    [trend] = run(world)
    world.db.execute("DELETE FROM items WHERE id = ?", (lead,))
    [after] = current(world)
    assert after["lead"] is None
    assert len(items_of(world, trend["id"])) == 2


def test_the_loop_waits_between_runs_and_while_paused(world):
    s0, s1, s2, *_ = world.sources
    for hour, source in ((5, s0), (4, s1), (3, s2)):
        article(world, [source], EVENT, NOW - timedelta(hours=hour))
    clock = [NOW]
    loop = TrendsLoop(world.state, clock=lambda: clock[0])
    world.state.embeddings.paused = True
    assert asyncio.run(loop.run_pass()).next_check is None
    assert current(world) == []
    world.state.embeddings.paused = False
    assert asyncio.run(loop.run_pass()).next_check == EVERY.total_seconds()
    assert len(current(world)) == 1
    clock[0] = NOW + timedelta(minutes=10)
    waiting = asyncio.run(loop.run_pass())
    assert not waiting.ran
    assert waiting.next_check == (SOONEST - timedelta(minutes=10)).total_seconds()
