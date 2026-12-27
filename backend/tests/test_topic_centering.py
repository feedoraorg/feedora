# SPDX-License-Identifier: AGPL-3.0-only

"""Topic cosines are centered (architecture §10.3): a direction every article
shares, such as a site's style, makes no topic match."""

import asyncio

import numpy as np
import pytest
from articles import NOW, add_item, add_source

from feedora.auth.accounts import create_account
from feedora.core.db import start_database, transaction
from feedora.embeddings.model import default_spec
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, centered_cosines, store, to_blob
from feedora.ranking.model import Columns, design
from feedora.ranking.scores import rescore_in_steps
from feedora.topics.tagging import (
    learned_threshold,
    retag_topic,
    set_example,
    tag_item,
)

THRESHOLDS = default_spec().thresholds


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, np.float32)
    return vector / np.linalg.norm(vector)


# Every article leans on the first axis; the topic is the second.
TOPIC = unit(0.9, 0.4, 0, 0)
ON = [unit(0.9, 0.4, 0.05 * n, 0) for n in range(3)]
OFF = [unit(0.9, 0, 0.4, 0.05 * n) for n in range(3)] + [
    unit(0.9, 0, 0.05 * n, 0.4) for n in range(3)
]


@pytest.fixture
def writer(tmp_path):
    db = start_database(tmp_path)
    with transaction(db.writer):
        create_account(db.writer, "Reader", "hash", "admin", NOW)
    yield db.writer
    db.close()


def archive(writer, vectors) -> tuple[list[int], list[int]]:
    source = add_source(writer)
    ids = []
    for n, vector in enumerate(ON + OFF):
        item_id = add_item(writer, source, n)
        with transaction(writer):
            store(writer, item_id, vector)
        vectors.add(item_id, vector)
        ids.append(item_id)
    return ids[: len(ON)], ids[len(ON) :]


def add_topic(writer) -> int:
    with transaction(writer):
        [topic] = writer.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', ?, ?) RETURNING id",
            (THRESHOLDS.topic, to_blob(TOPIC)),
        ).fetchone()
    return topic


def tagged(writer) -> set[int]:
    return {i for [i] in writer.execute("SELECT item_id FROM item_topics")}


def test_the_shared_direction_matches_no_topic(writer):
    vectors = Vectors(4)
    on, off = archive(writer, vectors)
    # Plain cosines would tag every article.
    assert min(float(TOPIC @ v) for v in OFF) > 0.7
    topic = add_topic(writer)

    with transaction(writer):
        retag_topic(writer, vectors, topic, TOPIC, THRESHOLDS.topic)
    assert tagged(writer) == set(on)

    with transaction(writer):
        writer.execute("DELETE FROM item_topics")
        for item_id in on + off:
            tag_item(writer, vectors, item_id)
    assert tagged(writer) == set(on)


def test_cold_start_scores_follow_the_centered_topic(writer):
    vectors = Vectors(4)
    on, off = archive(writer, vectors)
    add_topic(writer)

    asyncio.run(rescore_in_steps(writer, Embeddings(vectors), 1))

    scores = dict(writer.execute("SELECT item_id, score FROM item_scores"))
    assert min(scores[i] for i in on) > max(scores[i] for i in off)
    assert max(scores[i] for i in off) < THRESHOLDS.topic


def test_a_vector_that_isnt_finite_matches_no_topic_even_below_zero(writer):
    vectors = Vectors(4)
    archive(writer, vectors)
    broken = add_item(writer, add_source(writer, "Other"), 99)
    vector = np.array([np.nan, 0, 0, 0], np.float32)
    with transaction(writer):
        store(writer, broken, vector)
    vectors.add(broken, vector)
    topic = add_topic(writer)

    with transaction(writer):
        retag_topic(writer, vectors, topic, TOPIC, -0.5)
        tag_item(writer, vectors, broken)
    assert broken not in tagged(writer)


def test_the_learned_threshold_and_the_model_use_the_centered_cosine(writer):
    vectors = Vectors(4)
    on, off = archive(writer, vectors)
    topic = add_topic(writer)
    for item_id, positive in [(i, True) for i in on] + [(i, False) for i in off[:2]]:
        with transaction(writer):
            set_example(writer, topic, item_id, positive)

    threshold = learned_threshold(writer, vectors, topic, TOPIC)
    expected = centered_cosines(vectors.matrix, vectors.center, TOPIC)
    on_rows = [int(np.flatnonzero(vectors.ids == i)[0]) for i in on]
    off_rows = [int(np.flatnonzero(vectors.ids == i)[0]) for i in off[:2]]
    # Between the centered cosines of the removed and the confirmed articles.
    assert max(expected[off_rows]) < threshold <= min(expected[on_rows])

    # Examples leave the topic waiting for its prototype: stored again.
    with transaction(writer):
        writer.execute("UPDATE topics SET prototype = ?", (to_blob(TOPIC),))
    [row] = design(
        writer,
        Columns(topics=[topic], sources=[]),
        np.array([on[0]]),
        vectors.matrix[on_rows[:1]],
        vectors.center,
    )
    assert row[4] == pytest.approx(expected[on_rows[0]], abs=1e-6)
