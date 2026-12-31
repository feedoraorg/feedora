# SPDX-License-Identifier: AGPL-3.0-only

"""A digest's calls planned from its stories (architecture §12, Writing)."""

import pytest

from feedora.ai.tasks.base import Language, LimitTooSmall
from feedora.ai.tasks.digests import (
    BRIEF_BATCH,
    DIGEST_BRIEFS,
    SECTION_BATCH,
    SECTION_WORDS,
    DigestStory,
    digest_sections,
)
from feedora.digests.themes import NO_THEMES, Grouping, Theme
from feedora.digests.writing import plan

FRENCH = Language("fr", "French")


def _stories(count, text="mot " * 180):
    return [
        DigestStory(
            n, f"Titre {n}", ["Le Monde"], "2026-11-20", text if n % 7 else None
        )
        for n in range(1, count + 1)
    ]


def _plan(
    stories, max_input_tokens=128_000, detail="medium", extra="", grouping=NO_THEMES
):
    return plan(
        stories,
        grouping=grouping,
        scope="stream",
        name="",
        language=FRENCH,
        detail=detail,
        extra_instructions=extra,
        max_input_tokens=max_input_tokens,
    )


def test_sections_and_briefs_are_batched_in_order_by_number():
    digest = _plan(_stories(200, "mot " * 90))
    kinds = [batch.kind for batch in digest.batches]
    sections = [b for b in digest.batches if b.kind == "sections"]
    briefs = [b for b in digest.batches if b.kind == "briefs"]
    assert kinds == ["sections"] * len(sections) + ["briefs"] * len(briefs)
    assert all(len(batch.stories) <= SECTION_BATCH for batch in sections)
    # The best with a text are sections (story 7 has none: a brief, and the
    # next with a text takes its section), numbered first.
    written = [entry.story.item_id for batch in sections for entry in batch.stories]
    assert written == [n for n in range(1, 31) if n % 7]
    listed = [entry.story.item_id for batch in briefs for entry in batch.stories]
    assert listed == sorted(set(range(1, 201)) - set(written))
    numbers = [entry.number for batch in digest.batches for entry in batch.stories]
    assert numbers == list(range(1, 201))
    assert [len(batch.stories) for batch in briefs] == [60, 60, 54]
    assert (digest.sections, digest.briefs) == (26, 174)
    assert digest.covered == (*written, *listed)
    # Given in Top order: each story's rank is its id.
    assert digest.ranks == digest.covered
    assert digest.tokens == digest.opening.tokens + sum(
        batch.prompt.tokens for batch in digest.batches
    )


def test_a_small_model_gets_smaller_batches():
    digest = _plan(_stories(200, "mot " * 3_000), max_input_tokens=10_000)
    sizes = {len(b.stories) for b in digest.batches if b.kind == "sections"}
    assert sizes <= {1, 2, 3, 4} and max(sizes) > 1
    for batch in digest.batches:
        assert batch.prompt.tokens < 10_000
    # Too little room for 60 headlines: fewer briefs a call, every one kept.
    tight = _plan(_stories(200), max_input_tokens=DIGEST_BRIEFS.max_output_tokens + 900)
    briefs = [b for b in tight.batches if b.kind == "briefs"]
    assert max(len(b.stories) for b in briefs) < BRIEF_BATCH
    assert sum(len(b.stories) for b in briefs) == tight.briefs


def test_a_limit_without_room_for_one_story_is_refused():
    with pytest.raises(LimitTooSmall):
        _plan(_stories(3), max_input_tokens=DIGEST_BRIEFS.max_output_tokens + 100)


def test_a_section_batch_too_big_for_the_extra_instructions_is_split():
    stories = _stories(2, "mot " * 2_000)
    digest = _plan(stories, max_input_tokens=8_000, extra="Sois concis. " * 260)
    sections = [b for b in digest.batches if b.kind == "sections"]
    assert [len(b.stories) for b in sections] == [1, 1]


@pytest.mark.parametrize("detail", ["short", "medium", "long"])
def test_a_story_too_thin_for_a_section_is_a_brief_and_passes_it_on(detail):
    words = SECTION_WORDS[detail]
    stories = _stories(200, "mot " * words)
    # One word too few: a brief, and the first story past the count gets its
    # section. A Chinese character counts as one word.
    thin = "mot " * (words - 1)
    stories[0] = DigestStory(1, "Titre 1", ["Le Monde"], "2026-11-20", thin)
    stories[1] = DigestStory(2, "标题", ["人民日报"], "2026-11-20", "字" * words)
    count = digest_sections(detail, 200)
    digest = _plan(stories, detail=detail)
    written = [
        entry.story.item_id
        for batch in digest.batches
        if batch.kind == "sections"
        for entry in batch.stories
    ]
    # Story 7 and its multiples have no text: their sections are passed on too.
    assert written == [n for n in range(2, 200) if n % 7][:count]
    assert digest.sections == count


