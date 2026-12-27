# SPDX-License-Identifier: AGPL-3.0-only

"""Topic suggestions (architecture §11.8): what the call reads, the stories no
topic covers, and what is kept of its answer.

A story is uncovered when none of its visible articles has a topic of the
user, by the model or the user. The AI only ever proposes: a suggestion
becomes a topic when the user saves it, and existing topics are never sent
back rewritten.
"""

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import regex

from feedora.ai.tasks.topics import SUGGESTED_TOPICS, Headline, SuggestedTopic, Unusable
from feedora.core.db import db_time
from feedora.items.listing import sources_of
from feedora.topics.routes import name_key

RECENT = timedelta(days=30)
"""The stories the call looks at: first seen this recently."""

MAX_BELONGS = 5
MAX_EXCLUDED = 3
DISMISSED_KEPT = 50
"""The dismissed names remembered, and sent so they aren't suggested again."""

# The topic limits (§10.3).
NAME_LENGTH = 100
DESCRIPTION_LENGTH = 1_000
KEYWORDS_LENGTH = 500


_INVISIBLE = regex.compile(r"[\p{Cc}\p{Cf}]")
"""Control and invisible characters, which a name shown in the app never
needs, left once line breaks and tabs are spaces."""


@dataclass(frozen=True)
class Suggestion:
    """A kept entry: clipped to the topic limits, its examples as article ids
    with whether each belongs."""

    name: str
    description: str
    keywords: str
    examples: tuple[tuple[int, bool], ...]


def uncovered(
    db: sqlite3.Connection,
    user_id: int,
    since: datetime,
    published_since: datetime | None = None,
) -> list[Headline]:
    """The visible stories first seen since `since` (no visible article seen
    earlier) that no topic covers, one headline each: the story's first
    article, or the earliest listed when it is hidden. A headline published
    before `published_since` (`since` by default), such as a new feed's
    backlog, is no recent news; one without a date counts. In turn from
    each source, newest first within a source; the sources start with the
    one whose newest headline is newest."""
    rows = db.execute(
        "SELECT i.id, i.title, coalesce(i.cluster_id, i.id) FROM items i"
        " WHERE i.hidden_at IS NULL AND i.first_seen_at >= :since"
        " AND (i.published_at IS NULL OR i.published_at >= :published)"
        " AND NOT EXISTS (SELECT 1 FROM item_topics t"
        " JOIN topics p ON p.id = t.topic_id AND p.user_id = :user"
        " WHERE t.item_id = i.id)"
        # The story's other articles: none is tagged either.
        " AND NOT EXISTS (SELECT 1 FROM items m"
        " JOIN item_topics t ON t.item_id = m.id"
        " JOIN topics p ON p.id = t.topic_id AND p.user_id = :user"
        " WHERE m.cluster_id = i.cluster_id AND m.hidden_at IS NULL)"
        # A story first seen earlier is no new one.
        " AND NOT EXISTS (SELECT 1 FROM items o WHERE o.cluster_id = i.cluster_id"
        " AND o.hidden_at IS NULL AND o.first_seen_at < :since)"
        " ORDER BY i.listed_at DESC, i.id DESC",
        {
            "user": user_id,
            "since": db_time(since),
            "published": db_time(published_since or since),
        },
    ).fetchall()
    stories: dict[int, tuple] = {}
    for row in rows:
        story = row[2]
        # Rows come newest first: a later one was listed earlier.
        if story not in stories or stories[story][0] != story:
            stories[story] = row
    # Newest first, by the headline's own place.
    order = {row[0]: n for n, row in enumerate(rows)}
    picked = sorted(stories.values(), key=lambda row: order[row[0]])
    sources = sources_of(db, [row[0] for row in picked])
    by_source: dict[int | None, list[Headline]] = {}
    for item_id, title, _ in picked:
        [first, *_] = sources.get(item_id) or [None]
        by_source.setdefault(None if first is None else first.id, []).append(
            Headline(
                item_id=item_id,
                title=title,
                source=None if first is None else first.title,
            )
        )
    return list(_in_turn(by_source.values()))


def _in_turn(groups: Iterable[list[Headline]]) -> Iterable[Headline]:
    queues = list(groups)
    for n in range(max((len(q) for q in queues), default=0)):
        for queue in queues:
            if n < len(queue):
                yield queue[n]


def suggested_names(db: sqlite3.Connection, user_id: int) -> list[str]:
    """The suggestions' names a new one may not take, as the prompt lists
    them: the pending, newest first, then the last `DISMISSED_KEPT`
    dismissed. With the topics' names, they are `kept`'s `taken`."""
    return [
        name
        for [name] in db.execute(
            "SELECT name FROM topic_suggestions WHERE user_id = :user"
            " AND (status = 'pending' OR id IN (SELECT id FROM topic_suggestions"
            " WHERE user_id = :user AND status = 'dismissed'"
            " ORDER BY created_at DESC, id DESC LIMIT :dismissed))"
            " ORDER BY status = 'dismissed', created_at DESC, id DESC",
            {"user": user_id, "dismissed": DISMISSED_KEPT},
        )
    ]


def kept(
    entries: Sequence[SuggestedTopic | None],
    headlines: Sequence[Headline],
    taken: Iterable[str],
) -> list[Suggestion]:
    """The usable entries, at most `SUGGESTED_TOPICS`. An entry is dropped
    when its name equals a taken one (a topic's, a suggestion's, or an
    earlier entry's), case and accents aside, or when no headline it says
    belongs is left once its unknown, repeated and two-sided numbers are.
    Raises `Unusable` when the answer had entries and none was kept, unless
    one was a well-formed entry under a taken name: the model then found
    nothing new."""
    keys = {name_key(name) for name in taken}
    found: list[Suggestion] = []
    repeated = False
    for entry in entries:
        if entry is None:
            continue
        name = _INVISIBLE.sub("", " ".join(entry.name.split()))
        name = _clipped(name, NAME_LENGTH)
        if not name:
            continue
        belongs = _headline_ids(entry.belongs, headlines)
        excluded = _headline_ids(entry.excluded, headlines)
        both = set(belongs) & set(excluded)
        belongs = [i for i in belongs if i not in both][:MAX_BELONGS]
        excluded = [i for i in excluded if i not in both][:MAX_EXCLUDED]
        if not belongs:
            continue
        key = name_key(name)
        if key in keys:
            repeated = True
            continue
        keys.add(key)
        found.append(
            Suggestion(
                name=name,
                description=_clipped(entry.description, DESCRIPTION_LENGTH),
                keywords=_clipped(entry.keywords, KEYWORDS_LENGTH),
                examples=tuple(
                    [(i, True) for i in belongs] + [(i, False) for i in excluded]
                ),
            )
        )
        if len(found) == SUGGESTED_TOPICS:
            break
    if entries and not found and not repeated:
        raise Unusable
    return found


def _headline_ids(numbers: Sequence[int], headlines: Sequence[Headline]) -> list[int]:
    """The articles of the numbers that name a headline, each once."""
    ids = (headlines[n - 1].item_id for n in numbers if 1 <= n <= len(headlines))
    return list(dict.fromkeys(ids))


def _clipped(text: str, length: int) -> str:
    return text.strip()[:length].rstrip()
