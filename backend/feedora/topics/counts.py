# SPDX-License-Identifier: AGPL-3.0-only

"""The topics' counts in the status poll: each topic view's unread stories, and
its rows that arrived after a list's marker. A story counts once, as the lists
show it."""

import sqlite3

from feedora.items.listing import IN_A_STORY, Scope, View, story_rows


def unread_counts(db: sqlite3.Connection, user_id: int) -> list[tuple[int, int]]:
    """Each topic's unread stories, as (id, count) when not zero: the unread
    tagged articles, a story's members giving way to their story."""
    rows = db.execute(
        "SELECT topic_id, count(*) - count(CASE WHEN shared THEN 1 END)"
        " + count(DISTINCT CASE WHEN shared THEN cluster_id END)"
        f" FROM (SELECT t.topic_id, i.cluster_id, {IN_A_STORY} AS shared"
        " FROM topics p JOIN item_topics t ON t.topic_id = p.id"
        " JOIN items i ON i.id = t.item_id"
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        " WHERE p.user_id = :user AND i.hidden_at IS NULL AND s.read_at IS NULL)"
        " GROUP BY topic_id ORDER BY topic_id",
        {"user": user_id},
    )
    return [(topic_id, count) for topic_id, count in rows if count]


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
