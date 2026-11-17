"""Cold-start scores on fake vectors. No model."""

import asyncio
import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from articles import NOW, add_item, add_source
from starlette.datastructures import State

from feedora.auth.accounts import create_account
from feedora.core.db import db_time, start_database, transaction
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, store, to_blob
from feedora.ranking import scores as scores_module
from feedora.ranking.scores import (
    BONUS,
    PENALTY,
    relevance_floor,
    rescore,
    score_items,
    story_score,
)
from feedora.topics import loop as loop_module
from feedora.topics.loop import RetagLoop

DIM = 4


def at_cosine(cosine: float, axis: int = 1) -> np.ndarray:
    """A unit vector at this cosine to (1, 0, 0, 0), the rest on `axis`."""
    vector = np.zeros(DIM, np.float32)
    vector[0] = cosine
    vector[axis] = math.sqrt(1 - cosine**2)
    return vector


X, Y, Z = (np.eye(DIM, dtype=np.float32)[i] for i in range(3))


@pytest.fixture
def db(tmp_path):
    database = start_database(tmp_path)
    with transaction(database.writer):
        create_account(database.writer, "Reader", "hash", "admin", NOW)
    yield database
    database.close()


@pytest.fixture
def writer(db):
    return db.writer


@pytest.fixture
def vectors():
    return Vectors(DIM)


@pytest.fixture
def embedded(writer, vectors):
    source = add_source(writer)
    count = iter(range(1, 1000))

    def embedded(vector, seen=NOW) -> int:
        item_id = add_item(writer, source, next(count), seen=seen)
        with transaction(writer):
            store(writer, item_id, vector)
        vectors.add(item_id, vector)
        return item_id

    return embedded


def add_topic(db, proto, user_id=1) -> int:
    with transaction(db):
        [topic_id] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (?, 'T', '', '', 0.77, ?) RETURNING id",
            (user_id, None if proto is None else to_blob(proto)),
        ).fetchone()
    return topic_id


def rate(db, item_id, feedback) -> None:
    db.execute(
        "INSERT INTO item_state (user_id, item_id, feedback, feedback_at)"
        " VALUES (1, ?, ?, ?)",
        (item_id, feedback, db_time(NOW)),
    )


def scores(db, user_id=1) -> dict[int, tuple[float, float, int]]:
    return {
        item: (round(score, 4), round(first, 4), version)
        for item, score, first, version in db.execute(
            "SELECT item_id, score, first_score, model_version FROM item_scores"
            " WHERE user_id = ? ORDER BY item_id",
            (user_id,),
        )
    }


def rescored(db, vectors, now=NOW) -> dict[int, tuple[float, float, int]]:
    with transaction(db):
        rescore(db, vectors, 1, now)
    return scores(db)


def test_the_score_is_the_best_topic_cosine(writer, vectors, embedded):
    add_topic(writer, X)
    add_topic(writer, Y)
    near = embedded(at_cosine(0.9, axis=2))
    between = embedded(np.array([0.6, 0.8, 0, 0], np.float32))

    assert rescored(writer, vectors) == {
        near: (0.9, 0.9, 0),
        between: (0.8, 0.8, 0),
    }


def test_liked_neighbours_lift_and_disliked_ones_lower(writer, vectors, embedded):
    add_topic(writer, X)
    liked = embedded(Y)
    disliked = embedded(Z)
    article = embedded(np.array([0.6, 0.8, 0, 0], np.float32))
    rate(writer, liked, 1)
    rate(writer, disliked, -1)

    result = rescored(writer, vectors)

    assert result[article][0] == round(0.6 + BONUS * 0.8 - PENALTY * 0.0, 4)
    # Its own 👍 or 👎 doesn't count: only the other's, at cosine 0.
    assert result[liked][0] == 0.0
    assert result[disliked][0] == 0.0


def test_feedback_alone_scores_without_topics(writer, vectors, embedded):
    liked = embedded(X)
    near = embedded(at_cosine(0.5))

    rate(writer, liked, 1)

    assert rescored(writer, vectors)[near][0] == round(BONUS * 0.5, 4)


def test_without_topics_or_feedback_nothing_is_scored(writer, vectors, embedded):
    embedded(X)
    # A topic still waiting for its prototype doesn't count.
    add_topic(writer, None)

    assert rescored(writer, vectors) == {}
    assert relevance_floor(writer, 1) is None


def test_scores_go_when_the_last_topic_and_feedback_do(writer, vectors, embedded):
    topic = add_topic(writer, X)
    embedded(X)
    assert rescored(writer, vectors) != {}

    writer.execute("DELETE FROM topics WHERE id = ?", (topic,))

    assert rescored(writer, vectors) == {}


def test_first_score_is_written_once(writer, vectors, embedded):
    topic = add_topic(writer, X)
    article = embedded(at_cosine(0.9))
    rescored(writer, vectors)
    writer.execute(
        "UPDATE topics SET prototype = ? WHERE id = ?", (to_blob(at_cosine(0.6)), topic)
    )

    [[score, first, _]] = rescored(writer, vectors).values()

    assert first == 0.9
    assert score == round(float(at_cosine(0.6) @ at_cosine(0.9)), 4)
    assert article in scores(writer)


