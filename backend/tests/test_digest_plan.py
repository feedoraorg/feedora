"""A digest's calls planned from its stories (architecture §12, Writing)."""

import pytest

from feedora.ai import tasks
from feedora.ai.tasks import DIGEST_BRIEFS, DigestStory, Language
from feedora.digests.writing import plan

FRENCH = Language("fr", "French")


def _stories(count, text="Le texte."):
    return [
        DigestStory(
            n, f"Titre {n}", ["Le Monde"], "2026-11-20", text if n % 7 else None
        )
        for n in range(1, count + 1)
    ]


def _plan(stories, max_input_tokens=128_000, detail="medium", extra=""):
    return plan(
        stories,
        source=None,
        days=1,
        language=FRENCH,
        detail=detail,
        extra_instructions=extra,
        max_input_tokens=max_input_tokens,
    )


def test_sections_and_briefs_are_batched_in_order_by_number():
    digest = _plan(_stories(200))
    kinds = [batch.kind for batch in digest.batches]
    sections = [b for b in digest.batches if b.kind == "sections"]
    briefs = [b for b in digest.batches if b.kind == "briefs"]
    assert kinds == ["sections"] * len(sections) + ["briefs"] * len(briefs)
    assert all(len(batch.stories) <= tasks.SECTION_BATCH for batch in sections)
    # The best with a text are sections (story 7 has none: a brief).
    written = [entry.number for batch in sections for entry in batch.stories]
    assert written == [n for n in range(1, 27) if n % 7]
    listed = [entry.number for batch in briefs for entry in batch.stories]
    assert listed == sorted(set(range(1, 201)) - set(written))
    assert [len(batch.stories) for batch in briefs] == [60, 60, 57]
    assert (digest.sections, digest.briefs) == (23, 177)
    assert digest.covered == tuple(range(1, 201))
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
    assert max(len(b.stories) for b in briefs) < tasks.BRIEF_BATCH
    assert sum(len(b.stories) for b in briefs) == tight.briefs


def test_a_limit_without_room_for_one_story_is_refused():
    with pytest.raises(tasks.LimitTooSmall):
        _plan(_stories(3), max_input_tokens=DIGEST_BRIEFS.max_output_tokens + 100)


def test_a_section_batch_too_big_for_the_extra_instructions_is_split():
    stories = _stories(2, "mot " * 2_000)
    digest = _plan(stories, max_input_tokens=8_000, extra="Sois concis. " * 260)
    sections = [b for b in digest.batches if b.kind == "sections"]
    assert [len(b.stories) for b in sections] == [1, 1]
