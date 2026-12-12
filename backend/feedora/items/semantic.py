"""Semantic results for search (architecture §9): the query's vector and the
articles nearest it, which search merges with its full-text matches by
reciprocal rank fusion.

The query's wanted terms are embedded as typed, without its exclusions, on the
embedding thread. A first page waits for it at most `WAIT`, and none while the
thread has other work, such as an embed loop batch: that page is full-text
only. The vector is kept for the next pages and the same query typed again.
"""

import asyncio
import heapq
import logging
from collections import OrderedDict
from collections.abc import Iterator
from weakref import WeakKeyDictionary, WeakSet

import numpy as np

from feedora.core.threads import embedding_thread_busy, on_embedding_thread
from feedora.embeddings.state import Embeddings, TextEmbedder
from feedora.embeddings.vectors import Vectors, centered_cosines

log = logging.getLogger(__name__)

# The semantic hits merged with the full-text ones, at most.
SEMANTIC = 100
# The centered cosine an article needs to the query to be one: below it, the
# nearest articles of a query about nothing in the archive are unrelated
# (architecture §9).
MINIMUM = 0.35
# The characters of text an article needs to be a semantic match: a shorter
# one ("Happy Friday!") has a vector of little meaning, near any query about
# nothing (architecture §9). Full text still finds it; a title-only article,
# without text, stays one.
SHORT_TEXT = 80
# Reciprocal rank fusion's constant: a hit at rank r (from 1) of either list
# adds 1 / (RRF_K + r).
RRF_K = 60
# How long a first page waits for the query's vector, in seconds.
WAIT = 1.0
# The query vectors kept, per embedder.
KEPT = 64

_kept: WeakKeyDictionary[TextEmbedder, OrderedDict[str, asyncio.Task[np.ndarray]]]
_kept = WeakKeyDictionary()
# The embedders whose failure was logged: once each, not once per query.
_failed: WeakSet[TextEmbedder] = WeakSet()


async def query_vector(
    embeddings: Embeddings, text: str, *, wait: float | None
) -> np.ndarray | None:
    """The vector of the query `text`, waiting for it at most `wait` seconds
    (None: as long as it takes). None while the model isn't loaded or vector
    features are paused, past the wait, or if the embedding failed. With a
    wait, a query isn't embedded while the embedding thread has other work:
    it would wait behind it, and only delay that work."""
    embedder = embeddings.embedder
    if embedder is None or embeddings.paused:
        return None
    loop = asyncio.get_running_loop()
    kept = _kept.setdefault(embedder, OrderedDict())
    future = kept.get(text)
    if future is not None and future.get_loop() is not loop:
        future = None
    if future is None:
        if wait is not None and embedding_thread_busy():
            return None
        future = loop.create_task(on_embedding_thread(_embed, embedder, text))
        kept[text] = future
        if len(kept) > KEPT:
            _, evicted = kept.popitem(last=False)
            # Not embedded yet: no longer worth it.
            evicted.cancel()
    else:
        kept.move_to_end(text)
    try:
        # Shielded: past the wait, the vector is still made and kept.
        vector = await asyncio.wait_for(asyncio.shield(future), wait)
    except TimeoutError:
        return None
    except asyncio.CancelledError:
        if not future.cancelled():
            raise
        # Evicted before it was embedded.
        return None
    except Exception as error:
        if embedder not in _failed:
            _failed.add(embedder)
            log.error("Search query not embedded", exc_info=error)
        if kept.get(text) is future:
            del kept[text]
        return None
    return vector if np.isfinite(vector).all() else None


def _embed(embedder: TextEmbedder, text: str) -> np.ndarray:
    [vector] = embedder.embed_batch([(text, None)])
    return vector


def nearest(
    vectors: Vectors,
    vector: np.ndarray,
    count: int,
    *,
    among: np.ndarray | None = None,
    without: np.ndarray | None = None,
) -> list[int]:
    """The ids of the `count` articles nearest `vector` by centered cosine
    and at least `MINIMUM` from it, nearest first, equal ones by id: of
    `among` if given, but `without`; a vector that isn't finite is left out."""
    cosines = centered_cosines(vectors.matrix, vectors.center, vector)
    ids = vectors.ids
    # NaN is below it too.
    keep = cosines >= MINIMUM
    if among is not None:
        keep &= np.isin(ids, among)
    if without is not None:
        keep &= ~np.isin(ids, without)
    cosines, ids = cosines[keep], ids[keep]
    if len(ids) > count:
        # The `count` highest, ties at the edge included, then cut.
        edge = np.partition(cosines, len(ids) - count)[len(ids) - count]
        keep = cosines >= edge
        cosines, ids = cosines[keep], ids[keep]
    order = np.lexsort((ids, -cosines))
    return [int(i) for i in ids[order][:count]]


def fuse(matched: list[int], near: list[int]) -> Iterator[tuple[float, int]]:
    """Reciprocal rank fusion of the full-text matches and the nearest
    articles, best first: (score, id) pairs by score, equal ones by id.

    Lazy: a match that isn't near keeps its full-text order, so those are
    merged with the few near ones without scoring and sorting them all."""
    rank_near = {item_id: rank for rank, item_id in enumerate(near, start=1)}
    scores = {item_id: _part(rank) for item_id, rank in rank_near.items()}
    for rank, item_id in enumerate(matched, start=1):
        if item_id in scores:
            scores[item_id] += _part(rank)
    boosted = sorted(((score, i) for i, score in scores.items()), key=_best_first)
    alone = (
        (_part(rank), item_id)
        for rank, item_id in enumerate(matched, start=1)
        if item_id not in rank_near
    )
    return heapq.merge(alone, boosted, key=_best_first)


def _part(rank: int) -> float:
    return 1 / (RRF_K + rank)


def _best_first(pair: tuple[float, int]) -> tuple[float, int]:
    return -pair[0], pair[1]
