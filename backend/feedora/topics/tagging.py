"""Topic prototypes and tagging (architecture §10.3).

A topic's prototype is the normalized mean of the vector of its definition
("name: description. keywords") and of its positive examples' vectors. An
article gets every topic whose prototype's cosine to its vector reaches the
topic's threshold. Tags the user added (`source = user`) and articles the user
removed from a topic (negative examples) are never touched: the model only
writes and deletes its own tags.
"""

import sqlite3

import numpy as np

from feedora.embeddings.vectors import DTYPE, Vectors, to_blob

# The best description-only threshold in the Phase 0 labels, on chunked vectors.
DEFAULT_THRESHOLD = 0.77

# Cosines are float32: an article right at the threshold reaches it.
ROUNDING = 1e-6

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
    for topic_id, threshold, blob in rows.fetchall():
        proto = from_blob(blob, vectors.dimension)
        if proto is None:
            continue
        cosine = float(proto @ vector)
        if cosine >= threshold - ROUNDING:
            db.execute(
                _INSERT_TAG, {"item": item_id, "topic": topic_id, "confidence": cosine}
            )


def forget_prototypes_of_example(db: sqlite3.Connection, item_id: int) -> bool:
    """When the newly embedded article is a positive example, its topics need
    their prototype again: True if there are any, for the retag loop."""
    return bool(
        db.execute(
            "UPDATE topics SET prototype = NULL WHERE prototype IS NOT NULL AND id IN"
            " (SELECT topic_id FROM topic_examples WHERE item_id = ? AND positive = 1)",
            (item_id,),
        ).rowcount
    )


def retag_topic(
    db: sqlite3.Connection,
    vectors: Vectors,
    topic_id: int,
    proto: np.ndarray,
    threshold: float,
) -> None:
    """Stores the topic's prototype and tags the whole archive with it, with
    one matrix product, in the caller's transaction: the model's earlier tags
    of the topic are replaced. The matrix must hold only stored vectors
    (`Vectors.drop_deleted`)."""
    db.execute(
        "UPDATE topics SET prototype = ? WHERE id = ?", (to_blob(proto), topic_id)
    )
    db.execute(
        "DELETE FROM item_topics WHERE topic_id = ? AND source = 'model'", (topic_id,)
    )
    cosines = vectors.matrix @ proto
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
