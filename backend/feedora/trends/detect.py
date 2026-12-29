# SPDX-License-Identifier: AGPL-3.0-only

"""Finding the trends (architecture §10.6): what at least 3 sources shown in
Stream cover in the last 48 hours, one event or one subject, with at least 3
times the articles its previous 28 days would lead to expect.

The window and the baseline are read on the event loop, the vectors they need
copied there, and the grouping and the products run on the embedding thread:
these steps are plain functions, and the loop (`trends/loop.py`) chains them.
"""

import math
import sqlite3
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from feedora.core.db import db_time
from feedora.embeddings.grouping import average_linkage

WINDOW = timedelta(hours=48)
BASELINE = timedelta(days=28)
MOST_STORIES = 1000
"""The stories grouped at most, those with the most sources first: the
grouping's matrix grows with the square of their number."""
MIN_SOURCES = 3
MIN_ARTICLES = 3
MAX_SHARE = 0.70
"""The largest share of a trend's articles one source may bring: at 0.50 a
replay of the maintainer's feeds lost a real trend (Nvidia chips smuggled to
China, 57% from one site)."""
MIN_GROWTH = 3.0
MOST_TRENDS = 8
KEEP_ENDED = timedelta(days=7)
CHUNK = 4096
"""Baseline rows copied and compared at a time."""

# The visible articles with a vector that a source shown in Stream brought,
# listed between :start and :end; one row per such appearance.
_IN_SCOPE = (
    "SELECT i.id, coalesce(i.cluster_id, i.id), i.listed_at, a.source_id"
    " FROM items i INDEXED BY items_listed_at"
    " JOIN item_sources a ON a.item_id = i.id"
    " JOIN sources so ON so.id = a.source_id AND so.in_stream"
    " JOIN embeddings e ON e.item_id = i.id"
    " WHERE i.hidden_at IS NULL AND i.listed_at >= :start AND i.listed_at < :end"
)


@dataclass(frozen=True)
class Story:
    id: int
    """Its cluster id."""
    members: tuple[int, ...]
    """Its articles in the window, lowest id first."""
    sources: frozenset[int]
    first_listed: str


@dataclass(frozen=True)
class Window:
    stories: tuple[Story, ...]
    """At most `MOST_STORIES`, those with the most sources first,
    then each source's newest in turn."""
    sources: dict[int, frozenset[int]]
    """Each article's sources shown in Stream."""


@dataclass(frozen=True)
class Candidate:
    stories: tuple[Story, ...]
    centroid: np.ndarray
    """The normalized mean of its stories' centered vectors."""

    @property
    def articles(self) -> tuple[int, ...]:
        return tuple(sorted(m for s in self.stories for m in s.members))


@dataclass(frozen=True)
class Found:
    stories: tuple[int, ...]
    """Its stories' cluster ids."""
    articles: tuple[int, ...]
    sources: int
    score: float
    lead_item_id: int


def read_window(db: sqlite3.Connection, now: datetime) -> Window:
    """The stories with an article in scope listed in the 48 hours to `now`."""
    # Times are stored to the second: up to `now` included.
    end = db_time(now + timedelta(seconds=1))
    rows = db.execute(
        _IN_SCOPE, {"start": db_time(now - WINDOW), "end": end}
    ).fetchall()
    sources: dict[int, set[int]] = {}
    clusters: dict[int, set[int]] = {}
    listed: dict[int, str] = {}
    for item_id, cluster_id, listed_at, source_id in rows:
        sources.setdefault(item_id, set()).add(source_id)
        clusters.setdefault(cluster_id, set()).add(item_id)
        listed[item_id] = listed_at
    stories = [
        Story(
            id=cluster_id,
            members=tuple(sorted(members)),
            sources=frozenset(s for m in members for s in sources[m]),
            first_listed=min(listed[m] for m in members),
        )
        for cluster_id, members in clusters.items()
    ]
    newest = {s.id: max(listed[m] for m in s.members) for s in stories}
    stories.sort(key=lambda s: newest[s.id], reverse=True)
    # Each source's newest in turn: one that posts by the hundred doesn't push
    # out the other sources of an event.
    given = Counter[int]()
    turn = {}
    for story in stories:
        source = min(story.sources)
        turn[story.id] = given[source]
        given[source] += 1
    stories.sort(key=lambda s: (-len(s.sources), turn[s.id]))
    return Window(
        tuple(stories[:MOST_STORIES]),
        {item_id: frozenset(found) for item_id, found in sources.items()},
    )


def candidates(
    window: Window, representatives: np.ndarray, center: np.ndarray, cosine: float
) -> list[Candidate]:
    """The window's stories grouped by subject, those with enough sources and
    articles and no source above `MAX_SHARE`. `cosine` is the model's `theme`
    threshold. `representatives` holds one
    vector per story of the window, in its order. Runs on the embedding
    thread."""
    unit = _centered(representatives, center)
    found = []
    for rows in average_linkage(unit, cosine):
        stories = tuple(window.stories[n] for n in rows)
        articles = [m for s in stories for m in s.members]
        per_source = Counter(s for m in articles for s in window.sources[m])
        if (
            len(per_source) < MIN_SOURCES
            or len(articles) < MIN_ARTICLES
            or max(per_source.values()) > MAX_SHARE * len(articles)
        ):
            continue
        mean = unit[rows].mean(axis=0)
        length = np.linalg.norm(mean)
        if length > 1e-9:
            found.append(Candidate(stories, mean / length))
    return found


