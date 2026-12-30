# SPDX-License-Identifier: AGPL-3.0-only

"""The topics' counts in the status poll: each topic view's unread stories, and
its rows that arrived after a list's marker. A story counts once, as the lists
show it."""

import sqlite3

from feedora.items.listing import Scope, View, story_rows


def unread_counts(db: sqlite3.Connection, user_id: int) -> list[tuple[int, int]]:
    """Each topic's unread stories, as (id, count) when not zero. Within
    `items.counts.unread_articles`."""
    return db.execute(
        "SELECT t.topic_id, count(DISTINCT u.story) FROM topics p"
        " CROSS JOIN item_topics t ON t.topic_id = p.id"
        " CROSS JOIN unread u ON u.id = t.item_id"
        " WHERE p.user_id = ? GROUP BY t.topic_id ORDER BY t.topic_id",
        (user_id,),
    ).fetchall()


def new_counts(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int]
) -> list[tuple[int, int]]:
    """Each topic's rows after marker `after`, read or not, as (id, count) when
    not zero: the new tagged articles that are their story's row in the
    topic's view."""
    counts = []
    topics = db.execute(
        "SELECT id FROM topics WHERE user_id = ? ORDER BY id", (user_id,)
    ).fetchall()
    for [topic_id] in topics:
        scope = Scope(topic=topic_id)
        # Only fixed fragments are joined into the SQL; values are bound.
        where = [
            "(i.first_seen_at, i.id) > (:seen_at, :last)",
            "i.hidden_at IS NULL",
            "EXISTS (SELECT 1 FROM item_topics t"
            " WHERE t.item_id = i.id AND t.topic_id = :topic)",
            *story_rows(View.TOPIC, scope, unread=False),
        ]
        [count] = db.execute(
            f"SELECT count(*) FROM items i WHERE {' AND '.join(where)}",
            {"user": user_id, **scope.bound(), "seen_at": after[0], "last": after[1]},
        ).fetchone()
        if count:
            counts.append((topic_id, count))
    return counts
