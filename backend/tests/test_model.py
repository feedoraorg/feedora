# SPDX-License-Identifier: AGPL-3.0-only

"""The ranking model and the retrain loop on small fake data. No model."""

import asyncio
import json
import math

import numpy as np
import pytest
from articles import NOW, add_item, add_source, set_texts
from starlette.datastructures import State

from feedora.auth.accounts import create_account
from feedora.core.db import db_time, start_database, transaction
from feedora.embeddings.state import Embeddings
from feedora.embeddings.vectors import Vectors, store, to_blob
from feedora.ranking import retrain as retrain_module
from feedora.ranking import scores as scores_module
from feedora.ranking.model import (
    BACKGROUND_WEIGHT,
    CONTENT_LAMBDA,
    LAMBDA,
    Columns,
    RowFacts,
    background,
    baseline,
    design,
    features,
    fit,
    load_model,
    penalties,
    training_set,
)
from feedora.ranking.retrain import (
    DEBOUNCE_SECONDS,
    MAX_WAIT_SECONDS,
    Due,
    RetrainLoop,
)
from feedora.ranking.scores import score_items

DIM = 4
X, Y, Z = (np.eye(DIM, dtype=np.float32)[i] for i in range(3))


def unit(vector: np.ndarray) -> np.ndarray:
    return (vector / np.linalg.norm(vector)).astype(np.float32)


def logit(p: float) -> float:
    return math.log(p / (1 - p))


def test_irls_finds_the_known_intercept():
    x = np.ones((4, 1))
    free = np.zeros(1)

    assert fit(x, np.array([1.0, 1, 1, 0]), np.ones(4), free) == pytest.approx(
        [logit(0.75)]
    )
    # Weights count as repeated rows: 3 positives against 3 negatives.
    assert fit(x, np.array([1.0, 1, 1, 0]), np.array([1, 1, 1, 3.0]), free) == (
        pytest.approx([0], abs=1e-9)
    )


def test_irls_stops_where_the_penalized_gradient_is_zero():
    rng = np.random.default_rng(1)
    x = np.hstack([rng.normal(size=(40, 3)), np.ones((40, 1))])
    y = (x[:, 0] + rng.normal(size=40) > 0).astype(float)
    weights = rng.uniform(0.2, 1, size=40)
    penalty = np.array([CONTENT_LAMBDA, LAMBDA, LAMBDA, 0])

    w = fit(x, y, weights, penalty)

    p = 1 / (1 + np.exp(-x @ w))
    assert x.T @ (weights * (p - y)) + penalty * w == pytest.approx(
        np.zeros(4), abs=1e-6
    )
    # The first feature decides, and the penalty keeps it finite.
    assert w[0] > 1


def test_a_fit_in_parts_is_the_fit_at_once(monkeypatch):
    rng = np.random.default_rng(3)
    x = np.hstack([rng.normal(size=(50, 4)), np.ones((50, 1))])
    y = (x[:, 0] + rng.normal(size=50) > 0).astype(float)
    weights = rng.uniform(0.2, 1, size=50)
    penalty = np.array([LAMBDA] * 4 + [0])

    whole = fit(x, y, weights, penalty)
    monkeypatch.setattr("feedora.ranking.model._CHUNK", 7)

    assert fit(x, y, weights, penalty) == pytest.approx(whole, abs=1e-9)


def test_weights_count_as_repeated_rows():
    rng = np.random.default_rng(2)
    x = np.hstack([rng.normal(size=(10, 2)), np.ones((10, 1))])
    y = np.array([1.0, 0] * 5)

    penalty = np.array([LAMBDA, LAMBDA, 0])

    doubled = fit(x, y, np.array([2.0] + [1] * 9), penalty)

    assert doubled == pytest.approx(
        fit(np.vstack([x, x[:1]]), np.append(y, 1), np.ones(11), penalty)
    )


def test_content_and_topics_are_penalized_less_than_sources():
    penalty = penalties(3, Columns(topics=[7], sources=[1, 2]))

    assert penalty.tolist() == [CONTENT_LAMBDA] * 4 + [LAMBDA] * 3 + [0]


