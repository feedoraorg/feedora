# SPDX-License-Identifier: AGPL-3.0-only

"""`feedora model-thresholds FOLDER` on stub models: no model in CI."""

import tomllib
import zlib
from dataclasses import asdict

import numpy as np
import pytest
from articles import add_item, add_source, hide

from feedora import cli
from feedora.core.config import load_config
from feedora.core.db import start_database, transaction
from feedora.embeddings.model import DEFAULT_MODEL_TOML, default_spec
from feedora.embeddings.state import current_fingerprint, store_fingerprint
from feedora.embeddings.thresholds import (
    FEWEST_ARTICLES,
    MOST_ARTICLES,
    print_model_thresholds,
)
from feedora.embeddings.vectors import to_blob
from feedora.items.storage import compress
from feedora.items.texts import Text, write_text

DIM = 16
SUBJECTS = 24
CURRENT = asdict(default_spec().thresholds)


class Model:
    """Texts of one subject ("S3 …") are close. `shift` is a direction shared by
    every vector, which brings all of them closer: a cosine c becomes
    (c + shift²) / (1 + shift²), and nothing changes from the center."""

    def __init__(self, shift=0.0) -> None:
        self.shift = shift
        self.texts: list[str] = []
        self.searches: list[str] = []

    def _vector(self, text):
        [subject, _] = text.split(" ", 1)
        made = np.random.default_rng(zlib.crc32(subject.encode())).normal(size=DIM)
        made += 0.3 * np.random.default_rng(zlib.crc32(text.encode())).normal(size=DIM)
        made /= np.linalg.norm(made)
        length = np.hypot(1, self.shift)
        return (np.append(made, self.shift) / length).astype(np.float32)

    def embed_batch(self, articles):
        self.texts.extend(text or "" for _, text in articles)
        return np.array([self._vector(text or title) for title, text in articles])

    def embed_query(self, text):
        self.searches.append(text)
        return self._vector(text)


def folder(path, *, thresholds=True):
    path.mkdir()
    (path / "model.onnx").write_bytes(path.name.encode())
    (path / "tokenizer.json").write_bytes(b"{}")
    toml = DEFAULT_MODEL_TOML.read_text().replace(
        "dimension = 384", f"dimension = {DIM + 1}"
    )
    if not thresholds:
        toml = toml.partition("[thresholds]")[0]
    (path / "feedora-model.toml").write_text(toml)
    return path


@pytest.fixture
def config(tmp_path):
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
            "FEEDORA_EMBEDDING_MODEL": str(folder(tmp_path / "current")),
        }
    )


@pytest.fixture
def db(config):
    database = start_database(config.data_dir)
    with transaction(database.writer):
        store_fingerprint(database.writer, current_fingerprint(config))
    yield database.writer
    database.close()


def store(db, count):
    """`count` articles with the current model's vectors, newest last."""
    source, model = add_source(db), Model()
    ids = []
    for n in range(count):
        text = f"S{n % SUBJECTS} text {n}"
        item_id = add_item(db, source, n, title=f"S{n % SUBJECTS} title {n}")
        with transaction(db):
            write_text(db, item_id, f"A{n}", Text("page", text), False)
            db.execute(
                "INSERT INTO embeddings (item_id, vec) VALUES (?, ?)",
                (item_id, to_blob(model.embed_batch([("", text)])[0])),
            )
        ids.append(item_id)
    return ids


def compare(config, path, new):
    """The command's exit status, `path` being the folder of the model `new`."""
    return print_model_thresholds(
        config, path, load=lambda f, spec: new if f == path else Model()
    )


def test_the_same_scale_gives_the_same_thresholds(db, config, tmp_path, capsys):
    store(db, 200)
    new = Model()

    assert compare(config, folder(tmp_path / "new", thresholds=False), new) == 0

    found = tomllib.loads(capsys.readouterr().out)["thresholds"]
    assert list(found) == list(CURRENT)
    assert found == pytest.approx(CURRENT, abs=0.011)


