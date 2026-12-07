"""A narration script's calls (architecture §12, Audio digest): the stored
digest read back as its opening, sections and briefs, and the calls that say
its best sections as one connected run, then lead into the round-up of every
other story, which the app reads from the digest's own sentences."""

import asyncio
import json
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from feedora import prompts
from feedora.ai.calls import answer
from feedora.ai.client import Client, ProviderError, Target, Usage, summed
from feedora.ai.models import ModelSetting
from feedora.ai.tasks import (
    SCRIPT_FRAME,
    SCRIPT_OVERVIEW,
    SCRIPT_SECTION_BATCH,
    SCRIPT_SECTIONS,
    SECTION_WORDS,
    Detail,
    Language,
    LimitTooSmall,
    LlmTask,
    Prompt,
    SpokenSection,
    SpokenTheme,
    answer_text,
    closings,
    spoken,
    spoken_digest,
    spoken_words,
)
from feedora.ai.tasks import first_sentence as tasks_first_sentence
from feedora.digests.themes import THEMED_STORIES

AUDIO_SECTIONS = 10
"""The sections said one by one: the digest's best."""

FRAME_WORDS = 100
"""The script's words for its greeting, the round-up's lead-in and its
sign-off."""

OVERVIEW_WORDS = 25
"""The words of the overview's greeting, and of its line on each theme and on
the other stories."""

LONGEST_PART = 3
"""A spoken section's most words, as a multiple of those it is asked for:
room for a wordy model, and for Chinese or Japanese, whose characters count
as words, while a whole article pasted is over it."""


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
class EpisodePlan:
    """Which episode of a digest's audio a script tells (architecture §12,
    Audio digest): the whole digest, or a themed digest's overview, one of
    its themes, or its other stories."""

    kind: Literal["whole", "overview", "theme", "other"] = "whole"
    theme: int | None = None
    """A theme episode's theme number."""
    themes: tuple[str, ...] = ()
    """Every theme's name, in order."""
    next_name: str | None = None
    """The next episode's name, which the episode hands over to."""
    last: bool = True
    """The digest's last episode, which signs off."""
    deep: bool = False
    """A deep dive's whole episode: framed, its sections in date order, and
    closing on what to watch."""


WHOLE = EpisodePlan()


@dataclass(frozen=True)
class ScriptCall:
    kind: Literal["sections", "frame", "overview"]
    numbers: tuple[int, ...]
    """The sections it says, from 1; none for the frame."""
    prompt: Prompt


@dataclass(frozen=True)
class ScriptCalls:
    parts: DigestParts
    sections: tuple[SpokenSection, ...]
    """The sections said one by one."""
    roundup: tuple[str, ...]
    """Every other story in one sentence, as the digest wrote it: the other
    sections' first sentences, then the briefs'. The app reads them."""
    section_words: int
    """The words each section is given: its detail level's."""
    calls: tuple[ScriptCall, ...]
    episode: EpisodePlan = WHOLE

    @property
    def closings(self) -> set[str]:
        """The closing lines its calls ask for."""
        episode = self.episode
        if episode.kind == "overview":
            return set()
        asked = {"more"} if self.roundup else set()
        if episode.kind == "theme":
            asked.add("takeaway")
        if self.deep:
            asked.add("watch")
        if episode.next_name is not None:
            asked.add("next")
        if episode.last:
            asked.add("end")
        return asked

    @property
    def deep(self) -> bool:
        return self.episode.deep and self.episode.kind == "whole"

    @property
    def words(self) -> int:
        """About how many words the model writes."""
        if self.episode.kind == "overview":
            return OVERVIEW_WORDS * (len(self.episode.themes) + 2)
        return FRAME_WORDS + len(self.sections) * self.section_words

    @property
    def read_words(self) -> int:
        """The round-up's words, which the app reads without a call."""
        return sum(spoken_words(line) for line in self.roundup)

    @property
    def tokens(self) -> int:
        """The estimated input of all its calls, retries aside."""
        return sum(call.prompt.tokens for call in self.calls)