def test_rated_sources_dont_outweigh_what_articles_are_about():
    # Vectors at the real scale: 384 values of about 0.05, the taste in one
    # direction. Liked articles come from source 1, disliked ones from source 2.
    rng = np.random.default_rng(3)
    dimension = 384
    taste = rng.normal(size=dimension)
    taste /= np.linalg.norm(taste)

    def articles(sign: int, count: int) -> np.ndarray:
        noise = rng.normal(size=(count, dimension)) / np.sqrt(dimension)
        vectors = sign * 0.35 * taste + noise
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    columns = Columns(topics=[], sources=[1, 2])
    center = np.zeros(dimension)
    no_topics = np.zeros((0, dimension))

    def rows(matrix: np.ndarray, sources: list[float]) -> np.ndarray:
        facts = RowFacts(np.tile(sources, (len(matrix), 1)), np.zeros((len(matrix), 1)))
        return features(matrix, center, no_topics, facts)

    x = np.vstack([rows(articles(1, 10), [1, 0]), rows(articles(-1, 10), [0, 1])])
    y = np.array([1.0] * 10 + [0] * 10)
    w = fit(x, y, np.ones(20), penalties(dimension, columns))

    def score(matrix: np.ndarray, sources: list[float]) -> float:
        return float(1 / (1 + np.exp(-rows(matrix, sources) @ w))[0])

    # A relevant article of a source never rated, as when only one language's
    # articles were rated, against an irrelevant one of the liked source.
    assert score(articles(1, 1), [0, 0]) > 0.7
    assert score(articles(-1, 1), [1, 0]) < 0.4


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
def source(writer):
    return add_source(writer)


@pytest.fixture
def embedded(writer, vectors, source):
    count = iter(range(1, 1000))

    def embedded(vector, source_id=None) -> int:
        item_id = add_item(writer, source_id or source, next(count))
        with transaction(writer):
            set_texts(writer, item_id, content_md_z=b"\x00")
            # The length written with a text: not title-only.
            writer.execute("UPDATE items SET content_len = 1 WHERE id = ?", (item_id,))
            store(writer, item_id, vector)
        vectors.add(item_id, vector)
        return item_id

    return embedded


def rate(db, item_id, feedback) -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO item_state (user_id, item_id, feedback, feedback_at)"
            " VALUES (1, ?, ?, ?)"
            " ON CONFLICT DO UPDATE SET feedback = excluded.feedback",
            (item_id, feedback, db_time(NOW)),
        )


def near(axis: np.ndarray, n: int) -> np.ndarray:
    """A unit vector close to `axis`, a little different for each n."""
    vector = axis + 0.05 * (n % 3) * np.eye(DIM, dtype=np.float32)[3]
    return (vector / np.linalg.norm(vector)).astype(np.float32)


def labeled(embedded, writer, liked=15, disliked=5) -> None:
    """Liked articles near X, disliked ones near Y."""
    for n in range(liked):
        rate(writer, embedded(near(X, n)), 1)
    for n in range(disliked):
        rate(writer, embedded(near(Y, n)), -1)


def test_training_needs_20_labels_with_5_negatives(writer, vectors, embedded):
    labeled(embedded, writer, liked=14, disliked=5)
    assert training_set(writer, vectors, 1, NOW) is None
    rate(writer, embedded(X), 1)

    training = training_set(writer, vectors, 1, NOW)

    assert training is not None
    assert (len(training.y), training.negatives) == (20, 5)
    assert training.penalty.tolist() == penalties(DIM, training.columns).tolist()
    # 20 labels, only 4 of them negative.
    with transaction(writer):
        writer.execute(
            "UPDATE item_state SET feedback = 1 WHERE item_id ="
            " (SELECT min(item_id) FROM item_state WHERE feedback = -1)"
        )
    assert training_set(writer, vectors, 1, NOW) is None


def test_unrated_articles_join_the_training_set_as_weak_negatives(
    writer, vectors, embedded
):
    labeled(embedded, writer)
    unrated = [embedded(near(Z, n)) for n in range(10)]

    training = training_set(writer, vectors, 1, NOW)

    assert training is not None
    # 3 per label, as many as there are.
    assert (training.labels, training.negatives, training.background) == (20, 5, 10)
    assert training.y[20:].tolist() == [0.0] * 10
    assert training.weights[20:].tolist() == [BACKGROUND_WEIGHT] * 10
    rated = np.setdiff1d(vectors.ids, unrated)
    assert sorted(background(vectors, rated, 30, 1).tolist()) == unrated
    # A fixed seed: the same archive and labels fit the same model.
    again = training_set(writer, vectors, 1, NOW)
    assert again is not None
    assert np.array_equal(again.x, training.x)


