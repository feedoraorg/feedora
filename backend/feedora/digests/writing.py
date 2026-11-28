"""Writing a digest (architecture §12, Writing): its calls planned from the
selected stories."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from feedora.ai.tasks import (
    BRIEF_BATCH,
    DIGEST_BRIEFS,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    Detail,
    DigestStory,
    Language,
    LimitTooSmall,
    Numbered,
    Prompt,
    digest_sections,
)


@dataclass(frozen=True)
class Batch:
    kind: Literal["sections", "briefs"]
    stories: tuple[Numbered, ...]
    prompt: Prompt


@dataclass(frozen=True)
class DigestPlan:
    """A digest's calls: its opening, then its batches in their order."""

    stories: tuple[DigestStory, ...]
    """Every story it holds, in its order: story N is `stories[N - 1]`."""
    opening: Prompt
    batches: tuple[Batch, ...]
    language: Language
    detail: Detail
    extra_instructions: str
    max_input_tokens: int

    @property
    def covered(self) -> tuple[int, ...]:
        return tuple(story.item_id for story in self.stories)

    @property
    def sections(self) -> int:
        return sum(len(b.stories) for b in self.batches if b.kind == "sections")

    @property
    def briefs(self) -> int:
        return len(self.stories) - self.sections

    @property
    def tokens(self) -> int:
        """The estimated input of all its calls, retries aside."""
        return self.opening.tokens + sum(b.prompt.tokens for b in self.batches)


def plan(
    stories: Sequence[DigestStory],
    *,
    source: str | None,
    days: int,
    language: Language,
    detail: Detail,
    extra_instructions: str,
    max_input_tokens: int,
) -> DigestPlan:
    """The best `digest_sections` stories with a text as sections, in batches
    of `DIGEST_SECTIONS.batch_size`; the others as briefs, in batches of
    `BRIEF_BATCH`; either fewer at once when a batch doesn't fit. Raises
    `LimitTooSmall` when not even one story fits a call."""
    opening = DIGEST_OPENING.prompt(
        source=source,
        days=days,
        stories=stories,
        language=language,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
    )
    count = digest_sections(detail, len(stories))
    numbered = [
        Numbered(n, story, story.text or "") for n, story in enumerate(stories, 1)
    ]
    sections = [entry for entry in numbered[:count] if entry.text]
    taken = {entry.number for entry in sections}
    briefs = [entry for entry in numbered if entry.number not in taken]
    batches = _batches(
        "sections",
        sections,
        DIGEST_SECTIONS.batch_size(max_input_tokens, detail),
        lambda chunk: DIGEST_SECTIONS.prompt(
            stories=chunk,
            language=language,
            detail=detail,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        ),
    )
    batches += _batches(
        "briefs",
        briefs,
        BRIEF_BATCH,
        lambda chunk: DIGEST_BRIEFS.prompt(
            stories=chunk,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        ),
    )
    return DigestPlan(
        stories=tuple(stories),
        opening=opening,
        batches=tuple(batches),
        language=language,
        detail=detail,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
    )


def _batches(
    kind: Literal["sections", "briefs"],
    stories: Sequence[Numbered],
    size: int,
    prompt: Callable[[tuple[Numbered, ...]], Prompt],
) -> list[Batch]:
    """The stories in batches of `size`, or fewer when a batch doesn't fit
    the model's room (its extra instructions, long titles): halved down to
    one story, then `LimitTooSmall`."""
    batches, start = [], 0
    while start < len(stories):
        chunk = tuple(stories[start : start + size])
        try:
            built = prompt(chunk)
        except LimitTooSmall:
            if size == 1:
                raise
            size = max(1, size // 2)
            continue
        batches.append(Batch(kind, chunk, built))
        start += len(chunk)
    return batches
