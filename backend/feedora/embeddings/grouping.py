"""Grouping articles by subject on their centered vectors (architecture
§10.3, §12 Themes, §10.6): what themed digests and Trending share."""

from collections.abc import Mapping

import numpy as np

SUBJECT_COSINE = 0.40
"""The average centered cosine two groups need to merge: on 200 real stories,
0.35 merged neighbouring subjects (the NFL and college football) and 0.45
split one; a replay of the maintainer's feeds grouped English and French
articles on one event at it."""


def centered(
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


def average_linkage(
    matrix: np.ndarray, cosine: float = SUBJECT_COSINE
) -> list[list[int]]:
    """Average-linkage clusters of the rows of `matrix` (unit vectors), as
    lists of row numbers: the two groups of the highest average cosine merge
    while it is at least `cosine`."""
    count = len(matrix)
    if not count:
        return []
    similar = matrix @ matrix.T
    np.fill_diagonal(similar, -np.inf)
    sizes = np.ones(count)
    members = [[n] for n in range(count)]
    while True:
        a, b = divmod(int(np.argmax(similar)), count)
        if similar[a, b] < cosine:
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