def test_the_background_draw_follows_ids_not_memory_order():
    forward, backward = Vectors(DIM), Vectors(DIM)
    for item_id in range(1, 101):
        forward.add(item_id, X)
        backward.add(101 - item_id, X)
    labeled = np.array([3, 50])

    drawn = background(forward, labeled, 20, 1)

    assert len(drawn) == 20
    assert drawn.tolist() == background(backward, labeled, 20, 1).tolist()
    assert not set(drawn.tolist()) & {3, 50}
    # One more label changes the draw by about one article, not all of it.
    other = background(forward, np.append(labeled, drawn[0]), 20, 1)
    assert len(set(other.tolist()) & set(drawn.tolist())) == 19
    # Not the same draw for another user, and never a vector that isn't finite.
    assert background(forward, labeled, 20, 2).tolist() != drawn.tolist()
    forward.add(int(drawn[1]), np.full(DIM, np.nan, dtype=np.float32))
    assert int(drawn[1]) not in background(forward, labeled, 20, 1).tolist()


def test_ratings_made_on_top_alone_keep_other_subjects_down(writer, vectors, embedded):
    """Every rated article is on the subject (X), liked or not for a detail
    (W); the archive also holds sport (Z), never rated."""
    w = np.eye(DIM, dtype=np.float32)[3]
    for n in range(12):
        rate(writer, embedded(unit(X + 0.3 * w + 0.01 * n * Y)), 1)
        rate(writer, embedded(unit(X - 0.3 * w + 0.01 * n * Y)), -1)
    for n in range(80):
        embedded(unit(Z + 0.01 * (n % 7) * Y))
    training = training_set(writer, vectors, 1, NOW)
    assert training is not None
    weights = fit(training.x, training.y, training.weights, training.penalty)

    def score(vector: np.ndarray) -> float:
        item_id = embedded(vector)
        x = design(
            writer,
            training.columns,
            np.array([item_id]),
            vector[None, :],
            vectors.center,
        )
        return float(1 / (1 + np.exp(-x @ weights))[0])

    assert score(X) > score(Z) + 0.2


def test_the_features_are_vector_topics_sources_title_only(writer, embedded, source):
    other = add_source(writer, "Other")
    article = embedded(X)
    with transaction(writer):
        writer.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " VALUES (?, ?, 'g', ?)",
            (article, other, db_time(NOW)),
        )
        set_texts(writer, article, content_md_z=None)
        writer.execute("UPDATE items SET content_len = NULL WHERE id = ?", (article,))
        [topic] = writer.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.77, ?) RETURNING id",
            (to_blob(np.array([0.6, 0.8, 0, 0], np.float32)),),
        ).fetchone()
    # A gone topic and an unseen source count 0.
    columns = Columns(topics=[topic, topic + 1], sources=[source, other, other + 1])

    # A zero center: the plain cosine.
    [row] = design(
        writer,
        columns,
        np.array([article]),
        X.reshape(1, DIM),
        np.zeros(DIM, np.float32),
    )

    assert row == pytest.approx([1, 0, 0, 0, 0.6, 0, 1, 1, 0, 1, 1])


def retrain_loop(db, vectors, clock=lambda: 0.0) -> tuple[RetrainLoop, Due]:
    state = State()
    state.db = db
    state.embeddings = Embeddings(vectors)
    state.retrain = Due(clock=clock)
    # Due now, as after a change.
    state.retrain.times[1] = clock()
    return RetrainLoop(state), state.retrain


@pytest.fixture
def inline(monkeypatch):
    async def inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(retrain_module, "on_embedding_thread", inline)


def scores(db) -> dict[int, tuple[float, float, int]]:
    return {
        item: (score, first, version)
        for item, score, first, version in db.execute(
            "SELECT item_id, score, first_score, model_version FROM item_scores"
            " WHERE user_id = 1"
        )
    }


def version(db) -> int | None:
    model = load_model(db, 1, DIM)
    return model.version if model else None


