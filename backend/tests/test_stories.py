# SPDX-License-Identifier: AGPL-3.0-only

"""Stories on fake vectors: matching, the story of an article and its split."""

import json
import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from articles import NOW, add_item, add_source, hide

from feedora.core.db import db_time, start_database, transaction
from feedora.embeddings.model import default_spec
from feedora.embeddings.vectors import Vectors
from feedora.stories.matching import WINDOW, join_story
from feedora.stories.members import story_members

THRESHOLDS = default_spec().thresholds

DIM = 4


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path)
    yield db.writer
    db.close()


def at_cosine(cosine: float) -> np.ndarray:
    """A unit vector at this cosine to (1, 0, 0, 0)."""
    return np.array([cosine, math.sqrt(1 - cosine**2), 0, 0], np.float32)


AXIS = at_cosine(1.0)


def new_item(db, source_id, n, seen=NOW) -> int:
    """An article fetched since stories came: not matched yet."""
    return add_item(db, source_id, n, seen=seen)


def match(db, vectors, item_id, vector) -> int:
    vectors.add(item_id, vector)
    with transaction(db):
        join_story(db, vectors, item_id)
    [cluster_id] = db.execute(
        "SELECT cluster_id FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    return cluster_id


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b)


def unit(*values) -> np.ndarray:
    vector = np.array(values, np.float32)
    return vector / np.linalg.norm(vector)


def test_an_article_joins_the_story_of_its_best_match(db):
    vectors = Vectors(DIM)
    sources = [add_source(db, f"S{n}") for n in range(4)]
    near = new_item(db, sources[0], 1)
    best = new_item(db, sources[1], 2)
    assert match(db, vectors, near, unit(0.9, 0.436, 0, 0)) == near
    assert match(db, vectors, best, unit(0.95, -0.312, 0, 0)) == best
    member = new_item(db, sources[2], 3)
    assert match(db, vectors, member, AXIS) == best
    # Its best match is a member, not the first: the story is the first's.
    assert (
        match(db, vectors, new_item(db, sources[3], 4), unit(0.97, 0, 0.243, 0)) == best
    )


def test_an_article_far_from_one_member_doesnt_join_the_story(db):
    """A live blog close to the article it joined, but not to the rest."""
    vectors = Vectors(DIM)
    sources = [add_source(db, f"S{n}") for n in range(3)]
    first = new_item(db, sources[0], 1)
    match(db, vectors, first, AXIS)
    blog = new_item(db, sources[1], 2)
    assert match(db, vectors, blog, at_cosine(0.95)) == first
    # 0.95 to the live blog, about 0.81 to the first article.
    other = new_item(db, sources[2], 3)
    assert match(db, vectors, other, at_cosine(0.81)) == other
    assert cosine(at_cosine(0.81), at_cosine(0.95)) > THRESHOLDS.same_story


def test_the_next_story_close_to_all_its_members_is_taken(db):
    vectors = Vectors(DIM)
    sources = [add_source(db, f"S{n}") for n in range(4)]
    # Story one: an article and one far from the newcomer.
    first = new_item(db, sources[0], 1)
    match(db, vectors, first, unit(1, 0, 0, 0))
    far = new_item(db, sources[1], 2)
    vectors.add(far, unit(0.94, 0, 0, 0.341))
    db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (first, far))
    # Story two, a little less close but close to all of it.
    second = new_item(db, sources[2], 3)
    match(db, vectors, second, unit(0.94, 0, 0.341, 0))
    item = new_item(db, sources[3], 4)
    assert match(db, vectors, item, unit(1, 0, 0.05, -0.2)) == second


def test_hidden_members_and_those_without_a_vector_arent_checked(db):
    vectors = Vectors(DIM)
    sources = [add_source(db, f"S{n}") for n in range(4)]
    first = new_item(db, sources[0], 1)
    match(db, vectors, first, AXIS)
    hidden = new_item(db, sources[1], 2)
    vectors.add(hidden, at_cosine(-1.0))
    db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (first, hidden))
    hide(db, hidden)
    waiting = new_item(db, sources[2], 3)
    db.execute("UPDATE items SET cluster_id = ? WHERE id = ?", (first, waiting))
    item = new_item(db, sources[3], 4)
    assert match(db, vectors, item, AXIS) == first


