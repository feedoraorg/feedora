# SPDX-License-Identifier: AGPL-3.0-only

"""Topic prototypes and tagging (architecture §10.3).

A topic's prototype is the normalized mean of the vector of its definition
("name: description. keywords") and of its positive examples' vectors. An
article gets every topic whose topic cosine (both taken from the archive's
center, `centered_cosines`) reaches the topic's threshold. Tags the user added
(`source = user`) and articles the user removed from a topic (negative
examples) are never touched: the model only writes and deletes its own tags.
"""

import json
import math
import sqlite3
from itertools import pairwise

import numpy as np

from feedora.core.stored import store, stored_json
from feedora.embeddings.vectors import DTYPE, Vectors, centered_cosines, to_blob

# Examples it takes before the threshold is learned from them.
MIN_EXAMPLES = 5

# Every topic is tagged again once the archive is this much larger or smaller.
_GROWTH = 1.25
# The archive's vectors when that was last done, in `settings`.
TAGGED_VECTORS_KEY = "tagged_vectors"

# Cosines are float32: an article right at the threshold reaches it.
ROUNDING = 1e-6


def reaches(cosine: float, threshold: float) -> bool:
    """Whether a topic cosine tags the article: float32, so one right at the
    threshold does."""
    return bool(cosine >= threshold - ROUNDING)


# Model tags never land on an article the user tagged or removed.
_INSERT_TAG = (
    "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
    " SELECT :item, :topic, :confidence, 'model' WHERE NOT EXISTS"
    " (SELECT 1 FROM topic_examples WHERE topic_id = :topic AND item_id = :item"
    " AND positive = 0)"
    " ON CONFLICT (item_id, topic_id) DO NOTHING"
)


def definition(name: str, description: str, keywords: str) -> str:
    """The text embedded for a topic's definition."""
    text = f"{name}: {description}".rstrip(": ")
    if keywords:
        text = f"{text}. {keywords}" if description else f"{text}: {keywords}"
    return text


def prototype(definition_vector: np.ndarray, examples: list[np.ndarray]) -> np.ndarray:
    """The normalized mean of the definition's vector and the positive
    examples' vectors."""
    mean = np.mean([definition_vector, *examples], axis=0, dtype=np.float32)
    norm = np.linalg.norm(mean)
    return mean / norm if norm else mean


def learned_threshold(
    db: sqlite3.Connection, vectors: Vectors, topic_id: int, proto: np.ndarray
) -> float:
    """The starting threshold until the topic has MIN_EXAMPLES examples with a
    vector; then the one that best separates its positive from its negative
    examples (fewest on the wrong side, the closest to the starting one among
    equals)."""
    rows = db.execute(
        "SELECT item_id, positive FROM topic_examples WHERE topic_id = ?",
        (topic_id,),
    ).fetchall()
    found = [(vectors.get(item_id), positive) for item_id, positive in rows]
    kept = [(v, bool(p)) for v, p in found if v is not None]
    cosines = (
        centered_cosines(np.array([v for v, _ in kept]), vectors.center, proto)
        if kept
        else []
    )
    examples = [(float(c), p) for c, (_, p) in zip(cosines, kept, strict=True)]
    if len(examples) < MIN_EXAMPLES:
        return vectors.thresholds.topic
    return best_threshold(
        [c for c, positive in examples if positive],
        [c for c, positive in examples if not positive],
        vectors.thresholds.topic,
    )


def best_threshold(
    positives: list[float], negatives: list[float], start: float
) -> float:
    """The threshold with the fewest positives below it and negatives at or
    above it. Every threshold in a gap between two neighbouring example
    cosines, (a, b], tags the same examples: the gap with the fewest errors
    wins, the widest among equals, and the threshold in it is the one closest
    to `start`. So confirmations alone lower it only as far as a
    positive needs, and removals alone raise it only just past a negative."""
    cosines = sorted(set(positives + negatives))
    gaps = [(-math.inf, cosines[0])]
    gaps += pairwise(cosines)
    gaps.append((cosines[-1], math.inf))

    def errors(gap: tuple[float, float]) -> int:
        # Any threshold in the gap: its top end.
        top = gap[1]
        return sum(c < top for c in positives) + sum(c >= top for c in negatives)

    low, high = min(gaps, key=lambda gap: (errors(gap), -(gap[1] - gap[0])))
    # Above `low`, by a little, and at most `high`.
    above_low = low + min(0.01, (high - low) / 2)
    return min(max(start, above_low), high, 1.0)


