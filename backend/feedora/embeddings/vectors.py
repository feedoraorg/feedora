# SPDX-License-Identifier: AGPL-3.0-only

"""Article vectors: stored as BLOBs in `embeddings`, held in memory as one matrix.

At startup every vector is loaded into one numpy matrix, a row per article, with
an index from item id to row. The embed loop adds rows as it embeds; a vector
deleted from the database (its article deleted, its text changed or removed) is
logged in `dropped_vectors` by a trigger, and `drop_deleted` removes it at the
next pass. The matrix is changed on the event loop only.
"""

import logging
import sqlite3

import numpy as np

from feedora.embeddings.model import Thresholds, default_spec

log = logging.getLogger(__name__)

# Little-endian float32, whatever the machine.
DTYPE = np.dtype("<f4")
# Rows allocated before the first vector, doubled when full.
INITIAL_ROWS = 1024


def to_blob(vector: np.ndarray) -> bytes:
    return vector.astype(DTYPE, copy=False).tobytes()


def store(db: sqlite3.Connection, item_id: int, vector: np.ndarray) -> None:
    """Writes an article's vector, replacing one it had, in the caller's
    transaction."""
    db.execute(
        "INSERT INTO embeddings (item_id, vec) VALUES (?, ?)"
        " ON CONFLICT (item_id) DO UPDATE SET vec = excluded.vec",
        (item_id, to_blob(vector)),
    )


def delete(db: sqlite3.Connection, item_id: int) -> None:
    """Deletes an article's vector, in the caller's transaction: its text
    changed, so the embed loop embeds it again."""
    db.execute("DELETE FROM embeddings WHERE item_id = ?", (item_id,))


def centered_cosines(
    matrix: np.ndarray, center: np.ndarray, others: np.ndarray
) -> np.ndarray:
    """The cosines between the rows of `matrix` and `others` (one vector or a
    matrix of them), both taken from `center` first (architecture §10.3,
    topic cosine): one row per row of `matrix`, one column per other, or a
    vector for one other. 0 where a centered vector is zero, NaN for a row
    that isn't finite, as a plain cosine would be. Without a copy of
    `matrix`: |v - c|² = |v|² - 2 v·c + |c|²."""
    single = others.ndim == 1
    shifted = np.atleast_2d(others).astype(np.float32) - center
    norms = np.linalg.norm(shifted, axis=1, keepdims=True)
    shifted = np.divide(shifted, norms, out=np.zeros_like(shifted), where=norms > 0)
    numerators = matrix @ shifted.T - center @ shifted.T
    squares = (
        np.einsum("ij,ij->i", matrix, matrix) - 2 * (matrix @ center) + center @ center
    )
    lengths = np.sqrt(np.maximum(squares, 0))[:, None]
    cosines = np.divide(
        numerators, lengths, out=np.zeros_like(numerators), where=lengths > 1e-6
    )
    cosines[~np.isfinite(squares)] = np.nan
    return cosines[:, 0] if single else cosines