def test_the_same_source_never_matches(db):
    vectors = Vectors(DIM)
    source = add_source(db)
    first = new_item(db, source, 1)
    match(db, vectors, first, AXIS)
    second = new_item(db, source, 2)
    assert match(db, vectors, second, AXIS) == second


def test_an_article_in_two_sources_matches_neither(db):
    vectors = Vectors(DIM)
    one, other = add_source(db, "One"), add_source(db, "Other")
    first = new_item(db, one, 1)
    match(db, vectors, first, AXIS)
    shared = new_item(db, other, 2)
    db.execute(
        "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
        " VALUES (?, ?, 'again', ?)",
        (shared, one, db_time(NOW)),
    )
    assert match(db, vectors, shared, AXIS) == shared


@pytest.mark.parametrize(
    ("cosine", "joins"),
    [(THRESHOLDS.same_story + 0.001, True), (THRESHOLDS.same_story - 0.001, False)],
)
def test_the_story_threshold(db, cosine, joins):
    vectors = Vectors(DIM)
    first = new_item(db, add_source(db, "One"), 1)
    match(db, vectors, first, AXIS)
    second = new_item(db, add_source(db, "Other"), 2)
    assert (match(db, vectors, second, at_cosine(cosine)) == first) is joins


def test_neighbouring_articles_of_one_niche_stay_apart(db):
    """Two different stories of one niche, as close as the 0.888 that put a
    console firmware article in another's story."""
    vectors = Vectors(DIM)
    first = new_item(db, add_source(db, "One"), 1)
    match(db, vectors, first, AXIS)
    second = new_item(db, add_source(db, "Other"), 2)
    assert match(db, vectors, second, at_cosine(0.888)) == second


def test_different_general_news_stories_stay_apart(db):
    """Two different stories of general news, as close as the 0.923 that put
    a Java flaw article in a story of tech outages."""
    vectors = Vectors(DIM)
    first = new_item(db, add_source(db, "One"), 1)
    match(db, vectors, first, AXIS)
    second = new_item(db, add_source(db, "Other"), 2)
    assert match(db, vectors, second, at_cosine(0.923)) == second


@pytest.mark.parametrize(
    ("apart", "joins"),
    [
        (WINDOW, True),
        (-WINDOW, True),
        (WINDOW + timedelta(seconds=1), False),
        (-WINDOW - timedelta(seconds=1), False),
    ],
)
def test_only_articles_first_seen_within_3_days_match(db, apart, joins):
    vectors = Vectors(DIM)
    first = new_item(db, add_source(db, "One"), 1, seen=NOW + apart)
    match(db, vectors, first, AXIS)
    second = new_item(db, add_source(db, "Other"), 2)
    assert (match(db, vectors, second, AXIS) == first) is joins


@pytest.mark.parametrize(
    ("apart", "joins"),
    [
        (WINDOW, True),
        (-WINDOW, True),
        (WINDOW + timedelta(seconds=1), False),
        (-WINDOW - timedelta(seconds=1), False),
        # A feed's archive, first seen with today's articles.
        (-timedelta(days=365), False),
    ],
)
def test_only_articles_published_within_3_days_match(db, apart, joins):
    """First seen together, as when a feed is added with its archive."""
    vectors = Vectors(DIM)
    seen = NOW + timedelta(days=400)
    first = add_item(db, add_source(db, "One"), 1, seen=seen, published=NOW + apart)
    match(db, vectors, first, AXIS)
    second = add_item(db, add_source(db, "Other"), 2, seen=seen, published=NOW)
    assert (match(db, vectors, second, AXIS) == first) is joins


