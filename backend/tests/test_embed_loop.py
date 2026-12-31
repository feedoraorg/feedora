# SPDX-License-Identifier: AGPL-3.0-only

"""The embed loop on a stub embedder and fake vectors: no model in CI."""

import asyncio
import hashlib
import sqlite3
from datetime import timedelta

import httpx2
import numpy as np
import pytest
from articles import NOW, add_item, add_source, hide
from starlette.datastructures import State

from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import start_database, transaction
from feedora.core.http import Fetcher, FetchError
from feedora.embeddings import download
from feedora.embeddings import loop as loop_module
from feedora.embeddings.loop import EMBED_JOB, PER_PASS, EmbedLoop
from feedora.embeddings.model import DEFAULT_MODEL_TOML
from feedora.embeddings.state import (
    current_fingerprint,
    start_embeddings,
    store_fingerprint,
    stored_fingerprint,
)
from feedora.embeddings.vectors import to_blob
from feedora.items.texts import Text, write_text
from feedora.stories.matching import join_story

DIM = 4


class Stub:
    """Embeds each article as a vector of its position in all calls, and keeps
    what it was given."""

    def __init__(self, during=None) -> None:
        self.inputs: list[tuple[str, str | None]] = []
        self.during = during

    def embed_batch(self, articles):
        if self.during:
            self.during()
        start = len(self.inputs)
        self.inputs.extend(articles)
        return np.array(
            [[n, 0, 0, 0] for n in range(start, len(self.inputs))], dtype=np.float32
        ).reshape(-1, DIM)

    def embed_query(self, text):
        raise AssertionError("no search here")


@pytest.fixture(autouse=True)
def on_the_loop(monkeypatch):
    """The embedding thread's work runs inline, so a stub may touch the
    database."""

    async def inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(loop_module, "on_embedding_thread", inline)


@pytest.fixture
def model(tmp_path):
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "model.onnx").write_bytes(b"model one")
    (folder / "tokenizer.json").write_bytes(b"{}")
    (folder / "feedora-model.toml").write_text(
        DEFAULT_MODEL_TOML.read_text().replace("dimension = 384", f"dimension = {DIM}")
    )
    return folder


@pytest.fixture
def state(tmp_path, model):
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
            "FEEDORA_EMBEDDING_MODEL": str(model),
        }
    )
    db = start_database(config.data_dir)
    state = State()
    state.config, state.db, state.fetcher = config, db, None
    state.embeddings = start_embeddings(db.writer, config)
    yield state
    db.close()


def extracted(db, source_id, n, text="Some text"):
    item_id = add_item(db, source_id, n)
    with transaction(db):
        write_text(db, item_id, f"A{n}", Text("page" if text else "none", text), False)
    return item_id


def run(state, stub, passes=1):
    loop = EmbedLoop(state, load=lambda folder, spec: stub)

    async def body():
        return [await loop.run_pass() for _ in range(passes)]

    return asyncio.run(body())


def stored(db) -> list[int]:
    return [i for [i] in db.execute("SELECT item_id FROM embeddings ORDER BY 1")]


def test_embeds_visible_extracted_articles_newest_first_in_batches(state):
    db = state.db.writer
    source_id = add_source(db)
    articles = [extracted(db, source_id, n) for n in range(PER_PASS + 2)]
    add_item(db, source_id, 100)  # not extracted yet
    hide(db, extracted(db, source_id, 101))
    removed = extracted(db, source_id, 102)
    db.execute(
        "UPDATE items SET text_removed_at = '2026-11-01T10:00:00Z' WHERE id = ?",
        (removed,),
    )
    stub = Stub()

    [first, second, third] = run(state, stub, passes=3)

    assert (first.backlog, first.next_check) == (2, 0)
    assert (second.backlog, second.next_check) == (0, None)
    assert third.backlog == 0
    assert stored(db) == sorted(articles)
    # Newest first: the same first-seen time, so the highest id first.
    assert [title for title, _ in stub.inputs] == [
        f"A{n}" for n in reversed(range(PER_PASS + 2))
    ]
    assert stub.inputs[0][1] == "Some text"
    vectors = state.embeddings.vectors
    assert sorted(vectors.ids.tolist()) == sorted(articles)
    newest = articles[-1]
    assert vectors.get(newest).tolist() == [0, 0, 0, 0]
    [blob] = db.execute(
        "SELECT vec FROM embeddings WHERE item_id = ?", (newest,)
    ).fetchone()
    assert np.frombuffer(blob, "<f4").tolist() == [0, 0, 0, 0]