class Vectors:
    """The vectors in memory: `matrix` holds one row per id of `ids`, in the
    same order. `center` is the mean of the finite ones, kept as they change.
    `thresholds` are those of the model that made them, the built-in one's unless
    given."""

    def __init__(self, dimension: int, thresholds: Thresholds | None = None) -> None:
        self.dimension = dimension
        self.thresholds = thresholds or default_spec().thresholds
        self._rows = np.zeros((0, dimension), dtype=np.float32)
        self._ids = np.zeros(0, dtype=np.int64)
        self._row_of: dict[int, int] = {}
        # The sum and count of the finite vectors, for `center`.
        self._sum = np.zeros(dimension, dtype=np.float64)
        self._finite = 0

    @classmethod
    def load(
        cls,
        db: sqlite3.Connection,
        dimension: int,
        thresholds: Thresholds | None = None,
    ) -> "Vectors":
        """Every stored vector. A BLOB of another size than 4 bytes per
        dimension, from another model or a damaged row, is skipped: one
        WARNING counts them."""
        vectors = cls(dimension, thresholds)
        size = dimension * DTYPE.itemsize
        [[total, good, first_skipped]] = db.execute(
            "SELECT count(*), count(*) FILTER (WHERE length(vec) = :size),"
            " min(item_id) FILTER (WHERE length(vec) != :size) FROM embeddings",
            {"size": size},
        )
        if total > good:
            log.warning(
                "Vectors of the wrong size skipped",
                extra={
                    "fields": {
                        "count": total - good,
                        "first_item": first_skipped,
                        "bytes": size,
                    }
                },
            )
        # Allocated once and filled from the cursor: no second copy of every
        # vector at once. With an eighth more, or the first article embedded
        # would double the matrix, holding both copies meanwhile; the system
        # gives no memory to the rows left unused.
        vectors._grow(good + max(good // 8, INITIAL_ROWS))
        rows = db.execute(
            "SELECT item_id, vec FROM embeddings WHERE length(vec) = ?"
            " ORDER BY item_id",
            (size,),
        )
        for row, (item_id, blob) in enumerate(rows):
            vectors._rows[row] = np.frombuffer(blob, dtype=DTYPE)
            vectors._ids[row] = item_id
            vectors._row_of[item_id] = row
        vectors._recount()
        return vectors

    def __len__(self) -> int:
        return len(self._row_of)

    def __contains__(self, item_id: int) -> bool:
        return item_id in self._row_of

    @property
    def matrix(self) -> np.ndarray:
        """The vectors, one row per id of `ids`: a view, valid until the next
        change."""
        return self._rows[: len(self)]

    @property
    def ids(self) -> np.ndarray:
        return self._ids[: len(self)]

    @property
    def center(self) -> np.ndarray:
        """The mean of the finite vectors; zeros without any."""
        if not self._finite:
            return np.zeros(self.dimension, dtype=np.float32)
        return (self._sum / self._finite).astype(np.float32)

    def get(self, item_id: int) -> np.ndarray | None:
        """A copy of the article's vector: its row may move."""
        row = self._row_of.get(item_id)
        return None if row is None else self._rows[row].copy()

    def rows(self, ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Those of `ids` that still have a vector, and a copy of their
        vectors, one row each: safe to read on another thread meanwhile."""
        found = [
            (item_id, row)
            for item_id in ids.tolist()
            if (row := self._row_of.get(item_id)) is not None
        ]
        kept = np.array([item_id for item_id, _ in found], dtype=np.int64)
        return kept, self._rows[[row for _, row in found]]

    def add(self, item_id: int, vector: np.ndarray) -> None:
        """Adds an article's vector, or replaces the one it has."""
        if vector.shape != (self.dimension,):
            raise ValueError(
                f"A vector of shape {vector.shape}, not ({self.dimension},)"
            )
        row = self._row_of.get(item_id)
        if row is None:
            row = len(self)
            self._grow(row + 1)
            self._ids[row] = item_id
            self._row_of[item_id] = row
        else:
            self._count(self._rows[row], -1)
        self._rows[row] = vector
        self._count(self._rows[row], 1)

    def remove(self, item_id: int) -> None:
        """Removes an article's vector, if it has one: the last row takes its
        place."""
        row = self._row_of.pop(item_id, None)
        if row is None:
            return
        self._count(self._rows[row], -1)
        last = len(self)
        if row != last:
            moved = int(self._ids[last])
            self._rows[row] = self._rows[last]
            self._ids[row] = moved
            self._row_of[moved] = row

    def clear(self) -> None:
        self._row_of.clear()
        self._recount()

    def _count(self, vector: np.ndarray, sign: int) -> None:
        if np.isfinite(vector).all():
            self._sum += sign * vector.astype(np.float64)
            self._finite += sign

    def _recount(self) -> None:
        """The sum and count again from the matrix, without rounding drift."""
        matrix = self.matrix
        finite = np.isfinite(matrix).all(axis=1)
        self._sum = np.add.reduce(
            matrix, axis=0, dtype=np.float64, where=finite[:, None]
        )
        self._finite = int(finite.sum())

    def drop_deleted(self, db: sqlite3.Connection) -> None:
        """Removes the vectors deleted since the last call: their article was
        deleted, or its text changed or was removed. An id whose vector was
        stored again since keeps its row, which the new vector replaced. Reads
        only the log of deleted vectors, in the caller's transaction or
        none."""
        [last] = db.execute("SELECT max(rowid) FROM dropped_vectors").fetchone()
        if last is None:
            return
        # Up to that row: another connection may log more meanwhile.
        rows = db.execute(
            "SELECT DISTINCT item_id FROM dropped_vectors d WHERE rowid <= ?"
            " AND NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.item_id = d.item_id)",
            (last,),
        )
        for [item_id] in rows.fetchall():
            self.remove(item_id)
        db.execute("DELETE FROM dropped_vectors WHERE rowid <= ?", (last,))

    def _grow(self, rows: int) -> None:
        if rows <= len(self._rows):
            return
        capacity = max(rows, INITIAL_ROWS, 2 * len(self._rows))
        grown = np.zeros((capacity, self.dimension), dtype=np.float32)
        grown[: len(self)] = self.matrix
        ids = np.zeros(capacity, dtype=np.int64)
        ids[: len(self)] = self.ids
        self._rows, self._ids = grown, ids
