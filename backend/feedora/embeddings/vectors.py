"""Article vectors: stored as BLOBs in `embeddings`, held in memory as one matrix.

At startup every vector is loaded into one numpy matrix, a row per article, with
an index from item id to row. The embed loop adds rows as it embeds; a vector
deleted with its article (a source deleted, a hidden article purged) is dropped
by `drop_deleted` at the loop's next pass. The matrix is changed on the event
loop only.
"""

import logging
import sqlite3

import numpy as np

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


class Vectors:
    """The vectors in memory: `matrix` holds one row per id of `ids`, in the
    same order."""

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self._rows = np.zeros((0, dimension), dtype=np.float32)
        self._ids = np.zeros(0, dtype=np.int64)
        self._row_of: dict[int, int] = {}

    @classmethod
    def load(cls, db: sqlite3.Connection, dimension: int) -> "Vectors":
        """Every stored vector. A BLOB of another size than 4 bytes per
        dimension, from another model or a damaged row, is skipped: one
        WARNING counts them."""
        vectors = cls(dimension)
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
        # vector at once.
        vectors._grow(good)
        rows = db.execute(
            "SELECT item_id, vec FROM embeddings WHERE length(vec) = ?"
            " ORDER BY item_id",
            (size,),
        )
        for row, (item_id, blob) in enumerate(rows):
            vectors._rows[row] = np.frombuffer(blob, dtype=DTYPE)
            vectors._ids[row] = item_id
            vectors._row_of[item_id] = row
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

    def get(self, item_id: int) -> np.ndarray | None:
        """A copy of the article's vector: its row may move."""
        row = self._row_of.get(item_id)
        return None if row is None else self._rows[row].copy()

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
        self._rows[row] = vector

    def remove(self, item_id: int) -> None:
        """Removes an article's vector, if it has one: the last row takes its
        place."""
        row = self._row_of.pop(item_id, None)
        if row is None:
            return
        last = len(self)
        if row != last:
            moved = int(self._ids[last])
            self._rows[row] = self._rows[last]
            self._ids[row] = moved
            self._row_of[moved] = row

    def clear(self) -> None:
        self._row_of.clear()

    def drop_deleted(self, db: sqlite3.Connection) -> None:
        """Removes the vectors no longer stored: their articles were deleted,
        and a new article may get one of their ids."""
        stored = {item_id for [item_id] in db.execute("SELECT item_id FROM embeddings")}
        for item_id in [i for i in self._row_of if i not in stored]:
            self.remove(item_id)

    def _grow(self, rows: int) -> None:
        if rows <= len(self._rows):
            return
        capacity = max(rows, INITIAL_ROWS, 2 * len(self._rows))
        grown = np.zeros((capacity, self.dimension), dtype=np.float32)
        grown[: len(self)] = self.matrix
        ids = np.zeros(capacity, dtype=np.int64)
        ids[: len(self)] = self.ids
        self._rows, self._ids = grown, ids
