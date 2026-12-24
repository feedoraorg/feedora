"""The vectors in memory and the model fingerprint, checked at startup.

`embedding_fingerprint` is the SHA-256 of what makes an article's vector: the
model's files, weights in separate files included, and the parameters that change
a vector. The others, such as the thresholds, can change with a restart. It is
stored on first use. Vectors made by one model mean nothing to
another, so when the fingerprint differs from the stored one while vectors
exist, vector features pause: a WARNING is logged, the System page shows a
notice, and `feedora reset-embeddings` starts the vectors over.
"""

import hashlib
import json
import logging
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Protocol

import numpy as np

from feedora.core.config import Config
from feedora.core.db import DatabaseError, open_existing, transaction
from feedora.embeddings import download
from feedora.embeddings.model import (
    MODEL_TOML,
    ModelSpec,
    default_spec,
    read_spec,
)
from feedora.embeddings.vectors import Vectors

log = logging.getLogger(__name__)

FINGERPRINT_KEY = "embedding_fingerprint"
# The topic threshold the topics were tagged with.
TOPIC_THRESHOLD_KEY = "topic_threshold"
# The parameters that change an article's vector.
VECTOR_PARAMETERS = (
    "dimension",
    "output",
    "pooling",
    "normalize",
    "max_tokens",
    "chunk_tokens",
    "article_prefix",
)


def model_spec(config: Config) -> ModelSpec:
    if config.embedding_model is None:
        return default_spec()
    return read_spec(config.embedding_model / MODEL_TOML)


def fingerprint(hashes: dict[str, str], spec: ModelSpec) -> str:
    """Of the SHA-256 of each of the model's files, by name, and of its
    parameters."""
    parameters = {key: getattr(spec, key) for key in VECTOR_PARAMETERS}
    made_of = json.dumps([sorted(hashes.items()), parameters])
    return hashlib.sha256(made_of.encode()).hexdigest()


def _hashes(files: dict[str, Path]) -> dict[str, str]:
    found = {}
    for name, path in files.items():
        with path.open("rb") as f:
            found[name] = hashlib.file_digest(f, "sha256").hexdigest()
    return found


def _folder_files(folder: Path) -> dict[str, Path]:
    """The files of a model set in FEEDORA_EMBEDDING_MODEL: all but its
    parameters and hidden ones, since the model's file names those that hold
    its weights."""
    found = {}
    for path in folder.rglob("*"):
        name = path.relative_to(folder)
        hidden = any(part.startswith(".") for part in name.parts)
        if path.is_file() and not hidden and name != Path(MODEL_TOML):
            found[name.as_posix()] = path
    return found


def current_fingerprint(config: Config) -> str | None:
    """The fingerprint of the model in use, None while the built-in one isn't
    downloaded."""
    if config.embedding_model is not None:
        files = _folder_files(config.embedding_model)
        return fingerprint(_hashes(files), model_spec(config))
    folder = config.data_dir / "models" / download.FOLDER
    files = {file.name: folder / file.name for file in download.FILES}
    if not all(path.is_file() for path in files.values()):
        return None
    return fingerprint(_hashes(files), model_spec(config))