def script_calls(
    parts: DigestParts,
    sites: dict[int, str],
    ranks: dict[int, int],
    *,
    detail: Detail,
    language: Language,
    extra_instructions: str,
    max_input_tokens: int,
    themes: dict[int, int] | None = None,
    episode: EpisodePlan = WHOLE,
    dates: dict[int, str] | None = None,
    others: int | None = None,
) -> ScriptCalls:
    """The calls of a digest's script: its `AUDIO_SECTIONS` best-ranked
    sections, in its own order, in batches of `SCRIPT_SECTION_BATCH`, the
    first with the greeting, each later one told the heading said before it,
    the last with the round-up's lead-in and the sign-off; with no section,
    one frame call writes those lines. `sites` names the site of each article
    a section links, `ranks` its place in Top order (none in a digest from
    before ranks: its first sections). A themed digest's episode (`themes`
    gives each article's theme) is told from its own stories: a theme's
    sections best first, with a hook, its round-up, a takeaway and the
    handoff; Other stories' round-up alone; the overview, one call on the
    themes. A deep dive's whole episode (`dates` gives each article's date,
    YYYY-MM-DD) is framed with its span, says its sections in date order and
    closes on what to watch. `others` counts the digest's stories in Other
    stories, as stored; without it, its lines in no theme."""
    section_words = SECTION_WORDS[detail]
    themes = themes or {}
    dates = dates or {}
    deep = episode.deep and episode.kind == "whole"
    # Above any rank: a section whose article is gone goes last.
    unranked = THEMED_STORIES + 1
    stories = len(parts.sections) + len(parts.briefs)
    if episode.kind == "overview":
        return _overview(
            parts,
            themes,
            episode,
            section_words,
            stories,
            others,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    def rank(at: int) -> tuple[int, int]:
        item_id = parts.sections[at].item_id
        return ranks.get(item_id, unranked) if item_id is not None else unranked, at

    def own(item_id: int | None) -> bool:
        """In the episode: a theme's article, or one in no theme."""
        theme = None if item_id is None else themes.get(item_id)
        return theme == episode.theme

    indexes = range(len(parts.sections))
    if deep:
        # Oldest first: how the subject got where it stands.
        def dated(at: int) -> tuple[str, int]:
            item_id = parts.sections[at].item_id
            return (dates.get(item_id, "~") if item_id is not None else "~"), at

        top = sorted(sorted(indexes, key=rank)[:AUDIO_SECTIONS], key=dated)
    elif episode.kind == "whole":
        top = sorted(sorted(indexes, key=rank)[:AUDIO_SECTIONS])
    elif episode.kind == "theme":
        # The theme's best story first, then the others by rank.
        mine = (at for at in indexes if own(parts.sections[at].item_id))
        top = sorted(mine, key=rank)[:AUDIO_SECTIONS]
    else:
        top = []
    sections = tuple(
        SpokenSection(
            n,
            section.heading,
            section.text,
            None if section.item_id is None else sites.get(section.item_id),
        )
        for n, section in enumerate((parts.sections[at] for at in top), 1)
    )
    chosen = set(top)
    themed = episode.kind != "whole"
    unsaid = (
        s
        for at, s in enumerate(parts.sections)
        if at not in chosen and (not themed or own(s.item_id))
    )
    roundup = tuple(
        line for s in unsaid if (line := first_sentence(s.text, s.heading) or s.heading)
    )
    roundup += tuple(
        brief.text
        for brief in parts.briefs
        if brief.text and (not themed or own(brief.item_id))
    )
    # Only a whole digest's episode greets; a theme's opens on its hook.
    greeting = stories if episode.kind == "whole" else None
    hook = None
    if episode.kind == "theme" and episode.theme is not None:
        hook = episode.themes[episode.theme - 1]
    more = len(roundup) or None
    known = sorted(dates.values())
    span = (known[0], known[-1]) if deep and known else None

    def section_prompt(chunk: Sequence[SpokenSection]) -> Prompt:
        first = chunk[0].number
        last = chunk[-1] is sections[-1]
        return SCRIPT_SECTIONS.prompt(
            sections=chunk,
            # The greeting is told the whole digest's count, not its batch's.
            greeting=greeting if first == 1 else None,
            hook=hook if first == 1 else None,
            previous=None if first == 1 else sections[first - 2].heading,
            more=more if last else None,
            sign_off=last and episode.last,
            takeaway=last and episode.kind == "theme",
            next_name=episode.next_name if last else None,
            span=span if first == 1 else None,
            watch=last and deep,
            words=section_words,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )

    calls = [
        ScriptCall("sections", tuple(s.number for s in chunk), built)
        for chunk, built in _batches(sections, SCRIPT_SECTION_BATCH, section_prompt)
    ]
    if not calls:
        frame = SCRIPT_FRAME.prompt(
            greeting=greeting,
            hook=hook,
            more=more,
            sign_off=episode.last,
            takeaway=episode.kind == "theme",
            next_name=episode.next_name,
            span=span,
            watch=deep,
            language=language,
            extra_instructions=extra_instructions,
            max_input_tokens=max_input_tokens,
        )
        calls.append(ScriptCall("frame", (), frame))
    return ScriptCalls(parts, sections, roundup, section_words, tuple(calls), episode)


def _overview(
    parts: DigestParts,
    themes: dict[int, int],
    episode: EpisodePlan,
    section_words: int,
    stories: int,
    others: int | None,
    *,
    language: Language,
    extra_instructions: str,
    max_input_tokens: int,
) -> ScriptCalls:
    """The overview's one call: each theme told its stories' headings, then
    sentences, as the digest orders them."""
    titles: dict[int | None, list[str]] = {}
    for item_id, line in [
        *((s.item_id, s.heading) for s in parts.sections),
        *((b.item_id, b.text) for b in parts.briefs),
    ]:
        theme = None if item_id is None else themes.get(item_id)
        titles.setdefault(theme, []).append(line)
    spoken = [
        SpokenTheme(n, name, titles.get(n, []))
        for n, name in enumerate(episode.themes, 1)
    ]
    prompt = SCRIPT_OVERVIEW.prompt(
        stories=stories,
        themes=spoken,
        others=len(titles.get(None, [])) if others is None else others,
        language=language,
        extra_instructions=extra_instructions,
        max_input_tokens=max_input_tokens,
    )
    count = len(spoken) + (1 if titles.get(None) else 0)
    call = ScriptCall("overview", tuple(range(1, count + 1)), prompt)
    return ScriptCalls(parts, (), (), section_words, (call,), episode)


_STOP = re.compile(r"[.!?\u2026\u3002\uff01\uff1f]")
_UNSPOKEN = re.compile(r"[\W_]+")


def first_sentence(text: str, heading: str = "") -> str:
    """An unsaid section's first sentence, read as a brief's is, from its
    first paragraph that ends a sentence: a line that repeats its heading or
    ends none (a heading the model wrote again) is passed. Without one, its
    first paragraph."""
    paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    same = _UNSPOKEN.sub("", heading).casefold()
    for paragraph in paragraphs:
        if same and _UNSPOKEN.sub("", paragraph).casefold() == same:
            continue
        if _STOP.search(paragraph):
            return tasks_first_sentence(" ".join(paragraph.split()))
    return paragraphs[0] if paragraphs else ""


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
    before each: every section said once, the missing ones asked once more,
    then read from the digest's own text; joined in order."""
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
        # The closing lines, from the last call that answers them.
        self.closings: dict[str, str] = {}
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
        for result in results:
            said.update(result)
        # Without its own, the digest's opening greets the listener; a theme
        # or the other stories go without.
        greeting = said.pop(0, None)
        if not greeting and planned.episode.kind in ("whole", "overview"):
            greeting = planned.parts.opening or None
        missing = planned.closings - self.closings.keys()
        if missing:
            # A closing line left unwritten: not as planned, not learned from;
            # asked once more, then left out.
            self.whole = False
            self.closings.update(await self._closings(missing))
        text = _joined(planned, greeting, said, self.closings)
        if not text:
            raise ProviderError("ai_bad_response", "The model wrote no script.")
        return Script(text, summed(self.usages), self.whole)

    async def _closings(self, missing: set[str]) -> dict[str, str]:
        """The closing lines `missing`, from one frame call of their own."""
        episode, planned = self.planned.episode, self.planned
        prompt = SCRIPT_FRAME.prompt(
            greeting=None,
            more=len(planned.roundup) if "more" in missing else None,
            sign_off="end" in missing,
            takeaway="takeaway" in missing,
            next_name=episode.next_name if "next" in missing else None,
            watch="watch" in missing,
            **self.common,
        )
        found = closings(await self._ask(SCRIPT_FRAME, prompt.text))
        return {tag: line for tag, line in found.items() if tag in missing}

    async def _ask(self, task: LlmTask, prompt: str) -> str:
        """One call's answer, stopped once it loops, sent once more after a
        rate limit or a cut answer."""
        async with self.gate:
            answered = await answer(
                self.client,
                self.db,
                task,
                self.target,
                prompt,
                self.usages,
                check=self.check,
            )
            self.whole = self.whole and answered.whole
            return answer_text(answered.text)

    async def _call(self, planned: ScriptCall) -> dict[int, str]:
        """The call's answers, the sections it left out asked once more; its
        closing lines kept."""
        if planned.kind == "overview":
            answer = await self._ask(SCRIPT_OVERVIEW, planned.prompt.text)
            found = SCRIPT_OVERVIEW.answers(answer, [0, *planned.numbers])
            if any(n not in found for n in planned.numbers):
                self.whole = False
            return found
        if planned.kind == "frame":
            answer = await self._ask(SCRIPT_FRAME, planned.prompt.text)
            self.closings.update(closings(answer))
            return SCRIPT_FRAME.answers(answer)
        asked = list(planned.numbers)
        if asked[0] == 1:
            asked.insert(0, 0)
        answer = await self._ask(SCRIPT_SECTIONS, planned.prompt.text)
        found = self._fitting(SCRIPT_SECTIONS.answers(answer, asked))
        if planned.numbers[-1] == len(self.planned.sections):
            self.closings.update(closings(answer))
        missing = [n for n in planned.numbers if n not in found]
        if missing:
            self.whole = False
            by_number = {s.number: s for s in self.planned.sections}
            retry = SCRIPT_SECTIONS.prompt(
                sections=[by_number[n] for n in missing],
                greeting=None,
                sign_off=False,
                words=self.planned.section_words,
                **self.common,
            )
            again = SCRIPT_SECTIONS.answers(
                await self._ask(SCRIPT_SECTIONS, retry.text), missing
            )
            found.update(self._fitting(again))
        return found

    def _fitting(self, found: dict[int, str]) -> dict[int, str]:
        """The parts within `LONGEST_PART` times their words: a longer one,
        such as a whole article pasted, counts as missing. The greeting, 0,
        is kept."""
        most = LONGEST_PART * self.planned.section_words
        return {
            number: text
            for number, text in found.items()
            if number == 0 or spoken_words(text) <= most
        }


def _joined(
    planned: ScriptCalls,
    greeting: str | None,
    said: dict[int, str],
    closing: dict[str, str],
) -> str:
    """The script in order: greeting or hook, sections, the round-up's
    lead-in and its sentences, the takeaway, the handoff, the sign-off; a
    section never said reads the digest's own text, a closing line never
    written is left out. Nothing is dropped, however long it runs. An
    overview is its greeting, then its lines in order."""
    if planned.episode.kind == "overview":
        lines = [said[n] for n in sorted(said) if said[n]]
        return "\n\n".join(p for p in [greeting, *lines] if p)
    sections = [
        said.get(s.number) or s.text
        for s in planned.sections
        if said.get(s.number) or s.text
    ]
    roundup = [closing.get("more"), *planned.roundup] if planned.roundup else []
    paragraphs = [
        greeting,
        *sections,
        *roundup,
        closing.get("takeaway"),
        closing.get("watch"),
        closing.get("next"),
        closing.get("end"),
    ]
    return "\n\n".join(p for p in paragraphs if p)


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
    digest_id: int,
    number: int,
    digest: str,
    *,
    detail: Detail,
    language: Language,
    setting: ModelSetting,
) -> ScriptCalls:
    """The script calls of the stored digest's episode `number`, each
    section's site read from the database: the first source of the article
    it links, as said aloud."""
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
    ranks: dict[int, int] = {}
    themes: dict[int, int] = {}
    dates: dict[int, str] = {}
    others = 0
    for item_id, rank, theme, date in db.execute(
        # The date an article was published, else first listed.
        "SELECT d.item_id, d.rank, d.theme,"
        " substr(coalesce(i.published_at, i.listed_at), 1, 10)"
        " FROM digest_items d JOIN items i ON i.id = d.item_id"
        " WHERE d.digest_id = ?",
        (digest_id,),
    ):
        if rank is not None:
            ranks[item_id] = rank
        if theme is not None:
            themes[item_id] = theme
        else:
            others += 1
        if date:
            dates[item_id] = date
    [deep] = db.execute(
        "SELECT deep FROM digests WHERE id = ?", (digest_id,)
    ).fetchone() or (0,)
    episode = replace(episode_plan(db, digest_id, number), deep=bool(deep))
    return script_calls(
        parts,
        sites,
        ranks,
        detail=detail,
        language=language,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
        themes=themes,
        episode=episode,
        dates=dates,
        others=others,
    )


def episode_plan(db: sqlite3.Connection, digest_id: int, number: int) -> EpisodePlan:
    """What the digest's episode `number` tells, and the one after it."""
    names = tuple(
        name
        for (name,) in db.execute(
            "SELECT name FROM digest_themes WHERE digest_id = ? ORDER BY number",
            (digest_id,),
        )
    )
    rows = db.execute(
        "SELECT number, kind, theme FROM digest_episodes WHERE digest_id = ?"
        " AND number >= ? ORDER BY number LIMIT 2",
        (digest_id, number),
    ).fetchall()
    if not rows or rows[0][0] != number:
        return WHOLE
    _, kind, theme = rows[0]
    next_name = None
    if len(rows) > 1:
        _, next_kind, next_theme = rows[1]
        if next_kind == "theme" and next_theme is not None:
            next_name = names[next_theme - 1] if next_theme <= len(names) else None
        elif next_kind == "other":
            next_name = prompts.part("audio", "other_stories")
    return EpisodePlan(
        kind=kind,
        theme=theme,
        themes=names,
        next_name=next_name,
        last=len(rows) == 1,
    )
