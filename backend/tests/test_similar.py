# SPDX-License-Identifier: AGPL-3.0-only

"""More like this on fake vectors: the nearest visible articles, one per story,
none of the article's own story."""

import json
import math

import numpy as np
from articles import add_item, add_source, hide

from feedora.embeddings.vectors import Vectors, store
from feedora.ranking import similar

DIM = 4


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine to the first axis, the rest on the second."""
    return np.array([cosine, math.sqrt(1 - cosine**2), 0, 0], dtype=np.float32)


def embed(app, db, item_id, vector):
    store(db, item_id, vector)
    app.state.embeddings.vectors.add(item_id, vector)


def join_story(db, first, *members):
    for item_id in (first, *members):
        db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (first, item_id))


async def get(app, asgi_get, headers, item_id):
    reply = await asgi_get(app, f"/api/items/{item_id}/similar", headers)
    return reply.status, json.loads(reply.body)


def titles(found):
    return [row["title"] for row in found["items"]]


def test_the_nearest_first_one_per_story_none_of_its_own(run, app, asgi_get):
    async def body(db, headers):
        app.state.embeddings.vectors = Vectors(DIM)
        source = add_source(db, "One")
        ids = {}
        for n, (title, cosine) in enumerate(
            [
                ("Target", 1.0),
                ("Same story", 0.99),
                ("Near", 0.9),
                ("Near, same story", 0.95),
                ("Hidden", 0.97),
                ("Middle", 0.5),
                ("Far", -0.5),
            ]
        ):
            ids[title] = add_item(db, source, n, title=title)
            embed(app, db, ids[title], at_cosine(cosine))
        join_story(db, ids["Target"], ids["Same story"])
        join_story(db, ids["Near"], ids["Near, same story"])
        hide(db, ids["Hidden"])
        # Not embedded yet.
        add_item(db, source, 99, title="Waiting")
        return await get(app, asgi_get, headers, ids["Target"])

    status, found = run(body)
    assert status == 200
    # The story's nearest member stands for it.
    assert titles(found) == ["Near, same story", "Middle", "Far"]
    row = found["items"][0]
    assert row["sources"] == [{"id": 1, "title": "One", "sender": None}]
    assert row["read"] is False
    # "Near", one article of the same source, is the other article of its story.
    assert row["story_others"] == 1


def test_at_most_20_past_the_skipped_ones(run, app, asgi_get, monkeypatch):
    # Batches of 2, so that the skipped articles span several.
    monkeypatch.setattr(similar, "BATCH", 2)

    async def body(db, headers):
        app.state.embeddings.vectors = Vectors(DIM)
        source = add_source(db)
        target = add_item(db, source, 0, title="Target")
        embed(app, db, target, at_cosine(1))
        for n in range(1, 31):
            item_id = add_item(db, source, n, title=f"A{n}")
            embed(app, db, item_id, at_cosine(1 - n / 100))
            if n % 3 == 0:
                hide(db, item_id)
        return await get(app, asgi_get, headers, target)

    status, found = run(body)
    assert status == 200
    expected = [f"A{n}" for n in range(1, 31) if n % 3][:20]
    assert titles(found) == expected


def test_without_a_vector_or_while_paused_there_are_none(run, app, asgi_get):
    async def body(db, headers):
        app.state.embeddings.vectors = Vectors(DIM)
        source = add_source(db)
        target = add_item(db, source, 0)
        other = add_item(db, source, 1)
        waiting = add_item(db, source, 2)
        broken = add_item(db, source, 3)
        embed(app, db, target, at_cosine(1))
        embed(app, db, other, at_cosine(0.5))
        app.state.embeddings.vectors.add(broken, np.full(DIM, np.nan, np.float32))
        found = [
            await get(app, asgi_get, headers, waiting),
            await get(app, asgi_get, headers, broken),
            # A non-finite neighbour is left out.
            await get(app, asgi_get, headers, target),
            await get(app, asgi_get, headers, 999),
        ]
        app.state.embeddings.paused = True
        found.append(await get(app, asgi_get, headers, target))
        return other, found

    other, found = run(body)
    assert found[0] == (200, {"items": []})
    assert found[1] == (200, {"items": []})
    assert [row["id"] for row in found[2][1]["items"]] == [other]
    assert found[3][0] == 404
    assert found[4] == (200, {"items": []})


def test_the_candidates_looked_at_are_bounded(run, app, asgi_get, monkeypatch):
    monkeypatch.setattr(similar, "BATCH", 2)
    monkeypatch.setattr(similar, "MAX_BATCHES", 2)

    async def body(db, headers):
        app.state.embeddings.vectors = Vectors(DIM)
        source = add_source(db)
        target = add_item(db, source, 0, title="Target")
        embed(app, db, target, at_cosine(1))
        for n in range(1, 8):
            item_id = add_item(db, source, n, title=f"A{n}")
            embed(app, db, item_id, at_cosine(1 - n / 100))
            if n in (1, 3):
                hide(db, item_id)
        return await get(app, asgi_get, headers, target)

    status, found = run(body)
    assert status == 200
    # 4 candidates: the article itself, then A1 to A3, A1 and A3 hidden.
    assert titles(found) == ["A2"]
