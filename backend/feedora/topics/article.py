# SPDX-License-Identifier: AGPL-3.0-only

"""An article's topics, as the reader shows them."""

import sqlite3

from pydantic import BaseModel


class ItemTopic(BaseModel):
    id: int
    name: str
    # Added by the user, or tagged by the model.
    by_user: bool


def article_topics(
    db: sqlite3.Connection, user_id: int, item_id: int
) -> list[ItemTopic]:
    """The user's topics of the article, by name."""
    return [
        ItemTopic(id=topic_id, name=name, by_user=source == "user")
        for topic_id, name, source in db.execute(
            "SELECT t.id, t.name, it.source FROM item_topics it"
            " JOIN topics t ON t.id = it.topic_id"
            " WHERE it.item_id = ? AND t.user_id = ? ORDER BY t.name COLLATE NOCASE",
            (item_id, user_id),
        )
    ]