def test_another_scale_moves_the_thresholds_of_plain_cosines_only(
    db, config, tmp_path, capsys
):
    store(db, 200)

    assert compare(config, folder(tmp_path / "new"), Model(shift=1)) == 0

    found = tomllib.loads(capsys.readouterr().out)["thresholds"]
    plain = ("same_story", "story_floor", "similar")
    assert found == pytest.approx(
        {n: (v + 1) / 2 if n in plain else v for n, v in CURRENT.items()}, abs=0.011
    )


def test_a_threshold_few_pairs_reach_is_marked(db, config, tmp_path, capsys):
    ids = store(db, FEWEST_ARTICLES)
    apart = np.random.default_rng(1).normal(size=(len(ids), DIM + 1))
    apart /= np.linalg.norm(apart, axis=1, keepdims=True)
    apart[1] = apart[0]
    with transaction(db):
        db.executemany(
            "UPDATE embeddings SET vec = ? WHERE item_id = ?",
            [(to_blob(apart[n]), item_id) for n, item_id in enumerate(ids)],
        )

    assert compare(config, folder(tmp_path / "new"), Model()) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "[thresholds]"
    assert lines[1].startswith("same_story = ")
    assert lines[1].endswith("  # uncertain, pairs that reach it: 1")
    [topic] = [line for line in lines if line.startswith("topic")]
    assert "#" not in topic


def test_articles_of_stories_come_first_then_the_newest(db, config, tmp_path):
    ids = store(db, MOST_ARTICLES + 5)
    with transaction(db):
        db.executemany(
            "UPDATE items SET cluster_id = ? WHERE id = ?",
            [(ids[0], ids[0]), (ids[0], ids[1])],
        )
        hide(db, ids[-1])
    new = Model()

    assert compare(config, folder(tmp_path / "new"), new) == 0

    compared = [int(text.rsplit(" ", 1)[1]) for text in new.texts if "text" in text]
    newest = range(MOST_ARTICLES + 3, 5, -1)
    assert sorted(compared[:2]) == [0, 1]
    assert compared[2:] == list(newest)
    assert len(new.searches) == MOST_ARTICLES


def test_too_few_articles(db, config, tmp_path, capsys):
    store(db, FEWEST_ARTICLES - 1)

    assert compare(config, folder(tmp_path / "new"), Model()) == 1

    printed = capsys.readouterr()
    assert printed.out == ""
    assert "Only 99 articles have a vector and their text: 100 are" in printed.err


def test_an_article_without_a_text_is_left_out(db, config, tmp_path, capsys):
    ids = store(db, FEWEST_ARTICLES + 1)
    with transaction(db):
        # Its feed's own content keeps the row of a PDF link's missing text.
        db.execute(
            "UPDATE item_texts SET feed_content_z = ? WHERE item_id = ?",
            (compress("Read the PDF"), ids[-1]),
        )
        write_text(db, ids[-1], "A PDF", Text("pdf"), False)
        db.execute(
            "INSERT OR REPLACE INTO embeddings (item_id, vec) VALUES (?, ?)",
            (ids[-1], to_blob(Model().embed_batch([("S1 pdf", None)])[0])),
        )

    assert compare(config, folder(tmp_path / "new"), Model()) == 0

    assert f"Comparing {FEWEST_ARTICLES} articles." in capsys.readouterr().err


def test_vectors_of_another_model(db, config, tmp_path, capsys):
    store(db, FEWEST_ARTICLES)
    with transaction(db):
        store_fingerprint(db, "another")

    assert compare(config, folder(tmp_path / "new"), Model()) == 1

    assert "aren't the current model's" in capsys.readouterr().err


def test_the_command_says_why_a_folder_cant_be_used(
    db, config, tmp_path, capsys, monkeypatch
):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(config.data_dir))
    new = folder(tmp_path / "new", thresholds=False)
    (new / "tokenizer.json").unlink()

    assert cli.main(["model-thresholds", str(new)]) == 1

    assert capsys.readouterr().err == f"feedora: {new} has no tokenizer.json\n"


def test_no_database_yet(config, tmp_path, capsys):
    assert compare(config, folder(tmp_path / "new"), Model()) == 1

    assert "start Feedora first" in capsys.readouterr().err