def test_the_end_of_a_scored_cycle_is_announced_once(state):
    db = state.db.writer
    source_id = add_source(db)
    for n in range(PER_PASS + 2):
        extracted(db, source_id, n)
    scored = []
    loop = EmbedLoop(
        state, load=lambda folder, spec: Stub(), on_scored=lambda: scored.append(1)
    )

    async def passes(count):
        return [await loop.run_pass() for _ in range(count)]

    asyncio.run(passes(1))
    # Articles left: the cycle goes on.
    assert scored == []
    asyncio.run(passes(3))
    # Nothing new scored since: announced once.
    assert scored == [1]


def test_users_whose_labeled_articles_get_a_vector_are_due_after_the_backlog(
    state,
):
    db = state.db.writer
    with transaction(db):
        for name in ("Reader", "Other", "Quiet"):
            create_account(db, name, "hash", "admin", NOW)
    source_id = add_source(db)
    articles = [extracted(db, source_id, n) for n in range(PER_PASS + 2)]
    with transaction(db):
        # The oldest, embedded in the second pass; a 👎, an AI action and
        # reading time all count.
        db.execute(
            "INSERT INTO item_state (user_id, item_id, feedback, feedback_at)"
            " VALUES (1, ?, -1, '2026-11-01T10:00:00Z')",
            (articles[0],),
        )
        db.execute(
            "INSERT INTO item_state (user_id, item_id, ai_action_at)"
            " VALUES (2, ?, '2026-11-01T10:00:00Z')",
            (articles[1],),
        )
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_seconds) VALUES (1, ?, 40)",
            (articles[-1],),
        )
        # Read without a signal: nothing to learn.
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at)"
            " VALUES (3, ?, '2026-11-01T10:00:00Z')",
            (articles[2],),
        )
    due = []
    loop = EmbedLoop(
        state, load=lambda folder, spec: Stub(), on_labels_embedded=due.append
    )

    async def passes(count):
        return [await loop.run_pass() for _ in range(count)]

    asyncio.run(passes(1))
    # Articles left: a retrain now would miss the rest.
    assert due == []
    asyncio.run(passes(3))
    # Once, when nothing is left.
    assert sorted(due) == [1, 2]


def test_a_cycle_of_unlabeled_articles_makes_nobody_due(state):
    db = state.db.writer
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
    source_id = add_source(db)
    labeled = extracted(db, source_id, 1)
    with transaction(db):
        db.execute(
            "INSERT INTO item_state (user_id, item_id, feedback, feedback_at)"
            " VALUES (1, ?, 1, '2026-11-01T10:00:00Z')",
            (labeled,),
        )
    due = []
    loop = EmbedLoop(
        state, load=lambda folder, spec: Stub(), on_labels_embedded=due.append
    )

    async def passes(count):
        return [await loop.run_pass() for _ in range(count)]

    asyncio.run(passes(2))
    assert due == [1]
    extracted(db, source_id, 2)
    asyncio.run(passes(2))
    assert due == [1]


def test_a_title_only_article_embeds_its_title(state):
    db = state.db.writer
    extracted(db, add_source(db), 1, text=None)
    stub = Stub()

    run(state, stub)

    assert stub.inputs == [("A1", None)]


def test_a_new_text_deletes_the_vector_and_is_embedded_again(state):
    db = state.db.writer
    item_id = extracted(db, add_source(db), 1)
    stub = Stub()
    run(state, stub)
    assert stored(db) == [item_id]

    with transaction(db):
        write_text(db, item_id, "A1", Text("feed", "Another text"), False)
    assert stored(db) == []
    run(state, stub)

    assert stub.inputs[-1] == ("A1", "Another text")
    assert state.embeddings.vectors.get(item_id).tolist() == [1, 0, 0, 0]


def test_a_text_changed_while_embedding_is_not_stored(state):
    db = state.db.writer
    item_id = extracted(db, add_source(db), 1)

    def change():
        with transaction(db):
            write_text(db, item_id, "A1", Text("feed", "Changed"), False)

    run(state, Stub(during=change))

    assert stored(db) == []
    assert item_id not in state.embeddings.vectors


