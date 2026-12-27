# SPDX-License-Identifier: AGPL-3.0-only

"""The trends loop (architecture §8, §10.6): Trending worked out again after
new articles get their vectors, 30 minutes apart at the soonest, and hourly
otherwise so trends age without new articles. Nothing runs while vector
features are paused."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import numpy as np
from starlette.datastructures import State

from feedora.core.db import transaction
from feedora.core.jobs import Pass
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors
from feedora.trends import detect

TRENDS_JOB = "trends"
SOONEST = timedelta(minutes=30)
"""The least time between two runs, however often new vectors come."""
EVERY = timedelta(hours=1)
"""The most time between two runs."""


class TrendsLoop:
    def __init__(
        self, state: State, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._state = state
        self._clock = clock
        self._last: datetime | None = None

    @property
    def _embeddings(self) -> Embeddings:
        return self._state.embeddings

    async def run_pass(self) -> Pass:
        now = self._clock()
        if self._last is not None and now - self._last < SOONEST:
            wait = SOONEST - (now - self._last)
            return Pass(next_check=wait.total_seconds(), ran=False)
        if self._embeddings.paused:
            return Pass()
        await self.run(now)
        self._last = now
        return Pass(next_check=EVERY.total_seconds())

    async def run(self, now: datetime) -> None:
        db = self._state.db.writer
        vectors = self._embeddings.vectors
        with transaction(db):
            vectors.drop_deleted(db)
            window = detect.read_window(db, now)
            ids = detect.baseline_ids(db, now)
        center = vectors.center.astype(np.float64)
        window, rows = _representatives(window, vectors)
        cosine = vectors.thresholds.theme
        found = await on_embedding_thread(
            detect.candidates, window, rows, center, cosine
        )
        centroids = np.array([c.centroid for c in found] or np.zeros((0, len(center))))
        counts = np.zeros(len(found), dtype=np.int64)
        baseline = np.array(ids if found else [], dtype=np.int64)
        for start in range(0, len(baseline), detect.CHUNK):
            _, chunk = vectors.rows(baseline[start : start + detect.CHUNK])
            counts += await on_embedding_thread(
                detect.baseline_counts, chunk, centroids, center, cosine
            )
        trends = detect.keep(window, found, counts.tolist())
        with transaction(db):
            # Paused, or the vectors started over, while it ran: the baseline
            # may have been counted on vectors that were gone.
            if self._embeddings.paused or self._embeddings.vectors is not vectors:
                return
            detect.store(db, trends, now)


def _representatives(
    window: detect.Window, vectors: Vectors
) -> tuple[detect.Window, np.ndarray]:
    """Each story's first member with a vector, copied, and the window without
    the stories that have none, so the stories and the rows stay in step."""
    members = [m for s in window.stories for m in s.members]
    kept, rows = vectors.rows(np.array(members, dtype=np.int64))
    row_of = {item_id: n for n, item_id in enumerate(kept.tolist())}
    stories, chosen = [], []
    for story in window.stories:
        found = next((row_of[m] for m in story.members if m in row_of), None)
        if found is not None:
            stories.append(story)
            chosen.append(found)
    return detect.Window(tuple(stories), window.sources), rows[chosen]