def test_relevance_chooses_the_sections_and_the_digest_shows_them_oldest_first():
    # Given best first, the best ones the newest.
    stories = [
        DigestStory(
            n,
            f"Titre {n}",
            ["Le Monde"],
            "2026-11-20",
            "mot " * 90 if n <= 3 else None,
            listed_at=f"2026-11-{30 - n:02d}T08:00:00Z",
        )
        for n in range(1, 7)
    ]
    digest = _plan(stories)
    assert digest.covered == (3, 2, 1, 6, 5, 4)
    assert digest.ranks == (3, 2, 1, 6, 5, 4)
    numbered = {
        entry.number: (batch.kind, entry.story.item_id)
        for batch in digest.batches
        for entry in batch.stories
    }
    assert numbered == {
        1: ("sections", 3),
        2: ("sections", 2),
        3: ("sections", 1),
        4: ("briefs", 6),
        5: ("briefs", 5),
        6: ("briefs", 4),
    }
    # The opening still sees them best first.
    assert digest.opening.text.index("Titre 1") < digest.opening.text.index("Titre 3")


def test_a_themed_digest_is_ordered_by_theme_each_best_story_a_section():
    # Theme 1: stories 150-159, far down in rank; theme 2: the even stories
    # up to 20; the rest are Other stories.
    first = tuple(range(150, 160))
    second = tuple(range(2, 21, 2))
    grouping = Grouping(
        (Theme(first, 4, "Climat"), Theme(second)),
        tuple(n for n in range(1, 201) if n not in {*first, *second}),
    )
    digest = _plan(_stories(200, "mot " * 90), grouping=grouping)
    covered, themes = list(digest.covered), list(digest.themes)
    # Each theme's stories, then Other stories.
    assert set(covered[:10]) == set(first) and themes[:10] == [1] * 10
    assert set(covered[10:20]) == set(second) and themes[10:20] == [2] * 10
    assert themes[20:] == [None] * 180
    sections = [
        entry.story.item_id
        for batch in digest.batches
        if batch.kind == "sections"
        for entry in batch.stories
    ]
    # Theme 1's best story has a section first, the rest go by rank.
    assert sections[0] == 150 and 151 not in sections
    assert digest.sections == 26
    # Each part's sections, then its briefs: the batches follow the digest.
    numbers = [entry.number for batch in digest.batches for entry in batch.stories]
    assert numbers == list(range(1, 201))
    parts = [(b.kind, digest.themes[b.stories[0].number - 1]) for b in digest.batches]
    assert parts[:3] == [("sections", 1), ("briefs", 1), ("sections", 2)]
    # A topic's theme is named after it; the other is named by a call, after
    # its best story until then.
    assert digest.theme_names() == (("Climat", 4), ("Titre 2", None))
    assert digest.theme_names({2: "Économie"}) == (("Climat", 4), ("Économie", None))
    assert digest.naming is not None and "Number: 2\n- Titre 2\n" in digest.naming.text
    assert "Number: 1" not in digest.naming.text
    assert digest.tokens == digest.opening.tokens + digest.naming.tokens + sum(
        batch.prompt.tokens for batch in digest.batches
    )
    assert "in this order: Climat; Titre 2." in digest.opening.text
    assert (
        "in this order: Climat; Économie."
        in digest.opening_prompt({2: "Économie"}).text
    )


def test_a_digest_with_one_theme_is_not_ordered_by_it():
    grouping = Grouping((Theme((4, 5, 6, 7, 8, 9, 10)),), (1, 2, 3))
    digest = _plan(_stories(10, "mot " * 90), grouping=grouping)
    assert digest.themes == (None,) * 10 and digest.theme_names() == ()
    assert digest.naming is None and "theme by theme" not in digest.opening.text
    # Its sections, then story 7, without text, as a brief.
    assert digest.covered == (1, 2, 3, 4, 5, 6, 8, 9, 10, 7)
    assert grouping.deep


def test_the_calls_read_no_link_address():
    text = "mot " * 180 + "[Quitter](https://example.com/leave?token=t)"
    plan = _plan(_stories(40, text))
    assert {batch.kind for batch in plan.batches} == {"sections", "briefs"}
    for batch in plan.batches:
        assert "example.com/leave" not in batch.prompt.text
    assert "[Quitter]" in plan.batches[0].prompt.text
