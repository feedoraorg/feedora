"""Article scores (architecture §10.4), per user, for every article with a
vector, and the relevance floor computed from them.

Until a model is trained, an article's cold-start score is its best cosine to
the user's topic prototypes, plus BONUS times its cosine to the nearest 👍 article,
minus PENALTY times its cosine to the nearest 👎 article, the article itself left
out. A user with neither a topic prototype nor a 👍/👎 has no scores, so Top
equals Latest.

Once a model is trained (`ranking/model.py`), the score is its predicted
probability, with the model's version.

The embed loop scores each newly embedded article (`score_items`); the retrain
loop rescores the archive after each retrain, which a topic's new prototype also
brings, in cold start too (`rescore_in_steps`: the scores are computed on the
embedding thread and written STEP articles at a time, so the event loop is never
held for long). `first_score` is written once; a rescore changes only `score`.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from feedora.core.db import db_time, transaction
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, centered_cosines
from feedora.ranking.model import load_model, model_prototypes, row_facts
from feedora.topics.tagging import from_blob

BONUS = 0.1
PENALTY = 0.1
# The `model_version` of cold-start scores.
COLD_START = 0
# The relevance floor's percentile, over the articles of the last 30 days.
FLOOR_PERCENTILE = 75
FLOOR_DAYS = 30
FLOOR_KEY = "relevance_floor"
# Articles scored per matrix product, to bound memory with many 👍/👎.
_CHUNK = 4096

# A story scores as its best visible member; an article not in a story, as
# itself. `{item}` is the alias of the article's row in `items`.
STORY_SCORE = (
    "(SELECT max(m.score) FROM item_scores m JOIN items o ON o.id = m.item_id"
    " WHERE m.user_id = :user AND o.hidden_at IS NULL AND (o.id = {item}.id"
    " OR o.cluster_id = {item}.cluster_id))"
)

# Articles rescored per step of `rescore_in_steps`: a write of about 10 ms
# on the reference hardware.
STEP = 2048

_UPSERT = (
    "INSERT INTO item_scores (user_id, item_id, score, first_score, model_version)"
    " VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, item_id) DO UPDATE"
    " SET score = excluded.score, model_version = excluded.model_version"
)


# The same, skipping an article whose vector was deleted meanwhile, with it or
# with its text.
_UPSERT_EMBEDDED = (
    "INSERT INTO item_scores (user_id, item_id, score, first_score, model_version)"
    " SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM embeddings WHERE item_id = ?)"
    " ON CONFLICT (user_id, item_id) DO UPDATE"
    " SET score = excluded.score, model_version = excluded.model_version"
)


@dataclass(frozen=True)
class _Feedback:
    ids: np.ndarray
    matrix: np.ndarray


@dataclass(frozen=True)
class Profile:
    """What a user's cold-start scores come from."""

    prototypes: np.ndarray
    liked: _Feedback
    disliked: _Feedback
    # The archive's center, for the topic cosines.
    center: np.ndarray

    def scores(self, ids: np.ndarray, matrix: np.ndarray) -> np.ndarray:
        """The cold-start scores of the articles `ids`, whose vectors are the
        rows of `matrix`; 0 for a vector that isn't finite."""
        scores = np.zeros(len(ids), dtype=np.float32)
        for start in range(0, len(ids), _CHUNK):
            part, rows = ids[start : start + _CHUNK], matrix[start : start + _CHUNK]
            chunk = scores[start : start + _CHUNK]
            if len(self.prototypes):
                chunk += centered_cosines(rows, self.center, self.prototypes).max(
                    axis=1
                )
            chunk += BONUS * _nearest(part, rows, self.liked)
            chunk -= PENALTY * _nearest(part, rows, self.disliked)
        return np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)


