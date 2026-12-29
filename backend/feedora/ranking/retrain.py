# SPDX-License-Identifier: AGPL-3.0-only

"""The retrain loop (architecture §10.4): each user's model trained again from
their labels, then their archive rescored.

A user is due at a time kept in memory. A label change (👍/👎, reading time,
an AI action) makes them due DEBOUNCE_SECONDS later, each change pushing it
back, up to MAX_WAIT_SECONDS after the first. A reset of the signals, a deleted
topic, a topic's new prototype (in cold start, for its rescore) and a change of
"Use reading activity" make them due at once, and end a retrain under way, whose
input is out of date. At
startup every user is due once, DEBOUNCE_SECONDS later, out of the way of the
other startup work, since the times of a stopped Feedora are gone.

One user per pass. Below the label thresholds the user's model is deleted and
the archive gets cold-start scores again. The fit, the archive's mean feature
row and the scores are computed on the embedding thread, a part of the
archive at a time; the database is read and written on the event loop, in short
steps. Nothing runs while vector features are paused.
"""

import math
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime

import numpy as np
from starlette.datastructures import State

from feedora.core.db import transaction
from feedora.core.jobs import Pass
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.ranking.model import (
    ArchiveSums,
    Columns,
    archive_sums,
    baseline,
    fit,
    model_prototypes,
    row_facts,
    store_model,
    training_set,
)
from feedora.ranking.scores import STEP, rescore_in_steps

RETRAIN_JOB = "retrain"
DEBOUNCE_SECONDS = 60.0
MAX_WAIT_SECONDS = 600.0


class Due:
    """When each user's retrain is due, on `clock`'s scale. `wake` wakes the
    retrain loop."""

    def __init__(
        self,
        wake: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.times: dict[int, float] = {}
        # The latest each may be put off to: at once after `now`.
        self._latest: dict[int, float] = {}
        self.clock = clock
        self._wake = wake

    def soon(self, user_id: int) -> None:
        """After a label change: due DEBOUNCE_SECONDS from now, or when the
        first change since the last retrain has waited MAX_WAIT_SECONDS."""
        now = self.clock()
        latest = self._latest.setdefault(user_id, now + MAX_WAIT_SECONDS)
        self.times[user_id] = min(now + DEBOUNCE_SECONDS, latest)
        self._wake()

    def now(self, user_id: int) -> None:
        self.times[user_id] = self._latest[user_id] = self.clock()
        self._wake()

    def take(self, user_id: int) -> None:
        """The user's retrain starts."""
        del self.times[user_id]
        self._latest.pop(user_id, None)

    def overdue(self, user_id: int) -> bool:
        """Whether the user is due again and can't be put off: a retrain under
        way is of what they no longer have."""
        return self._latest.get(user_id, math.inf) <= self.clock()


class RetrainLoop:
    """The pass of the `retrain` job."""

    def __init__(self, state: State) -> None:
        self._state = state
        self._started = False

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    @property
    def _embeddings(self) -> Embeddings:
        return self._state.embeddings

    @property
    def _due(self) -> Due:
        return self._state.retrain

    async def run_pass(self) -> Pass:
        if self._embeddings.paused:
            return Pass()
        if not self._started:
            self._started = True
            for [user_id] in self._db.execute("SELECT id FROM users"):
                self._due.times.setdefault(
                    user_id, self._due.clock() + DEBOUNCE_SECONDS
                )
        now = self._due.clock()
        ready = sorted(user for user, at in self._due.times.items() if at <= now)
        if ready:
            user_id = ready[0]
            self._due.take(user_id)
            try:
                await self._retrain(user_id)
            except BaseException:
                # Tried again with the pass, rather than left stale.
                self._due.times.setdefault(user_id, self._due.clock())
                raise
        wait = (
            min(self._due.times.values()) - self._due.clock()
            if self._due.times
            else None
        )
        return Pass(
            backlog=max(len(ready) - 1, 0),
            next_check=None if wait is None else max(wait, 0),
            # Woken by a change not due yet: not a run.
            ran=bool(ready),
        )

    async def _retrain(self, user_id: int) -> None:
        vectors = self._embeddings.vectors
        vectors.drop_deleted(self._db)
        topics = _prototypes(self._db, user_id)
        training = training_set(self._db, vectors, user_id, datetime.now(UTC))
        weights = sums = None
        if training is not None:
            weights = await on_embedding_thread(
                fit, training.x, training.y, training.weights, training.penalty
            )
            sums = await self._archive_sums(training.columns)
        with transaction(self._db):
            if (
                self._embeddings.paused
                or self._due.overdue(user_id)
                or not self._db.execute(
                    "SELECT 1 FROM users WHERE id = ?", (user_id,)
                ).fetchone()
            ):
                return
            # Vectors deleted meanwhile go before the scores (the baseline is
            # summed from the vectors at the start; it only explains a score).
            vectors.drop_deleted(self._db)
            if training is None or weights is None or not np.isfinite(weights).all():
                self._db.execute(
                    "DELETE FROM ranking_models WHERE user_id = ?", (user_id,)
                )
            else:
                mean = baseline(self._db, vectors, training.columns, sums)
                store_model(
                    self._db, user_id, training, weights, datetime.now(UTC), mean
                )
        await rescore_in_steps(
            self._db, self._embeddings, user_id, lambda: self._due.overdue(user_id)
        )
        if _prototypes(self._db, user_id) != topics:
            # A topic changed during the retrain: its features are stale.
            self._due.now(user_id)

    async def _archive_sums(self, columns: Columns) -> ArchiveSums:
        """What the model's `baseline` averages, STEP vectors at a time, summed
        on the embedding thread."""
        vectors = self._embeddings.vectors
        prototypes = model_prototypes(self._db, columns, vectors.dimension)
        center = vectors.center
        ids = vectors.ids.copy()
        total = ArchiveSums(
            np.zeros(len(columns.topics)), 0, np.zeros(len(columns.sources)), 0, 0
        )
        for start in range(0, len(ids), STEP):
            part, matrix = vectors.rows(ids[start : start + STEP])
            facts = row_facts(self._db, columns, part)
            total += await on_embedding_thread(
                archive_sums, matrix, center, prototypes, facts
            )
        return total


def _prototypes(db: sqlite3.Connection, user_id: int) -> list[tuple[int, bytes]]:
    return db.execute(
        "SELECT id, prototype FROM topics WHERE user_id = ? AND prototype IS NOT NULL"
        " ORDER BY id",
        (user_id,),
    ).fetchall()
