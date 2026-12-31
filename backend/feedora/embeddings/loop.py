# SPDX-License-Identifier: AGPL-3.0-only

"""The embed loop: a vector for each visible article that has its text.

It takes the visible extracted articles without a vector whose text is still
there, newest first, a batch per pass, from `embed_queue`, which triggers keep.
The model is needed once vectors exist (after a restart, for search and topics)
or an article waits (a new install):
the first such pass gets it (downloaded on first use), checks its fingerprint
and loads it; a failure, such as of the download, is the loop's error, tried again
after a growing wait, which new articles don't cut short. The embedding thread
embeds, the loop writes the vectors, adds them to the matrix, puts each newly
embedded article in its story, tags and scores it.

A vector is written only if the article's text is the one embedded, and only
while the stored fingerprint is the loaded model's: `feedora reset-embeddings`
may store another one beside a running Feedora. Nothing is embedded while vector
features are paused because the model changed.
"""

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from starlette.datastructures import State

from feedora.core.db import transaction
from feedora.core.jobs import Backoff, Pass
from feedora.core.threads import on_embedding_thread
from feedora.embeddings import download
from feedora.embeddings.download import model_folder
from feedora.embeddings.embedder import Embedder
from feedora.embeddings.model import ModelSpec
from feedora.embeddings.state import (
    Embeddings,
    TextEmbedder,
    current_fingerprint,
    model_spec,
    store_fingerprint,
    stored_fingerprint,
)
from feedora.embeddings.vectors import to_blob
from feedora.items.markdown import plain_text
from feedora.items.storage import decompress
from feedora.ranking.scores import score_items
from feedora.stories.matching import join_story
from feedora.topics.tagging import (
    forget_prototypes_of_another_size,
    forget_prototypes_of_example,
    tag_item,
)

log = logging.getLogger(__name__)

# The job's name, which the extract loop wakes after each pass.
EMBED_JOB = "embed"
# Articles embedded in one pass, about 5 s of the embedding thread on the
# reference hardware; a longer backlog goes on in the next, at once.
PER_PASS = 8
# A failed pass, such as a download, is tried again after 1 minute, then twice
# as long each time, up to 6 hours.
RETRY_AFTER_ERROR = 60.0
MAX_RETRY_AFTER_ERROR = 6 * 60 * 60.0

# The articles to embed: visible, extracted, with their text, without a vector.
# The `embed_queue` table holds them, kept by triggers; this checks one
# article before its vector is written.
_WAITING = (
    "i.hidden_at IS NULL AND i.content_from IS NOT NULL"
    " AND i.text_removed_at IS NULL"
    " AND NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.item_id = i.id)"
)


