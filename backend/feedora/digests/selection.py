# SPDX-License-Identifier: AGPL-3.0-only

"""What a digest covers: the user's unread, visible articles of a list view
(the Stream, Today, a source, a topic or a saved search), however old, or the
picked ones, read or not; one per story, in Top order, the best
`DIGEST_STORIES`."""

import sqlite3
from dataclasses import dataclass

from feedora.ai.tasks.digests import DIGEST_STORIES, DigestStory
from feedora.items.listing import Scope, View, score_join, sources_of, view_sql
from feedora.items.storage import decompress


@dataclass(frozen=True)
class Selection:
    articles: int
    """The unread articles found, several in a story counted each."""
    stories: list[DigestStory]
    """The best `DIGEST_STORIES` stories they make, in Top order, with their
    texts."""
    found: int
    """The stories they make, those past the best counted too."""


def select(
    db: sqlite3.Connection,
    user_id: int,
    view: View,
    scope: Scope,
) -> Selection:
    """Each story is its best-ranked article found: scored before unscored,
    then by (score, id), the unscored by (listed_at, id), as Top orders them;
    the best `DIGEST_STORIES`."""
    _, _, join, where = view_sql(view, scope, unread=view is not View.PICKED)
    rows = db.execute(
        "SELECT i.id, coalesce(i.cluster_id, i.id)"
        f" FROM items i {join}{score_join()} WHERE {' AND '.join(where)}"
        " ORDER BY sc.score IS NULL, sc.score DESC,"
        " CASE WHEN sc.score IS NULL THEN i.listed_at END DESC, i.id DESC",
        {"user": user_id, **scope.bound()},
    )
    articles = 0
    found: set[int] = set()
    ids: list[int] = []
    for item_id, story in rows:
        articles += 1
        if story not in found:
            found.add(story)
            if len(ids) < DIGEST_STORIES:
                ids.append(item_id)
    sources = sources_of(db, ids)
    texts = {
        item_id: (title, listed_at, text)
        for item_id, title, listed_at, text in db.execute(
            "SELECT i.id, i.title, i.listed_at, t.content_md_z"
            " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
            f" WHERE i.id IN ({','.join('?' * len(ids))})",
            ids,
        )
    }
    stories = [
        DigestStory(
            item_id=item_id,
            title=title,
            sources=[source.title for source in sources.get(item_id, [])],
            date=listed_at[:10],
            text=None if text is None else decompress(text),
            listed_at=listed_at,
        )
        for item_id, (title, listed_at, text) in ((id, texts[id]) for id in ids)
    ]
    return Selection(articles, stories, len(found))
