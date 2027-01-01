# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/topics` on a stub embedder: no model."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from articles import NOW, add_item, add_source, hide

from feedora import app as app_module
from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import transaction
from feedora.core.jobs import Pass
from feedora.embeddings.model import default_spec
from feedora.embeddings.vectors import store, to_blob
from feedora.topics import routes
from feedora.topics.routes import name_key

THRESHOLDS = default_spec().thresholds

DIM = 384


def unit(*values) -> np.ndarray:
    vector = np.zeros(DIM, np.float32)
    vector[: len(values)] = values
    return vector / np.linalg.norm(vector)


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine from `unit(1, 0)`."""
    return unit(cosine, (1 - cosine**2) ** 0.5)


class Stub:
    """Embeds a definition by the first word of its name."""

    def __init__(self, vectors: dict[str, np.ndarray]) -> None:
        self.vectors = vectors
        self.texts: list[str] = []

    def embed_batch(self, articles):
        self.texts.extend(title for title, _ in articles)
        return np.array(
            [self.vectors[title.split(":")[0]] for title, _ in articles], np.float32
        )


class _NoRetag:
    """The prototypes are the test's own: no retag loop computes them."""

    def __init__(self, state, on_new_prototype=None) -> None:
        pass

    async def run_pass(self) -> Pass:
        return Pass()


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "RetagLoop", _NoRetag)
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def send(app, asgi_get):
    async def send(headers, method, path, body=None):
        reply = await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return send


def prototypes(db) -> dict[str, bytes | None]:
    return dict(db.execute("SELECT name, prototype FROM topics").fetchall())


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("Sécurité", "securite", True),
        ("Open  source", " open source ", True),
        ("ÉCOLE", "école", True),
        ("Security", "Securities", False),
        # Another word with another mark, however it is stored.
        ("カキ", "カギ", False),
        ("カギ", "カキ\u3099", True),
        ("क्या", "कया", False),
        ("أمل", "امل", False),
    ],
)
def test_name_keys(one, other, same):
    assert (name_key(one) == name_key(other)) is same


def test_create_list_change_and_delete(run, send):
    async def body(db, headers):
        status, saved = await send(
            headers,
            "POST",
            "/api/topics",
            {"name": " Security ", "description": "Attacks", "keywords": "CVE"},
        )
        assert status == 201, saved
        topic_id = saved["topic"]["id"]
        assert saved == {
            "topic": {
                "id": topic_id,
                "name": "Security",
                "description": "Attacks",
                "keywords": "CVE",
            },
            # No model loaded: no check, no warning.
            "similar_to": None,
        }
        assert db.execute("SELECT threshold FROM topics").fetchone() == (
            THRESHOLDS.topic,
        )
        await send(headers, "POST", "/api/topics", {"name": "alpha"})
        status, listed = await send(headers, "GET", "/api/topics")
        assert [t["name"] for t in listed] == ["alpha", "Security"]

        # A stored prototype is dropped by an edit, so the topic retags.
        with transaction(db):
            db.execute("UPDATE topics SET prototype = x'00'")
        status, changed = await send(
            headers, "PATCH", f"/api/topics/{topic_id}", {"keywords": "CVE, exploit"}
        )
        assert status == 200, changed
        assert changed["topic"]["description"] == "Attacks"
        assert prototypes(db) == {"Security": None, "alpha": b"\x00"}
        # Saving the same text keeps it.
        with transaction(db):
            db.execute("UPDATE topics SET prototype = x'00'")
        await send(headers, "PATCH", f"/api/topics/{topic_id}", {"name": "Security"})
        assert prototypes(db)["Security"] == b"\x00"

        assert (await send(headers, "DELETE", f"/api/topics/{topic_id}"))[0] == 204
        status, listed = await send(headers, "GET", "/api/topics")
        assert [t["name"] for t in listed] == ["alpha"]

    run(body)