def _stored(db: sqlite3.Connection, key: str) -> tuple[object] | None:
    """The instance's value under `key`, None for one that isn't JSON; no tuple
    without a row."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?", (key,)
    ).fetchone()
    if row is None:
        return None
    try:
        return (json.loads(row[0]),)
    except ValueError:
        return (None,)


def _store(db: sqlite3.Connection, key: str, value: object) -> None:
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)"
        " ON CONFLICT (ifnull(user_id, 0), key)"
        " DO UPDATE SET value_json = excluded.value_json",
        (key, json.dumps(value)),
    )


def stored_fingerprint(db: sqlite3.Connection) -> str | None:
    row = _stored(db, FINGERPRINT_KEY)
    if row is None:
        return None
    [value] = row
    # Not a string, which only a hand edit can store: a fingerprint of no model.
    return value if isinstance(value, str) else ""


def store_fingerprint(db: sqlite3.Connection, value: str | None) -> None:
    """Stores the fingerprint, or forgets it for None, in the caller's
    transaction."""
    if value is None:
        db.execute(
            "DELETE FROM settings WHERE user_id IS NULL AND key = ?",
            (FINGERPRINT_KEY,),
        )
        return
    _store(db, FINGERPRINT_KEY, value)


class TextEmbedder(Protocol):
    """What the app uses of the embedder: (title, text) pairs to vectors, and
    a search query to its own."""

    def embed_batch(self, articles: list[tuple[str, str | None]]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class Embeddings:
    """The app's vectors, the embedder once the embed loop has loaded it, and
    whether vector features are paused because the model changed.

    The embed loop checks the fingerprint once it has the model (hashing it off
    the event loop), and writes a vector only while the stored fingerprint is
    its model's: `feedora reset-embeddings` may store another one beside a
    running Feedora."""

    def __init__(self, vectors: Vectors) -> None:
        self.vectors = vectors
        self.embedder: TextEmbedder | None = None
        # The loaded embedder's model fingerprint.
        self.fingerprint: str | None = None
        self.paused = False

    def check(self, db: sqlite3.Connection, current: str) -> None:
        """Compares the model's fingerprint with the stored one, on the writer
        connection: stored on first use, or while no vector exists; else a
        difference pauses vector features until `feedora reset-embeddings`."""
        stored = stored_fingerprint(db)
        if stored == current:
            self.paused = False
            self._check_topic_threshold(db)
            return
        has_vectors = db.execute("SELECT 1 FROM embeddings LIMIT 1").fetchone()
        if stored is not None and has_vectors:
            if not self.paused:
                log.warning(
                    "Embedding model changed: vector features are paused until"
                    " `feedora reset-embeddings` is run and Feedora restarted"
                )
            self.paused = True
            return
        with transaction(db):
            store_fingerprint(db, current)
        self.paused = False
        self._check_topic_threshold(db)

    def _check_topic_threshold(self, db: sqlite3.Connection) -> None:
        """When the parameters' topic threshold changed, every topic waits for
        the retag loop, which starts it from the new one."""
        threshold = self.vectors.thresholds.topic
        stored = _stored(db, TOPIC_THRESHOLD_KEY)
        if stored == (threshold,):
            return
        with transaction(db):
            if stored is not None:
                db.execute("UPDATE topics SET prototype = NULL")
            _store(db, TOPIC_THRESHOLD_KEY, threshold)

    def forget(self) -> None:
        """After Reset Feedora: no vector is left, and the next check stores
        the fingerprint again."""
        self.vectors.clear()
        self.paused = False


def start_embeddings(db: sqlite3.Connection, config: Config) -> Embeddings:
    """Startup: every vector into memory, then the fingerprint check when the
    model is there. The built-in model's is checked once it is downloaded."""
    # Before loading: what is deleted from here on is logged for the matrix.
    db.execute("DELETE FROM dropped_vectors")
    spec = model_spec(config)
    embeddings = Embeddings(Vectors.load(db, spec.dimension, spec.thresholds))
    try:
        current = current_fingerprint(config)
    except OSError as e:
        # Checked again once the embed loop has the model.
        log.warning("Embedding model not readable", extra={"fields": {"error": e}})
        return embeddings
    if current is not None:
        embeddings.check(db, current)
    return embeddings


def reset_embeddings(config: Config) -> int:
    """`feedora reset-embeddings`: deletes every vector, topic prototype,
    model topic tag, score and ranking model, and stores the current model's
    fingerprint (or forgets the stored one while the built-in model isn't
    downloaded: the first use stores it). Feedora uses them after a restart.
    The exit status: 0 once done, else 1 with nothing changed."""
    try:
        db = open_existing(config.data_dir)
    except DatabaseError as e:
        return _fail(str(e))
    with closing(db):
        try:
            current = current_fingerprint(config)
            with transaction(db):
                count = db.execute("DELETE FROM embeddings").rowcount
                # Derived from the vectors: computed again by the retag loop.
                # The user's tags and examples stay.
                db.execute("DELETE FROM item_topics WHERE source = 'model'")
                db.execute("UPDATE topics SET prototype = NULL")
                # Scores and models are made of vectors too: cold start again.
                db.execute("DELETE FROM item_scores")
                db.execute("DELETE FROM ranking_models")
                store_fingerprint(db, current)
        except OSError as e:
            return _fail(f"The model can't be read ({e}). Nothing changed.")
        except sqlite3.Error as e:
            return _fail(f"The database refused the change ({e}). Nothing changed.")
    print(
        f"{count} article vectors deleted. Restart Feedora: it embeds every"
        " article again, newest first."
    )
    return 0


def _fail(message: str) -> int:
    print(f"feedora: {message}", file=sys.stderr)
    return 1
