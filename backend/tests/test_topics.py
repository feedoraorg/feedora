# SPDX-License-Identifier: AGPL-3.0-only

"""Topics on fake vectors: prototypes, tagging and the retag loop. No model."""

import asyncio
import math

import numpy as np
import pytest
from articles import NOW, add_item, add_source
from starlette.datastructures import State

from feedora.auth.accounts import create_account
from feedora.core.db import start_database, transaction
from feedora.embeddings.model import default_spec
from feedora.embeddings.state import Embeddings, store_fingerprint
from feedora.embeddings.vectors import Vectors, store, to_blob
from feedora.topics import loop as loop_module
from feedora.topics.loop import RetagLoop
from feedora.topics.tagging import (
    best_threshold,
    definition,
    prototype,
    retag_topic,
    set_example,
    tag_item,
)

THRESHOLDS = default_spec().thresholds

DIM = 4

# Hand-placed vectors: their plain cosines are the topic cosines.
pytestmark = pytest.mark.usefixtures("uncentered")


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine to (1, 0, 0, 0)."""
    return np.array([cosine, math.sqrt(1 - cosine**2), 0, 0], np.float32)


AXIS = at_cosine(1.0)


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path)
    with transaction(db.writer):
        create_account(db.writer, "Reader", "hash", "admin", NOW)
    yield db
    db.close()


@pytest.fixture
def writer(db):
    return db.writer


def add_topic(db, name="Security", proto=None, threshold=THRESHOLDS.topic) -> int:
    with transaction(db):
        [topic_id] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold,"
            " prototype) VALUES (1, ?, 'Attacks', 'CVE', ?, ?) RETURNING id",
            (name, threshold, None if proto is None else to_blob(proto)),
        ).fetchone()
    return topic_id


def embedded(db, vectors, n, vector, source=None) -> int:
    item_id = add_item(db, source or add_source(db), n)
    with transaction(db):
        store(db, item_id, vector)
    vectors.add(item_id, vector)
    return item_id


def tags(db, topic_id=None) -> dict[int, str]:
    """{item: source} of the topic's tags, or of every tag."""
    rows = db.execute(
        "SELECT item_id, source FROM item_topics WHERE ?1 IS NULL OR topic_id = ?1",
        (topic_id,),
    )
    return dict(rows.fetchall())


def example(db, topic_id, item_id, positive) -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO topic_examples (topic_id, item_id, positive) VALUES (?, ?, ?)",
            (topic_id, item_id, positive),
        )


def user_tag(db, topic_id, item_id) -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
            " VALUES (?, ?, NULL, 'user')",
            (item_id, topic_id),
        )


@pytest.mark.parametrize(
    ("parts", "text"),
    [
        (
            ("Security", "Attacks and fixes", "CVE, exploit"),
            "Security: Attacks and fixes. CVE, exploit",
        ),
        (("Security", "Attacks and fixes", ""), "Security: Attacks and fixes"),
        (("Security", "", "CVE, exploit"), "Security: CVE, exploit"),
        (("Security", "", ""), "Security"),
    ],
)
def test_the_definition_text(parts, text):
    assert definition(*parts) == text


def test_the_prototype_is_the_normalized_mean_of_definition_and_examples():
    first, second = (
        np.array([1, 0, 0, 0], np.float32),
        np.array([0, 1, 0, 0], np.float32),
    )
    np.testing.assert_allclose(prototype(first, []), first)
    np.testing.assert_allclose(
        prototype(first, [second, second]), np.array([1, 2, 0, 0]) / math.sqrt(5)
    )


@pytest.mark.parametrize(
    ("cosine", "tagged"),
    [
        (THRESHOLDS.topic + 0.001, True),
        (THRESHOLDS.topic, True),
        (THRESHOLDS.topic - 0.001, False),
        # A loose match, such as a broad topic's neighbouring subject.
        (0.2, False),
    ],
)
def test_the_topic_threshold(writer, cosine, tagged):
    vectors = Vectors(DIM)
    topic = add_topic(writer)
    item = embedded(writer, vectors, 1, at_cosine(cosine))
    with transaction(writer):
        retag_topic(writer, vectors, topic, AXIS, THRESHOLDS.topic)
    assert (item in tags(writer)) is tagged

    other = embedded(writer, vectors, 2, at_cosine(cosine))
    with transaction(writer):
        tag_item(writer, vectors, other)
    assert (other in tags(writer)) is tagged