def _nearest(ids: np.ndarray, matrix: np.ndarray, feedback: _Feedback) -> np.ndarray:
    """Each article's cosine to its nearest feedback article but itself, 0
    without one."""
    if not len(feedback.ids):
        return np.zeros(len(ids), dtype=np.float32)
    cosines = matrix @ feedback.matrix.T
    # `feedback.ids` is sorted: the column of each article that is rated.
    columns = np.searchsorted(feedback.ids, ids).clip(max=len(feedback.ids) - 1)
    rated = feedback.ids[columns] == ids
    cosines[np.flatnonzero(rated), columns[rated]] = -np.inf
    nearest = cosines.max(axis=1)
    return np.where(np.isfinite(nearest), nearest, 0).astype(np.float32)


def profile(db: sqlite3.Connection, vectors: Vectors, user_id: int) -> Profile | None:
    """The user's topic prototypes and 👍/👎 articles with a vector; None
    without any."""
    found = (
        from_blob(blob, vectors.dimension)
        for [blob] in db.execute(
            "SELECT prototype FROM topics WHERE user_id = ? AND prototype IS NOT NULL"
            " ORDER BY id",
            (user_id,),
        )
    )
    prototypes = [proto for proto in found if proto is not None]
    liked, disliked = (_feedback(db, vectors, user_id, sign) for sign in (1, -1))
    if not prototypes and not len(liked.ids) and not len(disliked.ids):
        return None
    return Profile(
        np.array(prototypes, dtype=np.float32).reshape(-1, vectors.dimension),
        liked,
        disliked,
        vectors.center,
    )


def _feedback(
    db: sqlite3.Connection, vectors: Vectors, user_id: int, feedback: int
) -> _Feedback:
    rated = [
        item_id
        for [item_id] in db.execute(
            "SELECT item_id FROM item_state WHERE user_id = ? AND feedback = ?"
            " ORDER BY item_id",
            (user_id, feedback),
        )
        if item_id in vectors
    ]
    matrix = np.array([vectors.get(i) for i in rated], dtype=np.float32)
    return _Feedback(
        np.array(rated, dtype=np.int64), matrix.reshape(-1, vectors.dimension)
    )


def score_items(db: sqlite3.Connection, vectors: Vectors, item_ids: list[int]) -> None:
    """Scores newly embedded articles for every user, in the caller's
    transaction."""
    ids = np.array([i for i in item_ids if i in vectors], dtype=np.int64)
    if not len(ids):
        return
    matrix = np.array([vectors.get(int(i)) for i in ids], dtype=np.float32)
    for [user_id] in db.execute("SELECT id FROM users ORDER BY id").fetchall():
        _score(db, vectors, user_id, ids, matrix)


async def rescore_in_steps(
    db: sqlite3.Connection, embeddings: Embeddings, user_id: int, now: datetime
) -> None:
    """Scores every article with a vector for the user, with their model or
    in cold start, then recomputes the relevance floor; in cold start without
    topics or 👍/👎 the user's scores go. The event loop is held only
    briefly: STEP articles at a time, their scores computed on the embedding
    thread, then written in a transaction of their own. Meanwhile Top mixes
    old and new scores. It stops when vector features pause, the user goes or
    their model changes: what changed brings its own rescore."""
    vectors = embeddings.vectors
    stored = _version(db, user_id)
    model = load_model(db, user_id, vectors.dimension)
    cold = None if model is not None else profile(db, vectors, user_id)
    if model is None and cold is None:
        with transaction(db):
            db.execute("DELETE FROM item_scores WHERE user_id = ?", (user_id,))
            store_floor(db, user_id, now)
        return
    version = COLD_START if model is None else model.version
    center = vectors.center
    prototypes = (
        None
        if model is None
        else model_prototypes(db, model.columns, vectors.dimension)
    )
    # The articles with a vector now: those embedded meanwhile are scored by
    # the embed loop, those deleted meanwhile are left out.
    ids = vectors.ids.copy()
    for start in range(0, len(ids), STEP):
        part, matrix = vectors.rows(ids[start : start + STEP])
        if model is not None and prototypes is not None:
            facts = row_facts(db, model.columns, part)
            values = await on_embedding_thread(
                model.predict, matrix, center, prototypes, facts
            )
        else:
            assert cold is not None
            values = await on_embedding_thread(cold.scores, part, matrix)
        if embeddings.paused or _version(db, user_id) != stored:
            return
        # A vector replaced meanwhile was scored by the embed loop.
        same = _unchanged(vectors, part, matrix)
        part, values = part[same], values[same]
        with transaction(db):
            db.executemany(
                _UPSERT_EMBEDDED,
                (
                    (user_id, item_id, score, score, version, item_id)
                    for item_id, score in zip(
                        part.tolist(), values.tolist(), strict=True
                    )
                ),
            )
    with transaction(db):
        store_floor(db, user_id, now)