def test_a_retrain_rescores_and_keeps_the_first_score(
    db, writer, vectors, embedded, inline, monkeypatch
):
    # The baseline is summed a few vectors at a time (the rescore keeps its
    # own STEP).
    monkeypatch.setattr(retrain_module, "STEP", 3)
    with transaction(writer):
        writer.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.77, ?)",
            (to_blob(Y),),
        )
    labeled(embedded, writer)
    fresh = embedded(near(X, 1))
    loop, due = retrain_loop(db, vectors)

    due.times.clear()
    # At startup, every user is due a minute later.
    assert asyncio.run(loop.run_pass()).next_check == DEBOUNCE_SECONDS
    due.now(1)
    asyncio.run(loop.run_pass())

    first = scores(writer)
    assert version(writer) == 1
    assert {version for _, _, version in first.values()} == {1}
    # Liked near X, though the cold start's topic is Y.
    assert first[fresh][0] > 0.5
    meta = json.loads(
        writer.execute("SELECT meta_json FROM ranking_models").fetchone()[0]
    )
    mean = meta.pop("baseline")
    assert meta == {
        "topics": [1],
        "sources": [1],
        "labels": 20,
        "background": 1,
        "negatives": 5,
    }
    # The archive's mean row, for Why this article?: the mean vector, its
    # cosine to the topic, the source's share (all), title-only's (none, every
    # article has text), the intercept.
    finite = vectors.matrix[np.isfinite(vectors.matrix).all(axis=1)]
    assert mean[:DIM] == pytest.approx(finite.mean(axis=0).tolist(), abs=1e-6)
    whole = baseline(writer, vectors, Columns([1], [1]))
    assert mean[DIM] == pytest.approx(whole[DIM], abs=1e-6)
    assert mean[DIM + 1 :] == [1.0, 0.0, 1.0]

    labeled(embedded, writer, liked=0, disliked=3)
    loop._state.retrain.now(1)
    asyncio.run(loop.run_pass())

    again = scores(writer)
    assert version(writer) == 2
    assert again[fresh][0] != first[fresh][0]
    assert again[fresh][1] == first[fresh][1]


def test_new_articles_are_scored_with_the_model(db, writer, vectors, embedded, inline):
    labeled(embedded, writer)
    asyncio.run(retrain_loop(db, vectors)[0].run_pass())
    article = embedded(near(X, 2))

    with transaction(writer):
        score_items(writer, vectors, [article])

    score, first, version = scores(writer)[article]
    assert score == first and score > 0.5 and version == 1


def test_too_few_labels_go_back_to_cold_start(db, writer, vectors, embedded, inline):
    labeled(embedded, writer)
    loop, due = retrain_loop(db, vectors)
    asyncio.run(loop.run_pass())
    with transaction(writer):
        writer.execute("UPDATE item_state SET feedback = NULL")

    due.now(1)
    asyncio.run(loop.run_pass())

    # No topics and no 👍/👎 left: no scores at all.
    assert load_model(writer, 1, DIM) is None
    assert scores(writer) == {}


def test_a_label_change_retrains_60_s_after_the_last(
    db, writer, vectors, embedded, inline
):
    now = [100.0]
    labeled(embedded, writer)
    loop, due = retrain_loop(db, vectors, clock=lambda: now[0])
    loop._started = True
    due.times.clear()

    due.soon(1)
    now[0] += 50
    due.soon(1)
    now[0] += 50

    done = asyncio.run(loop.run_pass())

    assert load_model(writer, 1, DIM) is None
    assert done.next_check == pytest.approx(DEBOUNCE_SECONDS - 50)
    now[0] += 10
    assert asyncio.run(loop.run_pass()).next_check is None
    assert load_model(writer, 1, DIM) is not None
    assert due.times == {}


def test_constant_reading_puts_a_retrain_off_10_minutes_at_most():
    now = [100.0]
    due = Due(clock=lambda: now[0])
    due.soon(1)
    for _ in range(40):
        now[0] += 30
        due.soon(1)

    assert due.times == {1: 100 + MAX_WAIT_SECONDS}

    # The next retrain waits anew.
    due.take(1)
    due.soon(1)
    assert due.times == {1: now[0] + DEBOUNCE_SECONDS}


def test_a_reset_is_never_put_off_by_reading():
    now = [100.0]
    due = Due(clock=lambda: now[0])
    due.now(1)
    now[0] += 30
    due.soon(1)

    assert due.times == {1: 100.0}