def test_deleting_a_topic_keeps_its_articles(run, send):
    async def body(db, headers):
        _, saved = await send(headers, "POST", "/api/topics", {"name": "Security"})
        topic_id = saved["topic"]["id"]
        item = add_item(db, add_source(db), 1)
        with transaction(db):
            db.execute(
                "INSERT INTO item_topics (item_id, topic_id, source)"
                " VALUES (?, ?, 'user')",
                (item, topic_id),
            )
        await send(headers, "DELETE", f"/api/topics/{topic_id}")
        assert db.execute("SELECT count(*) FROM item_topics").fetchone() == (0,)
        assert db.execute("SELECT 1 FROM items WHERE id = ?", (item,)).fetchone()

    run(body)


def test_an_equal_name_is_refused(run, send):
    async def body(db, headers):
        _, saved = await send(headers, "POST", "/api/topics", {"name": "Sécurité"})
        status, problem = await send(
            headers, "POST", "/api/topics", {"name": "SECURITE"}
        )
        assert (status, problem["code"]) == (409, "topic_name_taken")
        _, other = await send(headers, "POST", "/api/topics", {"name": "Privacy"})
        status, problem = await send(
            headers,
            "PATCH",
            f"/api/topics/{other['topic']['id']}",
            {"name": "sécurité"},
        )
        assert (status, problem["code"]) == (409, "topic_name_taken")
        # Its own name, in another case, is no conflict.
        status, _ = await send(
            headers,
            "PATCH",
            f"/api/topics/{saved['topic']['id']}",
            {"name": "SÉCURITÉ"},
        )
        assert status == 200

    run(body)


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {"name": "A", "description": "x" * 1001},
        {"name": "A", "keywords": "x" * 501},
        {"name": "A", "threshold": 0.5},
    ],
)
def test_invalid_topics_are_refused(run, send, body):
    async def check(db, headers):
        return await send(headers, "POST", "/api/topics", body)

    status, _ = run(check)
    assert status == 422


def test_unknown_topics_and_null_fields(run, send):
    async def body(db, headers):
        missing = [
            (await send(headers, method, "/api/topics/99", change))[0]
            for method, change in (("PATCH", {"name": "A"}), ("DELETE", None))
        ]
        _, saved = await send(headers, "POST", "/api/topics", {"name": "A"})
        status, _ = await send(
            headers, "PATCH", f"/api/topics/{saved['topic']['id']}", {"name": None}
        )
        return missing, status

    assert run(body) == ([404, 404], 422)


def test_a_near_duplicate_is_saved_with_a_warning(app, run, send):
    stub = Stub(
        {
            "Security": unit(1, 0),
            "Infosec": at_cosine(THRESHOLDS.close_topic + 0.001),
            "Cooking": at_cosine(THRESHOLDS.close_topic - 0.001),
        }
    )

    async def body(db, headers):
        app.state.embeddings.embedder = stub
        _, security = await send(headers, "POST", "/api/topics", {"name": "Security"})
        # Only a topic with a prototype counts: the retag loop stores it.
        with transaction(db):
            db.execute("UPDATE topics SET prototype = ?", (to_blob(unit(1, 0)),))
        status, near = await send(headers, "POST", "/api/topics", {"name": "Infosec"})
        assert status == 201
        assert near["similar_to"] == {"id": security["topic"]["id"], "name": "Security"}
        _, far = await send(headers, "POST", "/api/topics", {"name": "Cooking"})
        assert far["similar_to"] is None
        # Editing a topic never compares it with itself.
        _, edited = await send(
            headers,
            "PATCH",
            f"/api/topics/{security['topic']['id']}",
            {"description": "Attacks"},
        )
        assert edited["similar_to"] is None
        assert stub.texts[-1] == "Security: Attacks"

    run(body)


