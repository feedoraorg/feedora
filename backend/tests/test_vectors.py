# SPDX-License-Identifier: AGPL-3.0-only

"""Stored vectors, the matrix in memory and the model fingerprint, on small fake
vectors: no model in CI."""

import json
import logging

import numpy as np
import pytest
from articles import NOW, add_item, add_source, forget_ids

from feedora import cli
from feedora.auth.accounts import create_account
from feedora.core.config import Config, load_config
from feedora.core.db import start_database, transaction
from feedora.embeddings import download, state
from feedora.embeddings.model import DEFAULT_MODEL_TOML, default_spec
from feedora.embeddings.state import (
    FINGERPRINT_KEY,
    current_fingerprint,
    fingerprint,
    start_embeddings,
    stored_fingerprint,
)
from feedora.embeddings.vectors import Vectors, centered_cosines, delete, store

DIM = 384


def vector(seed: float, dim: int = DIM) -> np.ndarray:
    return np.full(dim, seed, dtype=np.float32)


@pytest.fixture
def config(tmp_path):
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )


@pytest.fixture
def db(config):
    database = start_database(config.data_dir)
    yield database.writer
    database.close()


def items(db, count: int) -> list[int]:
    source_id = add_source(db)
    return [add_item(db, source_id, n) for n in range(count)]


def model(config, content: bytes = b"model one") -> None:
    """The built-in model, as downloaded."""
    folder = config.data_dir / "models" / download.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.onnx").write_bytes(content)
    (folder / "tokenizer.json").write_bytes(b"{}")


def test_stored_vectors_load_into_one_matrix(db):
    [a, b, c] = items(db, 3)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2))
        store(db, b, vector(0.3))  # replaced
        store(db, c, vector(0.4))
        delete(db, c)

    vectors = Vectors.load(db, DIM)

    assert len(vectors) == 2
    assert vectors.ids.tolist() == [a, b]
    assert vectors.matrix.shape == (2, DIM)
    assert vectors.matrix.dtype == np.float32
    np.testing.assert_array_equal(vectors.get(b), vector(0.3))
    assert vectors.get(c) is None
    [blob] = db.execute("SELECT vec FROM embeddings WHERE item_id = ?", (a,)).fetchone()
    # Little-endian float32: 4 bytes per dimension.
    assert len(blob) == DIM * 4
    assert blob[:4] == np.array([0.1], dtype="<f4").tobytes()


def test_a_vector_of_the_wrong_size_is_skipped_with_a_warning(db, caplog):
    [a, b, c] = items(db, 3)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2, dim=DIM - 1))
        db.execute("INSERT INTO embeddings VALUES (?, x'00')", (c,))

    with caplog.at_level(logging.WARNING, logger="feedora.embeddings.vectors"):
        vectors = Vectors.load(db, DIM)

    assert vectors.ids.tolist() == [a]
    [record] = caplog.records
    assert record.getMessage() == "Vectors of the wrong size skipped"
    assert record.fields == {"count": 2, "first_item": b, "bytes": DIM * 4}


def test_adding_and_removing_keeps_matrix_and_ids_in_step():
    vectors = Vectors(2)
    for n in range(1, 2001):  # past the first allocation
        vectors.add(n, np.array([n, -n], dtype=np.float32))
    vectors.add(5, np.array([50, 50], dtype=np.float32))
    for n in range(1, 2001, 2):
        vectors.remove(n)
    vectors.remove(9999)

    assert len(vectors) == 1000
    assert sorted(vectors.ids.tolist()) == list(range(2, 2001, 2))
    for item_id, row in zip(vectors.ids, vectors.matrix, strict=True):
        assert row.tolist() == [item_id, -item_id]
        np.testing.assert_array_equal(vectors.get(int(item_id)), row)
    assert 5 not in vectors and 6 in vectors

    with pytest.raises(ValueError, match="shape"):
        vectors.add(1, np.zeros(3, dtype=np.float32))


def test_rows_copies_the_vectors_still_there():
    vectors = Vectors(2)
    for item_id in (1, 2, 3):
        vectors.add(item_id, np.full(2, item_id, dtype=np.float32))
    vectors.remove(2)

    ids, matrix = vectors.rows(np.array([3, 2, 1]))
    vectors.add(3, np.zeros(2, dtype=np.float32))

    assert ids.tolist() == [3, 1]
    assert matrix.tolist() == [[3, 3], [1, 1]]


def test_vectors_deleted_with_their_articles_are_dropped(db):
    [a, b, c] = items(db, 3)
    with transaction(db):
        for n, item_id in enumerate((a, b, c)):
            store(db, item_id, vector(n / 10))
    vectors = Vectors.load(db, DIM)
    with transaction(db):
        db.execute("DELETE FROM items WHERE id IN (?, ?)", (a, c))

    vectors.drop_deleted(db)

    assert vectors.ids.tolist() == [b]


