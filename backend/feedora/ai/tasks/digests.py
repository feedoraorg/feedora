# SPDX-License-Identifier: AGPL-3.0-only

"""The tasks that write a digest: its opening, sections, briefs and themes."""

from collections.abc import Sequence
from dataclasses import dataclass

from feedora import prompts
from feedora.ai.tasks.answers import answer_text, numbered
from feedora.ai.tasks.articles import STORY_ARTICLE_TOKENS, STORY_MIN_TOKENS
from feedora.ai.tasks.base import (
    Detail,
    DetailedTask,
    Language,
    LimitTooSmall,
    LlmTask,
    Prompt,
    beginning,
    data_line,
    estimate_tokens,
    fit,
    neutralized,
    one_line,
    room_left,
    source_name,
    unlinked,
    whole_prompt,
)
from feedora.ai.tasks.text import CJK, first_sentence, plain, spoken_words

DIGEST_STORIES = 100
"""The most stories a digest holds, the best-ranked: past them, the others are
left out, so even the biggest leaves room to say something on each."""

DIGEST_WORDS = 5_000
"""About how long a digest reads, which its sections and briefs share."""

SECTION_WORDS: dict[str, int] = {"short": 40, "medium": 90, "long": 180}
"""About how long a section is at each detail level."""

BRIEF_WORDS = 15
"""About how long a brief is: one sentence and its link."""

BRIEF_OPENING_TOKENS = 300
"""The most of a brief's text it gives: its opening."""

BRIEF_MIN_TOKENS = 50
"""The least opening worth giving a brief; below it, the briefs have their
headlines only."""


def digest_sections(detail: Detail, stories: int) -> int:
    """How many of the best `stories` get a section, the others a brief: the
    most for which the answer still fits `DIGEST_WORDS`, all when they fit."""
    section, brief = SECTION_WORDS[detail], BRIEF_WORDS
    if stories * section <= DIGEST_WORDS:
        return stories
    return max(0, (DIGEST_WORDS - stories * brief) // (section - brief))


@dataclass(frozen=True)
class DigestStory:
    """A story of a digest, as its best-ranked unread article: its id, title,
    sources, date and text, none when it has no text or isn't read."""

    item_id: int
    title: str
    sources: list[str]
    date: str
    text: str | None
    listed_at: str = ""
    """The date its row shows, which the digest orders its stories by."""


SECTION_BATCH = 5
"""The most sections one call writes."""

BRIEF_BATCH = 60
"""The most briefs one call writes."""

SECTION_BATCH_ROOM = 1_000
"""The least room a story takes in a section call: a model whose room holds
fewer than `SECTION_BATCH` of them writes fewer at once."""


@dataclass(frozen=True)
class Numbered:
    """A story of a digest call, as the number the model answers to."""

    number: int
    story: DigestStory
    text: str
    """What the call reads of its text: a section's text, a brief's opening,
    or nothing."""


@dataclass(frozen=True)
class Section:
    heading: str
    text: str


class _DigestOpening(LlmTask):
    name = "digest_opening"
    # A few sentences, with room for a reasoning model's thinking.
    max_output_tokens = 2_000

    def prompt(
        self,
        *,
        scope: str,
        name: str,
        stories: Sequence[DigestStory],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
        themes: Sequence[str] = (),
    ) -> Prompt:
        """Every story's headline that fits the limit, best first, and the
        digest's theme names in order, if any. Raises `LimitTooSmall` when
        not even one fits."""
        names = "; ".join(data_line(theme) for theme in themes)
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "scope": _scope(scope, name),
            "themes": prompts.part("digest", "themes", names=names) + "\n"
            if themes
            else "",
        }
        empty = prompts.render(self.name, headlines="", **variables)
        left = room_left(self, max_input_tokens, empty)
        lines = []
        for story in stories:
            line = f"- {_story_line(story)}\n"
            if estimate_tokens(line) > left:
                break
            lines.append(line)
            left -= estimate_tokens(line)
        if not lines:
            raise LimitTooSmall("stories")
        text = prompts.render(self.name, headlines="".join(lines), **variables)
        return Prompt(text, estimate_tokens(text), len(lines) < len(stories))

    def parse(self, output: str) -> str:
        """The opening as plain paragraphs: marks, headings and lists gone."""
        return "\n\n".join(plain(answer_text(output)).split("\n"))


