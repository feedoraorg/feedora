"""A narration script's plan and calls (architecture §12, Audio digest): the
stored digest read back as its opening, sections and briefs, the words each
gets within 20 minutes at the voice's pace, and the batches of the calls that
say them."""

import asyncio
import json
import re
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

from feedora.ai.calls import call
from feedora.ai.client import Client, ProviderError, Target, Usage, summed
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
    LlmTask,
    Prompt,
    SpokenBrief,
    SpokenSection,
    Tagged,
    answer_text,
    looping,
    spoken,
    spoken_digest,
    spoken_words,
)

SCRIPT_MINUTES = 20
"""How long a script is planned to read at the voice's pace."""

SCRIPT_SLACK = 0.1
"""How far past its plan a script may run (22 minutes) before it loses theme
sentences: sections often run a little long. Nothing else is ever cut, so
sections and briefs far over their plan still pass it."""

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
        # The greeting is told the whole digest's count, not its batch's.
        greeting = len(sections) + len(briefs) if chunk[0] is sections[0] else None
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


SCRIPT_CALLS = 2
"""The most calls of one script out at once."""


@dataclass(frozen=True)
class Script:
    text: str
    usage: Usage
    whole: bool
    """Every call answered as planned: none asked again or stopped."""


async def write_script(
    client: Client,
    db: sqlite3.Connection,
    target: Target,
    planned: ScriptCalls,
    *,
    language: Language,
    extra_instructions: str,
    max_input_tokens: int,
    check: Callable[[], None],
) -> Script:
    """The script, its calls at most `SCRIPT_CALLS` at once and `check`ed
    before each: every section and full brief said once, the missing ones
    asked once more, then read from the digest's own text; joined in order
    within the plan's words."""
    writer = _Script(client, db, target, planned, check)
    writer.common = {
        "language": language,
        "extra_instructions": extra_instructions,
        "max_input_tokens": max_input_tokens,
    }
    return await writer.run()


class _Script:
    def __init__(
        self,
        client: Client,
        db: sqlite3.Connection,
        target: Target,
        planned: ScriptCalls,
        check: Callable[[], None],
    ) -> None:
        self.client, self.db, self.target = client, db, target
        self.planned, self.check = planned, check
        self.gate = asyncio.Semaphore(SCRIPT_CALLS)
        self.usages: list[Usage] = []
        self.whole = True
        # The last section batch's, when no brief follows.
        self.sign_off: str | None = None
        self.common: dict = {}

    async def run(self) -> Script:
        planned = self.planned
        tasks = [asyncio.ensure_future(self._call(call)) for call in planned.calls]
        try:
            results = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        said: dict[int, str] = {}
        paragraphs: list[tuple[str, tuple[int, ...]]] = []
        themes: tuple[str, ...] = ()
        lead_in = sign_off = None
        for result in results:
            if isinstance(result, Tagged):
                paragraphs.extend(result.paragraphs)
                lead_in = lead_in or result.lead_in
                sign_off = result.sign_off or sign_off
            elif isinstance(result, dict):
                said.update(result)
            else:
                themes, sign_off = result[0], result[1] or sign_off
        # Without its own, the digest's opening greets the listener.
        greeting = said.pop(0, None) or planned.parts.opening or None
        sign_off = sign_off or self.sign_off
        text = _joined(
            planned, greeting, said, lead_in, paragraphs, list(themes), sign_off
        )
        if not text:
            raise ProviderError("ai_bad_response", "The model wrote no script.")
        return Script(text, summed(self.usages), self.whole)

    async def _ask(self, task: LlmTask, prompt: str) -> str:
        """One call's answer, stopped once it loops."""
        async with self.gate:
            self.check()
            usage, parts = Usage(), []
            self.usages.append(usage)
            messages = [{"role": "user", "content": prompt}]
            async with aclosing(
                call(self.client, self.db, task, self.target, messages, usage=usage)
            ) as deltas:
                async for delta in deltas:
                    parts.append(delta)
                    if "\n" in delta and looping("".join(parts)):
                        self.whole = False
                        break
            return answer_text("".join(parts))

    async def _call(
        self, planned: ScriptCall
    ) -> dict[int, str] | Tagged | tuple[tuple[str, ...], str | None]:
        """The call's answers, the numbers it left out asked once more."""
        if planned.kind == "themes":
            return SCRIPT_THEMES.answers(
                await self._ask(SCRIPT_THEMES, planned.prompt.text)
            )
        if planned.kind == "sections":
            asked = list(planned.numbers)
            if asked[0] == 1:
                asked.insert(0, 0)
            answer = await self._ask(SCRIPT_SECTIONS, planned.prompt.text)
            found = SCRIPT_SECTIONS.answers(answer, asked)
            self.sign_off = SCRIPT_SECTIONS.sign_off(answer) or self.sign_off
            missing = [n for n in planned.numbers if n not in found]
            if missing:
                self.whole = False
                by_number = {s.number: s for s in self.planned.sections}
                retry = SCRIPT_SECTIONS.prompt(
                    sections=[by_number[n] for n in missing],
                    greeting=None,
                    sign_off=False,
                    words=self.planned.plan.section_words,
                    **self.common,
                )
                again = SCRIPT_SECTIONS.answers(
                    await self._ask(SCRIPT_SECTIONS, retry.text), missing
                )
                found.update(again)
            return found
        first = await self._ask(SCRIPT_BRIEFS, planned.prompt.text)
        tagged = SCRIPT_BRIEFS.answers(first, planned.numbers)
        covered = {n for _, numbers in tagged.paragraphs for n in numbers}
        missing = [n for n in planned.numbers if n not in covered]
        if not missing:
            return tagged
        self.whole = False
        by_number = {b.number: b for b in self.planned.full}
        retry = SCRIPT_BRIEFS.prompt(
            briefs=[by_number[n] for n in missing],
            lead_in=False,
            sign_off=False,
            words=BRIEF_SPOKEN_WORDS,
            **self.common,
        )
        again = SCRIPT_BRIEFS.answers(
            await self._ask(SCRIPT_BRIEFS, retry.text), missing
        )
        return Tagged(
            tagged.paragraphs + again.paragraphs, tagged.lead_in, tagged.sign_off
        )


