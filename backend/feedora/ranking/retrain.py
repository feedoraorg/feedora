"""The retrain loop (architecture §10.4): each user's model trained again from
their labels, then their archive rescored.

A user is due at a time kept in memory. A label change (👍/👎, reading time,
an AI action, a reset of the signals) makes them due DEBOUNCE_SECONDS later,
each change pushing it back; a deleted topic, a topic's new prototype for a
trained model and a change of "Use reading activity" make them due at once. At
startup every user is due once, DEBOUNCE_SECONDS later, out of the way of the
other startup work, since the times of a stopped Feedora are gone.

One user per pass. Below the label thresholds the user's model is deleted and
the archive gets cold-start scores again. The fit runs on the embedding
thread; the rest on the event loop. Nothing runs while vector features are
paused.
"""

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
from feedora.ranking.model import baseline, fit, store_model, training_set
from feedora.ranking.scores import rescore

RETRAIN_JOB = "retrain"
DEBOUNCE_SECONDS = 60.0


class Due:
    """When each user's retrain is due, on `clock`'s scale. `wake` wakes the
    retrain loop."""

    def __init__(
        self,
        wake: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.times: dict[int, float] = {}
        self.clock = clock
        self._wake = wake

    def soon(self, user_id: int) -> None:
        """After a label change: due DEBOUNCE_SECONDS from now."""
        self.times[user_id] = self.clock() + DEBOUNCE_SECONDS
        self._wake()

    def now(self, user_id: int) -> None:
        self.times[user_id] = self.clock()
        self._wake()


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
            del self._due.times[user_id]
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
        weights = None
        if training is not None:
            weights = await on_embedding_thread(
                fit, training.x, training.y, training.weights
            )
        with transaction(self._db):
            if (
                self._embeddings.paused
                or not self._db.execute(
                    "SELECT 1 FROM users WHERE id = ?", (user_id,)
                ).fetchone()
            ):
                return
            # Vectors deleted meanwhile must not count nor be scored.
            vectors.drop_deleted(self._db)
            if training is None or weights is None or not np.isfinite(weights).all():
                self._db.execute(
                    "DELETE FROM ranking_models WHERE user_id = ?", (user_id,)
                )
            else:
                mean = baseline(self._db, vectors, training.columns)
                store_model(
                    self._db, user_id, training, weights, datetime.now(UTC), mean
                )
            rescore(self._db, vectors, user_id, datetime.now(UTC))
            if _prototypes(self._db, user_id) != topics:
                # A topic changed during the fit: its features are stale.
                self._due.now(user_id)


def _prototypes(db: sqlite3.Connection, user_id: int) -> list[tuple[int, bytes]]:
    return db.execute(
        "SELECT id, prototype FROM topics WHERE user_id = ? AND prototype IS NOT NULL"
        " ORDER BY id",
        (user_id,),
    ).fetchall()