def test_a_vector_deleted_for_a_new_text_is_dropped_and_logged_once(db):
    [a, b] = items(db, 2)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2))
    vectors = Vectors.load(db, DIM)
    with transaction(db):
        delete(db, a)

    vectors.drop_deleted(db)

    assert vectors.ids.tolist() == [b]
    assert db.execute("SELECT count(*) FROM dropped_vectors").fetchone() == (0,)


def test_a_vector_stored_again_keeps_its_row(db):
    [a] = items(db, 1)
    with transaction(db):
        store(db, a, vector(0.1))
    vectors = Vectors.load(db, DIM)
    with transaction(db):
        delete(db, a)
        store(db, a, vector(0.3))
    vectors.add(a, vector(0.3))

    vectors.drop_deleted(db)

    kept = vectors.get(a)
    assert kept is not None
    assert kept.tolist() == vector(0.3).tolist()


def test_dropping_reads_only_the_log_of_deleted_vectors(db):
    [a, b] = items(db, 2)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2))
    vectors = Vectors.load(db, DIM)
    statements = []
    db.set_trace_callback(statements.append)
    try:
        vectors.drop_deleted(db)
    finally:
        db.set_trace_callback(None)

    assert statements == ["SELECT max(rowid) FROM dropped_vectors"]
    assert len(vectors) == 2


def test_startup_empties_the_log_before_loading(db, config):
    [a, b] = items(db, 2)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2))
        delete(db, a)

    embeddings = start_embeddings(db, config)

    assert embeddings.vectors.ids.tolist() == [b]
    assert db.execute("SELECT count(*) FROM dropped_vectors").fetchone() == (0,)


def test_the_built_in_models_fingerprint_changes_only_with_a_migration():
    # Another value means that every installation is asked to reset, unless a
    # migration replaces the stored one.
    value = fingerprint({f.name: f.sha256 for f in download.FILES}, default_spec())
    assert value == "b8650c3074017a5b337046311e5d38920fddb297111ebfabd075c632f6f788ac"


def custom_model(tmp_path, *changes) -> Config:
    """A model folder with its weights in a file of their own."""
    custom = tmp_path / "custom"
    custom.mkdir(exist_ok=True)
    (custom / "model.onnx").write_bytes(b"graph")
    (custom / "model.onnx_data").write_bytes(b"weights")
    (custom / "tokenizer.json").write_bytes(b"{}")
    (custom / ".cache").write_bytes(b"")
    toml = DEFAULT_MODEL_TOML.read_text()
    for old, new in changes:
        assert old in toml
        toml = toml.replace(old, new)
    (custom / "feedora-model.toml").write_text(toml)
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path / "data"),
            "FEEDORA_EMBEDDING_MODEL": str(custom),
        }
    )


@pytest.mark.parametrize("name", ["model.onnx", "model.onnx_data", "tokenizer.json"])
def test_every_file_of_a_model_counts_in_its_fingerprint(tmp_path, name):
    config = custom_model(tmp_path)
    before = current_fingerprint(config)
    (tmp_path / "custom" / name).write_bytes(b"other")
    assert current_fingerprint(config) != before


@pytest.mark.parametrize(
    ("old", "new", "same"),
    [
        ('article_prefix = ""', 'article_prefix = "passage: "', False),
        ('pooling = "cls"', 'pooling = "mean"', False),
        ("chunk_tokens = 512", "chunk_tokens = 1024", False),
        ('search_prefix = ""', 'search_prefix = "query: "', True),
        ("same_story = 0.93", "same_story = 0.72", True),
        ("topic = 0.25", "topic = 0.3", True),
    ],
)
def test_only_what_changes_a_vector_changes_the_fingerprint(tmp_path, old, new, same):
    before = current_fingerprint(custom_model(tmp_path))
    after = current_fingerprint(custom_model(tmp_path, (old, new)))
    assert (after == before) is same


def test_a_hidden_file_does_not_change_the_fingerprint(tmp_path):
    config = custom_model(tmp_path)
    before = current_fingerprint(config)
    (tmp_path / "custom" / ".cache").write_bytes(b"other")
    assert current_fingerprint(config) == before


