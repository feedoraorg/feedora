"""A narration script's plan and calls (architecture §12, Audio digest): the
stored digest read back as its opening, sections and briefs, the words each
gets within 20 minutes at the voice's pace, and the batches of the calls that
say them."""

import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from feedora.ai.models import ModelSetting
from feedora.ai.tasks import (
    SCRIPT_BRIEF_BATCH,
    SCRIPT_BRIEFS,
    SCRIPT_SECTION_BATCH,
    SCRIPT_SECTIONS,
    SCRIPT_THEMES,
    SECTION_WORDS,
    Detail,
    Language,
    LimitTooSmall,
    Prompt,
    SpokenBrief,
    SpokenSection,
    spoken,
    spoken_digest,
)
from feedora.items.listing import sources_of

SCRIPT_MINUTES = 20
"""How long a script reads at the voice's pace, at most."""

FIRST_PACE = 120
"""Words a minute until a voice's own pace is learned."""

FRAME_WORDS = 100
"""The script's words for its greeting, its lead-in to the briefs and its
sign-off."""

SECTION_SHARE = 2 / 3
"""The most of the room the sections take, so the briefs keep some."""

SECTION_MIN_WORDS = 30
"""The least a section is given aloud."""

BRIEF_SPOKEN_WORDS = 15
"""About what a brief said in full is given: one spoken sentence."""

THEME_WORDS = 200
"""The words kept for the briefs summed up by theme."""


@dataclass(frozen=True)
class DigestSection:
    heading: str
    text: str
    item_id: int | None


@dataclass(frozen=True)
class DigestBrief:
    text: str
    item_id: int | None


@dataclass(frozen=True)
class DigestParts:
    """The stored digest as the script is made from it, in its order."""

    opening: str
    sections: tuple[DigestSection, ...]
    briefs: tuple[DigestBrief, ...]


_ITEM = re.compile(r"feedora:item/(\d+)", re.IGNORECASE)
_ESCAPE = re.compile(r"\\([\\`*_\[\]()<>#|~!+\-.=])")
_BRIEF = re.compile(r"^[-*+][ \t]+")
_HEADING = re.compile(r"^#{1,6}[ \t]")


def _said(markdown: str) -> str:
    """Markdown as said: its links and addresses gone, its escapes undone,
    its marks removed."""
    return spoken(_ESCAPE.sub(r"\1", spoken_digest(markdown)))


def _item(markdown: str) -> int | None:
    found = _ITEM.search(markdown)
    return int(found[1]) if found else None


def read_digest(text: str) -> DigestParts:
    """The opening (the paragraphs before the first heading), the sections
    (each `## ` heading and what follows it, linking its first article) and
    the briefs (the list lines linking an article). Other headings, and
    lines among the briefs, aren't said."""
    opening: list[str] = []
    sections: list[DigestSection] = []
    briefs: list[DigestBrief] = []
    heading: str | None = None
    body: list[str] = []

    def close() -> None:
        if heading is not None:
            block = "\n".join(body)
            sections.append(
                DigestSection(_said(heading), _said(block), _item(heading + block))
            )

    for line in text.split("\n"):
        if _BRIEF.match(line) and _ITEM.search(line):
            close()
            heading, body = None, []
            said = _said(_BRIEF.sub("", line))
            if said:
                briefs.append(DigestBrief(said, _item(line)))
        elif line.startswith("## "):
            close()
            heading, body = line[3:], []
        elif briefs or _HEADING.match(line):
            continue
        elif heading is not None:
            body.append(line)
        else:
            opening.append(line)
    close()
    return DigestParts(_said("\n".join(opening)), tuple(sections), tuple(briefs))


@dataclass(frozen=True)
class ScriptPlan:
    """Each part's spoken share within `words`."""

    words: int
    """The most the script says: `SCRIPT_MINUTES` at the voice's pace."""
    sections: int
    section_words: int
    full: int
    """The best briefs, said in full."""
    themed: int
    """The other briefs, summed up by theme."""

    @property
    def planned(self) -> int:
        """About how long the script is."""
        themes = THEME_WORDS if self.themed else 0
        full = self.full * BRIEF_SPOKEN_WORDS
        return FRAME_WORDS + self.sections * self.section_words + full + themes