@pytest.mark.parametrize("trained", [True, False], ids=["fit", "cold start"])
def test_a_retrain_stores_nothing_learned_before_a_reset(
    db, writer, vectors, embedded, monkeypatch, trained
):
    """The signals are erased while the fit, or the cold-start scores, are
    computed on the embedding thread."""
    labeled(embedded, writer, liked=15 if trained else 1)
    loop, due = retrain_loop(db, vectors)

    async def while_computing(function, *args):
        result = function(*args)
        with transaction(writer):
            writer.execute("UPDATE item_state SET feedback = NULL")
        due.now(1)
        return result

    for module in (retrain_module, scores_module):
        monkeypatch.setattr(module, "on_embedding_thread", while_computing)

    done = asyncio.run(loop.run_pass())

    assert version(writer) is None
    assert scores(writer) == {}
    assert done.next_check == 0


def test_nothing_runs_while_vector_features_are_paused(db, writer, vectors, embedded):
    labeled(embedded, writer)
    loop, _ = retrain_loop(db, vectors)
    loop._state.embeddings.paused = True

    asyncio.run(loop.run_pass())

    assert load_model(writer, 1, DIM) is None


def test_label_changes_make_the_retrain_due(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        item = add_item(db, source, 1)
        due = app.state.retrain
        due.times.clear()
        await asgi_get(
            app,
            f"/api/items/{item}/state",
            {**headers, "content-type": "application/json"},
            "PUT",
            json.dumps({"feedback": 1}).encode(),
        )
        after_feedback = dict(due.times)
        due.times.clear()
        await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            "PATCH",
            json.dumps({"use_reading_activity": False}).encode(),
        )
        return after_feedback, dict(due.times), due.clock()

    after_feedback, after_setting, clock = run(body)

    assert after_feedback[1] == pytest.approx(clock + DEBOUNCE_SECONDS, abs=5)
    assert after_setting[1] == pytest.approx(clock, abs=5)


def test_training_needs_5_positives_and_finite_vectors(writer, vectors, embedded):
    labeled(embedded, writer, liked=4, disliked=16)
    assert training_set(writer, vectors, 1, NOW) is None
    rate(writer, embedded(np.array([np.nan, 0, 0, 0], np.float32)), 1)
    # The broken vector's label doesn't count.
    assert training_set(writer, vectors, 1, NOW) is None
    rate(writer, embedded(X), 1)

    assert training_set(writer, vectors, 1, NOW) is not None


def test_a_failed_retrain_stays_due(db, writer, vectors, embedded, monkeypatch):
    async def fails(function, *args):
        raise MemoryError

    monkeypatch.setattr(retrain_module, "on_embedding_thread", fails)
    labeled(embedded, writer)
    loop, due = retrain_loop(db, vectors)

    with pytest.raises(MemoryError):
        asyncio.run(loop.run_pass())

    assert list(due.times) == [1]


def test_a_topic_changed_during_the_fit_retrains_again(
    db, writer, vectors, embedded, monkeypatch
):
    labeled(embedded, writer)
    loop, due = retrain_loop(db, vectors)

    async def while_fitting(function, *args):
        with transaction(writer):
            writer.execute(
                "INSERT INTO topics (user_id, name, description, keywords,"
                " threshold, prototype) VALUES (1, 'T', '', '', 0.77, ?)",
                (to_blob(X),),
            )
        return function(*args)

    monkeypatch.setattr(retrain_module, "on_embedding_thread", while_fitting)

    done = asyncio.run(loop.run_pass())

    assert version(writer) == 1
    assert list(due.times) == [1] and done.next_check == 0


def test_reading_time_teaches_only_with_reading_activity(run, app, asgi_get):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        due = app.state.retrain
        headers = {**headers, "content-type": "application/json"}

        async def send(method, path, change):
            due.times.clear()
            await asgi_get(app, path, headers, method, json.dumps(change).encode())
            return set(due.times)

        reading = f"/api/items/{item}/reading-time"
        on = await send("POST", reading, {"seconds": 30})
        await send("PATCH", "/api/settings", {"use_reading_activity": False})
        off = await send("POST", reading, {"seconds": 30})
        with transaction(db):
            [topic] = db.execute(
                "INSERT INTO topics (user_id, name, description, keywords,"
                " threshold) VALUES (1, 'T', '', '', 0.77) RETURNING id"
            ).fetchone()
        deleted = await send("DELETE", f"/api/topics/{topic}", {})
        return on, off, deleted

    assert run(body) == ({1}, set(), {1})
