# SPDX-License-Identifier: AGPL-3.0-only

"""The tasks that write an audio digest's script."""

from collections.abc import Sequence
from dataclasses import dataclass

import regex

from feedora import prompts
from feedora.ai.tasks.answers import numbered
from feedora.ai.tasks.base import (
    Language,
    LimitTooSmall,
    LlmTask,
    Prompt,
    data_line,
    estimate_tokens,
    neutralized,
    one_line,
    room_left,
    source_name,
    unlinked,
    whole_prompt,
)
from feedora.ai.tasks.spoken import spoken, untagged
from feedora.ai.tasks.text import SPACE

SCRIPT_SECTION_BATCH = 5
"""The most sections one script call says."""


@dataclass(frozen=True)
class SpokenSection:
    """A section as its script call reads it: its number, the digest's heading
    and text, and the site of the article it links, from the database."""

    number: int
    heading: str
    text: str
    site: str | None


_SOURCE_LABEL = regex.compile(rf"^\s*sources?{SPACE}*:{SPACE}*", regex.IGNORECASE)
"""The source line's label, which a spoken section may copy from its data
(`Source: espn.com. The Lakers…`)."""

_SOURCE_LINE_END = regex.compile(
    rf"(?:^|(?<=\n)|(?<=[.!?\u2026\u3002]){SPACE}+)sources?{SPACE}*:"
    rf"(?:(?![.!?\u2026\u3002]\s)[^\n])*$",
    regex.IGNORECASE,
)
"""The same label and a site as a part's closing sentence
(`… Source: Space.com.`)."""


class _ScriptSections(LlmTask):
    name = "audio_sections"
    # Five parts and the greeting, with room for a reasoning model's thinking.
    max_output_tokens = 6_000

    def prompt(
        self,
        *,
        sections: Sequence[SpokenSection],
        greeting: int | None,
        previous: str | None = None,
        more: int | None = None,
        sign_off: bool,
        words: int,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
        hook: str | None = None,
        takeaway: bool = False,
        next_name: str | None = None,
        span: tuple[str, str] | None = None,
        watch: bool = False,
    ) -> Prompt:
        """The sections to say, each about `words` words; with `greeting`, the
        digest's count of stories, part 0 greets the listener too, or with
        `hook`, a theme's name, says why it matters; `previous` is the heading
        said just before them, which the first may follow on from. After the
        last part, with `more`, a line leads into a round-up of that many
        stories, with `takeaway` one sums the theme up, with `next_name` one
        hands over to that episode, and with `sign_off` a last line signs
        off. Raises `LimitTooSmall` when they don't fit; the caller then
        sends fewer."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "words": str(words),
            "greeting": _part_zero(greeting, hook, span),
            "previous": ""
            if previous is None
            else prompts.part("audio", "previous", heading=data_line(previous)) + "\n",
            "closing": _closing(more, sign_off, takeaway, next_name, watch),
        }
        empty = prompts.render(self.name, stories="", **variables)
        blocks = "".join(map(_spoken_block, sections))
        if estimate_tokens(blocks) > room_left(self, max_input_tokens, empty):
            raise LimitTooSmall("stories")
        text = prompts.render(self.name, stories=blocks, **variables)
        return whole_prompt(text)

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """Each asked part's spoken text (0, the greeting, when asked), without
        a leading `Source:` label copied from the data, nor a closing sentence
        that is only that label and a site; the closing lines aren't parts."""
        found = {}
        for number, part in numbered(untagged(output), asked).items():
            part = _SOURCE_LABEL.sub("", part.strip(), count=1)
            text = spoken(_SOURCE_LINE_END.sub("", part))
            if text:
                found[number] = text
        return found


class _ScriptFrame(LlmTask):
    """An episode's first and closing lines when it has no section to say:
    the greeting or a theme's hook, the round-up's lead-in, the takeaway, the
    handoff and the sign-off, as asked."""

    name = "audio_frame"
    # Three lines, with room for a reasoning model's thinking.
    max_output_tokens = 3_000

    def prompt(
        self,
        *,
        greeting: int | None,
        more: int | None,
        sign_off: bool,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
        hook: str | None = None,
        takeaway: bool = False,
        next_name: str | None = None,
        span: tuple[str, str] | None = None,
        watch: bool = False,
    ) -> Prompt:
        text = prompts.render(
            self.name,
            language=language.described(),
            extra_instructions=extra_instructions,
            greeting=_part_zero(greeting, hook, span),
            closing=_closing(more, sign_off, takeaway, next_name, watch),
        )
        if estimate_tokens(text) > room_left(self, max_input_tokens, ""):
            raise LimitTooSmall("prompt")
        return whole_prompt(text)

    def answers(self, output: str) -> dict[int, str]:
        """Its greeting or hook, as part 0, when it was asked."""
        return SCRIPT_SECTIONS.answers(output, [0])


