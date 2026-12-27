# SPDX-License-Identifier: AGPL-3.0-only

"""Search's semantic matches on centered cosines (architecture §9)."""

import numpy as np

from feedora.embeddings.vectors import Vectors
from feedora.items import semantic


def unit(*values) -> np.ndarray:
    vector = np.array(values, np.float32)
    return vector / np.linalg.norm(vector)


def test_semantic_matches_are_ranked_by_centered_cosine():
    # Every article is mostly on the first axis, as articles share a site's
    # style or a language: the center takes it out.
    vectors = Vectors(3)
    articles = {
        1: unit(1, 0.05, 0),
        2: unit(1, 0, 0.6),
        3: unit(1, -0.05, 0),
        4: unit(1, 0, -0.6),
        5: unit(1, 0.3, 0),
    }
    for item_id, vector in articles.items():
        vectors.add(item_id, vector)
    query = unit(1, 0.2, 0.3)
    plain = {item_id: float(vector @ query) for item_id, vector in articles.items()}
    assert max(plain, key=plain.__getitem__) == 5
    # Centered, 2 leads, and those that only share the style aren't matches.
    assert semantic.nearest(vectors, query, 5) == [2, 5]