def test_the_warning_compares_centered_prototypes(app, run, send):
    # Every vector shares a large common direction, as Granite's do: plainly
    # any two topics are about 0.9 apart, centered only a near-duplicate is.
    common = unit(1)
    sport, climate = unit(0.95, 0.3), unit(0.95, 0, 0.3)
    football = unit(0.95, 0.28, 0.09)
    assert float(np.dot(sport, climate)) > 0.9
    stub = Stub({"Climate": climate, "Football": football})

    async def body(db, headers):
        vectors = app.state.embeddings.vectors
        offsets = (unit(0, 1), unit(0, -1), unit(0, 0, 1), unit(0, 0, -1))
        for item_id, offset in enumerate(offsets, 1):
            vectors.add(item_id, (0.95 * common + 0.3 * offset).astype(np.float32))
        app.state.embeddings.embedder = stub
        _, saved = await send(headers, "POST", "/api/topics", {"name": "Sport"})
        with transaction(db):
            db.execute("UPDATE topics SET prototype = ?", (to_blob(sport),))
        _, unrelated = await send(headers, "POST", "/api/topics", {"name": "Climate"})
        _, near = await send(headers, "POST", "/api/topics", {"name": "Football"})
        return saved["topic"]["id"], unrelated["similar_to"], near["similar_to"]

    sport_id, unrelated, near = run(body)
    assert unrelated is None
    assert near == {"id": sport_id, "name": "Sport"}


def test_saving_wakes_the_retag_loop(app, run, send, monkeypatch):
    async def body(db, headers):
        woken = []
        monkeypatch.setattr(app.state.jobs, "wake", woken.append)
        _, saved = await send(headers, "POST", "/api/topics", {"name": "A"})
        await send(
            headers, "PATCH", f"/api/topics/{saved['topic']['id']}", {"name": "B"}
        )
        return woken

    assert run(body) == ["retag", "retag"]


def test_another_users_topics_are_out_of_reach(run, send):
    async def body(db, headers):
        app_user = db.execute("SELECT id FROM users").fetchone()[0]
        with transaction(db):
            create_account(db, "Other", "hash", "user", NOW)
            [other] = db.execute(
                "INSERT INTO topics (user_id, name, description, keywords, threshold,"
                " prototype) SELECT id, 'Security', '', '', 0.77, ? FROM users"
                " WHERE id != ? RETURNING id",
                (to_blob(unit(1, 0)), app_user),
            ).fetchone()
        statuses = [
            (await send(headers, method, f"/api/topics/{other}", change))[0]
            for method, change in (("PATCH", {"name": "Mine"}), ("DELETE", None))
        ]
        _, listed = await send(headers, "GET", "/api/topics")
        # Its name is free for this user.
        status, saved = await send(headers, "POST", "/api/topics", {"name": "Security"})
        assert db.execute(
            "SELECT name FROM topics WHERE id = ?", (other,)
        ).fetchone() == ("Security",)
        return statuses, listed, status, saved["similar_to"]

    assert run(body) == ([404, 404], [], 201, None)


def test_deleting_a_topic_removes_its_examples(run, send):
    async def body(db, headers):
        _, saved = await send(headers, "POST", "/api/topics", {"name": "A"})
        source = add_source(db)
        items = [add_item(db, source, n) for n in (1, 2)]
        with transaction(db):
            db.executemany(
                "INSERT INTO topic_examples (topic_id, item_id, positive)"
                " VALUES (?, ?, ?)",
                [
                    (saved["topic"]["id"], items[0], 1),
                    (saved["topic"]["id"], items[1], 0),
                ],
            )
        await send(headers, "DELETE", f"/api/topics/{saved['topic']['id']}")
        return db.execute("SELECT count(*) FROM topic_examples").fetchone()

    assert run(body) == (0,)


@pytest.mark.parametrize("why", ["paused", "fails"])
def test_without_a_usable_model_the_topic_saves_without_warning(app, run, send, why):
    stub = Stub({})

    async def body(db, headers):
        app.state.embeddings.embedder = stub
        app.state.embeddings.paused = why == "paused"
        with transaction(db):
            db.execute(
                "INSERT INTO topics (user_id, name, description, keywords, threshold,"
                " prototype) SELECT id, 'Other', '', '', 0.77, ? FROM users",
                (to_blob(unit(1, 0)),),
            )
        return await send(headers, "POST", "/api/topics", {"name": "Security"})

    status, saved = run(body)
    assert (status, saved["similar_to"]) == (201, None)
    # Paused: not even tried. Failing: the stub knows no definition.
    assert stub.texts == ([] if why == "paused" else ["Security"])


