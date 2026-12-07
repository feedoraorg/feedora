"""A digest's themes (architecture §12, Themes): its stories grouped by
subject before anything is written, the user's topics first, then the rest
clustered on their vectors, with numpy only."""

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from feedora.embeddings.state import Embeddings

THEMED_STORIES = 200
"""The most stories a themed digest holds: its themes keep each one short."""

THEME_STORIES = 3
"""The fewest stories a theme holds: fewer join another theme or Other
stories."""

THEME_COSINE = 0.40
"""The average centered cosine two groups need to merge, and a story to join
a theme: on 200 real stories, 0.35 merged neighbouring subjects (the NFL and
college football) and 0.45 split one."""

MOST_THEMES = 8
"""The most themes a digest has, those whose best story ranks best."""


@dataclass(frozen=True)
class Theme:
    stories: tuple[int, ...]
    """Its stories' item ids, best-ranked first."""
    topic_id: int | None = None
    """The topic it is, named after it."""
    name: str | None = None
    """The topic's name; a theme of the rest is named later."""


@dataclass(frozen=True)
class Grouping:
    themes: tuple[Theme, ...]
    """In the order of their best story's rank."""
    other: tuple[int, ...]
    """The stories in no theme, best-ranked first."""

    @property
    def themed(self) -> bool:
        """With at least 2 themes, the digest is told theme by theme."""
        return len(self.themes) >= 2

    @property
    def deep(self) -> bool:
        """One theme holding at least two thirds of the stories: a deep
        dive."""
        stories = sum(len(t.stories) for t in self.themes) + len(self.other)
        return len(self.themes) == 1 and 3 * len(self.themes[0].stories) >= 2 * stories


NO_THEMES = Grouping((), ())


def story_themes(
    db: sqlite3.Connection,
    user_id: int,
    embeddings: Embeddings,
    stories: Sequence[int],
) -> Grouping:
    """The stories' grouping (item ids in Top order), from each one's best
    topic tag (a user tag first, then the highest confidence) and its vector;
    none while vector features are paused."""
    tags: dict[int, tuple[int, str]] = {}
    rows = db.execute(
        "SELECT t.item_id, p.id, p.name FROM item_topics t"
        " JOIN topics p ON p.id = t.topic_id AND p.user_id = ?"
        " WHERE t.item_id IN (SELECT value FROM json_each(?))"
        " ORDER BY t.item_id, t.source = 'user' DESC, t.confidence DESC, p.id",
        (user_id, _json(stories)),
    )
    for item_id, topic_id, name in rows:
        tags.setdefault(item_id, (topic_id, name))
    vectors = {}
    if not embeddings.paused:
        found = embeddings.vectors
        for item_id in stories:
            vector = found.get(item_id)
            if vector is not None and np.isfinite(vector).all():
                vectors[item_id] = vector
        center = found.center
    else:
        center = np.zeros(0, dtype=np.float32)
    return group(stories, tags, vectors, center)