def test_a_new_topic_threshold_starts_every_topic_again(db, tmp_path):
    def prototypes():
        return db.execute("SELECT prototype FROM topics").fetchall()

    start_embeddings(db, custom_model(tmp_path))
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
        db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.25, x'00')"
        )
    start_embeddings(db, custom_model(tmp_path))
    assert prototypes() == [(b"\0",)]

    changed = custom_model(tmp_path, ("topic = 0.25", "topic = 0.3"))
    embeddings = start_embeddings(db, changed)

    assert not embeddings.paused
    assert embeddings.vectors.thresholds.topic == 0.3
    assert prototypes() == [(None,)]


def test_the_first_use_stores_the_fingerprint(db, config):
    assert current_fingerprint(config) is None
    embeddings = start_embeddings(db, config)
    assert stored_fingerprint(db) is None

    model(config)
    current = current_fingerprint(config)
    assert current is not None
    embeddings.check(db, current)

    assert stored_fingerprint(db) == current
    assert not embeddings.paused


def test_another_model_without_vectors_just_replaces_the_fingerprint(db, config):
    model(config, b"model one")
    start_embeddings(db, config)
    model(config, b"model two")

    embeddings = start_embeddings(db, config)

    assert not embeddings.paused
    assert stored_fingerprint(db) == current_fingerprint(config)


def test_another_model_with_vectors_pauses_until_reset(
    db, config, caplog, capsys, monkeypatch
):
    [a, b] = items(db, 2)
    model(config, b"model one")
    start_embeddings(db, config)
    first = stored_fingerprint(db)
    with transaction(db):
        store(db, a, vector(0.1))
        store(db, b, vector(0.2))
    model(config, b"model two")

    with caplog.at_level(logging.WARNING, logger="feedora.embeddings.state"):
        embeddings = start_embeddings(db, config)

    assert embeddings.paused
    # Existing vectors stay: their scores and clusters are kept meanwhile.
    assert len(embeddings.vectors) == 2
    assert stored_fingerprint(db) == first
    [record] = caplog.records
    assert "feedora reset-embeddings" in record.getMessage()

    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(config.data_dir))
    assert cli.main(["reset-embeddings"]) == 0
    assert "2 article vectors deleted" in capsys.readouterr().out
    assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (0,)
    assert stored_fingerprint(db) == current_fingerprint(config)

    # After the restart, vector features resume.
    restarted = start_embeddings(db, config)
    assert not restarted.paused
    assert len(restarted.vectors) == 0


def test_reset_embeddings_drops_model_topics_and_keeps_the_users(
    db, config, monkeypatch
):
    [a, b] = items(db, 2)
    with transaction(db):
        create_account(db, "Reader", "hash", "admin", NOW)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, 'T', '', '', 0.77, x'0000803f') RETURNING id"
        ).fetchone()
        db.executemany(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, ?)",
            [(a, topic, "model"), (b, topic, "user")],
        )
        db.execute(
            "INSERT INTO topic_examples (topic_id, item_id, positive) VALUES (?, ?, 0)",
            (topic, a),
        )
        db.execute(
            "INSERT INTO item_scores (user_id, item_id, score, first_score,"
            " model_version) VALUES (1, ?, 0.5, 0.5, 1)",
            (a,),
        )
        db.execute(
            "INSERT INTO ranking_models (user_id, version, weights, meta_json,"
            " trained_at) VALUES (1, 1, x'00', '{}', '2026-11-01T10:00:00Z')"
        )
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(config.data_dir))

    assert cli.main(["reset-embeddings"]) == 0

    assert db.execute("SELECT prototype FROM topics").fetchall() == [(None,)]
    assert db.execute("SELECT item_id, source FROM item_topics").fetchall() == [
        (b, "user")
    ]
    assert db.execute("SELECT count(*) FROM topic_examples").fetchone() == (1,)
    assert db.execute(
        "SELECT (SELECT count(*) FROM item_scores),"
        " (SELECT count(*) FROM ranking_models)"
    ).fetchone() == (0, 0)


def test_reset_embeddings_without_the_model_forgets_the_fingerprint(
    db, config, capsys, monkeypatch
):
    with transaction(db):
        db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, ?)",
            (FINGERPRINT_KEY, json.dumps("old")),
        )
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(config.data_dir))

    assert cli.main(["reset-embeddings"]) == 0

    assert stored_fingerprint(db) is None
    assert "0 article vectors deleted" in capsys.readouterr().out


def test_reset_embeddings_without_a_database_changes_nothing(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(tmp_path / "none"))

    assert cli.main(["reset-embeddings"]) == 1
    assert capsys.readouterr().err.startswith("feedora: ")


def test_the_status_says_when_the_model_changed(app, run, asgi_get):
    async def body(db, headers):
        before = await asgi_get(app, "/api/status", headers)
        app.state.embeddings.paused = True
        after = await asgi_get(app, "/api/status", headers)
        return [json.loads(r.body)["embedding_model_changed"] for r in (before, after)]

    assert run(body) == [False, True]


