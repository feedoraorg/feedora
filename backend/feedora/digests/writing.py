"""Writing a digest (architecture §12, Writing): its calls planned from the
selected stories, run at most `DIGEST_CALLS` at once, their answers read by
number as they come, and the Markdown the app builds from them, streamed in
order: each part once fixed, the one being written as a draft."""

import asyncio
import dataclasses
import re
import sqlite3
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from feedora.ai.calls import answer as answer_call
from feedora.ai.client import Client, ProviderError, Target, Usage, summed
from feedora.ai.tasks import (
    BRIEF_BATCH,
    BRIEF_WORDS,
    DIGEST_BRIEFS,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    DIGEST_THEMES,
    SECTION_WORDS,
    THEME_NAME_WORDS,
    THEME_TITLES,
    Detail,
    DigestStory,
    Language,
    LimitTooSmall,
    LlmTask,
    NamedTheme,
    Numbered,
    Prompt,
    Section,
    digest_sections,
    numbered,
    spoken_words,
    unlinked,
)
from feedora.core.problems import Problem
from feedora.core.sse import event
from feedora.digests.jobs import Draft
from feedora.digests.themes import NO_THEMES, Grouping

DIGEST_CALLS = 2
"""The most calls of one digest out at once."""

OPENING_WORDS = 60
"""About how long the opening is: two or three sentences."""


@dataclass(frozen=True)
class Batch:
    kind: Literal["sections", "briefs"]
    stories: tuple[Numbered, ...]
    prompt: Prompt
    closes: bool = False
    """The last batch of a theme of sections only: its untold sections are
    listed after it, in their theme."""


@dataclass(frozen=True)
class DigestPlan:
    """A digest's calls: its opening, then its batches in their order."""

    stories: tuple[DigestStory, ...]
    """Every story it holds, in its order: story N is `stories[N - 1]`."""
    top: tuple[DigestStory, ...]
    """The same in Top order, as the opening's headlines list them."""
    ranks: tuple[int, ...]
    """Each story's place in Top order, from 1, as `stories`."""
    themes: tuple[int | None, ...]
    """Each story's theme number, from 1, as `stories`; None in Other stories
    and in a digest without themes."""
    grouping: Grouping
    """Its themes, when it has at least 2; for a deep dive, its one theme."""
    opening: Prompt
    """Its opening's, told the themes' names as they stand before the naming
    call: the one sent is told those the call gave."""
    naming: Prompt | None
    """The call naming its themes not named after a topic, if any."""
    batches: tuple[Batch, ...]
    scope: str
    name: str
    """Its scope's name as the opening gives it, which it is stored under."""
    language: Language
    detail: Detail
    extra_instructions: str
    max_input_tokens: int

    @property
    def covered(self) -> tuple[int, ...]:
        return tuple(story.item_id for story in self.stories)

    def theme_names(
        self, named: Mapping[int, str] | None = None
    ) -> tuple[tuple[str, int | None], ...]:
        """Each theme's name and topic, in order: a topic's name, else the
        name `named` gives its number, else its best story's title; none
        without themes."""
        return _theme_names(self.grouping, self.top, named or {})

    def opening_prompt(self, named: Mapping[int, str]) -> Prompt:
        """The opening's prompt, told the themes' names."""
        names = [name for name, _ in self.theme_names(named)]
        return _opening(
            self.scope,
            self.name,
            self.top,
            self.language,
            self.extra_instructions,
            self.max_input_tokens,
            names,
        )

    @property
    def sections(self) -> int:
        return sum(len(b.stories) for b in self.batches if b.kind == "sections")

    @property
    def briefs(self) -> int:
        return len(self.stories) - self.sections

    @property
    def tokens(self) -> int:
        """The estimated input of all its calls, retries aside."""
        naming = self.naming.tokens if self.naming else 0
        return self.opening.tokens + naming + sum(b.prompt.tokens for b in self.batches)

    @property
    def words(self) -> int:
        """The words planned for its answers: the themes' names, the
        opening, then each section at its detail level and each brief."""
        named = sum(1 for theme in self.grouping.themes if theme.name is None)
        return (
            (THEME_NAME_WORDS * named if self.naming else 0)
            + OPENING_WORDS
            + self.sections * SECTION_WORDS[self.detail]
            + self.briefs * BRIEF_WORDS
        )