@dataclass(frozen=True)
class SpokenTheme:
    number: int
    name: str
    titles: Sequence[str]
    """Its stories' headings and sentences, best first."""


OVERVIEW_TITLES = 6
"""The most of a theme's titles the overview is told."""


class _ScriptOverview(LlmTask):
    """A themed digest's first episode: the greeting, then a sentence on each
    theme, then a line on how many other stories close it."""

    name = "audio_overview"
    # A dozen short lines, with room for a reasoning model's thinking.
    max_output_tokens = 3_000

    def prompt(
        self,
        *,
        stories: int,
        themes: Sequence[SpokenTheme],
        others: int,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """Each theme's number, name and best `OVERVIEW_TITLES` titles, as
        many as fit, every theme's first before any second; `others` stories
        in no theme get the part after the last theme's. Raises
        `LimitTooSmall` when not even each name fits."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "greeting": _part_zero(stories, None),
            "others": prompts.part(
                "audio", "others", number=str(len(themes) + 1), stories=str(others)
            )
            + " "
            if others
            else "",
        }
        empty = prompts.render(self.name, themes="", **variables)
        left = room_left(self, max_input_tokens, empty)
        heads = [
            prompts.part("digest", "number", number=str(theme.number))
            + "\n"
            + prompts.part("audio", "theme", name=data_line(theme.name))
            + "\n"
            for theme in themes
        ]
        left -= sum(map(estimate_tokens, heads))
        if left < 0:
            raise LimitTooSmall("themes")
        lines: list[list[str]] = [[] for _ in themes]
        for at in range(OVERVIEW_TITLES):
            for theme, taken in zip(themes, lines, strict=True):
                if at >= len(theme.titles):
                    continue
                line = f"- {data_line(theme.titles[at])}\n"
                if estimate_tokens(line) > left:
                    continue
                taken.append(line)
                left -= estimate_tokens(line)
        blocks = "".join(
            f"<theme>\n{head}{''.join(taken)}</theme>\n"
            for head, taken in zip(heads, lines, strict=True)
        )
        text = prompts.render(self.name, themes=blocks, **variables)
        return whole_prompt(text)

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """The greeting as part 0, each theme's sentence by its number, and
        the line on the other stories after them."""
        return SCRIPT_SECTIONS.answers(output, asked)


def _part_zero(
    stories: int | None, hook: str | None, span: tuple[str, str] | None = None
) -> str:
    """Part 0: the greeting, told the digest's count of stories, a deep
    dive's framing, told also the span of its stories' dates, or a theme's
    hook, told its name; nothing for none."""
    if span is not None and stories is not None:
        first, last = span
        return (
            prompts.part(
                "audio", "framing", stories=str(stories), first=first, last=last
            )
            + " "
        )
    if hook is not None:
        name = data_line(hook)
        return prompts.part("audio", "hook", name=name) + " "
    if stories is None:
        return ""
    return prompts.part("audio", "greeting", stories=str(stories)) + " "


def _closing(
    more: int | None,
    sign_off: bool,
    takeaway: bool = False,
    next_name: str | None = None,
    watch: bool = False,
) -> str:
    lines = []
    if more:
        lines.append(prompts.part("audio", "more", stories=str(more)))
    if takeaway:
        lines.append(prompts.part("audio", "takeaway"))
    if watch:
        lines.append(prompts.part("audio", "watch"))
    if next_name is not None:
        name = data_line(next_name)
        lines.append(prompts.part("audio", "next", name=name))
    if sign_off:
        lines.append(prompts.part("audio", "sign_off"))
    return "".join(line + " " for line in lines)


def _spoken_block(section: SpokenSection) -> str:
    """The section in its block: its number, heading and source on a line
    each, then its text."""
    number = prompts.part("digest", "number", number=str(section.number))
    head = f"# {one_line(section.heading)}"
    if section.site:
        head += "\n" + prompts.part("audio", "source", name=source_name(section.site))
    head = unlinked(neutralized(head))
    text = unlinked(neutralized(section.text))
    return f"\n<story>\n{number}\n{head}\n\n{text}\n</story>\n"


SCRIPT_SECTIONS = _ScriptSections()
SCRIPT_FRAME = _ScriptFrame()
SCRIPT_OVERVIEW = _ScriptOverview()