def test_an_article_gets_every_topic_it_matches(writer):
    vectors = Vectors(DIM)
    near = add_topic(writer, "Near", AXIS)
    also = add_topic(writer, "Also", at_cosine(0.9))
    add_topic(writer, "Far", np.array([0, 0, 1, 0], np.float32))
    waiting = add_topic(writer, "Waiting")
    item = embedded(writer, vectors, 1, AXIS)

    with transaction(writer):
        tag_item(writer, vectors, item)

    rows = writer.execute(
        "SELECT topic_id, round(confidence, 3), source FROM item_topics ORDER BY 1"
    ).fetchall()
    assert rows == [(near, 1.0, "model"), (also, 0.9, "model")]
    # A topic waiting for its prototype is tagged by the retag loop.
    assert waiting not in [r[0] for r in rows]


def test_user_tags_and_removals_are_never_overwritten(writer):
    vectors = Vectors(DIM)
    topic = add_topic(writer, proto=AXIS)
    added = embedded(writer, vectors, 1, np.array([0, 0, 1, 0], np.float32))
    removed = embedded(writer, vectors, 2, AXIS)
    user_tag(writer, topic, added)
    example(writer, topic, removed, 0)

    with transaction(writer):
        tag_item(writer, vectors, added)
        tag_item(writer, vectors, removed)
        retag_topic(writer, vectors, topic, AXIS, THRESHOLDS.topic)

    assert tags(writer) == {added: "user"}


def test_a_new_vector_replaces_the_model_tags(writer):
    vectors = Vectors(DIM)
    topic = add_topic(writer, proto=AXIS)
    item = embedded(writer, vectors, 1, AXIS)
    with transaction(writer):
        tag_item(writer, vectors, item)
    vectors.add(item, np.array([0, 0, 1, 0], np.float32))
    with transaction(writer):
        tag_item(writer, vectors, item)
    assert tags(writer, topic) == {}


def test_deleting_a_topic_removes_its_tags_only(writer):
    vectors = Vectors(DIM)
    topic = add_topic(writer, proto=AXIS)
    kept = add_topic(writer, "Kept", proto=AXIS)
    item = embedded(writer, vectors, 1, AXIS)
    with transaction(writer):
        tag_item(writer, vectors, item)
    example(writer, topic, item, 1)

    with transaction(writer):
        writer.execute("DELETE FROM topics WHERE id = ?", (topic,))

    assert tags(writer, kept) == {item: "model"}
    assert tags(writer, topic) == {}
    assert writer.execute("SELECT count(*) FROM topic_examples").fetchone() == (0,)
    assert writer.execute("SELECT 1 FROM items WHERE id = ?", (item,)).fetchone()


class Stub:
    """Embeds every text as the axis, keeping the texts."""

    def __init__(self, during=None) -> None:
        self.texts: list[tuple[str, str | None]] = []
        self.during = during

    def embed_batch(self, articles):
        if self.during:
            self.during()
        self.texts.extend(articles)
        return np.array([AXIS for _ in articles], np.float32)


@pytest.fixture
def state(db, monkeypatch):
    async def inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(loop_module, "on_embedding_thread", inline)
    state = State()
    state.db = db
    state.embeddings = Embeddings(Vectors(DIM))
    state.embeddings.embedder = Stub()
    return state


def retag(state, passes=1):
    loop = RetagLoop(state)

    async def body():
        return [await loop.run_pass() for _ in range(passes)]

    return asyncio.run(body())


