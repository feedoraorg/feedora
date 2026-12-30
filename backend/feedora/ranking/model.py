# SPDX-License-Identifier: AGPL-3.0-only

"""The ranking model (architecture §10.4): a weighted logistic regression over
an article's features, trained per user from their labels.

The features are the vector, one topic cosine (centered) per prototype, one
column per source the article appeared in (those seen in training), a
title-only flag and an intercept. The fit is L2-regularized Newton/IRLS in
numpy, with a lighter penalty on the vector and topic columns than on the
others (`penalties`), on the embedding thread; reading the labels and features
and storing the weights happen on the event loop. A model is trained only with
MIN_LABELS labels on articles with a finite vector, MIN_NEGATIVES of them
negative and MIN_POSITIVES positive; unrated articles join its training set
as weak negatives (`background`).
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from feedora.core.db import db_time
from feedora.embeddings.vectors import Vectors, centered_cosines
from feedora.ranking.labels import ranking_labels
from feedora.topics.tagging import from_blob

MIN_LABELS = 20
MIN_NEGATIVES = 5
MIN_POSITIVES = 5
# Unrated articles added to the training set as weak negatives, per label, and
# their weight. Labels made on Top alone are all on-topic, and without them the
# model never sees the rest of the archive: what it learned between liked and
# disliked on-topic articles then lifted sport and press releases.
BACKGROUND_PER_LABEL = 3
BACKGROUND_WEIGHT = 0.1
_GOLDEN = 0x9E3779B97F4A7C15
# The L2 penalty on the source and title-only weights.
LAMBDA = 1.0
# The L2 penalty on the vector and topic-cosine weights. A source column is 0
# or 1, while a vector value is about 0.05 and a topic cosine spans about 0.5,
# so under one penalty a rated source outweighed what articles are about. A
# sixteenth is the same fit as those columns multiplied by 4.
CONTENT_LAMBDA = LAMBDA / 16
MAX_STEPS = 50
TOLERANCE = 1e-6
# Articles whose features are built at once, to bound memory.
_CHUNK = 4096


@dataclass(frozen=True)
class Columns:
    """What the columns after the vector stand for: the topics, then the
    sources, by id."""

    topics: list[int]
    sources: list[int]


@dataclass(frozen=True)
class Model:
    version: int
    columns: Columns
    weights: np.ndarray
    # The archive's mean feature row when trained (`baseline`), which Why
    # this article? measures against; None for a model stored without one.
    baseline: np.ndarray | None = None

    def matches(self, dimension: int) -> bool:
        """Whether the weights fit vectors of this dimension."""
        columns = dimension + len(self.columns.topics) + len(self.columns.sources)
        return len(self.weights) == columns + 2

    def scores(
        self,
        db: sqlite3.Connection,
        ids: np.ndarray,
        matrix: np.ndarray,
        center: np.ndarray,
    ) -> np.ndarray:
        """The predicted probabilities of the articles `ids`, whose vectors
        are the rows of `matrix`; 0 for a vector that isn't finite."""
        scores = np.zeros(len(ids), dtype=np.float32)
        prototypes = model_prototypes(db, self.columns, matrix.shape[1])
        for start in range(0, len(ids), _CHUNK):
            part = slice(start, start + _CHUNK)
            facts = row_facts(db, self.columns, ids[part])
            scores[part] = self.predict(matrix[part], center, prototypes, facts)
        return scores

    def predict(
        self,
        matrix: np.ndarray,
        center: np.ndarray,
        prototypes: np.ndarray,
        facts: "RowFacts",
    ) -> np.ndarray:
        """The predicted probabilities of articles from their vectors and
        `row_facts`, without the database: for the embedding thread. 0 for a
        vector that isn't finite."""
        x = features(matrix, center, prototypes, facts)
        scores = _sigmoid(x @ self.weights.astype(np.float64)).astype(np.float32)
        return np.nan_to_num(scores, nan=0.0)