def _joined(
    planned: ScriptCalls,
    greeting: str | None,
    said: dict[int, str],
    lead_in: str | None,
    paragraphs: list[tuple[str, tuple[int, ...]]],
    themes: list[str],
    sign_off: str | None,
) -> str:
    """The script in order: greeting, sections, lead-in, briefs, themes,
    sign-off; a section or full brief never said reads the digest's own text.
    Past the plan's words and its slack, theme sentences go, from the last;
    never a section, a full brief or the sign-off."""
    sections = [
        said.get(s.number) or s.text
        for s in planned.sections
        if said.get(s.number) or s.text
    ]
    covered = {n for _, numbers in paragraphs for n in numbers}
    briefs = [text for text, _ in paragraphs]
    briefs += [b.text for b in planned.full if b.number not in covered]
    head = [p for p in (greeting, *sections, lead_in if briefs else None) if p]
    tail = [sign_off] if sign_off else []

    def words() -> int:
        return sum(spoken_words(p) for p in (*head, *briefs, *themes, *tail))

    most = planned.plan.words * (1 + SCRIPT_SLACK)
    while themes and words() > most:
        themes.pop()
    return "\n\n".join([*head, *briefs, *themes, *tail])


def spoken_site(title: str | None) -> str:
    """A feed's title as its site is named aloud: without the feed's section
    part (`World news | The Guardian`, `www.espn.com - TOP`) or a leading
    `www.`. A name the user gave is said as it is."""
    name = (title or "").strip()
    name = name.rsplit(" | ", 1)[-1]
    for dash in (" - ", " \u2013 ", " \u2014 "):
        name = name.split(dash, 1)[0]
    name = name.strip()
    return name[4:] if name.lower().startswith("www.") else name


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
    database: the first source of the article it links, as said aloud."""
    parts = read_digest(digest)
    linked = [s.item_id for s in parts.sections if s.item_id is not None]
    rows = db.execute(
        # First seen first, as an article's sources are listed.
        "SELECT a.item_id, s.custom_title, s.title FROM item_sources a"
        " JOIN sources s ON s.id = a.source_id"
        " WHERE a.item_id IN (SELECT value FROM json_each(?))"
        " GROUP BY a.item_id, s.id ORDER BY min(a.first_seen_at), s.id",
        (json.dumps(linked),),
    )
    sites: dict[int, str] = {}
    for item_id, custom, title in rows:
        name = custom.strip() if custom and custom.strip() else spoken_site(title)
        if name:
            sites.setdefault(item_id, name)
    return script_calls(
        parts,
        sites,
        detail=detail,
        pace=pace,
        language=language,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
