# SPDX-License-Identifier: AGPL-3.0-only

"""An article a feed lists under two entries is in that source once."""

import numpy as np
import pytest
from articles import NOW, add_item, add_source

from feedora.core.db import start_database, transaction
from feedora.embeddings.vectors import Vectors, store
from feedora.items.listing import sources_of
from feedora.items.reader import find_item
from feedora.items.storage import Entry, store_entry
from feedora.ranking.model import Columns, baseline
from feedora.stories.members import sources


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path)
    yield db.writer
    db.close()


def twice_in_one_feed(db):
    feed, other = add_source(db, "France 24"), add_source(db, "Other")
    url = "https://example.com/peltola"
    item_id = add_item(db, feed, 1, url=url)
    assert add_item(db, feed, 2, url=url) == item_id
    assert add_item(db, other, 3, url=url) == item_id
    return item_id, feed, other


def test_the_list_names_each_source_once(db):
    item_id, feed, other = twice_in_one_feed(db)
    assert [s.id for s in sources_of(db, [item_id])[item_id]] == [feed, other]


def test_a_story_names_each_source_once(db):
    item_id, feed, other = twice_in_one_feed(db)
    assert [s.id for s in sources(db, item_id)] == [feed, other]


def test_the_reader_names_each_source_once(db):
    item_id, feed, other = twice_in_one_feed(db)
    item = find_item(db, Vectors(4), 1, item_id)
    assert [s.id for s in item.sources] == [feed, other]


def test_the_reader_keeps_the_discussion_of_either_entry(db):
    feed = add_source(db, "Hacker News")
    url = "https://example.com/post"
    item_id = add_item(db, feed, 1, url=url)
    thread = "https://news.ycombinator.com/item?id=1"
    entry = Entry(guid="g2", url=url, title="A post", comments_url=thread)
    assert store_entry(db, feed, entry, NOW).item_id == item_id
    [source] = find_item(db, Vectors(4), 1, item_id).sources
    assert source.comments_url == thread


def test_the_ranking_baseline_counts_articles_not_entries(db):
    item_id, feed, other = twice_in_one_feed(db)
    alone = add_item(db, other, 4)
    vectors = Vectors(2)
    with transaction(db):
        for n in (item_id, alone):
            store(db, n, np.array([1, 0], np.float32))
    vectors.add(item_id, np.array([1, 0], np.float32))
    vectors.add(alone, np.array([1, 0], np.float32))
    row = baseline(db, vectors, Columns(topics=[], sources=[feed, other]))
    # One article of two in the feed, both in the other source.
    assert list(row[2:4]) == [0.5, 1.0]