def test_vectors_of_deleted_articles_leave_the_matrix(state):
    db = state.db.writer
    source_id = add_source(db)
    item_id = extracted(db, source_id, 1)
    stub = Stub()
    run(state, stub)
    with transaction(db):
        db.execute("DELETE FROM items WHERE id = ?", (item_id,))

    run(state, stub)

    assert item_id not in state.embeddings.vectors


def test_nothing_is_embedded_while_the_model_changed(state):
    db = state.db.writer
    extracted(db, add_source(db), 1)
    state.embeddings.paused = True
    loaded = []

    loop = EmbedLoop(state, load=lambda folder, spec: loaded.append(1) or Stub())
    done = asyncio.run(loop.run_pass())

    assert (done.backlog, loaded, stored(db)) == (0, [], [])


def test_a_model_that_differs_from_the_vectors_pauses_at_first_use(state, model):
    db = state.db.writer
    item_id = extracted(db, add_source(db), 1)
    with transaction(db):
        db.execute("INSERT INTO embeddings VALUES (?, ?)", (item_id, b"\0" * 16))
        db.execute(
            "UPDATE settings SET value_json = '\"other\"'"
            " WHERE key = 'embedding_fingerprint'"
        )
    extracted(db, 1, 2)

    run(state, Stub())

    assert state.embeddings.paused
    assert stored(db) == [item_id]


def test_a_fingerprint_stored_meanwhile_stops_the_writes(state):
    db = state.db.writer
    extracted(db, add_source(db), 1)

    def reset_for_another_model():
        with transaction(db):
            db.execute(
                "UPDATE settings SET value_json = '\"other\"'"
                " WHERE key = 'embedding_fingerprint'"
            )

    run(state, Stub(during=reset_for_another_model))

    assert stored(db) == []
    assert state.embeddings.paused
    assert stored_fingerprint(db) == "other"


def test_the_first_pass_stores_the_model_fingerprint(state, model):
    db = state.db.writer
    with transaction(db):
        db.execute("DELETE FROM settings WHERE key = 'embedding_fingerprint'")
    stub = Stub()
    loaded = []
    loop = EmbedLoop(state, load=lambda folder, spec: loaded.append(folder) or stub)
    # No article yet: the model waits.
    asyncio.run(loop.run_pass())
    assert (loaded, stored_fingerprint(db)) == ([], None)

    extracted(db, add_source(db), 1)
    asyncio.run(loop.run_pass())
    asyncio.run(loop.run_pass())

    assert loaded == [model]

    assert stored_fingerprint(db) == current_fingerprint(state.config)


def test_the_app_runs_the_loop_with_a_backoff(tmp_path):
    app = create_app(
        load_config(
            {
                "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
                "FEEDORA_DATA_DIR": str(tmp_path),
            }
        )
    )

    async def body():
        async with app.router.lifespan_context(app):
            [job] = [j for j in app.state.jobs.jobs if j.name == EMBED_JOB]
            return job._retry_after_error, job._max_retry_after_error

    assert asyncio.run(body()) == (60.0, 6 * 60 * 60.0)


def test_after_reset_feedora_embedding_goes_on(state):
    db = state.db.writer
    source_id = add_source(db)
    extracted(db, source_id, 1)
    stub = Stub()
    loop = EmbedLoop(state, load=lambda folder, spec: stub)
    asyncio.run(loop.run_pass())
    # What Reset Feedora leaves: an empty database, no stored fingerprint.
    with transaction(db):
        db.execute("DELETE FROM items")
        db.execute("DELETE FROM settings")
    state.embeddings.forget()
    item_id = extracted(db, add_source(db), 2)

    asyncio.run(loop.run_pass())

    assert not state.embeddings.paused
    assert stored(db) == [item_id]
    assert stored_fingerprint(db) is not None


