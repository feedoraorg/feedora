# SPDX-License-Identifier: AGPL-3.0-only

"""A digest's stories grouped by subject (architecture §12, Themes)."""

import numpy as np

from feedora.digests.themes import MOST_THEMES, group
from feedora.embeddings.model import default_spec

THRESHOLDS = default_spec().thresholds

DIMENSION = 16


def axis(n, noise=0.0, seed=0):
    """A vector along axis `n`, with a little noise from `seed`."""
    vector = np.zeros(DIMENSION, dtype=np.float32)
    vector[n] = 1.0
    if noise:
        vector += np.random.default_rng(seed).normal(0, noise, DIMENSION)
    return vector.astype(np.float32)


CENTER = np.zeros(DIMENSION, dtype=np.float32)


def test_stories_close_together_make_a_theme_and_lone_ones_go_to_other():
    # 1-4 on axis 0, 5-8 on axis 1, 9 and 10 each alone.
    vectors = {n: axis(0, 0.05, n) for n in range(1, 5)}
    vectors |= {n: axis(1, 0.05, n) for n in range(5, 9)}
    vectors |= {9: axis(2), 10: axis(3)}
    # Ranked 5 first: its theme comes first.
    ranked = [5, 1, 9, 2, 6, 3, 7, 10, 4, 8]
    found = group(ranked, {}, vectors, CENTER, THRESHOLDS.theme)
    assert [theme.stories for theme in found.themes] == [(5, 6, 7, 8), (1, 2, 3, 4)]
    assert found.other == (9, 10)
    assert found.themed and not found.deep


def test_a_topic_of_three_stories_is_a_theme_under_its_name():
    tags = {1: (7, "Climat"), 2: (7, "Climat"), 3: (7, "Climat")}
    # A topic of two is not a theme: its stories go back to the rest.
    tags |= {4: (8, "Budget"), 5: (8, "Budget")}
    found = group([1, 2, 3, 4, 5, 6], tags, {}, CENTER, THRESHOLDS.theme)
    [theme] = found.themes
    assert (theme.stories, theme.topic_id, theme.name) == ((1, 2, 3), 7, "Climat")
    assert found.other == (4, 5, 6)
    # One theme is not a themed digest; half its stories is not a deep dive.
    assert not found.themed and not found.deep


def test_a_story_left_joins_the_nearest_theme_when_close_enough():
    tags = {n: (7, "Climat") for n in (1, 2, 3)}
    vectors = {n: axis(0, 0.05, n) for n in (1, 2, 3)}
    # 4 is near the topic's stories; 5 is not.
    vectors |= {4: axis(0, 0.1, 4), 5: axis(4)}
    found = group([1, 2, 3, 4, 5], tags, vectors, CENTER, THRESHOLDS.theme)
    assert [theme.stories for theme in found.themes] == [(1, 2, 3, 4)]
    assert found.other == (5,)
    # Four of five stories in one theme: a deep dive.
    assert found.deep


def test_vectors_are_compared_from_the_center():
    # Every vector shares a large common part: only the difference counts.
    common = np.full(DIMENSION, 3.0, dtype=np.float32)
    vectors = {n: common + axis(0, 0.05, n) for n in range(1, 4)}
    vectors |= {n: common + axis(1, 0.05, n) for n in range(4, 7)}
    found = group(list(range(1, 7)), {}, vectors, common, THRESHOLDS.theme)
    assert [theme.stories for theme in found.themes] == [(1, 2, 3), (4, 5, 6)]


def test_at_most_eight_themes_are_kept_the_best_ranked():
    vectors = {}
    ranked = []
    for subject in range(MOST_THEMES + 2):
        stories = [100 * subject + n for n in range(3)]
        vectors |= {s: axis(subject, 0.05, s) for s in stories}
        ranked += stories
    found = group(ranked, {}, vectors, CENTER, THRESHOLDS.theme)
    assert len(found.themes) == MOST_THEMES
    assert [theme.stories[0] for theme in found.themes] == [
        100 * subject for subject in range(MOST_THEMES)
    ]
    assert found.other == (800, 801, 802, 900, 901, 902)


def test_without_vectors_or_topics_nothing_is_grouped():
    found = group([1, 2, 3], {}, {}, CENTER, THRESHOLDS.theme)
    assert found.themes == () and found.other == (1, 2, 3)
    assert not found.themed and not found.deep


def test_neighbouring_subjects_at_a_cosine_under_0_4_stay_apart():
    # Two subjects sharing a part (football: the NFL, college football),
    # their stories' cosines across them 0.36: two themes, not one.
    shared = 0.6
    vectors = {
        n: np.sqrt(1 - shared**2) * axis(0 if n < 4 else 1) + shared * axis(2)
        for n in range(1, 7)
    }
    found = group(list(range(1, 7)), {}, vectors, CENTER, THRESHOLDS.theme)
    assert [theme.stories for theme in found.themes] == [(1, 2, 3), (4, 5, 6)]