def test_an_edit_keeps_the_prototype_only_when_no_text_changes(run, send):
    async def body(db, headers):
        fields = {"name": "Security", "description": "Attacks", "keywords": "CVE"}
        _, saved = await send(headers, "POST", "/api/topics", fields)
        path = f"/api/topics/{saved['topic']['id']}"
        kept = []
        for change in (fields, {"name": "security"}):
            with transaction(db):
                db.execute("UPDATE topics SET prototype = x'00'")
            await send(headers, "PATCH", path, change)
            kept.append(prototypes(db)["Security" if change is fields else "security"])
        return kept

    assert run(body) == [b"\x00", None]


def test_an_edit_saved_while_embedding_is_kept(app, run, send, monkeypatch):
    async def inline(function, *args):
        return function(*args)

    # On the event loop, so the stub may write to the database.
    monkeypatch.setattr(routes, "on_embedding_thread", inline)

    async def body(db, headers):
        _, saved = await send(headers, "POST", "/api/topics", {"name": "Security"})
        topic_id = saved["topic"]["id"]

        class Meanwhile(Stub):
            def embed_batch(self, articles):
                # Another edit lands while this one is embedded.
                with transaction(db):
                    db.execute("UPDATE topics SET description = 'Attacks'")
                return super().embed_batch(articles)

        app.state.embeddings.embedder = Meanwhile({"Security": unit(1, 0)})
        _, changed = await send(
            headers, "PATCH", f"/api/topics/{topic_id}", {"keywords": "CVE"}
        )
        return changed["topic"], db.execute(
            "SELECT description, keywords FROM topics"
        ).fetchone()

    topic, row = run(body)
    assert row == ("Attacks", "CVE")
    assert (topic["description"], topic["keywords"]) == ("Attacks", "CVE")


async def topic(send, headers, name="Security", **fields):
    status, saved = await send(headers, "POST", "/api/topics", {"name": name, **fields})
    assert status == 201, saved
    return saved["topic"]["id"]


def item_topics(db) -> tuple[list[tuple], list[tuple]]:
    """(item, topic, source) of every tag, (item, topic, positive) of every
    example."""
    return (
        db.execute(
            "SELECT item_id, topic_id, source FROM item_topics ORDER BY 1, 2"
        ).fetchall(),
        db.execute(
            "SELECT item_id, topic_id, positive FROM topic_examples ORDER BY 1, 2"
        ).fetchall(),
    )


def test_adding_and_removing_a_topic_on_an_article(app, run, send, monkeypatch):
    async def body(db, headers):
        woken = []
        monkeypatch.setattr(app.state.jobs, "wake", woken.append)
        security = await topic(send, headers)
        privacy = await topic(send, headers, "Privacy")
        item = add_item(db, add_source(db), 1)
        with transaction(db):
            db.execute(
                "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
                " VALUES (?, ?, 0.8, 'model')",
                (item, privacy),
            )
        path = f"/api/items/{item}/topics"
        status, added = await send(
            headers, "PUT", path, {"topic_id": security, "belongs": True}
        )
        assert status == 200, added
        assert added == [
            {"id": privacy, "name": "Privacy", "by_user": False},
            {"id": security, "name": "Security", "by_user": True},
        ]
        _, removed = await send(
            headers, "PUT", path, {"topic_id": privacy, "belongs": False}
        )
        assert removed == [{"id": security, "name": "Security", "by_user": True}]
        # The reader's article lists them too.
        _, article = await send(headers, "GET", f"/api/items/{item}")
        assert article["topics"] == removed
        assert item_topics(db) == (
            [(item, security, "user")],
            [(item, security, 1), (item, privacy, 0)],
        )
        assert woken[-2:] == ["retag", "retag"]

    run(body)