def test_an_old_article_doesnt_match_an_undated_one(db):
    """An undated article is listed at its arrival."""
    vectors = Vectors(DIM)
    source = add_source(db, "One")
    old = add_item(db, source, 1, published=NOW - timedelta(days=30))
    match(db, vectors, old, AXIS)
    undated = new_item(db, add_source(db, "Other"), 2)
    assert match(db, vectors, undated, AXIS) == undated


def test_an_article_dated_year_1_is_matched(db):
    """Some feeds send the zero time 0001-01-01 as the date."""
    vectors = Vectors(DIM)
    zero = datetime(1, 1, 1, tzinfo=UTC)
    item = add_item(db, add_source(db, "One"), 1, published=zero)
    assert match(db, vectors, item, AXIS) == item


def test_hidden_and_unmatched_articles_are_no_candidates(db):
    vectors = Vectors(DIM)
    other = add_source(db, "Other")
    hidden = new_item(db, other, 1)
    match(db, vectors, hidden, AXIS)
    hide(db, hidden)
    # Embedded, but not matched yet.
    waiting = new_item(db, other, 2)
    vectors.add(waiting, AXIS)
    item = new_item(db, add_source(db, "One"), 3)
    assert match(db, vectors, item, AXIS) == item


def test_an_article_is_matched_once(db):
    vectors = Vectors(DIM)
    first = new_item(db, add_source(db, "One"), 1)
    match(db, vectors, first, AXIS)
    # Its own story, as after "Not the same story"; then its text changes and
    # it is embedded again.
    second = new_item(db, add_source(db, "Other"), 2)
    match(db, vectors, second, at_cosine(0.5))
    assert match(db, vectors, second, AXIS) == second


def story_of(db, item_id):
    return db.execute(
        "SELECT cluster_id FROM items WHERE id = ?", (item_id,)
    ).fetchone()[0]


def test_deleting_the_first_member_hands_the_story_to_the_next(db):
    one, other = add_source(db, "One"), add_source(db, "Other")
    later = add_item(db, other, 3, seen=NOW + timedelta(hours=2))
    second = add_item(db, other, 2, seen=NOW + timedelta(hours=1))
    # The newest id, so the next article gets it once it is deleted.
    first = add_item(db, one, 1, seen=NOW)
    story(db, first, later, second)

    db.execute("DELETE FROM items WHERE id = ?", (first,))

    assert (story_of(db, second), story_of(db, later)) == (second, second)
    reused = add_item(db, one, 4)
    assert reused == first
    assert story_of(db, reused) is None
    assert (story_of(db, second), story_of(db, later)) == (second, second)


async def send(app, asgi_get, headers, method, path):
    reply = await asgi_get(app, path, headers, method=method)
    return reply.status, json.loads(reply.body)


def story(db, *items):
    """Puts the articles in one story, the first one's."""
    db.execute(
        f"UPDATE items SET cluster_id = ? WHERE id IN ({','.join('?' * len(items))})",
        (items[0], *items),
    )


def read(db, item_id, via):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
        " VALUES (1, ?, ?, ?)",
        (item_id, db_time(NOW), via),
    )


def test_the_story_lists_its_other_visible_members(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db, "One"), add_source(db, "Other")
        db.execute("UPDATE sources SET custom_title = 'Mine' WHERE id = ?", (other,))
        first = add_item(db, one, 1, seen=NOW)
        second = add_item(db, other, 2, seen=NOW + timedelta(hours=1))
        third = add_item(db, one, 3, seen=NOW + timedelta(hours=2))
        hidden = add_item(db, other, 4)
        hide(db, hidden)
        story(db, first, second, third, hidden)
        read(db, second, "open")
        alone = add_item(db, one, 5)
        return (
            [first, second, third, alone],
            [one, other],
            await send(app, asgi_get, headers, "GET", f"/api/items/{third}/story"),
            await send(app, asgi_get, headers, "GET", f"/api/items/{alone}/story"),
            await send(app, asgi_get, headers, "GET", "/api/items/999/story"),
        )

    items, sources, (status, story_), alone, missing = run(body)
    first, second, _, _ = items
    one, other = sources
    assert status == 200
    # Without vectors, first seen first.
    assert story_ == {
        "members": [
            {
                "id": first,
                "title": "A1",
                "first_seen_at": db_time(NOW),
                "read": False,
                "sources": [{"id": one, "title": "One"}],
            },
            {
                "id": second,
                "title": "A2",
                "first_seen_at": db_time(NOW + timedelta(hours=1)),
                "read": True,
                "sources": [{"id": other, "title": "Mine"}],
            },
        ]
    }
    assert alone == (200, {"members": []})
    assert (missing[0], missing[1]["code"]) == (404, "not_found")