class _DigestSections(DetailedTask):
    name = "digest_sections"
    # Five sections, twice as long at the long level, with room for a
    # reasoning model's thinking.
    max_output_tokens = 6_000

    def batch_size(self, max_input_tokens: int, detail: Detail) -> int:
        """How many sections one call writes within the model's limit."""
        room = max_input_tokens - self.output_room(detail)
        return max(1, min(SECTION_BATCH, room // SECTION_BATCH_ROOM))

    def prompt(
        self,
        *,
        stories: Sequence[Numbered],
        language: Language,
        detail: Detail,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The stories with their texts, sharing the room evenly (an article
        shorter than its share passes the rest on), at most
        `STORY_ARTICLE_TOKENS` each, shortened as chat shortens a story's
        other articles. Raises `LimitTooSmall` when a text would get less
        than `STORY_MIN_TOKENS`."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "detail": prompts.part("digest", detail),
            "words": str(SECTION_WORDS[detail]),
        }
        empty = prompts.render(self.name, stories="", **variables)
        left = room_left(self, max_input_tokens, empty, self.output_room(detail))
        heads = [_numbered_block(entry, "") for entry in stories]
        left -= sum(estimate_tokens(head) for head in heads)
        blocks, shortened = [], False
        for done, entry in enumerate(stories):
            space = min(STORY_ARTICLE_TOKENS, (left - 1) // (len(stories) - done))
            if space < STORY_MIN_TOKENS:
                raise LimitTooSmall("stories")
            text, cut = fit(unlinked(neutralized(entry.text)), space)
            shortened = shortened or cut
            block = _numbered_block(entry, text)
            left -= estimate_tokens(block) - estimate_tokens(heads[done])
            blocks.append(block)
        text = prompts.render(self.name, stories="".join(blocks), **variables)
        return Prompt(text, estimate_tokens(text), shortened)

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, Section]:
        """Each asked story's heading (its part's first line) and paragraphs.
        A heading line too long to be one, or a part of one line, is the
        text, under the article's own title (an empty heading). Neither can
        give a link: the app writes each story's own."""
        found = {}
        for number, part in numbered(output, asked).items():
            if section := self.section(part):
                found[number] = section
        return found

    def section(self, part: str) -> Section | None:
        """One story's part as `answers` reads it, or None without text."""
        first, _, rest = plain(part).partition("\n")
        heading, text = first, rest
        if not rest or not _heading_fits(heading):
            heading, text = "", plain(part)
        if not text:
            return None
        return Section(unlinked(heading), unlinked("\n\n".join(text.split("\n"))))

    def heading(self, part: str) -> str | None:
        """The heading a part being written starts with, while its first line
        is all there is of it: None once it has a text, or when that line is
        too long to be one."""
        line = plain(part)
        if "\n" in line or not line or not _heading_fits(line):
            return None
        return unlinked(line)


HEADING_WORDS = 16
"""The longest a section's heading line is, in words; a longer one is its
text."""

HEADING_CJK_CHARACTERS = 40
"""The same limit for Chinese or Japanese, which have no spaces: a heading of
20 characters is short, not 20 words."""


def _heading_fits(line: str) -> bool:
    """Whether a line is short enough to be a heading: its words and its
    Chinese or Japanese characters, each against their own limit, share it."""
    characters = len(CJK.findall(line))
    words = spoken_words(line) - characters
    return words / HEADING_WORDS + characters / HEADING_CJK_CHARACTERS <= 1


class _DigestBriefs(LlmTask):
    name = "digest_briefs"
    # Sixty short lines, with room for a reasoning model's thinking.
    max_output_tokens = 6_000

    def prompt(
        self,
        *,
        stories: Sequence[Numbered],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The stories with their openings, at most `BRIEF_OPENING_TOKENS`
        each from an even share of the room, none below `BRIEF_MIN_TOKENS`.
        Raises `LimitTooSmall` when their headlines alone don't fit; the
        caller then sends fewer at once."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
        }
        empty = prompts.render(self.name, stories="", **variables)
        heads = [_numbered_block(entry, "") for entry in stories]
        left = room_left(self, max_input_tokens, empty) - sum(
            map(estimate_tokens, heads)
        )
        if left < 0:
            raise LimitTooSmall("stories")
        # Each opening's line breaks, and its estimate rounding up, on top.
        share = min(BRIEF_OPENING_TOKENS, (left - 2 * len(stories)) // len(stories))
        blocks = []
        for entry, head in zip(stories, heads, strict=True):
            if share < BRIEF_MIN_TOKENS or not entry.text:
                blocks.append(head)
                continue
            opening = beginning(unlinked(neutralized(entry.text)), share)
            blocks.append(_numbered_block(entry, opening))
        text = prompts.render(self.name, stories="".join(blocks), **variables)
        return whole_prompt(text)

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """Each asked story's sentence: the first of its part, plain, unable to
        give a link."""
        found = {}
        for number, part in numbered(output, asked).items():
            if sentence := self.sentence(part):
                found[number] = sentence
        return found

    def sentence(self, part: str) -> str | None:
        """One story's part as `answers` reads it, or None without text."""
        sentence = first_sentence(" ".join(plain(part).split()))
        return unlinked(sentence) if sentence else None


THEME_NAME_WORDS = 6
"""The most words of a theme's name."""

THEME_TITLES = 8
"""The most titles a theme is named from, best-ranked first."""


@dataclass(frozen=True)
class NamedTheme:
    number: int
    titles: Sequence[str]
    """Its stories' titles, best-ranked first."""


class _DigestThemes(LlmTask):
    name = "digest_themes"
    # Eight short lines, with room for a reasoning model's thinking.
    max_output_tokens = 2_000

    def prompt(
        self,
        *,
        themes: Sequence[NamedTheme],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """Each theme's number and its best `THEME_TITLES` titles, as many as
        fit, every theme's first title before any second one. Raises
        `LimitTooSmall` when not even one title each fits."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "words": str(THEME_NAME_WORDS),
        }
        empty = prompts.render(self.name, themes="", **variables)
        left = room_left(self, max_input_tokens, empty)
        heads = [
            prompts.part("digest", "number", number=str(theme.number)) + "\n"
            for theme in themes
        ]
        lines: list[list[str]] = [[] for _ in themes]
        left -= sum(map(estimate_tokens, heads))
        for at in range(THEME_TITLES):
            for theme, taken in zip(themes, lines, strict=True):
                if at >= len(theme.titles):
                    continue
                line = f"- {data_line(theme.titles[at])}\n"
                if estimate_tokens(line) > left:
                    break
                taken.append(line)
                left -= estimate_tokens(line)
        if not all(lines):
            raise LimitTooSmall("stories")
        blocks = "".join(
            f"<theme>\n{head}{''.join(taken)}</theme>\n"
            for head, taken in zip(heads, lines, strict=True)
        )
        text = prompts.render(self.name, themes=blocks, **variables)
        shortened = sum(map(len, lines)) < sum(
            min(len(theme.titles), THEME_TITLES) for theme in themes
        )
        return Prompt(text, estimate_tokens(text), shortened)

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """Each asked theme's name: the first line of its part, plain, unable
        to give a link, without a closing stop, at most `THEME_NAME_WORDS`
        words (a longer one cut)."""
        found = {}
        for number, part in numbered(output, asked).items():
            line = next((x for x in plain(part).split("\n") if x.strip()), "")
            words = unlinked(line).strip().strip("\"'«»“”").split()
            name = " ".join(words[:THEME_NAME_WORDS]).rstrip(".;:,")
            if name:
                found[number] = name
        return found


def _scope(scope: str, name: str) -> str:
    """What a digest covers, as its prompt says it: the Stream, Today, the
    picked articles, or the source, topic, saved search or category
    named."""
    if scope in ("stream", "today", "picked"):
        return prompts.part("digest", scope)
    return prompts.part(
        "digest",
        scope,
        name=data_line(source_name(name) if scope == "source" else name),
    )


DIGEST_OPENING = _DigestOpening()
DIGEST_SECTIONS = _DigestSections()
DIGEST_BRIEFS = _DigestBriefs()
DIGEST_THEMES = _DigestThemes()


def _story_line(story: DigestStory) -> str:
    """The story's title, its sources and date on one line, as data."""
    about = [data_line(source_name(source)) for source in story.sources]
    about.append(story.date)
    return " · ".join([data_line(story.title), *about])


def _numbered_block(entry: Numbered, text: str) -> str:
    """The story in its block: its number, its title, its sources and date,
    each on a line, then its text, if any."""
    number = prompts.part("digest", "number", number=str(entry.number))
    title = one_line(entry.story.title)
    about = " · ".join([*map(source_name, entry.story.sources), entry.story.date])
    # As one piece of data: a tag can't start on one line and end on the next.
    head = unlinked(neutralized(f"# {title}\n{about}"))
    body = f"\n{text}\n" if text else ""
    return f"\n<story>\n{number}\n{head}\n{body}</story>\n"
