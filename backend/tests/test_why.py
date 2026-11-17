"""Why this article? on fake vectors: reasons from a trained model and from
cold start, never the score."""

import json
import math

import numpy as np
from articles import NOW, add_item, add_source

from feedora.core.db import db_time
from feedora.embeddings.vectors import Vectors, store, to_blob

DIM = 4
X, Y, Z = (np.eye(DIM, dtype=np.float32)[i] for i in range(3))


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine to X, the rest on Y."""
    return np.array([cosine, math.sqrt(1 - cosine**2), 0, 0], dtype=np.float32)


def embed(app, db, item_id, vector):
    store(db, item_id, vector)
    app.state.embeddings.vectors.add(item_id, vector)


def add_topic(db, name, prototype) -> int:
    [topic_id] = db.execute(
        "INSERT INTO topics (user_id, name, description, keywords, threshold,"
        " prototype) VALUES (1, ?, '', '', 0.77, ?) RETURNING id",
        (name, to_blob(prototype)),
    ).fetchone()
    return topic_id


def rate(db, item_id, feedback):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, feedback, feedback_at)"
        " VALUES (1, ?, ?, ?)",
        (item_id, feedback, db_time(NOW)),
    )


def score(db, item_id, value=0.5):
    db.execute(
        "INSERT INTO item_scores (user_id, item_id, score, first_score, model_version)"
        " VALUES (1, ?, ?, ?, 0)",
        (item_id, value, value),
    )


def articles(app, db):
    """The article explained, at X in source One, and three others: a near
    it, b at Y and c at Z, b and c in source Two."""
    app.state.embeddings.vectors = Vectors(DIM)
    one, two = add_source(db, "One"), add_source(db, "Two")
    target = add_item(db, one, 1, title="Target")
    a = add_item(db, one, 2, title="Near")
    b = add_item(db, two, 3, title="Far")
    c = add_item(db, two, 4, title="Other")
    for item_id, vector in zip(
        (target, a, b, c), (X, at_cosine(0.9), Y, Z), strict=True
    ):
        embed(app, db, item_id, vector)
    score(db, target)
    return (one, two), (target, a, b, c)


async def why(app, asgi_get, headers, item_id):
    reply = await asgi_get(app, f"/api/items/{item_id}/why", headers)
    return reply.status, json.loads(reply.body)


def test_a_trained_model_gives_its_largest_contributions(run, app, asgi_get):
    async def body(db, headers):
        (one, two), (target, a, b, c) = articles(app, db)
        topic = add_topic(db, "Kernel", X)
        rate(db, a, 1)
        rate(db, b, 1)
        rate(db, c, -1)
        rate(db, target, 1)
        # Vector, the topic's cosine, sources One and Two, title-only,
        # intercept. Against the mean article (x = 0.475, One in half of
        # them, every one title-only): content +1.05, One -1, the topic
        # +0.525; title-only 0, left out.
        weights = np.array([2, 0, 0, 0, 1, -2, 3, 5, 0.5], dtype=np.float32)
        meta = {"topics": [topic], "sources": [one, two], "labels": 20, "negatives": 5}
        db.execute(
            "INSERT INTO ranking_models (user_id, version, weights, meta_json,"
            " trained_at) VALUES (1, 1, ?, ?, ?)",
            (weights.tobytes(), json.dumps(meta), db_time(NOW)),
        )
        return (one, topic, a, b), await why(app, asgi_get, headers, target)

    (one, topic, a, b), (status, found) = run(body)
    assert status == 200
    assert found == {
        "trained": True,
        "reasons": [
            {
                "kind": "content",
                "raises": True,
                "topic": None,
                "source": None,
                # The liked labels nearest it, itself left out.
                "articles": [{"id": a, "title": "Near"}, {"id": b, "title": "Far"}],
            },
            {
                "kind": "source",
                "raises": False,
                "topic": None,
                "source": {"id": one, "title": "One"},
                "articles": [],
            },
            {
                "kind": "topic",
                "raises": True,
                "topic": {"id": topic, "name": "Kernel"},
                "source": None,
                "articles": [],
            },
        ],
    }


def test_cold_start_gives_the_best_topic_and_the_nearest_rated(run, app, asgi_get):
    async def body(db, headers):
        _, (target, a, b, c) = articles(app, db)
        add_topic(db, "Desktop", Y)
        kernel = add_topic(db, "Kernel", X)
        rate(db, target, 1)
        rate(db, b, 1)
        rate(db, a, 1)
        rate(db, c, -1)
        return (kernel, a, c), await why(app, asgi_get, headers, target)

    (kernel, a, c), (status, found) = run(body)
    assert status == 200
    assert found == {
        "trained": False,
        "reasons": [
            {
                "kind": "topic",
                "raises": True,
                "topic": {"id": kernel, "name": "Kernel"},
                "source": None,
                "articles": [],
            },
            {
                "kind": "liked",
                "raises": True,
                "topic": None,
                "source": None,
                "articles": [{"id": a, "title": "Near"}],
            },
            {
                "kind": "disliked",
                "raises": False,
                "topic": None,
                "source": None,
                "articles": [{"id": c, "title": "Other"}],
            },
        ],
    }


def test_an_article_without_a_score_has_no_reasons(run, app, asgi_get):
    async def body(db, headers):
        _, (_, a, _, _) = articles(app, db)
        add_topic(db, "Kernel", X)
        source = add_source(db, "Three")
        waiting = add_item(db, source, 9, title="Not embedded")
        return [
            # Embedded, not scored yet.
            await why(app, asgi_get, headers, a),
            # No vector.
            await why(app, asgi_get, headers, waiting),
            await why(app, asgi_get, headers, 999),
        ]

    found = run(body)
    assert found[:2] == [(200, {"trained": False, "reasons": []})] * 2
    assert found[2][0] == 404


def test_paused_vector_features_give_no_reasons(run, app, asgi_get):
    async def body(db, headers):
        _, (target, *_) = articles(app, db)
        add_topic(db, "Kernel", X)
        app.state.embeddings.paused = True
        return await why(app, asgi_get, headers, target)

    assert run(body) == (200, {"trained": False, "reasons": []})


def test_a_reason_can_lower_the_rank_against_the_stored_mean(run, app, asgi_get):
    """Content lowering the rank is explained by the labels that aren't
    liked; only the groups that matter are given."""

    async def body(db, headers):
        _, (target, a, b, c) = articles(app, db)
        rate(db, a, 1)
        rate(db, c, -1)
        rate(db, b, -1)
        # Vector, title-only, intercept; the mean stored at training.
        weights = np.array([-2, 0, 0, 0, 3, 0], dtype=np.float32)
        meta = {
            "topics": [],
            "sources": [],
            "labels": 20,
            "negatives": 5,
            "baseline": [0.5, 0, 0, 0, 0.25, 1],
        }
        db.execute(
            "INSERT INTO ranking_models (user_id, version, weights, meta_json,"
            " trained_at) VALUES (1, 1, ?, ?, ?)",
            (weights.tobytes(), json.dumps(meta), db_time(NOW)),
        )
        return (b, c), await why(app, asgi_get, headers, target)

    (b, c), (status, found) = run(body)
    assert status == 200
    # Title-only: 3 * (1 - 0.25); content: -2 * (1 - 0.5).
    assert found["reasons"] == [
        {
            "kind": "title_only",
            "raises": True,
            "topic": None,
            "source": None,
            "articles": [],
        },
        {
            "kind": "content",
            "raises": False,
            "topic": None,
            "source": None,
            "articles": [{"id": b, "title": "Far"}, {"id": c, "title": "Other"}],
        },
    ]


def test_an_article_whose_vector_isnt_finite_has_no_reasons(run, app, asgi_get):
    async def body(db, headers):
        _, (target, *_) = articles(app, db)
        add_topic(db, "Kernel", X)
        app.state.embeddings.vectors.add(target, np.full(DIM, np.nan, np.float32))
        return await why(app, asgi_get, headers, target)

    assert run(body) == (200, {"trained": False, "reasons": []})
