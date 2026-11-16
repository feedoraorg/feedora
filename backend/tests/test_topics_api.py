"""`/api/topics` on a stub embedder: no model."""

import asyncio
import json

import numpy as np
import pytest
from articles import NOW, add_item, add_source

from feedora import app as app_module
from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import transaction
from feedora.core.jobs import Pass
from feedora.embeddings.vectors import to_blob
from feedora.topics import routes
from feedora.topics.routes import NEAR_DUPLICATE, name_key
from feedora.topics.tagging import DEFAULT_THRESHOLD

DIM = 384


def unit(*values) -> np.ndarray:
    vector = np.zeros(DIM, np.float32)
    vector[: len(values)] = values
    return vector / np.linalg.norm(vector)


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

    def __init__(self, state) -> None:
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
            DEFAULT_THRESHOLD,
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
            "Infosec": unit(NEAR_DUPLICATE + 0.001, 0.527),
            "Cooking": unit(NEAR_DUPLICATE - 0.001, 0.528),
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