def test_new_articles_are_scored_for_every_user(writer, vectors, embedded):
    with transaction(writer):
        create_account(writer, "Other", "hash", "user", NOW)
    add_topic(writer, X)
    add_topic(writer, Y, user_id=2)
    article = embedded(at_cosine(0.8))
    # Not in the matrix: skipped.
    gone = add_item(writer, add_source(writer, "Other"), 999)

    with transaction(writer):
        score_items(writer, vectors, [article, gone])

    assert scores(writer, 1) == {article: (0.8, 0.8, 0)}
    assert scores(writer, 2) == {article: (0.6, 0.6, 0)}


def test_a_rescore_leaves_other_users_alone(writer, vectors, embedded):
    with transaction(writer):
        create_account(writer, "Other", "hash", "user", NOW)
    add_topic(writer, Y, user_id=2)
    article = embedded(at_cosine(0.8))
    with transaction(writer):
        rescore(writer, vectors, 2, NOW)
    add_topic(writer, X)

    rescored(writer, vectors)

    assert scores(writer, 2) == {article: (0.6, 0.6, 0)}
    assert relevance_floor(writer, 2) == pytest.approx(0.6)


def test_large_archives_score_in_chunks(writer, vectors, embedded, monkeypatch):
    monkeypatch.setattr(scores_module, "_CHUNK", 2)
    add_topic(writer, X)
    liked = embedded(Y)
    rate(writer, liked, 1)
    articles = [embedded(at_cosine(c)) for c in (0.1, 0.2, 0.3, 0.4)]

    result = rescored(writer, vectors)

    assert result[liked][0] == 0.0
    for article, cosine in zip(articles, (0.1, 0.2, 0.3, 0.4), strict=True):
        lift = BONUS * math.sqrt(1 - cosine**2)
        assert result[article][0] == round(cosine + lift, 4)


def test_a_vector_that_isnt_finite_scores_0(writer, vectors, embedded):
    add_topic(writer, X)
    broken = embedded(np.array([np.nan, 0, 0, 0], np.float32))

    with transaction(writer):
        score_items(writer, vectors, [broken])

    assert scores(writer) == {broken: (0.0, 0.0, 0)}


def test_a_trained_model_leaves_the_cold_start_alone(writer, vectors, embedded):
    add_topic(writer, X)
    article = embedded(X)
    writer.execute(
        "INSERT INTO ranking_models (user_id, version, weights, meta_json,"
        " trained_at) VALUES (1, 1, x'00', '{}', ?)",
        (db_time(NOW),),
    )

    with transaction(writer):
        score_items(writer, vectors, [article])

    assert rescored(writer, vectors) == {}


def test_the_floor_is_the_75th_percentile_of_the_last_30_days(
    writer, vectors, embedded
):
    add_topic(writer, X)
    for cosine in (0.1, 0.2, 0.3, 0.4, 0.5):
        embedded(at_cosine(cosine))
    # Older than 30 days: left out of the floor.
    embedded(X, seen=NOW - timedelta(days=31))

    rescored(writer, vectors, now=NOW + timedelta(hours=1))

    assert relevance_floor(writer, 1) == pytest.approx(0.4)


def test_a_story_scores_as_its_best_visible_member(writer, vectors, embedded):
    add_topic(writer, X)
    lead = embedded(at_cosine(0.5))
    best = embedded(at_cosine(0.9))
    hidden = embedded(X)
    alone = embedded(at_cosine(0.3))
    writer.execute(
        "UPDATE items SET cluster_id = ? WHERE id IN (?, ?, ?)",
        (lead, lead, best, hidden),
    )
    writer.execute(
        "UPDATE items SET hidden_at = ? WHERE id = ?", (db_time(NOW), hidden)
    )
    rescored(writer, vectors)

    assert story_score(writer, 1, lead) == pytest.approx(0.9)
    assert story_score(writer, 1, best) == pytest.approx(0.9)
    assert story_score(writer, 1, alone) == pytest.approx(0.3)


class Stub:
    dimension = DIM

    def embed_batch(self, articles):
        return np.array([X for _ in articles], np.float32)


def test_the_retag_loop_rescores_the_archive(
    db, writer, vectors, embedded, monkeypatch
):
    async def inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(loop_module, "on_embedding_thread", inline)
    state = State()
    state.db = db
    state.embeddings = Embeddings(vectors)
    state.embeddings.embedder = Stub()
    # The loop's floor covers the last 30 days from now.
    article = embedded(at_cosine(0.8), seen=datetime.now(UTC))
    add_topic(writer, None)

    asyncio.run(RetagLoop(state).run_pass())

    assert scores(writer) == {article: (0.8, 0.8, 0)}
    assert relevance_floor(writer, 1) == pytest.approx(0.8)