class EmbedLoop:
    """The pass of the `embed` job, on the app's writer connection, shared
    fetcher and vectors. `load` loads the model from its folder (a stub in
    tests). `on_topics_changed` wakes the retag loop once the model is loaded
    and when a topic's prototype must be computed again, for a new example or an
    archive of another size; `on_scored` wakes the
    auto-summary and topic-suggest loops when a pass leaves nothing to embed
    after articles were scored: the end of a fetch cycle; `on_labels_embedded`
    makes each user due for a retrain at that moment when articles they
    labeled got a vector, as after `feedora reset-embeddings`; `now` is the
    clock."""

    def __init__(
        self,
        state: State,
        load: Callable[[Path, ModelSpec], TextEmbedder] = Embedder.load,
        on_topics_changed: Callable[[], None] = lambda: None,
        on_scored: Callable[[], None] = lambda: None,
        on_labels_embedded: Callable[[int], None] = lambda user_id: None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._state = state
        self._load = load
        self._on_topics_changed = on_topics_changed
        self._on_scored = on_scored
        self._on_labels_embedded = on_labels_embedded
        self._now = now
        # Articles scored since the last time nothing was left to embed.
        self._scored = False
        # Users with a signal on an article embedded since then.
        self._labelers: set[int] = set()
        # The fingerprint of the model this loop loaded, None until it has.
        self._fingerprint: str | None = None
        # Whether the built-in files were hashed against their pinned SHA-256.
        self._hashed = False
        # The wait after a failure to get the model or to load it.
        self._model_backoff = Backoff(RETRY_AFTER_ERROR, MAX_RETRY_AFTER_ERROR)
        # Articles the model failed on, left out until Feedora restarts.
        self._failed: set[int] = set()

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    @property
    def _embeddings(self) -> Embeddings:
        return self._state.embeddings

    async def run_pass(self) -> Pass:
        # Paused at startup: a built-in model is checked for damaged files
        # once before it counts as another model.
        unchecked = (
            self._state.config.embedding_model is None
            and self._fingerprint is None
            and not self._hashed
        )
        if self._embeddings.paused and not unchecked:
            return Pass()
        self._embeddings.vectors.drop_deleted(self._db)
        rows = self._db.execute(
            "SELECT i.id, i.title,"
            " (SELECT content_md_z FROM item_texts WHERE item_id = i.id),"
            " i.text_hash FROM embed_queue q JOIN items i ON i.id = q.item_id"
            " WHERE q.item_id NOT IN (SELECT value FROM json_each(?))"
            " ORDER BY q.first_seen_at DESC, q.item_id DESC LIMIT ?",
            (json.dumps(sorted(self._failed)), PER_PASS + 1),
        ).fetchall()
        # Search, topics and their preview need the model once vectors exist,
        # even with nothing to embed; a new install gets it with its first
        # article.
        needed = bool(rows) or len(self._embeddings.vectors) > 0
        if needed and self._fingerprint is None:
            wait = self._model_backoff.left((), self._now())
            if wait is not None:
                # New articles woke it sooner than the job's own wait.
                return Pass(backlog=self._backlog(), next_check=wait, ran=False)
            try:
                started = await self._start()
            except Exception:
                self._model_backoff.failed((), self._now())
                raise
            self._model_backoff.clear()
            if not started:
                return Pass()
        if not rows:
            return self._cycle_ended()
        embedder = self._embeddings.embedder
        assert embedder is not None
        batch = rows[:PER_PASS]
        inputs = [
            (title, plain_text(decompress(text_z)) if text_z else None)
            for _, title, text_z, _ in batch
        ]
        try:
            embedded = await on_embedding_thread(embedder.embed_batch, inputs)
        except Exception:
            # One article the model fails on must not hold back the others.
            batch, embedded = await self._one_by_one(batch, inputs)
        self._scored |= self._write(batch, embedded)
        if len(rows) <= PER_PASS:
            return self._cycle_ended()
        return Pass(backlog=self._backlog(), next_check=0)

    def _backlog(self) -> int:
        [backlog] = self._db.execute(
            "SELECT count(*) FROM embed_queue"
            " WHERE item_id NOT IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(self._failed)),),
        ).fetchone()
        return backlog

    def _cycle_ended(self) -> Pass:
        """Nothing left to embed: the articles scored since are announced."""
        if self._scored:
            self._scored = False
            with transaction(self._db):
                resized = forget_prototypes_of_another_size(
                    self._db, len(self._embeddings.vectors)
                )
            if resized:
                self._on_topics_changed()
            self._on_scored()
        # Their training set changed; at the end, not during a rebuild.
        for user_id in sorted(self._labelers):
            self._on_labels_embedded(user_id)
        self._labelers.clear()
        return Pass()

    async def _start(self) -> bool:
        """Gets the model, checks its fingerprint and loads it; False when
        vector features are paused. Raises when the download fails."""
        config = self._state.config
        folder = await model_folder(config, self._state.fetcher)
        current = await on_embedding_thread(current_fingerprint, config)
        if current is None:
            raise RuntimeError(f"No model in {folder}")
        if config.embedding_model is None and stored_fingerprint(self._db) not in (
            None,
            current,
        ):
            # A built-in file damaged on disk with its size kept differs too:
            # downloaded again, rather than called another model.
            damaged = await on_embedding_thread(download.unpinned, folder)
            if damaged:
                log.warning(
                    "Embedding model file damaged: downloading it again",
                    extra={"fields": {"files": [file.name for file in damaged]}},
                )
                for file in damaged:
                    (folder / file.name).unlink(missing_ok=True)
                folder = await model_folder(config, self._state.fetcher)
                current = await on_embedding_thread(current_fingerprint, config)
                if current is None:
                    raise RuntimeError(f"No model in {folder}")
            # Not before: a failed download is tried again at the next pass.
            self._hashed = True
        self._embeddings.check(self._db, current)
        if self._embeddings.paused:
            return False
        try:
            self._embeddings.embedder = await on_embedding_thread(
                self._load, folder, model_spec(config)
            )
        except Exception:
            if config.embedding_model is None:
                # Whole once, damaged since: downloaded again at the next try.
                for file in download.FILES:
                    (folder / file.name).unlink(missing_ok=True)
            raise
        self._fingerprint = self._embeddings.fingerprint = current
        # Topics saved before the model was there get their prototype.
        self._on_topics_changed()
        log.info("Embedding model loaded", extra={"fields": {"folder": folder}})
        return True

    async def _one_by_one(
        self, batch: list[tuple], inputs: list[tuple[str, str | None]]
    ) -> tuple[list[tuple], np.ndarray]:
        """The batch embedded one article at a time, without those that fail."""
        embedder = self._embeddings.embedder
        assert embedder is not None
        kept, vectors = [], []
        for row, article in zip(batch, inputs, strict=True):
            try:
                [vector] = await on_embedding_thread(embedder.embed_batch, [article])
            except Exception as error:
                self._failed.add(row[0])
                log.error(
                    "Article not embedded",
                    exc_info=error,
                    extra={"fields": {"item": row[0]}},
                )
                continue
            kept.append(row)
            vectors.append(vector)
        return kept, np.array(vectors, dtype=np.float32)

    def _write(self, batch: list[tuple], embedded: np.ndarray) -> bool:
        """Stores the vectors of the articles whose text is still the one
        embedded, adds them to the matrix, puts each article in its story, tags
        and scores it, in one transaction: a vector is never stored without its
        match, its topics and its scores. Vectors added to the matrix by a
        transaction that rolls back are removed from it at once."""
        vectors = self._embeddings.vectors
        examples = False
        embedded_ids = []
        try:
            with transaction(self._db):
                stored = stored_fingerprint(self._db)
                if stored is None:
                    # Reset Feedora emptied the database: a first use again.
                    store_fingerprint(self._db, self._fingerprint)
                elif stored != self._fingerprint:
                    # `feedora reset-embeddings` ran for another model: its
                    # vectors come after a restart.
                    self._embeddings.paused = True
                    log.warning(
                        "Embedding fingerprint changed while running: restart Feedora"
                    )
                    return False
                for (item_id, _, _, text_hash), vector in zip(
                    batch, embedded, strict=True
                ):
                    cursor = self._db.execute(
                        "INSERT INTO embeddings (item_id, vec)"
                        " SELECT id, ? FROM items i WHERE id = ? AND text_hash IS ?"
                        f" AND {_WAITING}",
                        (to_blob(vector), item_id, text_hash),
                    )
                    if cursor.rowcount:
                        vectors.add(item_id, vector)
                        embedded_ids.append(item_id)
                        # In order, so an article can join the story of one
                        # embedded before it in the same batch.
                        join_story(self._db, vectors, item_id)
                        tag_item(self._db, vectors, item_id)
                        examples |= forget_prototypes_of_example(self._db, item_id)
                score_items(self._db, vectors, embedded_ids)
                labelers = self._db.execute(
                    "SELECT DISTINCT user_id FROM item_state"
                    " WHERE item_id IN (SELECT value FROM json_each(?))"
                    " AND (feedback IS NOT NULL OR ai_action_at IS NOT NULL"
                    " OR read_seconds > 0)",
                    (json.dumps(embedded_ids),),
                ).fetchall()
        except BaseException:
            for item_id in embedded_ids:
                vectors.remove(item_id)
            raise
        self._labelers.update(user_id for [user_id] in labelers)
        if examples:
            self._on_topics_changed()
        return bool(embedded_ids)