def test_an_article_the_model_fails_on_doesnt_hold_back_the_others(state, caplog):
    db = state.db.writer
    source_id = add_source(db)
    good = extracted(db, source_id, 1)
    bad = extracted(db, source_id, 2, text="poison")

    class Picky(Stub):
        def embed_batch(self, articles):
            if any(text == "poison" for _, text in articles):
                raise RuntimeError("model failed")
            return super().embed_batch(articles)

    loop = EmbedLoop(state, load=lambda folder, spec: Picky())
    first = asyncio.run(loop.run_pass())
    second = asyncio.run(loop.run_pass())

    assert stored(db) == [good]
    assert bad not in state.embeddings.vectors
    assert (first.backlog, second.backlog) == (0, 0)
    assert [r.fields for r in caplog.records if r.msg == "Article not embedded"] == [
        {"item": bad}
    ]


def test_a_built_in_model_that_fails_to_load_is_downloaded_again(tmp_path, monkeypatch):
    body = b"model"
    monkeypatch.setattr(
        download,
        "FILES",
        (
            download.RemoteFile("m", "model.onnx", len(body), "x"),
            download.RemoteFile("t", "tokenizer.json", len(body), "x"),
        ),
    )
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )
    folder = tmp_path / "models" / download.FOLDER
    folder.mkdir(parents=True)
    for name in ("model.onnx", "tokenizer.json"):
        (folder / name).write_bytes(body)
    db = start_database(config.data_dir)
    state = State()
    state.config, state.db, state.fetcher = config, db, None
    state.embeddings = start_embeddings(db.writer, config)
    extracted(db.writer, add_source(db.writer), 1)

    def corrupt(folder, spec):
        raise RuntimeError("protobuf parsing failed")

    try:
        with pytest.raises(RuntimeError, match="protobuf"):
            asyncio.run(EmbedLoop(state, load=corrupt).run_pass())
    finally:
        db.close()
    assert list(folder.iterdir()) == []


def test_embedded_articles_join_their_story_in_order(state):
    db = state.db.writer
    one, other = add_source(db, "One"), add_source(db, "Other")
    # Embedded newest first, the stub's vectors are (2,0,0,0), (1,0,0,0) and 0.
    oldest, middle, newest = (
        extracted(db, one, 1),
        extracted(db, other, 2),
        extracted(db, one, 3),
    )

    run(state, Stub())

    clusters = dict(db.execute("SELECT id, cluster_id FROM items"))
    # The oldest joins the middle one, embedded before it in the same batch;
    # the newest matches nothing, and its own source never.
    assert clusters == {oldest: middle, middle: middle, newest: newest}


def test_a_failed_match_stores_no_vector_and_is_tried_again(state, monkeypatch):
    db = state.db.writer
    item_id = extracted(db, add_source(db), 1)
    stub = Stub()
    loop = EmbedLoop(state, load=lambda folder, spec: stub)

    calls = []

    def fails_once(db, vectors, item_id):
        calls.append(item_id)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        join_story(db, vectors, item_id)

    monkeypatch.setattr(loop_module, "join_story", fails_once)

    async def body():
        with pytest.raises(sqlite3.OperationalError):
            await loop.run_pass()
        failed = stored(db)
        await loop.run_pass()
        return failed

    assert asyncio.run(body()) == []
    assert stored(db) == [item_id]
    assert db.execute(
        "SELECT cluster_id FROM items WHERE id = ?", (item_id,)
    ).fetchone() == (item_id,)
    assert len(state.embeddings.vectors) == 1


def test_a_rolled_back_write_leaves_nothing_in_the_matrix(state, monkeypatch):
    db = state.db.writer
    extracted(db, add_source(db), 1)
    loop = EmbedLoop(state, load=lambda folder, spec: Stub())

    def fails(db, vectors, item_id):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(loop_module, "join_story", fails)

    async def body():
        with pytest.raises(sqlite3.OperationalError):
            await loop.run_pass()

    asyncio.run(body())

    assert stored(db) == []
    assert len(state.embeddings.vectors) == 0