def script_plan(
    sections: int, briefs: int, detail: Detail, pace: float = FIRST_PACE
) -> ScriptPlan:
    """The sections at the detail level's words, fewer when they'd take more
    than `SECTION_SHARE` of the room (at least `SECTION_MIN_WORDS`); then the
    best briefs at `BRIEF_SPOKEN_WORDS` each, as many as fit while
    `THEME_WORDS` are kept for the others, when any are left."""
    words = round(SCRIPT_MINUTES * pace)
    room = words - FRAME_WORDS
    section = SECTION_WORDS[detail]
    share = int(room * SECTION_SHARE)
    if sections and sections * section > share:
        section = max(SECTION_MIN_WORDS, share // sections)
    rest = room - sections * section
    full = briefs
    if briefs * BRIEF_SPOKEN_WORDS > rest:
        full = max(0, min(briefs, (rest - THEME_WORDS) // BRIEF_SPOKEN_WORDS))
    return ScriptPlan(words, sections, section, full, briefs - full)


@dataclass(frozen=True)
class ScriptCall:
    kind: Literal["sections", "briefs", "themes"]
    numbers: tuple[int, ...]
    """The numbers it says: sections from 1, then the briefs said in full;
    none for the themes."""
    prompt: Prompt


@dataclass(frozen=True)
class ScriptCalls:
    plan: ScriptPlan
    parts: DigestParts
    sections: tuple[SpokenSection, ...]
    full: tuple[SpokenBrief, ...]
    themed: tuple[SpokenBrief, ...]
    calls: tuple[ScriptCall, ...]

    @property
    def tokens(self) -> int:
        """The estimated input of all its calls, retries aside."""
        return sum(call.prompt.tokens for call in self.calls)


def script_calls(
    parts: DigestParts,
    sites: dict[int, str],
    *,
    detail: Detail,
    pace: float,
    language: Language,
    extra_instructions: str,
    max_input_tokens: int,
) -> ScriptCalls:
    """The calls that say the digest's parts within its plan: its sections
    in batches of `SCRIPT_SECTION_BATCH`, the first with the greeting; the
    briefs said in full in batches of `SCRIPT_BRIEF_BATCH`, the first with
    the lead-in, the last with the sign-off when none are summed up; then one
    call on the others, with the sign-off. `sites` names the site of each
    article a section links."""
    plan = script_plan(len(parts.sections), len(parts.briefs), detail, pace)
    sections = tuple(
        SpokenSection(
            n,
            section.heading,
            section.text,
            None if section.item_id is None else sites.get(section.item_id),
        )
        for n, section in enumerate(parts.sections, 1)
    )
    first = len(sections) + 1
    briefs = [SpokenBrief(n, brief.text) for n, brief in enumerate(parts.briefs, first)]
    full, themed = tuple(briefs[: plan.full]), tuple(briefs[plan.full :])

    def section_prompt(chunk: Sequence[SpokenSection]) -> Prompt:
        greeting = len(sections) if chunk[0] is sections[0] else None
        return SCRIPT_SECTIONS.prompt(
            sections=chunk,
            greeting=greeting,
            # No brief follows: the last section batch signs off.
            sign_off=chunk[-1] is sections[-1] and not briefs,
            words=plan.section_words,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    def brief_prompt(chunk: Sequence[SpokenBrief]) -> Prompt:
        return SCRIPT_BRIEFS.prompt(
            briefs=chunk,
            lead_in=chunk[0] is full[0],
            sign_off=chunk[-1] is full[-1] and not themed,
            words=BRIEF_SPOKEN_WORDS,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    calls = [
        ScriptCall("sections", tuple(s.number for s in chunk), built)
        for chunk, built in _batches(sections, SCRIPT_SECTION_BATCH, section_prompt)
    ]
    calls += [
        ScriptCall("briefs", tuple(b.number for b in chunk), built)
        for chunk, built in _batches(full, SCRIPT_BRIEF_BATCH, brief_prompt)
    ]
    if themed:
        calls.append(
            ScriptCall(
                "themes",
                (),
                SCRIPT_THEMES.prompt(
                    briefs=themed,
                    language=language,
                    extra_instructions=extra_instructions,
                    max_input_tokens=max_input_tokens,
                ),
            )
        )
    return ScriptCalls(plan, parts, sections, full, themed, tuple(calls))


def _batches[T](
    entries: Sequence[T], size: int, prompt: Callable[[Sequence[T]], Prompt]
) -> list[tuple[tuple[T, ...], Prompt]]:
    """The entries in batches of `size`, each with its prompt; a batch too big
    for the model's room is halved until it fits, down to one entry, then
    `LimitTooSmall`."""
    batches, start = [], 0
    while start < len(entries):
        chunk = tuple(entries[start : start + size])
        try:
            built = prompt(chunk)
        except LimitTooSmall:
            if size == 1:
                raise
            size = max(1, size // 2)
            continue
        batches.append((chunk, built))
        start += len(chunk)
    return batches


OUTPUT_TASK = "audio_script"
"""The task a script's output ratio is learned for, all its calls together."""


def planned_script(
    db: sqlite3.Connection,
    digest: str,
    *,
    detail: Detail,
    language: Language,
    setting: ModelSetting,
    pace: float = FIRST_PACE,
) -> ScriptCalls:
    """The stored digest's script calls, each section's site read from the
    database: the first source of the article it links."""
    parts = read_digest(digest)
    linked = [s.item_id for s in parts.sections if s.item_id is not None]
    sites = {
        item_id: found[0].title
        for item_id, found in sources_of(db, linked).items()
        if found
    }
    return script_calls(
        parts,
        sites,
        detail=detail,
        pace=pace,
        language=language,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