def test_choosing_an_unknown_topic_or_article(run, send):
    async def body(db, headers):
        with transaction(db):
            create_account(db, "Other", "hash", "user", NOW)
            [others] = db.execute(
                "INSERT INTO topics (user_id, name, description, keywords, threshold)"
                " SELECT max(id), 'Theirs', '', '', 0.77 FROM users RETURNING id"
            ).fetchone()
        mine = await topic(send, headers)
        item = add_item(db, add_source(db), 1)
        return [
            (await send(headers, "PUT", path, {"topic_id": t, "belongs": True}))[0]
            for path, t in (
                ("/api/items/999/topics", mine),
                (f"/api/items/{item}/topics", 999),
                (f"/api/items/{item}/topics", others),
            )
        ], item_topics(db)

    assert run(body) == ([404, 404, 404], ([], []))


def test_preview_rows_are_saved_as_examples_with_the_topic(run, send):
    async def body(db, headers):
        source = add_source(db)
        yes, no, other = (add_item(db, source, n) for n in (1, 2, 3))
        examples = [
            {"item_id": yes, "belongs": True},
            {"item_id": no, "belongs": False},
        ]
        created = await topic(send, headers, examples=examples)
        saved = item_topics(db)
        status, problem = await send(
            headers,
            "PATCH",
            f"/api/topics/{created}",
            {
                "name": "Renamed",
                "examples": [
                    {"item_id": other, "belongs": True},
                    {"item_id": 999, "belongs": True},
                ],
            },
        )
        # An unknown article refuses the whole edit.
        assert (status, problem["code"]) == (404, "not_found")
        assert db.execute("SELECT name FROM topics").fetchone() == ("Security",)
        await send(
            headers,
            "PATCH",
            f"/api/topics/{created}",
            {"examples": [{"item_id": no, "belongs": True}]},
        )
        return created, (yes, no), saved, item_topics(db)

    created, (yes, no), saved, after = run(body)
    assert saved == ([(yes, created, "user")], [(yes, created, 1), (no, created, 0)])
    assert after == (
        [(yes, created, "user"), (no, created, "user")],
        [(yes, created, 1), (no, created, 1)],
    )


def test_the_preview_lists_the_best_recent_matches(app, run, send):
    stub = Stub({"Security": unit(1, 0)})

    async def body(db, headers):
        status, problem = await send(
            headers, "POST", "/api/topics/preview", {"name": "Security"}
        )
        assert (status, problem["code"]) == (409, "model_not_ready")
        app.state.embeddings.embedder = stub
        vectors = app.state.embeddings.vectors
        source = add_source(db, "Feed")
        now = datetime.now(UTC)
        ids = {}
        for n, (cosine, seen) in enumerate(
            [
                (0.5, now),
                (0.9, now),
                (0.99, now - timedelta(days=31)),
                (0.7, now - timedelta(days=29)),
                (0.95, now),
            ]
        ):
            ids[cosine] = add_item(db, source, n, seen=seen)
            embed(db, vectors, ids[cosine], unit(cosine, (1 - cosine**2) ** 0.5))
        hide(db, ids[0.95])
        # Its row shows the publisher's date, as every row does.
        db.execute(
            "UPDATE items SET published_at = '2026-11-01T08:00:00Z' WHERE id = ?",
            (ids[0.9],),
        )
        # A new feed's back catalog: arrived now, published 31 days ago.
        archive = add_item(db, source, 5, seen=now, published=now - timedelta(days=31))
        embed(db, vectors, archive, unit(0.98, (1 - 0.98**2) ** 0.5))
        for n in range(30):
            embed(
                db, vectors, add_item(db, source, 100 + n, seen=now), unit(0.1, 0.995)
            )
        # Its vector is no longer stored (a new text): the matrix's is stale.
        stale = add_item(db, source, 200, seen=now)
        vectors.add(stale, unit(1, 0))
        status, answer = await send(
            headers, "POST", "/api/topics/preview", {"name": "Security"}
        )
        assert status == 200, answer
        rows = answer["rows"]
        assert len(rows) == 20
        assert [r["id"] for r in rows[:3]] == [ids[0.9], ids[0.7], ids[0.5]]
        assert rows[0]["sources"] == [{"id": source, "title": "Feed"}]
        assert rows[0]["title"] == "A1"
        assert rows[0]["published_at"] == "2026-11-01T08:00:00Z"
        assert rows[1]["published_at"] is None
        assert stale not in [r["id"] for r in rows]

        class Failing:
            def embed_batch(self, articles):
                raise RuntimeError("model")

        app.state.embeddings.embedder = Failing()
        status, problem = await send(
            headers, "POST", "/api/topics/preview", {"name": "Security"}
        )
        assert (status, problem["code"]) == (503, "embedding_failed")

    run(body)