def stored_prototype(db, topic_id) -> np.ndarray | None:
    [blob] = db.execute(
        "SELECT prototype FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()
    return None if blob is None else np.frombuffer(blob, np.float32)


def test_a_new_topic_gets_its_prototype_and_tags_the_archive(state, writer):
    vectors = state.embeddings.vectors
    near = embedded(writer, vectors, 1, at_cosine(0.8))
    far = embedded(writer, vectors, 2, np.array([0, 0, 1, 0], np.float32))
    positive = embedded(writer, vectors, 3, at_cosine(0.1))
    first, second = add_topic(writer, "First"), add_topic(writer, "Second")
    example(writer, first, positive, 1)

    [done] = retag(state)

    assert state.embeddings.embedder.texts == [("First: Attacks. CVE", None)]
    assert (done.backlog, done.next_check) == (1, 0)
    proto = stored_prototype(writer, first)
    assert proto is not None
    np.testing.assert_allclose(proto, prototype(AXIS, [at_cosine(0.1)]), rtol=1e-6)
    assert stored_prototype(writer, second) is None
    # The example draws the prototype to itself, near enough to be tagged.
    assert tags(writer, first) == {near: "model", positive: "model"}
    assert far not in tags(writer)

    [done] = retag(state)
    assert (done.backlog, done.next_check) == (0, None)
    assert tags(writer, second) == {near: "model"}


def test_an_edited_topic_retags_the_archive(state, writer):
    vectors = state.embeddings.vectors
    topic = add_topic(writer)
    item = embedded(writer, vectors, 1, AXIS)
    retag(state)
    assert tags(writer, topic) == {item: "model"}

    # An edit leaves the topic waiting; its new definition lands elsewhere.
    state.embeddings.embedder.embed_batch = lambda texts: np.array(
        [[0, 0, 1, 0]], np.float32
    )
    with transaction(writer):
        writer.execute(
            "UPDATE topics SET description = 'Other', prototype = NULL WHERE id = ?",
            (topic,),
        )
    retag(state)

    assert tags(writer, topic) == {}


@pytest.mark.parametrize("why", ["no model yet", "model changed"])
def test_nothing_is_retagged_without_a_usable_model(state, writer, why):
    add_topic(writer)
    embedded(writer, state.embeddings.vectors, 1, AXIS)
    if why == "no model yet":
        state.embeddings.embedder = None
    else:
        state.embeddings.paused = True

    [done] = retag(state)

    assert done.next_check is None
    assert tags(writer) == {}


@pytest.mark.parametrize("edit", ["name = 'Renamed'", "threshold = 0.5"])
def test_a_topic_edited_while_embedding_waits_for_the_next_pass(state, writer, edit):
    topic = add_topic(writer)
    embedded(writer, state.embeddings.vectors, 1, AXIS)

    def change():
        writer.execute(f"UPDATE topics SET {edit} WHERE id = ?", (topic,))

    state.embeddings.embedder = Stub(during=change)
    [done] = retag(state)

    assert stored_prototype(writer, topic) is None
    assert tags(writer) == {}
    assert done.next_check == 0


def test_articles_deleted_or_without_text_are_not_tagged(state, writer):
    vectors = state.embeddings.vectors
    source = add_source(writer)
    kept, deleted, removed = (
        embedded(writer, vectors, n, AXIS, source) for n in range(3)
    )
    with transaction(writer):
        # Deleted, and its id taken by no one yet; the other lost its text.
        writer.execute("DELETE FROM items WHERE id = ?", (deleted,))
        writer.execute("DELETE FROM embeddings WHERE item_id = ?", (removed,))
    topic = add_topic(writer)

    [done] = retag(state)

    assert done.next_check is None
    assert tags(writer, topic) == {kept: "model"}
    assert sorted(vectors.ids.tolist()) == [kept]


def test_another_model_stored_meanwhile_pauses_the_retag(state, writer):
    topic = add_topic(writer)
    embedded(writer, state.embeddings.vectors, 1, AXIS)
    state.embeddings.fingerprint = "loaded"

    def reset_for_another_model():
        store_fingerprint(writer, "another")

    state.embeddings.embedder = Stub(during=reset_for_another_model)
    retag(state)

    assert state.embeddings.paused
    assert stored_prototype(writer, topic) is None


@pytest.mark.parametrize(
    ("positives", "negatives", "threshold"),
    # Cosines 0.52 below the 0.77 these were written for: the same gaps.
    [
        # Separable: the starting threshold, when it separates them.
        ([0.38, 0.33, 0.28], [0.08, -0.02], THRESHOLDS.topic),
        ([0.47, 0.46, 0.45, 0.44], [-0.32], THRESHOLDS.topic),
        # Else as close to it as separates them.
        ([0.47, 0.43, 0.38], [0.33, -0.02], 0.34),
        ([0.23, 0.18, 0.16], [0.08, -0.02], 0.16),
        # Confirmations alone lower it only as far as one needs.
        ([0.38, 0.33, 0.28, 0.27, 0.08], [], 0.08),
        ([0.38, 0.33, 0.28, 0.27, 0.26], [], THRESHOLDS.topic),
        # Removals alone raise it only just past one.
        ([], [-0.02, 0.08, 0.18, 0.23, 0.28], 0.29),
        ([], [-0.02, 0.08, 0.18, 0.23, 0.24], THRESHOLDS.topic),
        # Overlapping: the widest of the gaps with the fewest errors.
        ([0.38, 0.33, 0.18], [0.28, 0.08, -0.02], 0.18),
    ],
)
def test_the_threshold_that_best_separates_the_examples(
    positives, negatives, threshold
):
    assert best_threshold(positives, negatives, THRESHOLDS.topic) == pytest.approx(
        threshold
    )


def examples_at(writer, vectors, topic, cosines, first=100) -> list[int]:
    """Articles at these cosines to the axis, as examples: positive for a
    positive cosine sign, negative otherwise (the cosine is its absolute)."""
    items = []
    for n, signed in enumerate(cosines):
        item = embedded(writer, vectors, first + n, at_cosine(abs(signed)))
        with transaction(writer):
            set_example(writer, topic, item, signed > 0)
        items.append(item)
    return items


def test_the_threshold_is_learned_from_5_examples(state, writer):
    vectors = state.embeddings.vectors
    topic = add_topic(writer)
    # The definition is the axis; positives pull the prototype little.
    examples_at(writer, vectors, topic, [0.99, 0.98, 0.97, -0.9])
    retag(state)
    [[threshold]] = writer.execute("SELECT threshold FROM topics")
    assert threshold == THRESHOLDS.topic

    between = embedded(writer, vectors, 1, at_cosine(0.85))
    examples_at(writer, vectors, topic, [-0.88], first=200)
    retag(state)

    [[threshold]] = writer.execute("SELECT threshold FROM topics")
    # Between the negatives (0.95 to the prototype) and positives (0.995).
    assert 0.96 < threshold < 0.99
    # Tagged at the learned threshold: 0.85 no longer reaches it.
    assert between not in tags(writer, topic)


def test_choices_stick_through_retags(state, writer):
    vectors = state.embeddings.vectors
    topic = add_topic(writer)
    near = embedded(writer, vectors, 1, AXIS)
    far = embedded(writer, vectors, 2, np.array([0, 0, 1, 0], np.float32))
    retag(state)
    assert tags(writer, topic) == {near: "model"}

    with transaction(writer):
        set_example(writer, topic, near, False)
        set_example(writer, topic, far, True)
    assert stored_prototype(writer, topic) is None
    retag(state)

    assert tags(writer, topic) == {far: "user"}
    # Changing one's mind: the removed article is added back.
    with transaction(writer):
        set_example(writer, topic, near, True)
    retag(state)
    assert tags(writer, topic) == {near: "user", far: "user"}
    assert writer.execute(
        "SELECT item_id, positive FROM topic_examples ORDER BY 1"
    ).fetchall() == [(near, 1), (far, 1)]


def test_fewer_than_5_examples_go_back_to_the_starting_threshold(state, writer):
    vectors = state.embeddings.vectors
    topic = add_topic(writer)
    items = examples_at(writer, vectors, topic, [0.99, 0.98, 0.97, -0.9, -0.88])
    retag(state)
    assert writer.execute("SELECT threshold FROM topics").fetchone() != (
        THRESHOLDS.topic,
    )

    # A purged article takes its example with it.
    with transaction(writer):
        writer.execute("DELETE FROM items WHERE id = ?", (items[-1],))
        writer.execute("UPDATE topics SET prototype = NULL")
    retag(state)

    assert writer.execute("SELECT threshold FROM topics").fetchone() == (
        THRESHOLDS.topic,
    )
