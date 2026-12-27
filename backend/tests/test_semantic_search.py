# SPDX-License-Identifier: AGPL-3.0-only

"""Search's semantic results on a stub embedder and fake vectors: merged with
the full-text matches by reciprocal rank fusion."""

import asyncio
import json
import math
import threading
import time
from urllib.parse import quote

import numpy as np
import pytest
from articles import add_item, add_source, hide, set_text

from feedora.core.db import transaction
from feedora.core.threads import on_embedding_thread
from feedora.embeddings.model import default_spec
from feedora.embeddings.vectors import Vectors, store
from feedora.items import search as search_module
from feedora.items import semantic

THRESHOLDS = default_spec().thresholds

DIM = 4
# Cosines on a few hand-placed vectors: plain ones.
pytestmark = pytest.mark.usefixtures("uncentered")


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine to the first axis, the rest on the second."""
    return np.array([cosine, math.sqrt(1 - cosine**2), 0, 0], dtype=np.float32)


QUERY = at_cosine(1)


class Stub:
    """Embeds every query on the first axis; `delay` seconds each."""

    def __init__(self, delay: float = 0) -> None:
        self.delay = delay
        self.texts: list[str] = []

    def embed_query(self, text):
        time.sleep(self.delay)
        self.texts.append(text)
        return QUERY


class Failing:
    def embed_query(self, text):
        raise RuntimeError("no model")


def ready(app, embedder=None):
    app.state.embeddings.vectors = Vectors(DIM)
    app.state.embeddings.embedder = embedder or Stub()


def embed(app, db, item_id, cosine):
    vector = at_cosine(cosine)
    store(db, item_id, vector)
    app.state.embeddings.vectors.add(item_id, vector)


async def get(app, asgi_get, headers, query):
    reply = await asgi_get(app, f"/api/search?{query}", headers)
    return reply.status, json.loads(reply.body)


async def ids(app, asgi_get, headers, query):
    status, page = await get(app, asgi_get, headers, query)
    assert status == 200, page
    return [row["id"] for row in page["items"]]


# Texts long enough to be semantic matches (`semantic.SHORT_TEXT`).
KERNEL_TEXT = (
    "Some words about the kernel, its scheduler and the drivers that changed"
    " in this release."
)
NEAR_TEXT = (
    "Laptops idle longer: the new release lets the processor sleep deeper"
    " between interrupts."
)


def articles(app, db):
    """`kernel` in the title of `title`, in the text of `text`; `near` has no
    such word but is nearest the query, `text` next, then `far` and `title`."""
    source = add_source(db)
    title = add_item(db, source, 1, title="Kernel news")
    text = add_item(db, source, 2, title="Weekly notes")
    set_text(db, text, KERNEL_TEXT)
    near = add_item(db, source, 3, title="Linux power use")
    set_text(db, near, NEAR_TEXT)
    far = add_item(db, source, 4, title="Gardening")
    for item_id, cosine in ((title, 0.36), (text, 0.8), (near, 0.9), (far, 0.5)):
        embed(app, db, item_id, cosine)
    return source, (title, text, near, far)


def test_matches_and_nearest_are_merged_by_reciprocal_rank(run, app, asgi_get):
    async def body(db, headers):
        ready(app)
        _, (title, text, near, far) = articles(app, db)
        status, page = await get(app, asgi_get, headers, "q=kernel")
        latest = await ids(app, asgi_get, headers, "q=kernel&order=latest")
        return (title, text, near, far), status, page, latest

    (title, text, near, far), status, page, latest = run(body)
    assert status == 200
    # Full text: title, text. Nearest: near, text, far, title. `text` is high
    # on both lists; `title` first of one and last of the other still passes
    # `near`, first of one only.
    assert [row["id"] for row in page["items"]] == [text, title, near, far]
    assert app.state.embeddings.embedder.texts == ["kernel"]
    rows = {row["id"]: row for row in page["items"]}
    assert any(segment["match"] for segment in rows[text]["snippet"])
    # A semantic match without the words: its text's beginning, as is.
    assert rows[near]["snippet"] == [{"text": NEAR_TEXT, "match": False}]
    # Latest stays full-text only.
    assert latest == [text, title]


def test_filters_and_exclusions_apply_to_semantic_matches(run, app, asgi_get):
    async def body(db, headers):
        ready(app)
        source, (title, text, near, far) = articles(app, db)
        other = add_source(db, title="Other")
        elsewhere = add_item(db, other, 5, title="Elsewhere")
        embed(app, db, elsewhere, 0.95)
        hidden = add_item(db, source, 6, title="Hidden")
        embed(app, db, hidden, 0.99)
        hide(db, hidden)
        return (title, text, near, far, elsewhere), [
            await ids(app, asgi_get, headers, "q=kernel"),
            await ids(app, asgi_get, headers, f"q=kernel&source={source}"),
            # `near` has the excluded word: never a match, nor a near one.
            await ids(app, asgi_get, headers, f"q={quote('kernel -laptops')}"),
            await ids(app, asgi_get, headers, "q=-kernel"),
        ]

    (title, text, near, far, elsewhere), found = run(body)
    assert found[0] == [text, title, elsewhere, near, far]
    assert found[1] == [text, title, near, far]
    assert found[2] == [text, title, elsewhere, far]
    assert found[3] == []
    # The exclusion isn't embedded: it would pull toward what it leaves out.
    assert app.state.embeddings.embedder.texts == ["kernel"]


def test_the_nearest_are_counted_among_the_filtered(run, app, asgi_get, monkeypatch):
    monkeypatch.setattr(semantic, "SEMANTIC", 5)

    async def body(db, headers):
        ready(app)
        mine, other = add_source(db, title="Mine"), add_source(db, title="Other")
        for n in range(1, 21):
            item_id = add_item(db, other, n, title=f"Other {n}")
            embed(app, db, item_id, 0.99)
        hidden = add_item(db, mine, 30, title="Hidden")
        embed(app, db, hidden, 0.99)
        hide(db, hidden)
        far = add_item(db, mine, 31, title="Far")
        embed(app, db, far, 0.4)
        return far, await ids(app, asgi_get, headers, f"q=kernel&source={mine}")

    far, found = run(body)
    assert found == [far]


def test_an_article_far_from_the_query_is_no_semantic_match(run, app, asgi_get):
    async def body(db, headers):
        ready(app)
        source = add_source(db)
        found = []
        for n, cosine in enumerate(
            (THRESHOLDS.search + 0.01, THRESHOLDS.search - 0.01, -0.5), start=1
        ):
            item_id = add_item(db, source, n, title=f"Unrelated {n}")
            embed(app, db, item_id, cosine)
            found.append(item_id)
        # A query about nothing in the archive finds nothing.
        return found, await ids(app, asgi_get, headers, "q=xyzzy")

    (close, *_), found = run(body)
    assert found == [close]


def test_no_query_waits_behind_other_embedding_work(run, app, asgi_get):
    async def body(db, headers):
        ready(app)
        _, (title, text, *_) = articles(app, db)
        busy = asyncio.ensure_future(on_embedding_thread(time.sleep, 0.3))
        await asyncio.sleep(0.01)
        found = await ids(app, asgi_get, headers, "q=kernel")
        await busy
        return (title, text), found

    (title, text), found = run(body)
    assert found == [title, text]
    # Not queued either.
    assert app.state.embeddings.embedder.texts == []


def test_fused_pages_follow_each_other(run, app, asgi_get, monkeypatch):
    monkeypatch.setattr(semantic, "SEMANTIC", 30)

    async def body(db, headers):
        ready(app)
        source = add_source(db)
        for n in range(1, 121):
            item_id = add_item(db, source, n, title="Kernel" + " notes" * (n % 7))
            embed(app, db, item_id, 1 - n / 200)
        for n in range(121, 141):
            item_id = add_item(db, source, n, title=f"Other {n}")
            embed(app, db, item_id, 1 - (n - 110) / 50)
        seen, cursor, pages = [], None, 0
        while True:
            query = "q=kernel" + (f"&cursor={cursor}" if cursor else "")
            status, page = await get(app, asgi_get, headers, query)
            assert status == 200, page
            seen += [row["id"] for row in page["items"]]
            cursor, pages = page["next_cursor"], pages + 1
            if cursor is None:
                break
        matched = [
            item_id
            for [item_id] in db.execute(
                "SELECT rowid FROM items_fts WHERE items_fts MATCH 'kernel'"
                " ORDER BY bm25(items_fts, 5.0, 1.0), rowid"
            )
        ]
        vectors = app.state.embeddings.vectors
        near = semantic.nearest(vectors, QUERY, 30, among=vectors.ids)
        return seen, pages, list(semantic.fuse(matched, near))

    seen, pages, fused = run(body)
    assert pages == 3
    assert len(seen) == len(set(seen))
    assert seen == [item_id for _, item_id in fused]
    # The 120 matches and the semantic matches without the word.
    assert len(seen) == 120 + len([i for _, i in fused if i > 120])


@pytest.mark.parametrize("state", ["paused", "no model", "failing"])
def test_without_semantic_results_search_is_full_text(run, app, asgi_get, state):
    async def body(db, headers):
        ready(app, Failing() if state == "failing" else None)
        if state == "paused":
            app.state.embeddings.paused = True
        if state == "no model":
            app.state.embeddings.embedder = None
        _, (title, text, *_) = articles(app, db)
        return (title, text), await ids(app, asgi_get, headers, "q=kernel")

    (title, text), found = run(body)
    assert found == [title, text]


def test_a_slow_query_vector_leaves_the_first_page_full_text(
    run, app, asgi_get, monkeypatch
):
    monkeypatch.setattr(semantic, "WAIT", 0.05)

    async def body(db, headers):
        ready(app, Stub(delay=0.3))
        _, (title, text, near, far) = articles(app, db)
        first = await ids(app, asgi_get, headers, "q=kernel")
        # The vector is still made, and kept for the same query.
        await asyncio.sleep(0.5)
        again = await ids(app, asgi_get, headers, "q=kernel")
        return (title, text, near, far), first, again

    (title, text, near, far), first, again = run(body)
    assert first == [title, text]
    assert again == [text, title, near, far]
    assert app.state.embeddings.embedder.texts == ["kernel"]


def test_a_fused_cursor_without_semantic_results_ends_the_list(
    run, app, asgi_get, monkeypatch
):
    monkeypatch.setattr(semantic, "SEMANTIC", 60)

    async def body(db, headers):
        ready(app)
        source = add_source(db)
        for n in range(1, 61):
            item_id = add_item(db, source, n, title="Kernel")
            embed(app, db, item_id, 1 - n / 100)
        _, page = await get(app, asgi_get, headers, "q=kernel")
        cursor = page["next_cursor"]
        app.state.embeddings.paused = True
        after = await get(app, asgi_get, headers, f"q=kernel&cursor={cursor}")
        # Nor is it a cursor of Latest.
        latest = await get(
            app, asgi_get, headers, f"q=kernel&order=latest&cursor={cursor}"
        )
        return after, latest

    after, latest = run(body)
    assert after == (200, {"items": [], "next_cursor": None})
    assert (latest[0], latest[1]["code"]) == (422, "validation_error")


def test_a_fused_page_reads_on_a_read_thread(run, app, asgi_get, monkeypatch):
    threads: list[tuple[str, str]] = []
    for name in ("_candidates", "_fused_rows"):
        original = getattr(search_module, name)

        def recorded(*args, original=original, name=name, **kwargs):
            threads.append((name, threading.current_thread().name))
            return original(*args, **kwargs)

        monkeypatch.setattr(search_module, name, recorded)

    async def body(db, headers):
        ready(app)
        _, (title, text, near, far) = articles(app, db)
        return (text, title, near, far), await ids(app, asgi_get, headers, "q=kernel")

    expected, found = run(body)
    assert found == list(expected)
    assert [name for name, _ in threads] == ["_candidates", "_fused_rows"]
    assert all(thread.startswith("read") for _, thread in threads)


@pytest.mark.parametrize("change", ["deleted", "hidden"])
def test_an_article_deleted_or_hidden_between_the_reads_is_left_out(
    run, app, asgi_get, monkeypatch, change
):
    original = semantic.nearest
    deleted = 0

    def then_deleted(*args, **kwargs):
        # On the loop, between the two reads.
        found = original(*args, **kwargs)
        with transaction(app.state.db.writer):
            if change == "deleted":
                app.state.db.writer.execute(
                    "DELETE FROM items WHERE id = ?", (deleted,)
                )
            else:
                hide(app.state.db.writer, deleted)
        return found

    monkeypatch.setattr(semantic, "nearest", then_deleted)

    async def body(db, headers):
        nonlocal deleted
        ready(app)
        _, (title, text, near, far) = articles(app, db)
        deleted = near
        return [text, title, far], await ids(app, asgi_get, headers, "q=kernel")

    expected, found = run(body)
    assert found == expected


def test_a_short_text_is_no_semantic_match(run, app, asgi_get):
    async def body(db, headers):
        ready(app)
        source = add_source(db)
        short = add_item(db, source, 1, title="Friday")
        set_text(db, short, "Happy Friday, everyone!")
        long = add_item(db, source, 2, title="Weekly notes")
        set_text(db, long, "Notes " * (semantic.SHORT_TEXT // 6 + 1))
        bare = add_item(db, source, 3, title="Linux 6.18 is out")
        for item_id in (short, long, bare):
            embed(app, db, item_id, 0.9)
        return (short, long, bare), [
            await ids(app, asgi_get, headers, "q=xyzzy"),
            await ids(app, asgi_get, headers, f"q=xyzzy&source={source}"),
            await ids(app, asgi_get, headers, "q=friday"),
        ]

    (short, long, bare), found = run(body)
    # Near any query, but too short to mean anything; a title alone stays.
    assert found[0] == [long, bare]
    assert found[1] == [long, bare]
    # Its words still find it.
    assert short in found[2]
