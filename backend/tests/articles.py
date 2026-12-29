# SPDX-License-Identifier: AGPL-3.0-only

"""Sources, articles and their state, written straight to the database."""

import gc
import math
import statistics
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from feedora.core.db import db_time, transaction
from feedora.items.markdown import plain_text
from feedora.items.search_index import index_text
from feedora.items.storage import Entry, compress, store_entry
from feedora.items.texts import text_hash

NOW = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
# The size of the database the time bounds hold on.
LARGE = 50_000
# The server target (architecture §14): p95 of a request, in seconds.
TARGET = 0.1
# Rounds a time is measured in, at most: a busy runner can stall one round, but
# a slow query is slow in every one.
ROUNDS = 3


def add_source(db, title="A source", custom_title=None) -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, custom_title, created_at)"
        " VALUES ('rss', 'https://example.com/feed', ?, ?, '2026-11-01T09:00:00Z')"
        " RETURNING id",
        (title, custom_title),
    ).fetchone()
    return source_id


def add_item(db, source_id, n, seen=NOW, url=None, title=None, published=None) -> int:
    entry = Entry(
        guid=f"g{n}",
        url=url or f"https://example.com/{n}",
        title=title or f"A{n}",
        published_at=published,
    )
    return store_entry(db, source_id, entry, seen).item_id


def forget_ids(db) -> None:
    """Lets the next article take the id of a deleted newest one, which the
    schema prevents: the guards against it must hold by themselves."""
    db.execute("DELETE FROM sqlite_sequence WHERE name = 'items'")


def add_too_old_rule(db) -> None:
    """Rule 1: Too old when first seen, as Add rule makes it, unless there is
    one already."""
    db.execute(
        "INSERT OR IGNORE INTO filter_rules (id, kind, params_json)"
        " VALUES (1, 'max_age', '{\"days\":14}')"
    )


def hide(db, item_id, rule_id=1) -> None:
    """Hides an item as a filter rule would; rule 1 is Too old when first seen."""
    add_too_old_rule(db)
    db.execute(
        "UPDATE items SET hidden_by_rule_id = ?, hidden_at = first_seen_at"
        " WHERE id = ?",
        (rule_id, item_id),
    )


def set_state(db, item_id, read_at=None, starred_at=None, user_id=1):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, starred_at)"
        " VALUES (?, ?, ?, ?)",
        (
            user_id,
            item_id,
            read_at and db_time(read_at),
            starred_at and db_time(starred_at),
        ),
    )


def fill_large(db, big: int, sparse: int) -> None:
    """LARGE articles, a minute apart, one in 50 in a story of two: one in 500
    in `sparse`, the others in `big`. The usual reader: everything read but the
    newest 100, one in 100 starred. Their text came with the feed, so the
    extract loop doesn't fetch their pages while a test times its reads."""
    with transaction(db):
        db.executemany(
            "INSERT INTO items"
            " (id, url, url_key, title, first_seen_at, listed_at, content_from)"
            " VALUES (?, ?, ?, ?, ?, ?, 'feed')",
            (
                (
                    n,
                    f"https://e.com/{n}",
                    f"e.com/{n}",
                    f"Title {n}",
                    db_time(NOW + timedelta(seconds=n * 60)),
                    db_time(NOW + timedelta(seconds=n * 60)),
                )
                for n in range(1, LARGE + 1)
            ),
        )
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " SELECT id, CASE WHEN id % 500 = 0 THEN :sparse ELSE :big END, id,"
            " first_seen_at FROM items",
            {"big": big, "sparse": sparse},
        )
        db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at, starred_at)"
            " SELECT 1, id, first_seen_at,"
            " CASE WHEN id % 100 = 0 THEN first_seen_at END"
            " FROM items WHERE id <= :read",
            {"read": LARGE - 100},
        )
        # Stories of their own, as most articles are, and one in 50 in the
        # story of the article before it.
        db.execute(
            "UPDATE items SET cluster_id = CASE WHEN id % 50 = 0 THEN id - 1"
            " ELSE id END"
        )
        # The newest 300 published in the last 24 hours, for Today, whatever
        # the day the tests run; the others a year earlier, in the same order.
        db.execute(
            "UPDATE items SET listed_at = CASE WHEN id > :day THEN :now"
            " ELSE strftime('%Y-%m-%dT%H:%M:%SZ', listed_at, '-1 year') END",
            {"day": LARGE - 300, "now": db_time(datetime.now(UTC))},
        )
    db.execute("PRAGMA optimize")
    # A full garbage collection of the test session's heap takes about 100 ms:
    # done now, none falls inside the requests the caller times.
    gc.collect()


def set_texts(db, item_id, **texts: bytes | None) -> None:
    """Sets an item's stored texts (`content_md_z`, `feed_content_z`)."""
    columns = ", ".join(texts)
    db.execute(
        f"INSERT INTO item_texts (item_id, {columns}) VALUES (?{', ?' * len(texts)})"
        " ON CONFLICT (item_id) DO UPDATE SET "
        + ", ".join(f"{column} = excluded.{column}" for column in texts),
        (item_id, *texts.values()),
    )


def texts(db, item_id) -> tuple[bytes | None, bytes | None]:
    """An item's (content_md_z, feed_content_z)."""
    row = db.execute(
        "SELECT content_md_z, feed_content_z FROM item_texts WHERE item_id = ?",
        (item_id,),
    ).fetchone()
    return row or (None, None)


def set_text(db, item_id, markdown) -> None:
    """Gives an item its extracted text and search row, as the extract loop does."""
    [title] = db.execute("SELECT title FROM items WHERE id = ?", (item_id,)).fetchone()
    db.execute(
        "UPDATE items SET content_from = 'page', content_len = ?, text_hash = ?"
        " WHERE id = ?",
        (len(plain_text(markdown)), text_hash(markdown), item_id),
    )
    set_texts(db, item_id, content_md_z=compress(markdown))
    db.execute(
        "UPDATE items_fts SET title = ?, content = ? WHERE rowid = ?",
        (index_text(title), index_text(plain_text(markdown)), item_id),
    )


async def request_p95(
    request: Callable[[int], Awaitable[object]], samples: int = 20
) -> float:
    """The 95th percentile time, in seconds, of `samples` awaits of `request(n)`
    for n from 0: the best of up to ROUNDS rounds, stopping at one within
    TARGET."""
    best = math.inf
    for _ in range(ROUNDS):
        times = []
        for n in range(samples):
            started = time.perf_counter()
            await request(n)
            times.append(time.perf_counter() - started)
        best = min(best, statistics.quantiles(times, n=20)[-1])
        if best <= TARGET:
            break
    return best