@dataclass(frozen=True)
class TrainingSet:
    columns: Columns
    x: np.ndarray
    y: np.ndarray
    weights: np.ndarray
    # The rows after the labels: unrated articles as weak negatives.
    background: int = 0

    @property
    def labels(self) -> int:
        return len(self.y) - self.background

    @property
    def negatives(self) -> int:
        return int((self.y[: self.labels] == 0).sum())

    @property
    def penalty(self) -> np.ndarray:
        """The penalty of each column (`penalties`)."""
        columns = self.columns
        dimension = self.x.shape[1] - len(columns.topics) - len(columns.sources) - 2
        return penalties(dimension, columns)


def penalties(dimension: int, columns: Columns) -> np.ndarray:
    """The L2 penalty of each feature column: CONTENT_LAMBDA for the vector
    and the topic cosines, LAMBDA for the sources and title-only, none for the
    intercept."""
    return np.concatenate(
        [
            np.full(dimension + len(columns.topics), CONTENT_LAMBDA),
            np.full(len(columns.sources) + 1, LAMBDA),
            [0.0],
        ]
    )


def training_set(
    db: sqlite3.Connection, vectors: Vectors, user_id: int, now: datetime
) -> TrainingSet | None:
    """The user's labels with their features; None below the thresholds."""
    labels = [
        label
        for label in ranking_labels(db, user_id, now)
        if _finite(vectors.get(label.item_id))
    ]
    negatives = sum(not label.liked for label in labels)
    if (
        len(labels) < MIN_LABELS
        or negatives < MIN_NEGATIVES
        or len(labels) - negatives < MIN_POSITIVES
    ):
        return None
    ids = np.array([label.item_id for label in labels], dtype=np.int64)
    topics = [
        topic_id
        for [topic_id] in db.execute(
            "SELECT id FROM topics WHERE user_id = ? AND prototype IS NOT NULL"
            " ORDER BY id",
            (user_id,),
        )
    ]
    sources = [
        source_id
        for [source_id] in db.execute(
            "SELECT DISTINCT source_id FROM item_sources"
            " WHERE item_id IN (SELECT value FROM json_each(?)) ORDER BY 1",
            (json.dumps(ids.tolist()),),
        )
    ]
    columns = Columns(topics, sources)
    unrated = background(vectors, ids, BACKGROUND_PER_LABEL * len(ids), user_id)
    ids = np.concatenate([ids, unrated])
    matrix = np.array([vectors.get(int(i)) for i in ids], dtype=np.float32)
    return TrainingSet(
        columns,
        design(db, columns, ids, matrix, vectors.center),
        np.array([float(label.liked) for label in labels] + [0.0] * len(unrated)),
        np.array(
            [label.weight for label in labels] + [BACKGROUND_WEIGHT] * len(unrated)
        ),
        len(unrated),
    )


def background(
    vectors: Vectors, labeled: np.ndarray, count: int, seed: int
) -> np.ndarray:
    """Up to `count` articles with a finite vector and no label, in a fixed
    pseudo-random order of their ids for the seed: the draw doesn't depend on
    the order of the vectors in memory, and a new label or article changes it
    by about one article, so a retrain doesn't redraw it all."""
    ids = vectors.ids
    # A multiplicative hash of id and seed (Knuth's golden-ratio constant).
    mixed = (ids.astype(np.uint64) + np.uint64(seed)) * np.uint64(_GOLDEN)
    order = ids[np.argsort(mixed ^ (mixed >> np.uint64(29)), kind="stable")]
    skip = set(labeled.tolist())
    drawn = []
    for item_id in order.tolist():
        if len(drawn) == count:
            break
        if item_id not in skip and _finite(vectors.get(item_id)):
            drawn.append(item_id)
    return np.array(drawn, dtype=np.int64)


def _finite(vector: np.ndarray | None) -> bool:
    return vector is not None and bool(np.isfinite(vector).all())


@dataclass(frozen=True)
class RowFacts:
    """What an article's features take from the database: a 1 per source
    column it appeared in, and its title-only flag."""

    sources: np.ndarray
    title_only: np.ndarray