@pytest.mark.usefixtures("uncentered")
def test_the_preview_counts_what_the_topic_would_tag(app, run, send):
    stub = Stub({"Security": unit(1, 0)})

    async def body(db, headers):
        app.state.embeddings.embedder = stub
        vectors = app.state.embeddings.vectors
        source = add_source(db, "Feed")
        now = datetime.now(UTC)
        # Reaching 0.25: three recent ones; one too old, one hidden.
        items = []
        for n, (cosine, seen) in enumerate(
            [
                (0.9, now),
                (0.5, now),
                (0.26, now - timedelta(days=29)),
                (0.24, now),
                (0.9, now - timedelta(days=31)),
            ]
        ):
            items.append(add_item(db, source, n, seen=seen))
            embed(db, vectors, items[-1], unit(cosine, (1 - cosine**2) ** 0.5))
        hidden = add_item(db, source, 9)
        embed(db, vectors, hidden, unit(0.1, 0.995))
        hide(db, hidden)

        status, answer = await send(
            headers, "POST", "/api/topics/preview", {"name": "Security"}
        )
        assert status == 200, answer
        assert (answer["tagged"], answer["threshold"]) == (3, THRESHOLDS.topic)
        assert [row["tagged"] for row in answer["rows"]] == [True] * 3 + [False]

        # Editing a topic: the threshold its examples set, not the stored one,
        # and never an article it removed.
        with transaction(db):
            [topic] = db.execute(
                "INSERT INTO topics (user_id, name, description, keywords, threshold)"
                " VALUES (1, 'Security', '', '', 0.6) RETURNING id"
            ).fetchone()
            db.execute(
                "INSERT INTO topic_examples (topic_id, item_id, positive)"
                " VALUES (?, ?, 0)",
                (topic, items[0]),
            )
        status, answer = await send(
            headers,
            "POST",
            "/api/topics/preview",
            {"name": "Security", "topic_id": topic},
        )
        assert (answer["tagged"], answer["threshold"]) == (2, THRESHOLDS.topic)
        assert [row["tagged"] for row in answer["rows"]] == [False, True, True, False]
        # Not another user's, or a topic gone.
        status, problem = await send(
            headers,
            "POST",
            "/api/topics/preview",
            {"name": "Security", "topic_id": topic + 1},
        )
        assert (status, problem["code"]) == (404, "not_found")

    run(body)


def embed(db, vectors, item_id, vector) -> None:
    with transaction(db):
        store(db, item_id, vector)
    vectors.add(item_id, vector)


def test_an_article_marked_twice_is_refused(run, send):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        examples = [
            {"item_id": item, "belongs": True},
            {"item_id": item, "belongs": False},
        ]
        status, _ = await send(
            headers, "POST", "/api/topics", {"name": "A", "examples": examples}
        )
        return status, item_topics(db)

    assert run(body) == (422, ([], []))


