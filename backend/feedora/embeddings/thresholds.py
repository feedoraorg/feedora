# SPDX-License-Identifier: AGPL-3.0-only

"""`feedora model-thresholds FOLDER`: the thresholds of another embedding model
(architecture §10.1).

Each model scores similarity on its own scale, so a threshold of one means
nothing to another. What carries over is how many pairs reach it: on the same
stored articles, each threshold is the cosine that as many pairs reach with the
new model as reach the current threshold with the current model.

The pairs are what each feature compares: two articles for stories, "Why this
article?" and themes. A topic's definition and a search are short texts, for
which articles' titles stand in.
"""

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np

from feedora.core.config import Config
from feedora.core.db import DatabaseError, open_existing
from feedora.embeddings import download
from feedora.embeddings.embedder import Embedder
from feedora.embeddings.model import ModelError, ModelSpec, Thresholds, check_folder
from feedora.embeddings.state import (
    TextEmbedder,
    current_fingerprint,
    model_spec,
    stored_fingerprint,
)
from feedora.embeddings.vectors import DTYPE
from feedora.items.markdown import plain_text
from feedora.items.storage import decompress

# The articles compared: 300 make 44,850 pairs.
MOST_ARTICLES = 300
FEWEST_ARTICLES = 100
# A threshold that fewer pairs reach is uncertain.
FEWEST_PAIRS = 5
PROGRESS_SECONDS = 30

# Visible articles with a vector and their text, which a PDF link lacks. Those of
# a story with several come first, by newest story: few other pairs reach the
# stories' thresholds.
_ARTICLES = """
WITH candidates AS (
    SELECT i.id, i.title, i.first_seen_at, coalesce(i.cluster_id, i.id) AS story
    FROM items i JOIN embeddings e ON e.item_id = i.id
    WHERE i.hidden_at IS NULL AND length(e.vec) = :size
        AND EXISTS (
            SELECT 1 FROM item_texts t
            WHERE t.item_id = i.id AND t.content_md_z IS NOT NULL
        )
), stories AS (
    SELECT story FROM candidates GROUP BY story HAVING count(*) > 1
)
SELECT c.title, t.content_md_z, e.vec FROM candidates c
JOIN item_texts t ON t.item_id = c.id JOIN embeddings e ON e.item_id = c.id
ORDER BY c.story IN (SELECT story FROM stories) DESC,
    CASE WHEN c.story IN (SELECT story FROM stories) THEN c.story END DESC,
    c.first_seen_at DESC, c.id DESC
LIMIT :most
"""


class CannotCompare(Exception):
    """Why no thresholds can be worked out."""


@dataclass(frozen=True)
class Sample:
    """The same articles' vectors by one model, one row each."""

    articles: np.ndarray
    titles: np.ndarray
    """Their titles, embedded as a topic's definition is."""
    searches: np.ndarray
    """Their titles, embedded as a search is."""


def print_model_thresholds(
    config: Config,
    folder: Path,
    load: Callable[[Path, ModelSpec], TextEmbedder] = Embedder.load,
) -> int:
    """The command: a `[thresholds]` table on stdout, the rest on stderr. The
    exit status: 0 once printed, else 1. Changes nothing."""
    try:
        spec = check_folder(folder, measured=False)
        rows = _articles(config)
        titles = [title for title, _, _ in rows]
        _say(f"Comparing {len(rows)} articles.")
        current = config.embedding_model or download.built_in_folder(config)
        before = _sample(
            load(current, model_spec(config)),
            titles,
            np.stack([vector for _, _, vector in rows]),
        )
        other = load(folder, spec)
        after = _sample(other, titles, _embed(other, [(t, x) for t, x, _ in rows]))
    except (CannotCompare, DatabaseError, ModelError, OSError, sqlite3.Error) as e:
        _say(str(e))
        return 1
    print("[thresholds]")
    current_thresholds = model_spec(config).thresholds
    for name, (value, pairs) in thresholds(before, after, current_thresholds).items():
        uncertain = f"  # uncertain, pairs that reach it: {pairs}"
        note = uncertain if pairs < FEWEST_PAIRS else ""
        print(f"{name} = {value:.2f}{note}")
    return 0