def row_facts(db: sqlite3.Connection, columns: Columns, ids: np.ndarray) -> RowFacts:
    """The `RowFacts` of the articles `ids`, one row each."""
    # A byte each: there may be thousands of columns.
    sources = np.zeros((len(ids), len(columns.sources)), dtype=np.uint8)
    row = {int(item_id): n for n, item_id in enumerate(ids)}
    column = {source_id: n for n, source_id in enumerate(columns.sources)}
    listed = json.dumps(ids.tolist())
    for item_id, source_id in db.execute(
        "SELECT item_id, source_id FROM item_sources"
        " WHERE item_id IN (SELECT value FROM json_each(?))",
        (listed,),
    ):
        if source_id in column:
            sources[row[item_id], column[source_id]] = 1
    title_only = np.zeros((len(ids), 1))
    # From `items`: `content_len` is NULL exactly when there is no text, and
    # reading `item_texts` would take a page of that table for each article.
    for [item_id] in db.execute(
        "SELECT id FROM items"
        " WHERE id IN (SELECT value FROM json_each(?)) AND content_len IS NULL",
        (listed,),
    ):
        title_only[row[item_id]] = 1
    return RowFacts(sources, title_only)


def features(
    matrix: np.ndarray, center: np.ndarray, prototypes: np.ndarray, facts: RowFacts
) -> np.ndarray:
    """The feature rows: vector, topic cosines (taken from `center`), sources,
    title-only and the intercept's 1. No database: for the embedding thread."""
    return np.hstack(
        [
            matrix,
            _topic_cosines(matrix, center, prototypes),
            facts.sources,
            facts.title_only,
            np.ones((len(matrix), 1)),
        ],
        dtype=np.float64,
    )


def design(
    db: sqlite3.Connection,
    columns: Columns,
    ids: np.ndarray,
    matrix: np.ndarray,
    center: np.ndarray,
) -> np.ndarray:
    """The feature rows of the articles `ids` (`features`)."""
    prototypes = model_prototypes(db, columns, matrix.shape[1])
    return features(matrix, center, prototypes, row_facts(db, columns, ids))


def model_prototypes(
    db: sqlite3.Connection, columns: Columns, dimension: int
) -> np.ndarray:
    """The prototypes of the columns' topics, a row of zeros for a topic gone
    or waiting for its prototype."""
    prototypes = np.zeros((len(columns.topics), dimension), dtype=np.float32)
    position = {topic_id: n for n, topic_id in enumerate(columns.topics)}
    for topic_id, blob in db.execute(
        "SELECT id, prototype FROM topics WHERE prototype IS NOT NULL"
        " AND id IN (SELECT value FROM json_each(?))",
        (json.dumps(columns.topics),),
    ):
        proto = from_blob(blob, dimension)
        if proto is not None:
            prototypes[position[topic_id]] = proto
    return prototypes


def _topic_cosines(
    matrix: np.ndarray, center: np.ndarray, prototypes: np.ndarray
) -> np.ndarray:
    """One topic cosine per article and prototype; 0 for a missing one."""
    cosines = centered_cosines(matrix, center, prototypes)
    cosines[:, ~prototypes.any(axis=1)] = 0
    return cosines


def fit(
    x: np.ndarray, y: np.ndarray, weights: np.ndarray, penalty: np.ndarray
) -> np.ndarray:
    """The weights minimizing the weighted log loss plus half the sum of each
    squared weight times its column's `penalty`. Pure numpy, for the embedding
    thread."""
    w = np.zeros(x.shape[1])
    for _ in range(MAX_STEPS):
        p = _sigmoid(x @ w)
        gradient = x.T @ (weights * (p - y)) + penalty * w
        hessian = _weighted_square(x, weights * p * (1 - p)) + np.diag(penalty)
        step = np.linalg.solve(hessian, gradient)
        w -= step
        if np.abs(step).max() < TOLERANCE:
            break
    return w