def baseline_ids(db: sqlite3.Connection, now: datetime) -> list[int]:
    """The articles in scope listed in the 28 days before the window."""
    start = now - WINDOW
    return sorted(
        {
            item_id
            for item_id, *_ in db.execute(
                _IN_SCOPE,
                {"start": db_time(start - BASELINE), "end": db_time(start)},
            )
        }
    )


def baseline_counts(
    rows: np.ndarray, centroids: np.ndarray, center: np.ndarray, cosine: float
) -> np.ndarray:
    """How many of `rows` reach `cosine` to each centroid. Runs on the
    embedding thread, a chunk at a time."""
    if not len(rows) or not len(centroids):
        return np.zeros(len(centroids), dtype=np.int64)
    return (_centered(rows, center) @ centroids.T >= cosine).sum(axis=0)


def keep(
    window: Window, found: Sequence[Candidate], baselines: Sequence[int]
) -> list[Found]:
    """The trends: growth over the baseline of at least `MIN_GROWTH`, the
    best `MOST_TRENDS` by score."""
    days = WINDOW / timedelta(days=1)
    trends = []
    for candidate, baseline in zip(found, baselines, strict=True):
        articles = candidate.articles
        expected = baseline * days / (BASELINE / timedelta(days=1))
        growth = (len(articles) + 1) / (expected + 1)
        if growth < MIN_GROWTH:
            continue
        sources = len({s for m in articles for s in window.sources[m]})
        lead = min(
            candidate.stories,
            key=lambda s: (-len(s.sources), s.first_listed, s.members[0]),
        )
        trends.append(
            Found(
                stories=tuple(sorted(s.id for s in candidate.stories)),
                articles=articles,
                sources=sources,
                score=sources * math.log2(growth),
                lead_item_id=lead.members[0],
            )
        )
    trends.sort(key=lambda t: (-t.score, t.lead_item_id))
    return trends[:MOST_TRENDS]


def store(db: sqlite3.Connection, trends: Sequence[Found], now: datetime) -> None:
    """Writes the run's trends in the caller's transaction: each takes the id
    of the current or recently ended trend whose stories it holds at least
    half of, the largest overlap first; the current ones left are ended, and
    those ended `KEEP_ENDED` ago deleted."""
    at = db_time(now)
    db.execute("DELETE FROM trends WHERE ended_at < ?", (db_time(now - KEEP_ENDED),))
    known: dict[int, set[int]] = {}
    for trend_id, story in db.execute(
        "SELECT t.trend_id, coalesce(i.cluster_id, i.id) FROM trend_items t"
        " JOIN items i ON i.id = t.item_id"
    ):
        known.setdefault(trend_id, set()).add(story)
    pairs = sorted(
        (
            (-len(shared), trend_id, n)
            for n, found in enumerate(trends)
            for trend_id, stories in known.items()
            if 2 * len(shared := stories & set(found.stories)) >= len(stories)
        ),
    )
    ids: dict[int, int] = {}
    for _, trend_id, n in pairs:
        if n not in ids and trend_id not in ids.values():
            ids[n] = trend_id
    for n, found in enumerate(trends):
        values = {
            "lead": found.lead_item_id,
            "articles": len(found.articles),
            "sources": found.sources,
            "score": found.score,
            "at": at,
        }
        if n in ids:
            trend_id = ids[n]
            db.execute(
                "UPDATE trends SET"
                " lead_item_id = (SELECT id FROM items WHERE id = :lead),"
                " articles = :articles,"
                " sources = :sources, score = :score, last_seen_at = :at,"
                " ended_at = NULL WHERE id = :id",
                {**values, "id": trend_id},
            )
            db.execute("DELETE FROM trend_items WHERE trend_id = ?", (trend_id,))
        else:
            [trend_id] = db.execute(
                "INSERT INTO trends (lead_item_id, articles, sources, score,"
                " first_seen_at, last_seen_at)"
                " VALUES ((SELECT id FROM items WHERE id = :lead), :articles, :sources,"
                " :score, :at, :at)"
                " RETURNING id",
                values,
            ).fetchone()
            ids[n] = trend_id
        # An article deleted since the window was read is left out.
        db.executemany(
            "INSERT INTO trend_items (trend_id, item_id)"
            " SELECT ?, id FROM items WHERE id = ?",
            [(trend_id, item_id) for item_id in found.articles],
        )
    db.execute(
        "UPDATE trends SET ended_at = ? WHERE ended_at IS NULL"
        " AND id NOT IN (SELECT value FROM json_each(?))",
        (at, "[" + ",".join(str(i) for i in ids.values()) + "]"),
    )


def _centered(rows: np.ndarray, center: np.ndarray) -> np.ndarray:
    """The rows taken from the center, at length 1; a row that is the center
    stays zero."""
    shifted = rows.astype(np.float64) - center
    lengths = np.linalg.norm(shifted, axis=1, keepdims=True)
    return np.divide(shifted, lengths, out=np.zeros_like(shifted), where=lengths > 1e-9)