def set_example(
    db: sqlite3.Connection, topic_id: int, item_id: int, belongs: bool
) -> None:
    """The user says the article belongs to the topic or not, in the caller's
    transaction: a positive example and a user tag, or a negative example and
    no tag. The topic then waits for its new prototype and threshold."""
    db.execute(
        "INSERT INTO topic_examples (topic_id, item_id, positive) VALUES (?, ?, ?)"
        " ON CONFLICT (topic_id, item_id) DO UPDATE SET positive = excluded.positive",
        (topic_id, item_id, int(belongs)),
    )
    if belongs:
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
            " VALUES (?, ?, NULL, 'user') ON CONFLICT (item_id, topic_id)"
            " DO UPDATE SET confidence = NULL, source = 'user'",
            (item_id, topic_id),
        )
    else:
        db.execute(
            "DELETE FROM item_topics WHERE item_id = ? AND topic_id = ?",
            (item_id, topic_id),
        )
    db.execute("UPDATE topics SET prototype = NULL WHERE id = ?", (topic_id,))


def positive_vectors(
    db: sqlite3.Connection, vectors: Vectors, topic_id: int
) -> list[np.ndarray]:
    """The vectors of the topic's positive examples that have one."""
    found = (
        vectors.get(item_id)
        for [item_id] in db.execute(
            "SELECT item_id FROM topic_examples WHERE topic_id = ? AND positive = 1"
            " ORDER BY item_id",
            (topic_id,),
        )
    )
    return [vector for vector in found if vector is not None]


def from_blob(blob: bytes | None, dimension: int) -> np.ndarray | None:
    """A stored prototype, None when there is none or it has another size."""
    if blob is None or len(blob) != dimension * DTYPE.itemsize:
        return None
    return np.frombuffer(blob, dtype=DTYPE).astype(np.float32)


def tag_item(db: sqlite3.Connection, vectors: Vectors, item_id: int) -> None:
    """Tags a newly embedded article with every topic it matches, in the
    caller's transaction, replacing the model's earlier tags. Topics waiting
    for their prototype are tagged by the retag loop."""
    vector = vectors.get(item_id)
    if vector is None:
        return
    db.execute(
        "DELETE FROM item_topics WHERE item_id = ? AND source = 'model'", (item_id,)
    )
    rows = db.execute(
        "SELECT id, threshold, prototype FROM topics WHERE prototype IS NOT NULL"
    )
    center = vectors.center
    for topic_id, threshold, blob in rows.fetchall():
        proto = from_blob(blob, vectors.dimension)
        if proto is None:
            continue
        cosine = float(centered_cosines(vector[None, :], center, proto)[0])
        if reaches(cosine, threshold):
            db.execute(
                _INSERT_TAG, {"item": item_id, "topic": topic_id, "confidence": cosine}
            )


def forget_prototypes_of_example(db: sqlite3.Connection, item_id: int) -> bool:
    """When the newly embedded article is an example, its topics need their
    prototype and threshold again: True if there are any, for the retag
    loop."""
    return bool(
        db.execute(
            "UPDATE topics SET prototype = NULL WHERE prototype IS NOT NULL AND id IN"
            " (SELECT topic_id FROM topic_examples WHERE item_id = ?)",
            (item_id,),
        ).rowcount
    )


def forget_prototypes_of_another_size(db: sqlite3.Connection, count: int) -> bool:
    """The archive's center moves as it fills, and an article keeps the tags of
    the center it arrived with: once the archive, of `count` vectors, is a
    quarter larger or smaller than the last time, every topic waits for the
    retag loop. True if any does. In the caller's transaction."""
    stored = stored_json(db, TAGGED_VECTORS_KEY)
    last = json.loads(stored) if stored else 0
    if last <= count * _GROWTH and count < last * _GROWTH:
        return False
    store(db, TAGGED_VECTORS_KEY, count)
    return bool(
        db.execute(
            "UPDATE topics SET prototype = NULL WHERE prototype IS NOT NULL"
        ).rowcount
    )


def retag_topic(
    db: sqlite3.Connection,
    vectors: Vectors,
    topic_id: int,
    proto: np.ndarray,
    threshold: float,
) -> None:
    """Stores the topic's prototype and threshold and tags the whole archive
    with them, with
    one matrix product, in the caller's transaction: the model's earlier tags
    of the topic are replaced. The matrix must hold only stored vectors
    (`Vectors.drop_deleted`)."""
    db.execute(
        "UPDATE topics SET prototype = ?, threshold = ? WHERE id = ?",
        (to_blob(proto), threshold, topic_id),
    )
    db.execute(
        "DELETE FROM item_topics WHERE topic_id = ? AND source = 'model'", (topic_id,)
    )
    cosines = centered_cosines(vectors.matrix, vectors.center, proto)
    matched = np.flatnonzero(cosines >= threshold - ROUNDING)
    db.executemany(
        _INSERT_TAG,
        (
            {
                "item": int(vectors.ids[row]),
                "topic": topic_id,
                "confidence": float(cosines[row]),
            }
            for row in matched
        ),
    )