@pytest.mark.parametrize("positive", [1, 0])
def test_embedded_articles_are_tagged_and_examples_wait_for_a_new_prototype(
    state, positive
):
    db = state.db.writer
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.77, ?) RETURNING id",
            (to_blob(np.array([1, 0, 0, 0], np.float32)),),
        ).fetchone()
    source = add_source(db)
    # Embedded newest first, the stub's vectors are (1,0,0,0) and 0.
    example, newest = extracted(db, source, 1), extracted(db, source, 2)
    with transaction(db):
        db.execute(
            "INSERT INTO topic_examples (topic_id, item_id, positive) VALUES (?, ?, ?)",
            (topic, example, positive),
        )
    woken = []
    loop = EmbedLoop(
        state,
        load=lambda folder, spec: Stub(),
        on_topics_changed=lambda: woken.append(1),
    )

    asyncio.run(loop.run_pass())

    assert db.execute(
        "SELECT item_id, topic_id, source FROM item_topics"
    ).fetchall() == ([(example, topic, "model")] if positive else [])
    assert newest not in [r[0] for r in db.execute("SELECT item_id FROM item_topics")]
    # Woken once the model was loaded, and for the example's new vector: a
    # removal never gets a model tag.
    assert woken == [1, 1]
    assert db.execute("SELECT prototype FROM topics").fetchone() == (None,)


def test_topics_are_tagged_again_once_the_archive_is_a_quarter_larger(state):
    db = state.db.writer
    source_id = add_source(db)
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
        db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'T', '', '', 0.25)"
        )
    changed = []
    loop = EmbedLoop(
        state,
        load=lambda folder, spec: Stub(),
        on_topics_changed=lambda: changed.append(True),
    )
    numbers = iter(range(1, 1000))

    def waiting() -> int:
        return db.execute("SELECT prototype IS NULL FROM topics").fetchone()[0]

    def fetched(count) -> bool:
        """Whether the topic waits again once `count` new articles are embedded."""
        db.execute("UPDATE topics SET prototype = ?", (to_blob(np.ones(DIM)),))
        for _ in range(count):
            extracted(db, source_id, next(numbers))
        changed.clear()

        async def drained():
            while (await loop.run_pass()).backlog:
                assert waiting() == 0

        asyncio.run(drained())
        assert changed or not waiting()
        return bool(waiting())

    # An archive of 16, 19, then 20: once, at the end of the backlog.
    assert [fetched(16), fetched(3), fetched(1), fetched(1)] == [
        True,
        False,
        True,
        False,
    ]


@pytest.mark.usefixtures("uncentered")
def test_embedded_articles_are_scored(state):
    db = state.db.writer
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
        db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.77, ?)",
            (to_blob(np.array([1, 0, 0, 0], np.float32)),),
        )
    source = add_source(db)
    older, newest = extracted(db, source, 1), extracted(db, source, 2)

    run(state, Stub())

    # Embedded newest first: the stub's vectors are 0 and (1,0,0,0).
    assert db.execute(
        "SELECT item_id, score, first_score FROM item_scores ORDER BY 1"
    ).fetchall() == [(older, 1.0, 1.0), (newest, 0.0, 0.0)]


def test_a_restart_with_vectors_loads_the_model_with_nothing_to_embed(state, model):
    db = state.db.writer
    item_id = extracted(db, add_source(db), 1)
    run(state, Stub())
    # A restart: the vectors come back from the database, nothing waits.
    state.embeddings = start_embeddings(db, state.config)
    woken = []
    stub = Stub()
    loop = EmbedLoop(
        state, load=lambda folder, spec: stub, on_topics_changed=lambda: woken.append(1)
    )

    done = asyncio.run(loop.run_pass())

    assert done.backlog == 0
    assert state.embeddings.embedder is stub
    assert woken == [1]
    assert stub.inputs == []
    assert stored(db) == [item_id]


def test_a_new_install_without_articles_downloads_no_model(tmp_path):
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )
    db = start_database(config.data_dir)
    state = State()
    # No fetcher: a download would fail the pass.
    state.config, state.db, state.fetcher = config, db, None
    state.embeddings = start_embeddings(db.writer, config)
    loaded = []
    loop = EmbedLoop(state, load=lambda folder, spec: loaded.append(1) or Stub())

    try:
        asyncio.run(loop.run_pass())
    finally:
        db.close()

    assert (loaded, state.embeddings.embedder) == ([], None)
    assert not (tmp_path / "models").exists()


def test_a_restart_with_vectors_and_a_damaged_model_fails_the_pass(state, model):
    db = state.db.writer
    extracted(db, add_source(db), 1)
    run(state, Stub())
    state.embeddings = start_embeddings(db, state.config)

    def damaged(folder, spec):
        raise RuntimeError("protobuf parsing failed")

    with pytest.raises(RuntimeError, match="protobuf"):
        asyncio.run(EmbedLoop(state, load=damaged).run_pass())
    assert state.embeddings.embedder is None