def test_a_fingerprint_set_by_hand_counts_as_another_model(db, config):
    [a] = items(db, 1)
    model(config)
    with transaction(db):
        store(db, a, vector(0.1))
        db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (NULL, ?, '42')",
            (FINGERPRINT_KEY,),
        )

    assert start_embeddings(db, config).paused


def test_a_model_of_another_dimension_skips_the_vectors_and_pauses(
    db, config, tmp_path
):
    [a] = items(db, 1)
    model(config)
    start_embeddings(db, config)
    with transaction(db):
        store(db, a, vector(0.1))
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "model.onnx").write_bytes(b"another model")
    (custom / "tokenizer.json").write_bytes(b"{}")
    (custom / "feedora-model.toml").write_text(
        DEFAULT_MODEL_TOML.read_text().replace("dimension = 384", "dimension = 768")
    )
    other = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(config.data_dir),
            "FEEDORA_EMBEDDING_MODEL": str(custom),
        }
    )

    embeddings = start_embeddings(db, other)

    assert embeddings.vectors.dimension == 768
    assert len(embeddings.vectors) == 0
    assert embeddings.paused
    assert current_fingerprint(other) != stored_fingerprint(db)


def test_an_unreadable_model_is_checked_later(db, config, monkeypatch, caplog):
    model(config)

    def refuse(*args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(state, "fingerprint", refuse)
    with caplog.at_level(logging.WARNING, logger="feedora.embeddings.state"):
        embeddings = start_embeddings(db, config)

    assert not embeddings.paused
    assert stored_fingerprint(db) is None
    assert [r.getMessage() for r in caplog.records] == ["Embedding model not readable"]


def test_a_reused_id_doesnt_keep_the_deleted_article_s_vector(db):
    [a] = items(db, 1)
    with transaction(db):
        store(db, a, vector(0.1))
    vectors = Vectors.load(db, DIM)
    with transaction(db):
        db.execute("DELETE FROM items WHERE id = ?", (a,))
        forget_ids(db)
    [reused] = items(db, 1)
    assert reused == a

    vectors.drop_deleted(db)

    assert reused not in vectors


def test_the_center_is_the_mean_of_the_finite_vectors():
    vectors = Vectors(2)
    np.testing.assert_array_equal(vectors.center, [0, 0])
    vectors.add(1, np.array([1, 0], np.float32))
    vectors.add(2, np.array([0, 1], np.float32))
    vectors.add(3, np.array([np.nan, 0], np.float32))
    np.testing.assert_allclose(vectors.center, [0.5, 0.5])
    # Replaced, removed (the last row moves), cleared.
    vectors.add(2, np.array([0, 3], np.float32))
    np.testing.assert_allclose(vectors.center, [0.5, 1.5])
    vectors.add(3, np.array([3, 3], np.float32))
    np.testing.assert_allclose(vectors.center, [4 / 3, 2])
    vectors.remove(1)
    np.testing.assert_allclose(vectors.center, [1.5, 3])
    vectors.clear()
    np.testing.assert_array_equal(vectors.center, [0, 0])


def test_loaded_vectors_have_their_center(db):
    source = add_source(db)
    for n, values in enumerate(([1, 0], [0, 1], [np.inf, 0])):
        item_id = add_item(db, source, n)
        with transaction(db):
            store(db, item_id, np.array(values, np.float32))
    np.testing.assert_allclose(Vectors.load(db, 2).center, [0.5, 0.5])


def test_centered_cosines_take_the_center_out_of_both():
    center = np.array([1, 1, 0], np.float32)
    matrix = np.array([[2, 1, 0], [1, 1, 0], [1, 1, 5]], np.float32)
    others = np.array([[2, 1, 0], [1, 2, 0]], np.float32)

    cosines = centered_cosines(matrix, center, others)

    # (1,0,0) against (1,0,0) and (0,1,0); the center itself is 0 to all;
    # (0,0,5) is orthogonal to both.
    np.testing.assert_allclose(cosines, [[1, 0], [0, 0], [0, 0]], atol=1e-6)
    np.testing.assert_allclose(
        centered_cosines(matrix, center, others[0]), [1, 0, 0], atol=1e-6
    )


def test_the_first_vector_after_a_start_copies_no_other(db):
    [first, second] = items(db, 2)
    store(db, first, vector(1))
    vectors = Vectors.load(db, DIM)
    before = vectors.matrix

    vectors.add(second, vector(2))

    assert np.shares_memory(before, vectors.matrix)
    assert vectors.ids.tolist() == [first, second]