def _weighted_square(x: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """xᵀ·diag(weights)·x, for weights of 0 or more, a part of the rows at a
    time: no second copy of `x`. numpy computes half of a matrix times its own
    transpose and mirrors it."""
    total = np.zeros((x.shape[1], x.shape[1]))
    for start in range(0, len(x), _CHUNK):
        part = slice(start, start + _CHUNK)
        scaled = x[part] * np.sqrt(weights[part])[:, None]
        total += scaled.T @ scaled
    return total


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


@dataclass(frozen=True)
class ArchiveSums:
    """What `baseline` averages, summed over a part of the archive's vectors:
    the topic cosines of the finite ones and how many there are, and the
    articles in each source column and title-only, of how many."""

    topics: np.ndarray
    finite: int
    sources: np.ndarray
    title_only: float
    total: int

    def __add__(self, other: "ArchiveSums") -> "ArchiveSums":
        return ArchiveSums(
            self.topics + other.topics,
            self.finite + other.finite,
            self.sources + other.sources,
            self.title_only + other.title_only,
            self.total + other.total,
        )


def archive_sums(
    matrix: np.ndarray, center: np.ndarray, prototypes: np.ndarray, facts: RowFacts
) -> ArchiveSums:
    """The `ArchiveSums` of these vectors and their `row_facts`. No database:
    for the embedding thread."""
    finite = np.isfinite(matrix).all(axis=1)
    cosines = _topic_cosines(matrix[finite], center, prototypes)
    return ArchiveSums(
        cosines.sum(axis=0, dtype=np.float64),
        int(finite.sum()),
        facts.sources.sum(axis=0),
        float(facts.title_only.sum()),
        len(matrix),
    )


def baseline(
    db: sqlite3.Connection,
    vectors: Vectors,
    columns: Columns,
    sums: ArchiveSums | None = None,
) -> np.ndarray:
    """The mean feature row of the articles with a vector: the mean finite
    vector, the mean of each topic cosine over the finite ones, and the shares
    of articles with each source and title-only. From `sums` when given (summed
    a part at a time), else from every vector at once."""
    center = vectors.center
    prototypes = model_prototypes(db, columns, vectors.dimension)
    if sums is None:
        sums = archive_sums(
            vectors.matrix, center, prototypes, row_facts(db, columns, vectors.ids)
        )
    nothing = RowFacts(np.zeros((1, len(columns.sources))), np.zeros((1, 1)))
    row = features(center[None, :], center, prototypes, nothing)[0]
    if sums.finite:
        row[vectors.dimension : vectors.dimension + len(columns.topics)] = (
            sums.topics / sums.finite
        )
    start = vectors.dimension + len(columns.topics)
    row[start : start + len(columns.sources)] = sums.sources / max(sums.total, 1)
    row[-2] = sums.title_only / max(sums.total, 1)
    return row


def store_model(
    db: sqlite3.Connection,
    user_id: int,
    training: TrainingSet,
    weights: np.ndarray,
    now: datetime,
    mean: np.ndarray | None = None,
) -> Model:
    """Stores the user's new model, one version after the last, with the
    archive's mean feature row `mean` (`baseline`), in the caller's
    transaction."""
    meta: dict[str, object] = {
        "topics": training.columns.topics,
        "sources": training.columns.sources,
        "labels": training.labels,
        "background": training.background,
        "negatives": training.negatives,
    }
    if mean is not None:
        meta["baseline"] = [float(value) for value in mean]
    [version] = db.execute(
        "INSERT INTO ranking_models (user_id, version, weights, meta_json, trained_at)"
        " VALUES (?, 1, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE"
        " SET version = version + 1, weights = excluded.weights,"
        " meta_json = excluded.meta_json, trained_at = excluded.trained_at"
        " RETURNING version",
        (
            user_id,
            weights.astype(np.float32).tobytes(),
            json.dumps(meta),
            db_time(now),
        ),
    ).fetchone()
    return Model(version, training.columns, weights.astype(np.float32), mean)


def load_model(db: sqlite3.Connection, user_id: int, dimension: int) -> Model | None:
    """The user's trained model, None in cold start or for vectors of another
    dimension."""
    row = db.execute(
        "SELECT version, weights, meta_json FROM ranking_models WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    version, blob, meta_json = row
    meta = json.loads(meta_json)
    weights = np.frombuffer(blob, dtype=np.float32)
    mean = meta.get("baseline")
    model = Model(
        version,
        Columns(meta["topics"], meta["sources"]),
        weights,
        np.array(mean) if mean and len(mean) == len(weights) else None,
    )
    return model if model.matches(dimension) else None