def test_the_preview_lists_included_articles_at_their_place(app, run, send):
    stub = Stub({"Security": unit(1, 0)})

    async def body(db, headers):
        app.state.embeddings.embedder = stub
        vectors = app.state.embeddings.vectors
        source = add_source(db, "Feed")
        now = datetime.now(UTC)
        best = []
        for n in range(25):
            best.append(add_item(db, source, n, seen=now))
            embed(db, vectors, best[-1], unit(0.9, 0.436))
        # Older than 30 days, and far: neither would be listed.
        old = add_item(db, source, 50, seen=now - timedelta(days=40))
        embed(db, vectors, old, unit(1, 0))
        far = add_item(db, source, 51, seen=now)
        embed(db, vectors, far, unit(0.1, 0.995))
        no_vector = add_item(db, source, 52, seen=now)
        hidden = add_item(db, source, 53, seen=now)
        embed(db, vectors, hidden, unit(0.1, 0.995))
        with transaction(db):
            db.execute(
                "UPDATE items SET hidden_at = '2026-11-22T00:00:00Z' WHERE id = ?",
                (hidden,),
            )
        plain = await send(headers, "POST", "/api/topics/preview", {"name": "Security"})
        status, answer = await send(
            headers,
            "POST",
            "/api/topics/preview",
            {"name": "Security", "include": [far, no_vector, old, far, hidden, 999]},
        )
        too_many = await send(
            headers,
            "POST",
            "/api/topics/preview",
            {"name": "Security", "include": list(range(1, 10))},
        )
        return plain[1], status, answer, too_many[0], (old, far, no_vector)

    plain, status, answer, too_many, (old, far, no_vector) = run(body)
    assert status == 200
    ids = [row["id"] for row in answer["rows"]]
    assert len(ids) == 23 and ids[0] == old
    assert ids[-2:] == [far, no_vector]
    assert answer["rows"][0]["tagged"] and not answer["rows"][-1]["tagged"]
    # The count stays that of the last 30 days.
    assert answer["tagged"] == plain["tagged"] == 25
    assert too_many == 422


def add_suggestion(db, user_id=1, status="pending"):
    with transaction(db):
        [suggestion_id] = db.execute(
            "INSERT INTO topic_suggestions (user_id, name, description, keywords,"
            " examples_json, status, automatic, created_at)"
            " VALUES (?, 'Security', '', '', '[]', ?, 0, '2026-11-22T00:00:00Z')"
            " RETURNING id",
            (user_id, status),
        ).fetchone()
    return suggestion_id


def suggestions(db):
    return db.execute("SELECT id FROM topic_suggestions").fetchall()


def test_a_topic_made_from_a_suggestion_deletes_it(run, send):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        suggestion = add_suggestion(db)
        created = await topic(
            send,
            headers,
            suggestion_id=suggestion,
            examples=[{"item_id": item, "belongs": True}],
        )
        return created, item, suggestions(db), item_topics(db)

    created, item, left, (_, examples) = run(body)
    assert left == [] and examples == [(item, created, 1)]


def test_a_refused_topic_keeps_its_suggestion(run, send):
    async def body(db, headers):
        with transaction(db):
            db.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at)"
                " VALUES (2, 'b', 'x', 'user', '2026-11-01T00:00:00Z')"
            )
        await topic(send, headers, "SECURITY")
        mine = add_suggestion(db)
        taken = await send(
            headers, "POST", "/api/topics", {"name": "Security", "suggestion_id": mine}
        )
        dismissed = add_suggestion(db, status="dismissed")
        theirs = add_suggestion(db, user_id=2)
        refused = [
            await send(
                headers, "POST", "/api/topics", {"name": "Other", "suggestion_id": n}
            )
            for n in (dismissed, theirs, 999)
        ]
        return taken, refused, suggestions(db), mine, prototypes(db)

    taken, refused, left, mine, topics = run(body)
    assert taken[0] == 409 and taken[1]["code"] == "topic_name_taken"
    assert [(s, p["code"]) for s, p in refused] == [(404, "not_found")] * 3
    assert (mine,) in left and list(topics) == ["SECURITY"]