def _articles(config: Config) -> list[tuple[str, str, np.ndarray]]:
    """The title, text and stored vector of each article compared."""
    with closing(open_existing(config.data_dir)) as db:
        fingerprint = current_fingerprint(config)
        if fingerprint is None or stored_fingerprint(db) != fingerprint:
            raise CannotCompare(
                "The stored vectors aren't the current model's. Run this while"
                " FEEDORA_EMBEDDING_MODEL still names the model that made them."
            )
        size = model_spec(config).dimension * DTYPE.itemsize
        rows = [
            (title, plain_text(decompress(text_z)), np.frombuffer(blob, dtype=DTYPE))
            for title, text_z, blob in db.execute(
                _ARTICLES, {"size": size, "most": MOST_ARTICLES}
            )
        ]
    rows = [row for row in rows if np.isfinite(row[2]).all()]
    if len(rows) < FEWEST_ARTICLES:
        raise CannotCompare(
            f"Only {len(rows)} articles have a vector and their text:"
            f" {FEWEST_ARTICLES} are needed to compare two models."
        )
    return rows


def _sample(embedder: TextEmbedder, titles: list[str], articles: np.ndarray) -> Sample:
    return Sample(
        articles=articles,
        titles=embedder.embed_batch([(title, None) for title in titles]),
        searches=np.stack([embedder.embed_query(title) for title in titles]),
    )


def _embed(embedder: TextEmbedder, articles: list[tuple[str, str]]) -> np.ndarray:
    """One at a time, saying how far it is: a large model takes minutes."""
    vectors = []
    said = time.monotonic()
    for title, text in articles:
        vectors.append(embedder.embed_batch([(title, text)])[0])
        if time.monotonic() - said >= PROGRESS_SECONDS:
            said = time.monotonic()
            _say(f"{len(vectors)} of {len(articles)} articles embedded.")
    return np.stack(vectors)


def thresholds(
    before: Sample, after: Sample, current: Thresholds
) -> dict[str, tuple[float, int]]:
    """Each threshold for the model of `after`, and how many pairs reach the
    `current` one with the model of `before`."""
    old, new = _pairs(before), _pairs(after)
    found = {}
    for field in fields(Thresholds):
        name = field.name
        reached = int((old[name] >= getattr(current, name)).sum())
        found[name] = (_reached_by(new[name], reached), reached)
    return found


def _pairs(sample: Sample) -> dict[str, np.ndarray]:
    """The cosines each threshold is compared with, one per pair of different
    articles."""
    center = sample.articles.mean(axis=0)
    articles, titles, searches = (
        _unit(rows - center)
        for rows in (sample.articles, sample.titles, sample.searches)
    )
    once = np.triu_indices(len(articles), 1)
    others = ~np.eye(len(articles), dtype=bool)
    plain = (sample.articles @ sample.articles.T)[once]
    return {
        "same_story": plain,
        "story_floor": plain,
        "similar": plain,
        "topic": (titles @ articles.T)[others],
        "close_topic": (titles @ titles.T)[once],
        "search": (searches @ articles.T)[others],
        "theme": (articles @ articles.T)[once],
    }


def _unit(rows: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(rows, axis=1, keepdims=True)
    return np.divide(rows, lengths, out=np.zeros_like(rows), where=lengths > 0)


def _reached_by(cosines: np.ndarray, count: int) -> float:
    """The cosine that `count` of `cosines` reach: halfway to the next one."""
    ordered = np.sort(cosines)[::-1]
    if count == 0:
        return float(ordered[0])
    if count == len(ordered):
        return float(ordered[-1])
    return float(ordered[count - 1] + ordered[count]) / 2


def _say(message: str) -> None:
    print(f"feedora: {message}", file=sys.stderr, flush=True)
