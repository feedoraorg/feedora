# SPDX-License-Identifier: AGPL-3.0-only

"""Cold-start scores on fake vectors. No model."""

import asyncio
import math
from datetime import UTC, datetime

import numpy as np
import pytest
from articles import NOW, add_item, add_source
from starlette.datastructures import State

from feedora.auth.accounts import create_account
from feedora.core.db import db_time, start_database, transaction
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, store, to_blob
from feedora.ranking import scores as scores_module
from feedora.ranking.retrain import Due, RetrainLoop
from feedora.ranking.scores import (
    BONUS,
    PENALTY,
    STORY_SCORE,
    rescore_in_steps,
    score_items,
)
from feedora.topics import loop as loop_module
from feedora.topics.loop import RetagLoop

DIM = 4

# Hand-placed vectors: their plain cosines are the topic cosines.
pytestmark = pytest.mark.usefixtures("uncentered")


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


def rescore(db, vectors, user_id=1) -> None:
    asyncio.run(rescore_in_steps(db, Embeddings(vectors), user_id))


def rescored(db, vectors) -> dict[int, tuple[float, float, int]]:
    rescore(db, vectors)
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
    # Each is its own nearest, at cosine 1.
    assert result[liked][0] == BONUS
    assert result[disliked][0] == -PENALTY


@pytest.mark.parametrize("feedback", [1, -1])
def test_a_single_vote_ranks_its_own_article_on_its_side(
    writer, vectors, embedded, feedback
):
    rated = embedded(X)
    others = [embedded(at_cosine(c)) for c in (0.3, 0.6, 0.9)]
    rate(writer, rated, feedback)

    result = rescored(writer, vectors)

    first = max if feedback == 1 else min
    assert first(result, key=lambda item: result[item][0]) == rated
    assert set(result) == {rated, *others}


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


def test_only_the_scores_that_changed_are_written(writer, vectors, embedded):
    liked, other = embedded(X), embedded(Y)
    rate(writer, liked, 1)
    before = rescored(writer, vectors)
    changes = writer.total_changes

    assert rescored(writer, vectors) == before
    assert writer.total_changes == changes

    # The score alone, or the version alone.
    writer.execute("UPDATE item_scores SET score = 0.5 WHERE item_id = ?", (liked,))
    writer.execute(
        "UPDATE item_scores SET model_version = 3 WHERE item_id = ?", (other,)
    )
    changes = writer.total_changes
    assert rescored(writer, vectors) == before
    assert writer.total_changes == changes + 2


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
    rescore(writer, vectors, 2)
    add_topic(writer, X)

    rescored(writer, vectors)

    assert scores(writer, 2) == {article: (0.6, 0.6, 0)}


def test_large_archives_score_in_chunks(writer, vectors, embedded, monkeypatch):
    monkeypatch.setattr(scores_module, "_CHUNK", 2)
    add_topic(writer, X)
    liked = embedded(Y)
    rate(writer, liked, 1)
    articles = [embedded(at_cosine(c)) for c in (0.1, 0.2, 0.3, 0.4)]

    result = rescored(writer, vectors)

    assert result[liked][0] == BONUS
    for article, cosine in zip(articles, (0.1, 0.2, 0.3, 0.4), strict=True):
        lift = BONUS * math.sqrt(1 - cosine**2)
        assert result[article][0] == round(cosine + lift, 4)


def test_a_vector_that_isnt_finite_scores_0(writer, vectors, embedded):
    add_topic(writer, X)
    broken = embedded(np.array([np.nan, 0, 0, 0], np.float32))

    with transaction(writer):
        score_items(writer, vectors, [broken])

    assert scores(writer) == {broken: (0.0, 0.0, 0)}


def story_score(db, item_id):
    [score] = db.execute(
        f"SELECT {STORY_SCORE.format(item='i')} FROM items i WHERE i.id = :id",
        {"user": 1, "id": item_id},
    ).fetchone()
    return score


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

    assert story_score(writer, lead) == pytest.approx(0.9)
    assert story_score(writer, best) == pytest.approx(0.9)
    assert story_score(writer, alone) == pytest.approx(0.3)


class Stub:
    dimension = DIM

    def embed_batch(self, articles):
        return np.array([X for _ in articles], np.float32)