def plan(
    stories: Sequence[DigestStory],
    *,
    scope: str,
    name: str,
    language: Language,
    detail: Detail,
    extra_instructions: str,
    max_input_tokens: int,
    grouping: Grouping = NO_THEMES,
) -> DigestPlan:
    """`stories` in Top order: the best `digest_sections` with at least the
    level's section words of text as sections, in batches of
    `DIGEST_SECTIONS.batch_size`; the others as briefs, in batches of
    `BRIEF_BATCH`; either fewer at once when a batch doesn't fit. Each part
    is ordered oldest first (architecture §12). A themed `grouping` gives
    every theme's best story with enough text a section first, and orders the
    digest by theme, then Other stories, each its sections then its briefs.
    Raises `LimitTooSmall` when not even one story fits a call."""
    count = digest_sections(detail, len(stories))
    # A story too thin to fill a section is a brief: the next with enough
    # text takes its section. Relevance chooses; the digest then shows its
    # sections, then its briefs, oldest first, numbered in that order.
    least = SECTION_WORDS[detail]
    full = [s.item_id for s in stories if spoken_words(s.text or "") >= least]
    by_id = {story.item_id: story for story in stories}
    themed = [list(t.stories) for t in grouping.themes] if grouping.themed else []
    in_theme = {item_id for group in themed for item_id in group}
    groups = [*themed, [s.item_id for s in stories if s.item_id not in in_theme]]
    # Each theme's best story with enough text first, then the best by rank.
    enough = set(full)
    firsts = [
        first
        for group in themed
        if (first := next((i for i in group if i in enough), None)) is not None
    ]
    chosen = set(firsts[:count])
    for item_id in full:
        if len(chosen) >= count:
            break
        chosen.add(item_id)
    rank = {story.item_id: n for n, story in enumerate(stories, 1)}
    ordered: list[DigestStory] = []
    themes: list[int | None] = []
    parts: list[tuple[int, int]] = []
    for number, group in enumerate(groups, 1):
        said = sorted((by_id[i] for i in group if i in chosen), key=_by_date)
        told = sorted((by_id[i] for i in group if i not in chosen), key=_by_date)
        parts.append((len(said), len(told)))
        ordered += said + told
        themes += [None if number == len(groups) else number] * len(group)
    numbered = [
        Numbered(n, story, story.text or "") for n, story in enumerate(ordered, 1)
    ]

    def sections_prompt(chunk: tuple[Numbered, ...]) -> Prompt:
        return DIGEST_SECTIONS.prompt(
            stories=chunk,
            language=language,
            detail=detail,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    def briefs_prompt(chunk: tuple[Numbered, ...]) -> Prompt:
        return DIGEST_BRIEFS.prompt(
            stories=chunk,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    size = DIGEST_SECTIONS.batch_size(max_input_tokens, detail)
    batches: list[Batch] = []
    start = 0
    for said, told in parts:
        sections = numbered[start : start + said]
        briefs = numbered[start + said : start + said + told]
        batches += _batches("sections", sections, size, sections_prompt)
        if not briefs and batches:
            batches[-1] = dataclasses.replace(batches[-1], closes=True)
        batches += _batches("briefs", briefs, BRIEF_BATCH, briefs_prompt)
        start += said + told
    titles = {story.item_id: story.title for story in stories}
    unnamed = [
        NamedTheme(n, [titles[i] for i in theme.stories[:THEME_TITLES]])
        for n, theme in enumerate(grouping.themes, 1)
        if theme.name is None
    ]
    naming = None
    if grouping.themed and unnamed:
        naming = DIGEST_THEMES.prompt(
            themes=unnamed,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )
    names = [name for name, _ in _theme_names(grouping, stories, {})]
    return DigestPlan(
        stories=tuple(ordered),
        top=tuple(stories),
        ranks=tuple(rank[story.item_id] for story in ordered),
        themes=tuple(themes),
        grouping=grouping,
        opening=_opening(
            scope,
            name,
            stories,
            language,
            extra_instructions,
            max_input_tokens,
            names,
        ),
        naming=naming,
        batches=tuple(batches),
        scope=scope,
        name=name,
        language=language,
        detail=detail,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
    )


def _theme_names(
    grouping: Grouping, stories: Sequence[DigestStory], named: Mapping[int, str]
) -> tuple[tuple[str, int | None], ...]:
    if not grouping.themed:
        return ()
    titles = {story.item_id: story.title for story in stories}
    return tuple(
        (theme.name or named.get(n) or titles[theme.stories[0]], theme.topic_id)
        for n, theme in enumerate(grouping.themes, 1)
    )


def _opening(
    scope: str,
    name: str,
    stories: Sequence[DigestStory],
    language: Language,
    extra_instructions: str,
    max_input_tokens: int,
    themes: Sequence[str],
) -> Prompt:
    return DIGEST_OPENING.prompt(
        scope=scope,
        name=name,
        stories=stories,
        language=language,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
        themes=themes,
    )


def _by_date(story: DigestStory) -> tuple[str, int]:
    return story.listed_at, story.item_id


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


def write(
    client: Client,
    db: sqlite3.Connection,
    target: Target,
    digest: DigestPlan,
    done: Callable[[Usage, str, bool, Mapping[int, str]], BaseModel],
) -> AsyncGenerator[str | Draft]:
    """The digest's events as its calls write: a `delta` for each of its
    parts once it is fixed (the next part of its answer started, or its call
    ended) and every part before it is sent, a `Draft` of the part being
    written after them, then `done` with what `done` stores from the whole
    text (and whether the model wrote it as planned: no call asked again or
    stopped, no section left unwritten, and the names the naming call gave the
    themes by number), or `error`. A fixed part stays as it
    was sent, so the stored text is the one streamed. Nothing is stored when
    a call fails or the reader leaves before the end."""
    return _Writing(client, db, target, digest).events(done)


@dataclass
class _Answer:
    """A call's answer as it comes: the parts fixed so far by number, and the
    one being written."""

    found: dict = field(default_factory=dict)
    output: str = ""
    current: tuple[int, str] | None = None


class _Writing:
    def __init__(
        self, client: Client, db: sqlite3.Connection, target: Target, plan: DigestPlan
    ) -> None:
        self.client, self.db, self.target, self.plan = client, db, target, plan
        self.usages: list[Usage] = []
        self.gate = asyncio.Semaphore(DIGEST_CALLS)
        # Sections the model wrote nothing on, listed with the briefs.
        self.untold: list[int] = []
        # The first call that failed, which ends the digest.
        self.failure: Problem | None = None
        # Every call answered as planned, so its usage measures the plan.
        self.whole = True
        # The opening's, then each batch's, answer so far.
        self.answers = [_Answer() for _ in range(len(plan.batches) + 1)]
        # The themes' names the naming call gave, by number.
        self.names: dict[int, str] = {}
        self._changed = asyncio.Event()

    def _seen(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def events(
        self, done: Callable[[Usage, str, bool, Mapping[int, str]], BaseModel]
    ) -> AsyncGenerator[str | Draft]:
        plan = self.plan
        # Started inside their tasks, so a task cancelled first leaves none.
        jobs: list[Callable[[], Awaitable[object]]] = [
            lambda: self._opening(self.answers[0])
        ]
        jobs += [
            lambda batch=batch, n=n: self._batch(batch, self.answers[n])
            for n, batch in enumerate(plan.batches, 1)
        ]
        tasks: list[asyncio.Future[object]] = []
        tasks += [asyncio.ensure_future(self._failing(job, tasks)) for job in jobs]
        for task in tasks:
            task.add_done_callback(lambda _: self._seen())
        written, wrote = [], False
        try:
            for n, task in enumerate(tasks):
                # Shown as it comes: its fixed parts, then a draft of the
                # part being written.
                sent, draft = "", ""
                while not task.done():
                    changed = self._changed
                    fixed, writing = self._shown(n)
                    if len(fixed) > len(sent):
                        yield event("delta", {"text": fixed[len(sent) :]})
                        sent, draft = fixed, ""
                    if writing != draft:
                        yield Draft(writing)
                        draft = writing
                    if not task.done():
                        await changed.wait()
                found = await task
                if n == 0:
                    assert isinstance(found, str)
                    part = markdown_paragraphs(DIGEST_OPENING.parse(found))
                    wrote = bool(part)
                    part = part and part + "\n\n"
                else:
                    assert isinstance(found, dict)
                    wrote = wrote or bool(found)
                    part = self._part(plan.batches[n - 1], found)
                if part:
                    written.append(part)
                if part[len(sent) :]:
                    yield event("delta", {"text": part[len(sent) :]})
                elif draft:
                    yield Draft("")
            if self.untold:
                written.append(self._lines(self.untold, {}))
                yield event("delta", {"text": written[-1]})
            if not wrote:
                raise ProviderError("ai_bad_response", "The model wrote nothing.")
        except asyncio.CancelledError:
            # Another call failed and cancelled this one: its error is told.
            if self.failure is None:
                raise
            await _cancel(tasks)
            yield event("error", self.failure.fields())
            return
        except Problem as error:
            await _cancel(tasks)
            yield event("error", error.fields())
            return
        finally:
            await _cancel(tasks)
        try:
            text = "".join(written).strip()
            stored = done(summed(self.usages), text, self.whole, self.names)
        except sqlite3.Error:
            yield event("error", {"code": "internal_error", "detail": "Not saved."})
            return
        yield event("done", stored.model_dump(mode="json"))

    def _shown(self, n: int) -> tuple[str, str]:
        """What call `n` shows while it writes: the Markdown of its parts
        fixed in a row from its first, and a draft of the part being written
        when it comes next."""
        answer = self.answers[n]
        if n == 0:
            return "", markdown_paragraphs(DIGEST_OPENING.parse(answer.output))
        batch = self.plan.batches[n - 1]
        fixed, draft = [], ""
        if batch.kind == "briefs":
            # The untold sections come first, as `_part` lists them.
            fixed.append(self._lines(self.untold, {}))
        for entry in batch.stories:
            if entry.number in answer.found:
                if batch.kind == "sections":
                    fixed.append(self._section(entry.story, answer.found[entry.number]))
                else:
                    fixed.append(self._lines([entry.number], answer.found))
                continue
            if answer.current is not None and answer.current[0] == entry.number:
                draft = self._draft(batch.kind, entry.story, answer.current[1])
            break
        return "".join(fixed), draft

    async def _failing(
        self,
        job: Callable[[], Awaitable[object]],
        tasks: Sequence[asyncio.Future[object]],
    ) -> object:
        """The job's result; a call that fails cancels every other at once, so
        no later batch starts or is billed."""
        try:
            return await job()
        except Problem as error:
            if self.failure is None:
                self.failure = error
                for task in tasks:
                    if task is not asyncio.current_task():
                        task.cancel()
            raise

    async def _ask(
        self, task: LlmTask, prompt: str, seen: Callable[[str], None]
    ) -> str:
        """One call's answer, stopped once it loops, sent once more after a
        rate limit or a cut answer; `seen` gets it as it comes."""

        def shown(text: str) -> None:
            seen(text)
            self._seen()

        async with self.gate:
            answered = await answer_call(
                self.client, self.db, task, self.target, prompt, self.usages, seen=shown
            )
            self.whole = self.whole and answered.whole
            return answered.text

    async def _opening(self, answer: _Answer) -> str:
        """The opening, written once the naming call, if any, has named the
        themes it is told."""

        def seen(text: str) -> None:
            answer.output = text

        prompt = self.plan.opening
        if self.plan.naming is not None:
            asked = [
                n for n, t in enumerate(self.plan.grouping.themes, 1) if not t.name
            ]
            named = await self._ask(DIGEST_THEMES, self.plan.naming.text, _unseen)
            self.names = DIGEST_THEMES.answers(named, asked)
            if len(self.names) < len(asked):
                self.whole = False
            prompt = self.plan.opening_prompt(self.names)
        return await self._ask(DIGEST_OPENING, prompt.text, seen)

    async def _batch(
        self, batch: Batch, answer: _Answer
    ) -> dict[int, Section] | dict[int, str]:
        """The batch's answers by number, the missing ones asked once more.
        Each part is fixed in `answer.found` once the next one starts, and
        stays as it was sent (a call sent again, a later read)."""

        def asking(stories: Sequence[Numbered]) -> Callable[[str], None]:
            asked = [entry.number for entry in stories]

            def seen(text: str) -> None:
                answer.output = text
                self._fix(batch.kind, answer, asked, final=False)

            return seen

        def ended(stories: Sequence[Numbered], text: str) -> None:
            answer.output = text
            asked = [entry.number for entry in stories]
            self._fix(batch.kind, answer, asked, final=True)

        text = await self._ask(_task(batch), batch.prompt.text, asking(batch.stories))
        ended(batch.stories, text)
        missing = [e for e in batch.stories if e.number not in answer.found]
        if missing:
            self.whole = False
            retry = self._prompt(batch.kind, missing)
            ended(missing, await self._ask(_task(batch), retry.text, asking(missing)))
        return answer.found

    def _fix(self, kind: str, answer: _Answer, asked: list[int], final: bool) -> None:
        """Fixes the answer's parts the next one follows, or all once its call
        ended; notes the part being written."""
        parts = list(numbered(answer.output, asked).items())
        answer.current = None if final or not parts else parts[-1]
        for number, part in parts if final else parts[:-1]:
            value = (
                DIGEST_SECTIONS.section(part)
                if kind == "sections"
                else DIGEST_BRIEFS.sentence(part)
            )
            if value:
                answer.found.setdefault(number, value)

    def _draft(self, kind: str, story: DigestStory, part: str) -> str:
        """The Markdown of a part being written, as far as it goes."""
        if kind == "briefs":
            sentence = DIGEST_BRIEFS.sentence(part)
            return f"- {markdown_text(sentence)}\n" if sentence else ""
        heading = DIGEST_SECTIONS.heading(part)
        if heading is not None:
            return self._section(story, Section(heading, ""))
        section = DIGEST_SECTIONS.section(part)
        return self._section(story, section) if section else ""

    def _prompt(self, kind: str, stories: Sequence[Numbered]) -> Prompt:
        plan = self.plan
        common = {
            "stories": stories,
            "language": plan.language,
            "extra_instructions": plan.extra_instructions,
            "max_input_tokens": plan.max_input_tokens,
        }
        if kind == "sections":
            return DIGEST_SECTIONS.prompt(detail=plan.detail, **common)
        return DIGEST_BRIEFS.prompt(**common)

    def _part(self, batch: Batch, found: dict) -> str:
        if batch.kind == "sections":
            blocks = []
            for entry in batch.stories:
                section = found.get(entry.number)
                if section is None:
                    self.untold.append(entry.number)
                    self.whole = False
                    continue
                blocks.append(self._section(entry.story, section))
            if batch.closes and self.untold:
                blocks.append(self._lines(self.untold, {}))
                self.untold = []
            return "".join(blocks)
        numbers = [entry.number for entry in batch.stories]
        # The untold sections go with the briefs, in the digest's order.
        last = max(numbers)
        early = [n for n in self.untold if n < last]
        self.untold = [n for n in self.untold if n >= last]
        return self._lines(sorted(numbers + early), found)

    @staticmethod
    def _section(story: DigestStory, section: Section) -> str:
        heading = markdown_text(section.heading) if section.heading else _title(story)
        site = markdown_text(story.sources[0]) if story.sources else heading
        text = markdown_paragraphs(section.text)
        return f"## {heading}\n[{site}](feedora:item/{story.item_id})\n\n" + (
            f"{text}\n\n" if text else ""
        )

    def _lines(self, numbers: Sequence[int], found: dict) -> str:
        lines = []
        for n in numbers:
            story = self.plan.stories[n - 1]
            sentence = found.get(n)
            text = markdown_text(sentence) if sentence else _title(story)
            lines.append(f"- {text} [·](feedora:item/{story.item_id})\n")
        return "".join(lines)


def _unseen(_: str) -> None:
    """An answer not shown as it comes."""


async def _cancel(tasks: Sequence[asyncio.Future[object]]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def _task(batch: Batch) -> LlmTask:
    return DIGEST_SECTIONS if batch.kind == "sections" else DIGEST_BRIEFS


_MARKDOWN = re.compile(r"([\\`*_\[\]()<>#|~!])")


_LIST_START = re.compile(r"^(?:[-+]|\d+(?=[.)]))")
_BLOCK_START = re.compile(r"^(?:[#>|+*\-=]|\d+(?=[.)])|\[(?=[^\]\n]*\]:))")


def markdown_text(text: str) -> str:
    """Text the model or an article wrote, unable to make Markdown: its marks
    escaped, on one line, starting no list."""
    text = _MARKDOWN.sub(r"\\\1", unlinked(" ".join(text.split())))
    return _LIST_START.sub(
        lambda found: found[0] + "\\" if found[0][0].isdigit() else "\\" + found[0],
        text,
    )


def markdown_paragraphs(text: str) -> str:
    """The model's paragraphs, a line each, as Markdown that is only
    paragraphs: no line starts a heading, a list, a quote, a table or a link
    reference, no HTML or autolink opens, and no in-app link is given, so the
    page finds no story but the app's."""
    lines = []
    for line in text.split("\n"):
        line = unlinked(line.strip()).replace("<", "\\<")
        line = _BLOCK_START.sub(_escaped_start, line)
        if line:
            lines.append(line)
    return "\n\n".join(lines)


def _escaped_start(found: re.Match[str]) -> str:
    mark = found[0]
    return mark + "\\" if mark[0].isdigit() else "\\" + mark


def _title(story: DigestStory) -> str:
    return markdown_text(story.title)