def _unchanged(vectors: Vectors, ids: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Which of `ids` still have the vectors of `matrix`, by row."""
    current, now = vectors.rows(ids)
    present = np.isin(ids, current)
    then = matrix[present]
    equal = ((now == then) | (np.isnan(now) & np.isnan(then))).all(axis=1)
    same = np.zeros(len(ids), dtype=bool)
    same[np.flatnonzero(present)] = equal
    return same


def _version(db: sqlite3.Connection, user_id: int) -> int | None:
    """The version of the user's stored model, COLD_START without one, None
    for a user deleted."""
    row = db.execute(
        "SELECT (SELECT version FROM ranking_models WHERE user_id = u.id)"
        " FROM users u WHERE u.id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    return COLD_START if row[0] is None else row[0]


def _score(
    db: sqlite3.Connection,
    vectors: Vectors,
    user_id: int,
    ids: np.ndarray,
    matrix: np.ndarray,
) -> bool:
    """Stores the user's scores of these articles; False when they have none."""
    model = load_model(db, user_id, vectors.dimension)
    if model is not None:
        _store(
            db,
            user_id,
            ids,
            model.scores(db, ids, matrix, vectors.center),
            model.version,
        )
        return True
    cold = profile(db, vectors, user_id)
    if cold is None:
        return False
    _store(db, user_id, ids, cold.scores(ids, matrix), COLD_START)
    return True


def trained(db: sqlite3.Connection, user_id: int) -> bool:
    """Whether the user's scores come from a trained model."""
    return bool(
        db.execute(
            "SELECT 1 FROM ranking_models WHERE user_id = ?", (user_id,)
        ).fetchone()
    )


def _store(
    db: sqlite3.Connection,
    user_id: int,
    ids: np.ndarray,
    scores: np.ndarray,
    version: int,
) -> None:
    db.executemany(
        _UPSERT,
        (
            (user_id, int(item_id), float(score), float(score), version)
            for item_id, score in zip(ids, scores, strict=True)
        ),
    )


def store_floor(db: sqlite3.Connection, user_id: int, now: datetime) -> None:
    """Stores the user's relevance floor, the FLOOR_PERCENTILE of the scores of
    the articles first seen in the last FLOOR_DAYS, in the caller's
    transaction; none without such scores."""
    scores = [
        score
        for [score] in db.execute(
            "SELECT s.score FROM item_scores s JOIN items i ON i.id = s.item_id"
            " WHERE s.user_id = ? AND i.first_seen_at >= ?",
            (user_id, db_time(now - timedelta(days=FLOOR_DAYS))),
        )
    ]
    if not scores:
        db.execute(
            "DELETE FROM settings WHERE user_id = ? AND key = ?", (user_id, FLOOR_KEY)
        )
        return
    floor = float(np.percentile(scores, FLOOR_PERCENTILE))
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)"
        " ON CONFLICT (ifnull(user_id, 0), key)"
        " DO UPDATE SET value_json = excluded.value_json",
        (user_id, FLOOR_KEY, json.dumps(floor)),
    )


def relevance_floor(db: sqlite3.Connection, user_id: int) -> float | None:
    """The user's relevance floor, None without scores."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id = ? AND key = ?",
        (user_id, FLOOR_KEY),
    ).fetchone()
    return json.loads(row[0]) if row else None


def story_score(db: sqlite3.Connection, user_id: int, item_id: int) -> float | None:
    """The score of the article's story for the user: its best visible
    member's."""
    row = db.execute(
        f"SELECT {STORY_SCORE.format(item='i')} FROM items i WHERE i.id = :id",
        {"user": user_id, "id": item_id},
    ).fetchone()
    return row[0] if row else None