def built_in(tmp_path, monkeypatch, body: bytes):
    """The built-in model's folder, whole, and a database whose vector it
    made: the state of a restart."""
    monkeypatch.setattr(
        download,
        "FILES",
        (
            download.RemoteFile(
                "onnx/m", "model.onnx", len(body), hashlib.sha256(body).hexdigest()
            ),
            download.RemoteFile(
                "t", "tokenizer.json", 2, hashlib.sha256(b"{}").hexdigest()
            ),
        ),
    )
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )
    folder = tmp_path / "models" / download.FOLDER
    folder.mkdir(parents=True)
    (folder / "model.onnx").write_bytes(body)
    (folder / "tokenizer.json").write_bytes(b"{}")
    db = start_database(config.data_dir)
    item_id = add_item(db.writer, add_source(db.writer), 1)
    with transaction(db.writer):
        store_fingerprint(db.writer, current_fingerprint(config))
        db.writer.execute(
            "INSERT INTO embeddings VALUES (?, ?)",
            (item_id, to_blob(np.ones(384, np.float32) / np.sqrt(384))),
        )
    return config, db, folder


def restart(config, db, handler):
    state = State()
    state.config, state.db = config, db
    state.fetcher = Fetcher(transport=httpx2.MockTransport(handler))
    state.embeddings = start_embeddings(db.writer, config)
    loaded = []

    def load(folder, spec):
        loaded.append((folder / "model.onnx").read_bytes())
        return Stub()

    async def run():
        try:
            await EmbedLoop(state, load=load).run_pass()
        finally:
            await state.fetcher.aclose()

    asyncio.run(run())
    return state, loaded


def test_a_damaged_built_in_model_is_downloaded_again(tmp_path, monkeypatch, caplog):
    body = b"model " * 100
    config, db, folder = built_in(tmp_path, monkeypatch, body)
    stored = stored_fingerprint(db.writer)
    # Damaged on disk, its size kept.
    (folder / "model.onnx").write_bytes(b"\0" * 6 + body[6:])
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx2.Response(200, content=body)

    try:
        state, loaded = restart(config, db, handler)
        assert not state.embeddings.paused
        assert loaded == [body]
        # The damaged file only.
        assert [path.rpartition("/")[2] for path in seen] == ["m"]
        assert stored_fingerprint(db.writer) == stored
        assert "Embedding model file damaged" in caplog.text
    finally:
        db.close()


def test_a_whole_built_in_model_that_differs_still_pauses(tmp_path, monkeypatch):
    config, db, _ = built_in(tmp_path, monkeypatch, b"model " * 100)
    with transaction(db.writer):
        store_fingerprint(db.writer, "another model")

    def handler(request):
        raise AssertionError("nothing to download")

    try:
        state, loaded = restart(config, db, handler)
        assert state.embeddings.paused
        assert loaded == []
    finally:
        db.close()


def test_a_failed_download_of_a_damaged_model_is_tried_again(tmp_path, monkeypatch):
    body = b"model " * 100
    config, db, folder = built_in(tmp_path, monkeypatch, body)
    (folder / "model.onnx").write_bytes(b"\0" * 6 + body[6:])
    answers = [httpx2.Response(503), httpx2.Response(200, content=body)]
    state = State()
    state.config, state.db = config, db
    state.fetcher = Fetcher(
        transport=httpx2.MockTransport(lambda request: answers.pop(0))
    )
    state.embeddings = start_embeddings(db.writer, config)
    now = NOW
    loop = EmbedLoop(state, load=lambda folder, spec: Stub(), now=lambda: now)

    async def run():
        nonlocal now
        try:
            with pytest.raises(FetchError):
                await loop.run_pass()
            # New articles wake the loop: the download keeps its wait.
            now += timedelta(seconds=20)
            woken = await loop.run_pass()
            assert (woken.next_check, woken.ran, len(answers)) == (40, False, 1)
            now += timedelta(seconds=40)
            await loop.run_pass()
        finally:
            await state.fetcher.aclose()

    try:
        asyncio.run(run())
        assert not state.embeddings.paused
        assert (folder / "model.onnx").read_bytes() == body
    finally:
        db.close()