def test_a_new_prototype_rescores_the_archive_through_the_retrain_loop(
    db, writer, vectors, embedded, monkeypatch
):
    async def inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(loop_module, "on_embedding_thread", inline)
    state = State()
    state.db = db
    state.embeddings = Embeddings(vectors)
    state.embeddings.embedder = Stub()
    state.retrain = Due(clock=lambda: 0.0)
    article = embedded(at_cosine(0.8), seen=datetime.now(UTC))
    add_topic(writer, None)

    asyncio.run(RetagLoop(state, on_new_prototype=state.retrain.now).run_pass())

    # In cold start too: the retrain loop rescores one user at a time, and a
    # failed rescore stays due.
    assert state.retrain.times == {1: 0.0}
    retrain = RetrainLoop(state)
    retrain._started = True
    asyncio.run(retrain.run_pass())
    assert scores(writer) == {article: (0.8, 0.8, 0)}


def test_a_rescore_writes_in_steps_letting_other_work_run(
    writer, vectors, embedded, monkeypatch
):
    monkeypatch.setattr(scores_module, "STEP", 2)
    articles = [embedded(at_cosine(0.8)) for _ in range(5)]
    add_topic(writer, X)
    steps = []

    async def body():
        async def meanwhile():
            # Between two steps: what the first wrote is committed, and an
            # article deleted now is left out of the next ones.
            while not scores(writer):
                await asyncio.sleep(0)
            steps.append(sorted(scores(writer)))
            with transaction(writer):
                writer.execute("DELETE FROM items WHERE id = ?", (articles[4],))

        other = asyncio.create_task(meanwhile())
        await rescore_in_steps(writer, Embeddings(vectors), 1)
        await other

    asyncio.run(body())

    assert steps == [articles[:2]]
    assert sorted(scores(writer)) == articles[:4]


def test_a_rescore_stops_once_the_model_changes(writer, vectors, embedded, monkeypatch):
    monkeypatch.setattr(scores_module, "STEP", 2)
    articles = [embedded(at_cosine(0.8)) for _ in range(5)]
    add_topic(writer, X)

    async def body():
        async def meanwhile():
            while not scores(writer):
                await asyncio.sleep(0)
            # A retrain stored a model: its own rescore follows.
            with transaction(writer):
                writer.execute(
                    "INSERT INTO ranking_models (user_id, version, weights,"
                    " meta_json, trained_at) VALUES (1, 1, x'', '{}', ?)",
                    (db_time(NOW),),
                )

        other = asyncio.create_task(meanwhile())
        await rescore_in_steps(writer, Embeddings(vectors), 1)
        await other

    asyncio.run(body())

    assert sorted(scores(writer)) == articles[:2]


@pytest.mark.parametrize("change", ["text removed", "embedded again"])
def test_a_vector_changed_during_its_step_keeps_the_newer_score(
    writer, vectors, embedded, monkeypatch, change
):
    monkeypatch.setattr(scores_module, "STEP", 2)
    articles = [embedded(at_cosine(0.8)) for _ in range(5)]
    add_topic(writer, X)
    last = articles[4]

    async def changed_meanwhile(function, ids, matrix):
        # The step's scores are computed from the vectors it copied; the
        # change lands before they are written.
        result = function(ids, matrix)
        if last in ids:
            with transaction(writer):
                if change == "text removed":
                    # As Keep article text does: the article stays, its
                    # vector and score go; Vectors drops it on its next pass.
                    writer.execute("DELETE FROM embeddings WHERE item_id = ?", (last,))
                    writer.execute("DELETE FROM item_scores WHERE item_id = ?", (last,))
                else:
                    # As the embed loop does with a new text.
                    store(writer, last, at_cosine(0.6))
                    vectors.add(last, at_cosine(0.6))
                    score_items(writer, vectors, [last])
        return result

    monkeypatch.setattr(scores_module, "on_embedding_thread", changed_meanwhile)

    rescore(writer, vectors)

    expected = None if change == "text removed" else (0.6, 0.6, 0)
    assert scores(writer).get(last) == expected
    assert sorted(scores(writer))[:4] == articles[:4]


def test_a_rescore_writes_without_reading_the_vectors_table(writer, vectors, embedded):
    articles = [embedded(at_cosine(0.8)) for _ in range(3)]
    add_topic(writer, X)
    statements: list[str] = []
    writer.set_trace_callback(statements.append)
    try:
        rescore(writer, vectors)
    finally:
        writer.set_trace_callback(None)

    assert sorted(scores(writer)) == articles
    # Only the log of deleted vectors is read, never a row per article.
    assert not [sql for sql in statements if "FROM embeddings" in sql]


def test_a_story_s_score_is_found_by_its_articles(run, app):
    """From the scores, each article would read all of the user's."""

    async def body(db, headers):
        return [
            row[-1]
            for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT "
                + STORY_SCORE.format(item="i")
                + " FROM items i",
                {"user": 1},
            )
        ]

    plan = run(body)
    [scores] = [line for line in plan if line.startswith("SEARCH m ")]
    assert "item_id=?" in scores, plan