def test_the_story_lists_the_most_similar_first(db):
    """By cosine to the article, then those without a vector, first seen first;
    a hidden article still has its story."""
    one, other, third_source = (add_source(db, f"S{n}") for n in range(3))
    article = add_item(db, one, 1, seen=NOW)
    far = add_item(db, other, 2, seen=NOW + timedelta(hours=1))
    near = add_item(db, third_source, 3, seen=NOW + timedelta(hours=2))
    unembedded = add_item(db, other, 4, seen=NOW - timedelta(hours=1))
    story(db, article, far, near, unembedded)
    vectors = Vectors(DIM)
    vectors.add(article, AXIS)
    vectors.add(far, at_cosine(0.93))
    vectors.add(near, at_cosine(0.97))

    def order(item_id):
        return [m.id for m in story_members(db, 1, item_id, vectors)]

    assert order(article) == [near, far, unembedded]
    # Without its own vector, first seen first.
    assert order(unembedded) == [article, far, near]
    hide(db, article)
    assert order(article) == [near, far, unembedded]
    assert order(far) == [near, unembedded]


def test_not_the_same_story_splits_and_restores_unread(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db, "One"), add_source(db, "Other")
        first = add_item(db, one, 1, seen=NOW)
        by_story = add_item(db, other, 2, seen=NOW + timedelta(hours=1))
        opened = add_item(db, other, 3, seen=NOW + timedelta(hours=2))
        story(db, first, by_story, opened)
        read(db, by_story, "cluster")
        read(db, opened, "open")
        path = "/api/items/{}/not-same-story"
        answers = [
            await send(app, asgi_get, headers, "POST", path.format(i))
            for i in (by_story, opened)
        ]
        return answers

    answers = run(body)
    assert answers == [(200, {"read": False}), (200, {"read": True})]


def test_a_split_leaves_the_others_in_their_story(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db, "One"), add_source(db, "Other")
        first = add_item(db, one, 1, seen=NOW)
        second = add_item(db, other, 2, seen=NOW + timedelta(hours=1))
        third = add_item(db, one, 3, seen=NOW + timedelta(hours=2))
        story(db, first, second, third)
        await send(
            app, asgi_get, headers, "POST", f"/api/items/{second}/not-same-story"
        )
        after_second = [story_of(db, i) for i in (first, second, third)]
        # The first member leaves: the next one takes the story over.
        await send(app, asgi_get, headers, "POST", f"/api/items/{first}/not-same-story")
        after_first = [story_of(db, i) for i in (first, second, third)]
        return [first, second, third], after_second, after_first

    [first, second, third], after_second, after_first = run(body)
    assert after_second == [first, second, first]
    assert after_first == [first, second, third]


def test_a_split_needs_an_article(run, app, asgi_get):
    async def body(db, headers):
        return await send(
            app, asgi_get, headers, "POST", "/api/items/999/not-same-story"
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_deleting_several_members_at_once_leaves_the_rest_a_story(db):
    one, other = add_source(db, "One"), add_source(db, "Other")
    first = add_item(db, one, 1, seen=NOW)
    second = add_item(db, one, 2, seen=NOW + timedelta(hours=1))
    third = add_item(db, other, 3, seen=NOW + timedelta(hours=2))
    fourth = add_item(db, other, 4, seen=NOW + timedelta(hours=3))
    story(db, first, second, third, fourth)

    db.execute("DELETE FROM items WHERE id IN (?, ?)", (first, second))

    assert (story_of(db, third), story_of(db, fourth)) == (third, third)