def group(
    stories: Sequence[int],
    tags: Mapping[int, tuple[int, str]],
    vectors: Mapping[int, np.ndarray],
    center: np.ndarray,
) -> Grouping:
    """The stories (item ids in Top order) grouped:

    1. by their topic tag: a topic with `THEME_STORIES` or more is a theme
       under its name, the others' stories go back to the rest;
    2. the rest with a vector, by average linkage on their centered cosines
       while two groups average `THEME_COSINE`: a group of `THEME_STORIES` or
       more is a theme;
    3. each story left joins the theme whose centered centroid is nearest,
       at `THEME_COSINE` or more, else Other stories;
    4. the `MOST_THEMES` themes whose best story ranks best are kept, in that
       order; the others' stories go to Other stories."""
    rank = {item_id: n for n, item_id in enumerate(stories)}
    by_topic: dict[int, list[int]] = {}
    for item_id in stories:
        if item_id in tags:
            by_topic.setdefault(tags[item_id][0], []).append(item_id)
    groups: list[tuple[list[int], int | None, str | None]] = [
        (members, topic_id, tags[members[0]][1])
        for topic_id, members in by_topic.items()
        if len(members) >= THEME_STORIES
    ]
    taken = {item_id for members, _, _ in groups for item_id in members}
    rest = [item_id for item_id in stories if item_id not in taken]
    unit = _centered(vectors, center)
    clustered = _clusters([i for i in rest if i in unit], unit)
    groups += [(c, None, None) for c in clustered if len(c) >= THEME_STORIES]
    taken |= {item_id for members, _, _ in groups for item_id in members}
    left = [item_id for item_id in rest if item_id not in taken]
    other = _join(left, groups, unit)
    groups.sort(key=lambda found: min(rank[i] for i in found[0]))
    for members, _, _ in groups[MOST_THEMES:]:
        other += members
    themes = tuple(
        Theme(tuple(sorted(members, key=rank.__getitem__)), topic_id, name)
        for members, topic_id, name in groups[:MOST_THEMES]
    )
    return Grouping(themes, tuple(sorted(other, key=rank.__getitem__)))


def _centered(
    vectors: Mapping[int, np.ndarray], center: np.ndarray
) -> dict[int, np.ndarray]:
    """Each vector taken from `center`, at length 1; one that is the center
    has no direction and is left out."""
    unit = {}
    for item_id, vector in vectors.items():
        shifted = vector.astype(np.float64) - center
        length = np.linalg.norm(shifted)
        if length > 1e-9:
            unit[item_id] = shifted / length
    return unit


def _clusters(ids: Sequence[int], unit: Mapping[int, np.ndarray]) -> list[list[int]]:
    """Average-linkage clusters: the two groups of the highest average cosine
    merge while it is at least `THEME_COSINE`."""
    if not ids:
        return []
    matrix = np.stack([unit[i] for i in ids])
    similar = matrix @ matrix.T
    np.fill_diagonal(similar, -np.inf)
    sizes = np.ones(len(ids))
    members = [[i] for i in ids]
    while True:
        flat = int(np.argmax(similar))
        a, b = divmod(flat, len(ids))
        if similar[a, b] < THEME_COSINE:
            break
        # A merged group's average cosine to each other group, by size.
        merged = (sizes[a] * similar[a] + sizes[b] * similar[b]) / (sizes[a] + sizes[b])
        similar[a], similar[:, a] = merged, merged
        similar[b], similar[:, b] = -np.inf, -np.inf
        similar[a, a] = -np.inf
        sizes[a] += sizes[b]
        members[a] += members[b]
        members[b] = []
    return [found for found in members if found]


def _join(
    left: Sequence[int],
    groups: list[tuple[list[int], int | None, str | None]],
    unit: Mapping[int, np.ndarray],
) -> list[int]:
    """Puts each story left in the group whose centroid is nearest, at
    `THEME_COSINE` or more; returns the others."""
    centroids = []
    for members, _, _ in groups:
        found = [unit[i] for i in members if i in unit]
        mean = np.mean(found, axis=0) if found else None
        length = 0.0 if mean is None else float(np.linalg.norm(mean))
        centroids.append(None if mean is None or length < 1e-9 else mean / length)
    joining: list[tuple[int, int]] = []
    other = []
    for item_id in left:
        best, nearest = THEME_COSINE, None
        if item_id in unit:
            for at, centroid in enumerate(centroids):
                if (
                    centroid is not None
                    and (c := float(unit[item_id] @ centroid)) >= best
                ):
                    best, nearest = c, at
        if nearest is None:
            other.append(item_id)
        else:
            joining.append((nearest, item_id))
    for at, item_id in joining:
        groups[at][0].append(item_id)
    return other


def _json(ids: Sequence[int]) -> str:
    return "[" + ",".join(str(int(i)) for i in ids) + "]"
