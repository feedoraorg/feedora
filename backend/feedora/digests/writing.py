"""Writing a digest (architecture §12, Writing): its calls planned from the
selected stories, run at most `DIGEST_CALLS` at once, their answers read by
number, and the Markdown the app builds from them, streamed in order."""

import asyncio
import re
import sqlite3
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from feedora.ai.calls import call
from feedora.ai.client import Client, ProviderError, Target, Usage, summed
from feedora.ai.tasks import (
    BRIEF_BATCH,
    BRIEF_WORDS,
    DIGEST_BRIEFS,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    SECTION_WORDS,
    Detail,
    DigestStory,
    Language,
    LimitTooSmall,
    LlmTask,
    Numbered,
    Prompt,
    Section,
    digest_sections,
    looping,
    spoken_words,
    unlinked,
)
from feedora.core.problems import Problem
from feedora.core.sse import event

DIGEST_CALLS = 2
"""The most calls of one digest out at once."""

OPENING_WORDS = 60
"""About how long the opening is: two or three sentences."""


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
    ranks: tuple[int, ...]
    """Each story's place in Top order, from 1, as `stories`."""
    opening: Prompt
    batches: tuple[Batch, ...]
    name: str
    """Its scope's name as the opening gives it, which it is stored under."""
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

    @property
    def words(self) -> int:
        """The words planned for its answers: the opening, then each section
        at its detail level and each brief."""
        return (
            OPENING_WORDS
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
) -> DigestPlan:
    """`stories` in Top order: the best `digest_sections` with at least the
    level's section words of text as sections, in batches of
    `DIGEST_SECTIONS.batch_size`; the others as briefs, in batches of
    `BRIEF_BATCH`; either fewer at once when a batch doesn't fit. Each part
    is ordered oldest first (architecture §12). Raises `LimitTooSmall` when
    not even one story fits a call."""
    opening = DIGEST_OPENING.prompt(
        scope=scope,
        name=name,
        stories=stories,
        language=language,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
    )
    count = digest_sections(detail, len(stories))
    # A story too thin to fill a section is a brief: the next with enough
    # text takes its section. Relevance chooses; the digest then shows its
    # sections, then its briefs, oldest first, numbered in that order.
    least = SECTION_WORDS[detail]
    chosen = [s for s in stories if spoken_words(s.text or "") >= least][:count]
    taken = {story.item_id for story in chosen}
    rest = [story for story in stories if story.item_id not in taken]
    rank = {story.item_id: n for n, story in enumerate(stories, 1)}
    ordered = sorted(chosen, key=_by_date) + sorted(rest, key=_by_date)
    numbered = [
        Numbered(n, story, story.text or "") for n, story in enumerate(ordered, 1)
    ]
    sections = numbered[: len(chosen)]
    briefs = numbered[len(chosen) :]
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
        stories=tuple(ordered),
        ranks=tuple(rank[story.item_id] for story in ordered),
        opening=opening,
        batches=tuple(batches),
        name=name,
        language=language,
        detail=detail,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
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
    done: Callable[[Usage, str, bool], BaseModel],
) -> AsyncGenerator[str]:
    """The digest's events: a `delta` for each of its parts once it and every
    part before it have come back, then `done` with what `done` stores from
    the whole text (and whether the model wrote it as planned: no call asked
    again or stopped, no section left unwritten), or `error`. Nothing is
    stored when a call fails or the reader leaves before the end."""
    return _Writing(client, db, target, digest).events(done)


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

    async def events(
        self, done: Callable[[Usage, str, bool], BaseModel]
    ) -> AsyncGenerator[str]:
        plan = self.plan
        # Started inside their tasks, so a task cancelled first leaves none.
        jobs: list[Callable[[], Awaitable[object]]] = [
            lambda: self._ask(DIGEST_OPENING, plan.opening.text)
        ]
        jobs += [lambda batch=batch: self._batch(batch) for batch in plan.batches]
        tasks: list[asyncio.Future[object]] = []
        tasks += [asyncio.ensure_future(self._failing(job, tasks)) for job in jobs]
        written, wrote = [], False
        try:
            opening = await tasks[0]
            assert isinstance(opening, str)
            text = markdown_paragraphs(DIGEST_OPENING.parse(opening))
            if text:
                wrote = True
                written.append(text + "\n\n")
                yield event("delta", {"text": written[-1]})
            for batch, task in zip(plan.batches, tasks[1:], strict=True):
                found = await task
                assert isinstance(found, dict)
                wrote = wrote or bool(found)
                part = self._part(batch, found)
                if part:
                    written.append(part)
                    yield event("delta", {"text": part})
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
            stored = done(summed(self.usages), text, self.whole)
        except sqlite3.Error:
            yield event("error", {"code": "internal_error", "detail": "Not saved."})
            return
        yield event("done", stored.model_dump(mode="json"))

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

    async def _ask(self, task: LlmTask, prompt: str) -> str:
        """One call's answer, stopped once it loops."""
        async with self.gate:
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
            return "".join(parts)

    async def _batch(self, batch: Batch) -> dict[int, Section] | dict[int, str]:
        """The batch's answers by number, the missing ones asked once more."""
        asked = [entry.number for entry in batch.stories]
        found = self._parse(
            batch.kind, await self._ask(_task(batch), batch.prompt.text), asked
        )
        missing = [entry for entry in batch.stories if entry.number not in found]
        if missing:
            self.whole = False
            retry = self._prompt(batch.kind, missing)
            numbers = [entry.number for entry in missing]
            found.update(
                self._parse(
                    batch.kind, await self._ask(_task(batch), retry.text), numbers
                )
            )
        return found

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

    @staticmethod
    def _parse(kind: str, output: str, asked: Sequence[int]) -> dict:
        if kind == "sections":
            return DIGEST_SECTIONS.answers(output, asked)
        return DIGEST_BRIEFS.answers(output, asked)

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
        return (
            f"## {heading}\n[{site}](feedora:item/{story.item_id})\n\n"
            f"{markdown_paragraphs(section.text)}\n\n"
        )

    def _lines(self, numbers: Sequence[int], found: dict) -> str:
        lines = []
        for n in numbers:
            story = self.plan.stories[n - 1]
            sentence = found.get(n)
            text = markdown_text(sentence) if sentence else _title(story)
            lines.append(f"- {text} [·](feedora:item/{story.item_id})\n")
        return "".join(lines)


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
