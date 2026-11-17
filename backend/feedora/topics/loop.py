"""The retag loop: a prototype for each topic waiting for one, then the whole
archive tagged with it and rescored (in cold start; a trained model is
trained again).

A topic waits (`prototype IS NULL`) once created or edited, after
`feedora reset-embeddings`, when its examples change, and when one of them gets
a new vector. The pass embeds the topic's definition on the embedding thread,
then, back on the event loop and in one transaction, computes
the prototype and the threshold (learned from the examples once there are
enough) and tags every vector with one matrix product. Nothing happens until
the embed loop has loaded the model, which wakes this loop, or while vector
features are paused.
"""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

from starlette.datastructures import State

from feedora.core.db import transaction
from feedora.core.jobs import Pass
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings, stored_fingerprint
from feedora.ranking.scores import rescore, trained
from feedora.topics.tagging import (
    definition,
    learned_threshold,
    positive_vectors,
    prototype,
    retag_topic,
)

RETAG_JOB = "retag"

_WAITING = "SELECT {} FROM topics WHERE prototype IS NULL"


class RetagLoop:
    """The pass of the `retag` job, one topic per pass."""

    def __init__(
        self, state: State, on_new_prototype: Callable[[int], None] = lambda _: None
    ) -> None:
        self._state = state
        # Called with the user of a topic with a new prototype, whose model
        # must be trained again.
        self._on_new_prototype = on_new_prototype

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    @property
    def _embeddings(self) -> Embeddings:
        return self._state.embeddings

    async def run_pass(self) -> Pass:
        embedder = self._embeddings.embedder
        if embedder is None or self._embeddings.paused:
            return Pass()
        row = self._db.execute(
            _WAITING.format("id, name, description, keywords, threshold")
            + " ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            return Pass()
        topic_id, name, description, keywords, threshold = row
        text = definition(name, description, keywords)
        [vector] = await on_embedding_thread(embedder.embed_batch, [(text, None)])
        vectors = self._embeddings.vectors
        with transaction(self._db):
            stored = stored_fingerprint(self._db)
            if stored is not None and stored != self._embeddings.fingerprint:
                # `feedora reset-embeddings` ran for another model meanwhile:
                # its prototypes come after a restart. (None: Reset Feedora
                # emptied the database, and the embed loop stores it again.)
                self._embeddings.paused = True
                return Pass()
            # Edited or deleted meanwhile: the next pass takes its new text.
            unchanged = self._db.execute(
                _WAITING.format("1") + " AND id = ? AND name = ? AND description = ?"
                " AND keywords = ? AND threshold = ?",
                (topic_id, name, description, keywords, threshold),
            ).fetchone()
            if unchanged and not self._embeddings.paused:
                # Vectors of deleted articles, or whose text was removed, must
                # not be tagged.
                vectors.drop_deleted(self._db)
                proto = prototype(vector, positive_vectors(self._db, vectors, topic_id))
                learned = learned_threshold(self._db, vectors, topic_id, proto)
                retag_topic(self._db, vectors, topic_id, proto, learned)
                # Scores follow the topics' prototypes: a model's cosine
                # features, or cold start's best topic.
                [user_id] = self._db.execute(
                    "SELECT user_id FROM topics WHERE id = ?", (topic_id,)
                ).fetchone()
                if trained(self._db, user_id):
                    self._on_new_prototype(user_id)
                else:
                    rescore(self._db, vectors, user_id, datetime.now(UTC))
        [backlog] = self._db.execute(_WAITING.format("count(*)")).fetchone()
        return Pass(backlog=backlog, next_check=0 if backlog else None)
