"""The `LlmTask` protocol and the built-in tasks: each one's template, the
variables it fills, the room it leaves for its answer, and how its
output is read. Long articles are shortened here to fit the model's limit."""

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import regex

from feedora import prompts
from feedora.core.problems import Problem

ModelKind = Literal["text", "chat", "speech", "discovery"]
"""The model settings: Speech only speaks, so no `LlmTask` runs on it. Feed
discovery writes the rules of a site without a feed."""

BYTES_PER_TOKEN = 3
"""The conservative ratio behind every token estimate. Current tokenizers give
about 4 UTF-8 bytes of English or French a token, and a Chinese or Japanese
character (3 bytes) or less, so bytes over 3 stays on the safe side in every
script, with no tokenizer to ship; characters over any one ratio would either
overflow on Chinese or cut French far too early."""

OUTLINE_BYTES_PER_TOKEN = 1.5
"""The ratio for a page's outline in feed discovery: tags and generated class
names take far more tokens than prose, 1.7 to 2.1 bytes a token on real pages
(a 66 kB outline was 37.5k tokens), so 1.5 stays on the safe side as 3 does
for text."""

OMITTED = prompts.part("shared", "omitted")
"""Put where a long article's middle is cut. The prompts mention it."""

NO_SUMMARY = prompts.part("chat", "no_summary")

CHAT_ARTICLE_SHARE = 0.75
"""The share of the chat model's room the article may take; the rest is left
to the conversation, so a long article doesn't crowd out every question."""

STORY_ARTICLES = 5
"""The most of the story's other articles chat reads."""

STORY_ARTICLE_TOKENS = 4_000
"""The most one of the story's other articles takes, its beginning and end
kept: about 3,000 words of English, so most are whole, and 5 of them add at
most 20k tokens to each question."""

STORY_MIN_TOKENS = 250
"""The least room worth giving one of the story's other articles; below it,
the rest are left out."""

Detail = Literal["short", "medium", "long"]
"""How much a summary keeps: the `summary_detail` setting. The summary,
discussion summary and digest prompts each have a part per level for it, in
their parts file, asking for the same shape at every level."""

DIGEST_STORIES = 200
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


_HIDDEN = r"[\s\p{Cf}]*"
"""Spaces and invisible characters (zero-width, soft hyphen, bidi controls)."""

_BLOCKS = (
    "article",
    "summary",
    "discussion",
    "story",
    "digest",
    "topics",
    "headlines",
    "outline",
    "items",
)
"""The prompts' data blocks, each between its tags."""

_DELIMITER = regex.compile(
    rf"(?:[<\uff1c]|&lt;)(?={_HIDDEN}[/\uff0f]?{_HIDDEN}(?:"
    + "|".join(r"\p{Cf}*".join(name) for name in _BLOCKS)
    + r")\b)|<(?=\|)",
    regex.IGNORECASE,
)
"""A tag of the prompt's blocks, or a chat template's special token (`<|`),
which some local servers read out of plain text."""


_REASONING = re.compile(r"\A\s*<think>.*?(?:</think>|\Z)", re.DOTALL)
"""A reasoning block at the start of an answer, which some local reasoning
models write into it; unclosed when the answer stopped inside it."""


def answer_text(output: str) -> str:
    """What is kept of a model's answer: without its leading reasoning block,
    trimmed."""
    return _REASONING.sub("", output).strip()


class LimitTooSmall(Problem):
    """The model's max input tokens leave no room for the article, or what
    else the task reads."""

    def __init__(self, what: str = "article") -> None:
        super().__init__(
            409,
            "ai_limit_too_small",
            f"The model's max input tokens leave no room for the {what}.",
        )


@dataclass(frozen=True)
class Language:
    """The AI output language: a BCP 47 tag and its English name."""

    tag: str
    name: str

    def described(self) -> str:
        """As the prompts name it, "French (fr)"."""
        return f"{self.name} ({self.tag})"


@dataclass(frozen=True)
class Prompt:
    text: str
    tokens: int
    """Its estimated size (`estimate_tokens`)."""
    shortened: bool
    """The article's middle was left out to fit the limit."""


@dataclass(frozen=True)
class Summary:
    tldr: str
    points: tuple[str, ...]
    """The key points, without their "- "; empty when the output had another
    shape, which is then kept whole as the TL;DR."""


@dataclass(frozen=True)
class StoryArticle:
    """Another article of the story, for chat: its title, sources and text."""

    title: str
    sources: list[str]
    text: str


@dataclass(frozen=True)
class DigestStory:
    """A story of a digest, as its best-ranked unread article: its id, title,
    sources, date and text, none when it has no text or isn't read."""

    item_id: int
    title: str
    sources: list[str]
    date: str
    text: str | None


class LlmTask(Protocol):
    name: str
    """The usage rows' task."""
    template: str
    """Its prompt template, in `feedora/prompts/`."""
    model: ModelKind
    """The model setting it runs on (chat with no provider runs on text)."""
    max_output_tokens: int
    """Room left for the answer within the model's limit; never sent."""

    def parse(self, output: str) -> object:
        """What the task keeps of the model's output."""
        ...


def estimate_tokens(text: str) -> int:
    """A conservative token count, from the text's UTF-8 size."""
    return math.ceil(len(text.encode()) / BYTES_PER_TOKEN)


class _Summary:
    name: str = "summary"
    template: str = "summary"
    model: ModelKind = "text"
    max_output_tokens: int = 1_000

    def output_room(self, detail: Detail) -> int:
        """The answer's room: twice as much at the long level."""
        return self.max_output_tokens * (2 if detail == "long" else 1)

    def prompt(
        self,
        *,
        title: str,
        article: str,
        language: Language,
        detail: Detail,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        return _fitted(
            self,
            max_input_tokens,
            article,
            output=self.output_room(detail),
            language=language.described(),
            detail=prompts.part(self.template, detail),
            extra_instructions=extra_instructions,
            title=_data(title),
        )

    def parse(self, output: str) -> Summary:
        """The TL;DR is what comes before the first "- " line, and the key
        points are the lines from there. Anything else after the first point
        is another shape, kept whole as the TL;DR, so nothing is lost."""
        output = output.strip()
        lines = output.splitlines()
        first = next((i for i, line in enumerate(lines) if line.startswith("- ")), 0)
        tldr = "\n".join(lines[:first]).strip()
        rest = [line for line in lines[first:] if line.strip()]
        if not tldr or not all(line.startswith("- ") for line in rest):
            return Summary(output, ())
        return Summary(tldr, tuple(line[2:].strip() for line in rest))


class _DiscussionSummary:
    name: str = "discussion_summary"
    template: str = "discussion_summary"
    model: ModelKind = "text"
    max_output_tokens: int = 1_500

    def output_room(self, detail: Detail) -> int:
        """The answer's room: twice as much at the long level."""
        return self.max_output_tokens * (2 if detail == "long" else 1)

    def prompt(
        self,
        *,
        title: str,
        discussion: str,
        language: Language,
        detail: Detail,
        extra_instructions: str,
    ) -> Prompt:
        """The comments are trimmed by their caller, which keeps the earliest."""
        text = prompts.render(
            self.template,
            language=language.described(),
            detail=prompts.part(self.template, detail),
            extra_instructions=extra_instructions,
            title=_data(title),
            discussion=_data(discussion),
        )
        return Prompt(text, estimate_tokens(text), shortened=False)

    def parse(self, output: str) -> str:
        return output.strip()


class _Chat:
    name: str = "chat"
    template: str = "chat"
    model: ModelKind = "chat"
    max_output_tokens: int = 2_000

    def prompt(
        self,
        *,
        title: str,
        article: str,
        summary: str | None,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
        story: Sequence[StoryArticle] = (),
    ) -> Prompt:
        """The instructions, the article, its summary and the story's other
        articles, sent first so provider prompt caching applies; the
        conversation follows them. The others, closest first, share what the
        article leaves of its room."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "title": _data(title),
            "summary": _data(summary) if summary else NO_SUMMARY,
        }
        empty = prompts.render(self.template, article="", story="", **variables)
        room = math.floor(_room(self, max_input_tokens, empty) * CHAT_ARTICLE_SHARE)
        article, shortened = _fit(_data(article), room)
        left = room - estimate_tokens(article)
        blocks = []
        for other in story[:STORY_ARTICLES]:
            heading = _story_block(other, "")
            space = left - estimate_tokens(heading)
            if space < STORY_MIN_TOKENS:
                break
            space = min(space, STORY_ARTICLE_TOKENS)
            block = _story_block(other, _fit(_data(other.text), space)[0])
            blocks.append(block)
            left -= estimate_tokens(block)
        text = prompts.render(
            self.template, article=article, story="".join(blocks), **variables
        )
        return Prompt(text, estimate_tokens(text), shortened)

    def parse(self, output: str) -> str:
        return output.strip()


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


class _DigestOpening:
    name: str = "digest_opening"
    template: str = "digest_opening"
    model: ModelKind = "text"
    # A few sentences, with room for a reasoning model's thinking.
    max_output_tokens: int = 2_000

    def prompt(
        self,
        *,
        source: str | None,
        days: int,
        stories: Sequence[DigestStory],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """Every story's headline that fits the limit, best first. Raises
        `LimitTooSmall` when not even one fits."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "scope": _scope(source),
            "days": prompts.part("digest", "day")
            if days == 1
            else prompts.part("digest", "days", count=str(days)),
        }
        empty = prompts.render(self.template, headlines="", **variables)
        left = _room(self, max_input_tokens, empty)
        lines = []
        for story in stories:
            line = f"- {_story_line(story)}\n"
            if estimate_tokens(line) > left:
                break
            lines.append(line)
            left -= estimate_tokens(line)
        if not lines:
            raise LimitTooSmall("stories")
        text = prompts.render(self.template, headlines="".join(lines), **variables)
        return Prompt(text, estimate_tokens(text), len(lines) < len(stories))

    def parse(self, output: str) -> str:
        """The opening as plain paragraphs: marks, headings and lists gone."""
        return "\n\n".join(plain(answer_text(output)).split("\n"))


class _DigestSections:
    name: str = "digest_sections"
    template: str = "digest_sections"
    model: ModelKind = "text"
    # Five sections, twice as long at the long level, with room for a
    # reasoning model's thinking.
    max_output_tokens: int = 6_000

    def output_room(self, detail: Detail) -> int:
        return self.max_output_tokens * (2 if detail == "long" else 1)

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
        empty = prompts.render(self.template, stories="", **variables)
        left = _room(self, max_input_tokens, empty, self.output_room(detail))
        heads = [_numbered_block(entry, "") for entry in stories]
        left -= sum(estimate_tokens(head) for head in heads)
        blocks, shortened = [], False
        for done, entry in enumerate(stories):
            space = min(STORY_ARTICLE_TOKENS, (left - 1) // (len(stories) - done))
            if space < STORY_MIN_TOKENS:
                raise LimitTooSmall("stories")
            text, cut = _fit(unlinked(_data(entry.text)), space)
            shortened = shortened or cut
            block = _numbered_block(entry, text)
            left -= estimate_tokens(block) - estimate_tokens(heads[done])
            blocks.append(block)
        text = prompts.render(self.template, stories="".join(blocks), **variables)
        return Prompt(text, estimate_tokens(text), shortened)

    def parse(self, output: str) -> str:
        return output.strip()

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, Section]:
        """Each asked story's heading (its part's first line) and paragraphs.
        A heading line too long to be one, or a part of one line, is the
        text, under the article's own title (an empty heading). Neither can
        give a link: the app writes each story's own."""
        found = {}
        for number, part in numbered(output, asked).items():
            first, _, rest = plain(part).partition("\n")
            heading, text = first, rest
            if not rest or spoken_words(heading) > HEADING_WORDS:
                heading, text = "", plain(part)
            if text:
                text = unlinked("\n\n".join(text.split("\n")))
                found[number] = Section(unlinked(heading), text)
        return found


HEADING_WORDS = 16
"""The longest a section's heading line is; a longer one is its text."""


class _DigestBriefs:
    name: str = "digest_briefs"
    template: str = "digest_briefs"
    model: ModelKind = "text"
    # Sixty short lines, with room for a reasoning model's thinking.
    max_output_tokens: int = 6_000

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
        empty = prompts.render(self.template, stories="", **variables)
        heads = [_numbered_block(entry, "") for entry in stories]
        left = _room(self, max_input_tokens, empty) - sum(map(estimate_tokens, heads))
        if left < 0:
            raise LimitTooSmall("stories")
        # Each opening's line breaks, and its estimate rounding up, on top.
        share = min(BRIEF_OPENING_TOKENS, (left - 2 * len(stories)) // len(stories))
        blocks = []
        for entry, head in zip(stories, heads, strict=True):
            if share < BRIEF_MIN_TOKENS or not entry.text:
                blocks.append(head)
                continue
            opening = _opening(unlinked(_data(entry.text)), share)
            blocks.append(_numbered_block(entry, opening))
        text = prompts.render(self.template, stories="".join(blocks), **variables)
        return Prompt(text, estimate_tokens(text), shortened=False)

    def parse(self, output: str) -> str:
        return output.strip()

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """Each asked story's sentence: the first of its part, plain, unable to
        give a link."""
        found = {}
        for number, part in numbered(output, asked).items():
            sentence = first_sentence(" ".join(plain(part).split()))
            if sentence:
                found[number] = unlinked(sentence)
        return found


_NUMBER = regex.compile(
    r"^[\s>*_#\-\u2022]*(?:\*\*|__)?(?:Number:[ \t]*)?(\d{1,4})(?:\*\*|__)?"
    r"[ \t]*(:|[.)](?=[ \t]))[ \t]*(?:\*\*|__)?"
)
"""A part's start: its number and a colon, after any list mark, bold or
heading marks and the data's own `Number:` label, or a dot or a bracket and a
space in an answer that uses no colon (`2.5 million` is no start)."""

_STOP = r"(?<=[.!?\u2026)\]\"\u201d\u00bb\u3002][ \t]*)"
"""Right after a sentence's end, where a run-together answer's next part may
start: "Part 2: Secret Wars" is no new part."""


def numbered(output: str, asked: Sequence[int]) -> dict[int, str]:
    """An answer read by its numbers (architecture §12, Checks): a line that
    starts with an asked number not answered yet starts that number's part,
    and a run-together line is split where the next asked number follows a
    sentence's end. A number answered twice keeps its first part; text
    before the first part goes."""
    order = list(dict.fromkeys(asked))
    lines = answer_text(output).splitlines()
    colons = any(
        (found := _NUMBER.match(line)) and found[2] == ":" and int(found[1]) in order
        for line in lines
    )
    parts: dict[int, list[str]] = {}
    current: int | None = None

    def following() -> int | None:
        return next((n for n in order if n not in parts), None)

    for line in lines:
        while True:
            match = _NUMBER.match(line)
            if match and colons and match[2] != ":":
                match = None
            number = int(match[1]) if match else None
            if match and number in order and number not in parts:
                current = number
                parts[current] = []
                line = line[match.end() :]
            elif match and number in parts:
                # Answered twice: the second part is dropped.
                current = None
                break
            nxt = following()
            cut = None
            if current is not None and nxt is not None:
                cut = regex.search(rf"{_STOP}\b{nxt}[ \t]*:[ \t]", line)
            if cut is None or cut.start() == 0:
                if current is not None:
                    parts[current].append(line)
                break
            assert current is not None
            parts[current].append(line[: cut.start()])
            line = line[cut.start() :]
    return {n: "\n".join(lines).strip() for n, lines in parts.items() if n in order}


_MARKS = regex.compile(
    r"(?<![\w*])(?:\*\*|__)(?=\S)|(?<=\S)(?:\*\*|__)(?![\w*])"
    r"|(?<![\w*])\*(?=\S)|(?<=\S)\*(?![\w*])|`"
)
_LINE_MARKS = regex.compile(r"^[ \t]*(?:#{1,6}[ \t]+|[-*+\u2022][ \t]+|>[ \t]*)")
_RULE = regex.compile(r"^[ \t]*(?:[-*_=][ \t]*){3,}$")


def plain(text: str) -> str:
    """Text without Markdown: no bold, emphasis or code marks, no heading,
    list or quote marks, no rules or links (their text kept); one line a
    paragraph, blank lines gone."""
    lines = []
    for line in text.splitlines():
        if _RULE.match(line):
            continue
        line = _LINE_MARKS.sub("", line)
        line = _LINK.sub(r"\1", line)
        line = _MARKS.sub("", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


_SENTENCE = regex.compile(
    r"(?<=[.!?\u2026])\s+(?=[\p{Lu}\p{Lo}\d\"\u201c\u00ab])"
    r"|(?<=[\u3002\uff01\uff1f])\s*(?=\S)"
)
"""Where a sentence ends: after its stop, before a capital, a digit or a
quote; Chinese and Japanese stops need no space."""


_ABBREVIATIONS = frozenset(
    {
        *("dr", "mr", "mrs", "ms", "mme", "mlle", "st", "no", "nos", "jr", "sr"),
        *("inc", "ltd", "co", "corp", "vs", "etc", "prof", "gen", "gov", "sen"),
        *("rep", "mt", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep"),
        *("sept", "oct", "nov", "dec", "av", "ave", "fig", "cf", "eg", "ie"),
    }
)
"""Words a stop doesn't end a sentence after, without their dots."""


def first_sentence(text: str) -> str:
    """The text's first sentence: up to where a sentence ends and another
    begins with a capital, a digit or a quote, not after an abbreviation, an
    initial or a dotted acronym ("Dr. Smith", "J. Doe", "the U.S. Senate")."""
    for found in _SENTENCE.finditer(text):
        before = text[: found.start()].rstrip()
        word = before.split()[-1] if before.split() else ""
        bare = word.strip("\"'\u201c\u00ab(").rstrip(".").lower()
        if before.endswith(".") and (
            bare.replace(".", "") in _ABBREVIATIONS
            or (len(bare) == 1 and bare.isalpha())
            or "." in bare
        ):
            continue
        return before.strip()
    return text.strip()


REPEATED_LINES = 3
"""A call that writes one line this many times is looping, and is stopped."""

LOOP_LINE = 20
"""The shortest line counted as a repeat."""


def looping(text: str) -> bool:
    """Whether a line of the answer so far comes back `REPEATED_LINES` times:
    complete lines only, of `LOOP_LINE` characters or more with a letter or a
    digit, so separators and short labels repeat freely."""
    lines = [
        line
        for line in (part.strip() for part in text.split("\n")[:-1])
        if len(line) >= LOOP_LINE and _SPOKEN_TEXT.search(line)
    ]
    counts: dict[str, int] = {}
    for line in lines:
        counts[line] = counts.get(line, 0) + 1
        if counts[line] >= REPEATED_LINES:
            return True
    return False


def _scope(source: str | None) -> str:
    """Where a digest's articles come from, as its prompt says it."""
    if source is None:
        return prompts.part("digest", "stream")
    name = unlinked(_data(_one_line(source)))
    return prompts.part("digest", "source", name=name)


SCRIPT_WORDS = 3_000
"""The longest narration script: about 20 minutes at 150 words a minute."""

FRAME_WORDS = 100
"""The script's words for its greeting and sign-off."""

BRIEF_SPOKEN_WORDS = 12
"""About what a brief is given aloud: one short sentence."""

BRIEF_SPOKEN_MIN = 8
"""The least a brief is given when every story at `BRIEF_SPOKEN_WORDS`
doesn't fit."""


@dataclass(frozen=True)
class ScriptPlan:
    """Each story's spoken share of a narration script, so that it names every
    story within `SCRIPT_WORDS`."""

    sections: int
    briefs: int
    section_words: int
    brief_words: int

    @property
    def words(self) -> int:
        """About how long the script is: the cap for a digest with no story
        found in it, read as it is."""
        if not self.sections + self.briefs:
            return SCRIPT_WORDS
        return min(
            SCRIPT_WORDS,
            FRAME_WORDS
            + self.sections * self.section_words
            + self.briefs * self.brief_words,
        )


_SECTION_LINE = re.compile(r"^## ", re.MULTILINE)
_BRIEF_LINE = re.compile(r"^- .*\]\(\s*<?feedora:item/\d+", re.MULTILINE)


def script_plan(digest: str, detail: Detail) -> ScriptPlan:
    """The digest's sections (its level-2 headings) and briefs (its lines
    linking an article: the model's briefs and the app's headlines), and the
    words each gets aloud: about `BRIEF_SPOKEN_WORDS` a brief (down to
    `BRIEF_SPOKEN_MIN` when there are too many), the rest split over the
    sections, at most the detail level's `SECTION_WORDS`."""
    sections = len(_SECTION_LINE.findall(digest))
    briefs = len(_BRIEF_LINE.findall(digest))
    room = SCRIPT_WORDS - FRAME_WORDS
    brief = BRIEF_SPOKEN_WORDS
    if (sections + briefs) * brief > room:
        brief = max(BRIEF_SPOKEN_MIN, room // (sections + briefs))
    section = SECTION_WORDS[detail]
    if sections:
        section = max(brief, min(section, (room - briefs * brief) // sections))
    return ScriptPlan(sections, briefs, section, brief)


_SPOKEN_WORD = regex.compile(
    r"[\p{Han}\p{Hiragana}\p{Katakana}]|[^\s\p{Han}\p{Hiragana}\p{Katakana}]+"
)
"""A word, or a Chinese or Japanese character, which have no spaces between
words: counted one each, 4,500 of them make about 18 minutes."""


def spoken_words(text: str) -> int:
    """The text's words, a Chinese or Japanese character counting as one."""
    return len(_SPOKEN_WORD.findall(text))


class _AudioScript:
    name: str = "audio_script"
    template: str = "audio_script"
    model: ModelKind = "text"
    # The script's words, in a language that takes two tokens a word, with
    # room for a reasoning model's thinking. An answer cut at the limit fails
    # (`ai_incomplete`) rather than ending mid-sentence.
    max_output_tokens: int = 12_000

    def prompt(
        self,
        *,
        digest: str,
        language: Language,
        detail: Detail,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The digest to rewrite for the ear, with each story's spoken share
        (`script_plan`), shortened at its middle if it doesn't fit, which a
        digest's own size limit makes rare."""
        plan = script_plan(digest, detail)
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "words": f"{SCRIPT_WORDS:,}",
            "sections": str(plan.sections),
            "briefs": str(plan.briefs),
            "section_words": str(plan.section_words),
            "brief_words": str(plan.brief_words),
        }
        empty = prompts.render(self.template, digest="", **variables)
        text, shortened = _fit(
            unlinked(_data(spoken_digest(digest))),
            _room(self, max_input_tokens, empty),
        )
        text = prompts.render(self.template, digest=text, **variables)
        return Prompt(text, estimate_tokens(text), shortened)

    def parse(self, output: str) -> str:
        """The script, cut after its last paragraph within `SCRIPT_WORDS`
        words; a first paragraph longer than that is cut at a word."""
        kept: list[str] = []
        words = 0
        for paragraph in re.split(r"\n\s*\n", output.strip()):
            paragraph = paragraph.strip()
            count = spoken_words(paragraph)
            if not count:
                continue
            if words + count > SCRIPT_WORDS:
                if not kept:
                    cut = list(_SPOKEN_WORD.finditer(paragraph))[SCRIPT_WORDS - 1]
                    kept.append(paragraph[: cut.end()])
                break
            kept.append(paragraph)
            words += count
        return "\n\n".join(kept)


SCRIPT_SECTION_BATCH = 5
"""The most sections one script call says."""

SCRIPT_BRIEF_BATCH = 60
"""The most briefs one script call says in full."""

THEME_SENTENCES = 8
"""The most sentences the other briefs are summed up in."""

THEME_SENTENCE_WORDS = 25
"""About how long one of those sentences is."""


@dataclass(frozen=True)
class SpokenSection:
    """A section as its script call reads it: its number, the digest's heading
    and text, and the site of the article it links, from the database."""

    number: int
    heading: str
    text: str
    site: str | None


@dataclass(frozen=True)
class SpokenBrief:
    """A brief as its script call reads it: its number and the digest's line,
    its sentence or its title."""

    number: int
    text: str


@dataclass(frozen=True)
class Tagged:
    """A brief batch's answer: its paragraphs with the numbers each covers,
    its lead-in (`[0]`) and its sign-off (`[end]`), when asked."""

    paragraphs: tuple[tuple[str, tuple[int, ...]], ...]
    lead_in: str | None
    sign_off: str | None


_TAG_BODY = r"\[\s*(end|\d{1,4}(?:\s*,\s*\d{1,4})*)\s*\]"
_STOPS = r"[.!?\u2026\u3002\uff01\uff1f]"
_TAG = regex.compile(rf"{_TAG_BODY}\s*{_STOPS}*\s*$", regex.IGNORECASE)
# A tag after a stop takes the stops after it; else they end the sentence.
_ANY_TAG = regex.compile(
    rf"(?<={_STOPS})[ \t]*{_TAG_BODY}{_STOPS}*|[ \t]*{_TAG_BODY}", regex.IGNORECASE
)
_RUN_ON = regex.compile(rf"({_TAG_BODY}{_STOPS}*)[ \t]+(?=\S)", regex.IGNORECASE)


def _untagged(output: str) -> str:
    """The answer without its sign-off line."""
    return "\n".join(
        line
        for line in _tag_lines(output)
        if not ((tag := _TAG.search(line)) and tag[1].lower() == "end")
    )


def _tag_lines(output: str) -> list[str]:
    """The answer's lines, a line split after each tag that text follows."""
    return _RUN_ON.sub(r"\1\n", answer_text(output)).split("\n")


def spoken(text: str) -> str:
    """Text as the narrator reads it: no Markdown, links, code fences, lines
    in square brackets (the shortened-article line) or number tags; one line a
    paragraph."""
    lines = []
    for line in plain(text).split("\n"):
        line = _GAP.sub(" ", _ANY_TAG.sub("", line)).strip()
        if line.startswith("```") or (line.startswith("[") and line.endswith("]")):
            continue
        if _SPOKEN_TEXT.search(line):
            lines.append(line)
    return "\n\n".join(lines)


def _spoken_items(lines: Sequence[str]) -> str:
    return "".join(f"{unlinked(_data(_one_line(line)))}\n" for line in lines)


class _ScriptSections:
    name: str = "audio_sections"
    template: str = "audio_sections"
    model: ModelKind = "text"
    # Five parts and the greeting, with room for a reasoning model's thinking.
    max_output_tokens: int = 6_000

    def prompt(
        self,
        *,
        sections: Sequence[SpokenSection],
        greeting: int | None,
        sign_off: bool,
        words: int,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The sections to say, each about `words` words; with `greeting`, the
        digest's count of sections, part 0 greets the listener too, and with
        `sign_off` (no brief follows) a last line signs off. Raises
        `LimitTooSmall` when they don't fit; the caller then sends fewer."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "words": str(words),
            "greeting": ""
            if greeting is None
            else prompts.part("audio", "greeting", sections=str(greeting)) + " ",
            "sign_off": prompts.part("audio", "sign_off_last") + " "
            if sign_off
            else "",
        }
        empty = prompts.render(self.template, stories="", **variables)
        blocks = "".join(map(_spoken_block, sections))
        if estimate_tokens(blocks) > _room(self, max_input_tokens, empty):
            raise LimitTooSmall("stories")
        text = prompts.render(self.template, stories=blocks, **variables)
        return Prompt(text, estimate_tokens(text), shortened=False)

    def parse(self, output: str) -> str:
        return output.strip()

    def answers(self, output: str, asked: Sequence[int]) -> dict[int, str]:
        """Each asked part's spoken text (0, the greeting, when asked); the
        sign-off line isn't one."""
        found = {}
        for number, part in numbered(_untagged(output), asked).items():
            text = spoken(part)
            if text:
                found[number] = text
        return found

    def sign_off(self, output: str) -> str | None:
        """The answer's last line tagged `[end]`, when it was asked."""
        found = None
        for line in _tag_lines(output):
            tag = _TAG.search(line)
            if tag is not None and tag[1].lower() == "end":
                found = spoken(line) or found
        return found


class _ScriptBriefs:
    name: str = "audio_briefs"
    template: str = "audio_briefs"
    model: ModelKind = "text"
    # Sixty briefs in a few paragraphs, with room for a reasoning model's
    # thinking.
    max_output_tokens: int = 6_000

    def prompt(
        self,
        *,
        briefs: Sequence[SpokenBrief],
        lead_in: bool,
        sign_off: bool,
        words: int,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The briefs to say in full, each about `words` words, by theme; the
        first batch leads in, the last signs off when no theme call
        follows."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "words": str(words),
            "lead_in": prompts.part("audio", "lead_in") + " " if lead_in else "",
            "sign_off": prompts.part("audio", "sign_off") + " " if sign_off else "",
        }
        empty = prompts.render(self.template, items="", **variables)
        items = _spoken_items([f"{brief.number}: {brief.text}" for brief in briefs])
        if estimate_tokens(items) > _room(self, max_input_tokens, empty):
            raise LimitTooSmall("stories")
        text = prompts.render(self.template, items=items, **variables)
        return Prompt(text, estimate_tokens(text), shortened=False)

    def parse(self, output: str) -> str:
        return output.strip()

    def answers(self, output: str, asked: Sequence[int]) -> Tagged:
        """The paragraphs whose tag names an asked number not said before,
        tagged with those; the lead-in and sign-off lines. A tag on a line of
        its own closes the paragraph before it, and text after a tag starts a
        new one; an untagged paragraph, or one saying only numbers already
        said, is left out. A paragraph that also names a story said before is
        kept: the story is then heard twice rather than one lost."""
        wanted = set(asked)
        said: set[int] = set()
        paragraphs: list[tuple[str, tuple[int, ...]]] = []
        lead_in = sign_off = None
        pending: list[str] = []
        before: list[str] = []
        for line in _tag_lines(output):
            found = _TAG.search(line)
            if found is None:
                if line.strip():
                    pending.append(line)
                elif pending:
                    before, pending = pending, []
                continue
            if not pending and not _TAG.sub("", line).strip():
                pending = before  # a tag on its own line, after a blank one
            text = spoken("\n".join([*pending, line]))
            pending, before = [], []
            if not text:
                continue
            if found[1].lower() == "end":
                sign_off = text
                continue
            numbers = [int(n) for n in found[1].split(",")]
            if numbers == [0]:
                lead_in = text
                continue
            new = tuple(n for n in dict.fromkeys(numbers) if n in wanted - said)
            if new:
                said.update(new)
                paragraphs.append((" ".join(text.split("\n\n")), new))
        return Tagged(tuple(paragraphs), lead_in, sign_off)


class _ScriptThemes:
    name: str = "audio_themes"
    template: str = "audio_themes"
    model: ModelKind = "text"
    # Eight sentences and a sign-off, with room for a reasoning model's
    # thinking.
    max_output_tokens: int = 3_000

    def prompt(
        self,
        *,
        briefs: Sequence[SpokenBrief],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        """The other briefs' lines, as many as fit, to sum up by theme."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "sentences": str(THEME_SENTENCES),
            "words": str(THEME_SENTENCE_WORDS),
        }
        empty = prompts.render(self.template, items="", count="", **variables)
        left = _room(self, max_input_tokens, empty)
        lines = []
        for brief in briefs:
            line = _spoken_items([brief.text])
            if estimate_tokens(line) > left:
                break
            lines.append(line)
            left -= estimate_tokens(line)
        if not lines:
            raise LimitTooSmall("stories")
        text = prompts.render(
            self.template, items="".join(lines), count=str(len(lines)), **variables
        )
        return Prompt(text, estimate_tokens(text), len(lines) < len(briefs))

    def parse(self, output: str) -> str:
        return output.strip()

    def answers(self, output: str) -> tuple[tuple[str, ...], str | None]:
        """At most `THEME_SENTENCES` theme lines, and the sign-off line (an
        `[end]` on its own line closes the line before it)."""
        lines: list[str] = []
        sign_off = None
        for line in _tag_lines(output):
            found = _TAG.search(line)
            text = spoken(line)
            if found is not None and found[1].lower() == "end":
                if not text and lines:
                    text = lines.pop()
                sign_off = text or sign_off
            elif found is None and text:
                lines.append(text)
        return tuple(lines[:THEME_SENTENCES]), sign_off


def _spoken_block(section: SpokenSection) -> str:
    """The section in its block: its number, heading and source on a line
    each, then its text."""
    number = prompts.part("digest", "number", number=str(section.number))
    head = f"# {_one_line(section.heading)}"
    if section.site:
        head += "\n" + prompts.part("audio", "source", name=_one_line(section.site))
    head = unlinked(_data(head))
    text = unlinked(_data(section.text))
    return f"\n<story>\n{number}\n{head}\n\n{text}\n</story>\n"


_TEXT = r"(?:[^\[\]\n]|\[[^\[\]\n]*\])*"
"""A link's text, which may hold one level of brackets, as `Reuters [EN]`."""
_ITEM_LINK = regex.compile(
    rf"\[{_TEXT}\]\(\s*<?feedora\p{{Cf}}*:item/\d+>?[^)\n]*\)", regex.IGNORECASE
)
_LINK = regex.compile(rf"!?\[({_TEXT})\]\((?:[^()\n]|\([^()\n]*\))*\)")
# Printable ASCII but `<` and `>`: an address ends at a space or at Chinese
# or Japanese punctuation.
_ADDRESS = regex.compile(
    r"(?<![A-Za-z0-9])<?(?:https?://|www\.|feedora\p{Cf}*:item/)[!-;=?-~]*>?",
    regex.IGNORECASE,
)
_ADDRESS_END = ".,;:!?)]'\""
"""Punctuation after an address, kept as the sentence's."""
_GAP = re.compile(r"(?<=\S)[ \t]{2,}")
_EMPTY_MARKS = re.compile(r"\*\*\*\*|____")
_LEFT_OVER = re.compile(
    r"[ \t]+(?=[.,\u3001\u3002\uff0c])|[ \t]*[\u2013\u2014-]+[ \t]*$"
)
_SPOKEN_TEXT = regex.compile(r"[\p{L}\p{N}]")
_BLANK_LINES = re.compile(r"\n(?:[ \t]*\n)+")


def _address_end(match: re.Match[str]) -> str:
    address = match.group()
    if address.endswith(">"):
        return ""
    return address[len(address.rstrip(_ADDRESS_END)) :]


def spoken_digest(digest: str) -> str:
    """The digest as its narration script is given it (architecture §12):
    without the app's article links and their text (a story's source line, a
    headline's source), with only the text of other links, and without web
    addresses, so none of them is read aloud. A line left with nothing to
    say goes."""
    lines = []
    for line in digest.split("\n"):
        spoken = _ITEM_LINK.sub("", line)
        spoken = _LINK.sub(r"\1", spoken)
        spoken = _ADDRESS.sub(_address_end, spoken)
        if spoken != line:
            spoken = _GAP.sub(" ", _EMPTY_MARKS.sub("", spoken))
            spoken = _LEFT_OVER.sub("", spoken).rstrip()
            if not _SPOKEN_TEXT.search(spoken):
                continue
        lines.append(spoken)
    return _BLANK_LINES.sub("\n\n", "\n".join(lines))


SUGGESTED_TOPICS = 8
"""The most topics one call suggests."""

SUGGESTION_HEADLINES = 300
"""The most headlines one call reads: about 10,000 tokens."""


@dataclass(frozen=True)
class Headline:
    """A story no topic covers, as its headline and its source's name (none
    for an article with no source left)."""

    item_id: int
    title: str
    source: str | None


@dataclass(frozen=True)
class TopicText:
    """A topic as the prompt shows it."""

    name: str
    description: str
    keywords: str


@dataclass(frozen=True)
class SuggestionPrompt(Prompt):
    headlines: tuple[Headline, ...] = ()
    """The headlines it holds, numbered from 1 in this order."""


@dataclass(frozen=True)
class SuggestedTopic:
    """One entry of the answer, as the model wrote it: its numbers are the
    headlines' and still unchecked."""

    name: str
    description: str
    keywords: str
    belongs: tuple[int, ...]
    excluded: tuple[int, ...]
    """Its "not": near misses."""


class Unusable(Problem):
    """The model's topic suggestions couldn't be read: nothing is stored."""

    def __init__(self) -> None:
        super().__init__(
            502,
            "topic_suggestions_unusable",
            "The model's answer held no usable topic.",
        )


_FENCE = re.compile(r"\A```[\w-]*[ \t]*\n?(.*?)\n?```\Z", re.DOTALL)


class _TopicSuggestions:
    name: str = "topic_suggestions"
    template: str = "topic_suggestions"
    model: ModelKind = "text"
    # Eight entries take about 1,500 tokens; the rest is room for a reasoning
    # model's thinking.
    max_output_tokens: int = 3_000

    def prompt(
        self,
        *,
        headlines: Sequence[Headline],
        topics: Sequence[TopicText],
        taken: Sequence[str],
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> SuggestionPrompt:
        """The first `SUGGESTION_HEADLINES` headlines, or as many as fit the
        limit, numbered. `taken` are the names of the pending and dismissed
        suggestions. Raises `LimitTooSmall` when not even one headline
        fits."""
        variables = {
            "language": language.described(),
            "extra_instructions": extra_instructions,
            "topics": _topics_block(topics, taken),
        }
        offered = list(headlines[:SUGGESTION_HEADLINES])
        room = max_input_tokens - self.max_output_tokens

        def render(kept: Sequence[Headline]) -> str:
            return prompts.render(
                self.template,
                headlines=_headlines_block(kept),
                **variables,
            )

        # Counted in bytes, which the estimate rounds only once: each line and
        # its line break bound what it adds, and a new source's name what it
        # adds to the sources line; the last lines are still taken back until
        # the whole fits.
        def size_of(text: str) -> int:
            return len(text.encode())

        left = room * BYTES_PER_TOKEN - size_of(render([]))
        kept: list[Headline] = []
        named: set[str] = set()
        for headline in offered:
            size = size_of(_headline_line(len(kept) + 1, headline)) + 1
            source = _source(headline)
            if source is not None and source not in named:
                size += size_of(f", {source}" if named else source)
            if size > left:
                # A shorter one may still fit.
                continue
            kept.append(headline)
            if source is not None:
                named.add(source)
            left -= size
        text = render(kept)
        while kept and estimate_tokens(text) > room:
            kept.pop()
            text = render(kept)
        if not kept:
            raise LimitTooSmall("headlines")
        return SuggestionPrompt(
            text,
            estimate_tokens(text),
            shortened=len(kept) < len(headlines),
            headlines=tuple(kept),
        )

    def parse(self, output: str) -> list[SuggestedTopic | None]:
        """The answer's entries, None for one of another shape. Raises
        `Unusable` when the answer isn't `{"topics": [...]}` JSON, after its
        reasoning block and a code fence are dropped."""
        text = _json_text(output)
        found = _answer_object(text, "topics")
        if found is None:
            raise Unusable
        return [_suggested(entry) for entry in found["topics"]]


def _json_text(output: str) -> str:
    """The answer where its JSON is: after its reasoning block, which a
    server that opens the reasoning in its chat template sends only the end
    of, and out of its code fence."""
    text = answer_text(output).rpartition("</think>")[2].strip()
    fenced = _FENCE.match(text)
    return fenced[1].strip() if fenced else text


_OBJECT_TRIES = 20


def _answer_object(text: str, key: str) -> dict | None:
    """The first JSON object in the text with a list under `key`: the whole
    text, or one with sentences around it."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    # Each try may read to the end of the text: an answer of nothing but
    # opening braces is not read once from each.
    for _ in range(_OBJECT_TRIES):
        if start < 0:
            break
        try:
            found, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            found = None
        if isinstance(found, dict) and isinstance(found.get(key), list):
            return found
        start = text.find("{", start + 1)
    return None


def _name(text: str) -> str:
    return _data(_one_line(text))


def _topics_block(topics: Sequence[TopicText], taken: Sequence[str]) -> str:
    lines = [prompts.part("topic_suggestions", "topics")]
    for topic in topics:
        # "…society; keywords: …", not "…society.; keywords: …".
        about = [_name(topic.description).rstrip(".")]
        if topic.keywords.strip():
            about.append(f"keywords: {_name(topic.keywords)}")
        line = "; ".join(part for part in about if part)
        lines.append(f"- {_name(topic.name)}" + (f": {line}" if line else ""))
    if not topics:
        lines.append(prompts.part("topic_suggestions", "no_topics"))
    names = "; ".join(_name(name) for name in taken) or prompts.part(
        "topic_suggestions", "no_names"
    )
    lines.append(prompts.part("topic_suggestions", "suggested", names=names))
    return "\n".join(lines)


_SOURCE_TAIL = re.compile(r"\s+[-|\u2013\u2014]\s.*")
SOURCE_LENGTH = 40
"""The longest source name in the prompt: a feed title often goes on with a
slogan ("Les Numériques - Toute l'actualité, les tests…"), on every line."""


def _source(headline: Headline) -> str | None:
    """The headline's source name as the prompt shows it: up to its first
    hyphen, bar, en or em dash between spaces, and at most `SOURCE_LENGTH`
    characters."""
    if headline.source is None:
        return None
    name = _one_line(headline.source)
    name = _SOURCE_TAIL.sub("", name) or name
    return _data(name[:SOURCE_LENGTH].rstrip())


def _headline_line(n: int, headline: Headline) -> str:
    source = _source(headline)
    prefix = f"[{source}] " if source is not None else ""
    return f"{n}. {prefix}{_name(headline.title)}"


def _headlines_block(headlines: Sequence[Headline]) -> str:
    sources = dict.fromkeys(_source(h) for h in headlines if h.source is not None)
    listed = ", ".join(str(source) for source in sources)
    lines = [prompts.part("topic_suggestions", "sources", sources=listed), ""]
    lines += [_headline_line(n, h) for n, h in enumerate(headlines, 1)]
    return "\n".join(lines)


def _suggested(entry: object) -> SuggestedTopic | None:
    if not isinstance(entry, dict):
        return None
    name, description, keywords = (
        entry.get("name"),
        entry.get("description") or "",
        entry.get("keywords") or "",
    )
    if isinstance(keywords, list) and all(isinstance(k, str) for k in keywords):
        keywords = ", ".join(k.strip() for k in keywords if k.strip())
    if not isinstance(name, str) or not isinstance(description, str):
        return None
    if not isinstance(keywords, str):
        return None
    return SuggestedTopic(
        name=name,
        description=description,
        keywords=keywords,
        belongs=_numbers(entry.get("belongs")),
        excluded=_numbers(entry.get("not")),
    )


def _numbers(found: object) -> tuple[int, ...]:
    """The whole numbers of a list, as written; anything else is left out."""
    if not isinstance(found, list):
        return ()
    numbers = []
    for n in found:
        if isinstance(n, str) and n.strip().isdecimal() and len(n.strip()) < 10:
            n = int(n)
        if isinstance(n, int) and not isinstance(n, bool):
            numbers.append(n)
    return tuple(numbers)


DISCOVERED_FEEDS = 5
"""The most lists of articles one analysis keeps of a page."""

OTHER_LISTINGS = 10
"""The most other pages an answer may point to."""

FEED_NAME_LENGTH = 100
FEED_PATTERN_LENGTH = 200
ANSWER_LENGTH = 8_000
"""The most of its first answer the repair call sends back, in characters:
five lists take about 2,500."""

REPAIR_TOKENS = 500
"""Room kept for what the repair call adds, beside the first answer."""

MIN_OUTLINE_TOKENS = 500
"""The least room worth giving a page's outline."""


@dataclass(frozen=True)
class DiscoveredFeed:
    """One list of the answer, as the model wrote it: its rules are still
    unchecked."""

    name: str
    pattern: str
    rules: Mapping[str, object]
    """Each rule's expression by its name, when the answer gave one."""


@dataclass(frozen=True)
class Discovery:
    feeds: tuple[DiscoveredFeed | None, ...]
    """None for an entry of another shape."""
    other: tuple[int, ...]
    """The numbers of the links to other pages that may list articles."""


class DiscoveryUnusable(Problem):
    """The model's answer about a page couldn't be read."""

    def __init__(self) -> None:
        super().__init__(
            502,
            "feed_discovery_unusable",
            "The model's answer couldn't be read.",
        )


class _FeedDiscovery:
    name: str = "feed_discovery"
    template: str = "feed_discovery"
    model: ModelKind = "discovery"
    # Five lists take about 1,000 tokens; the rest is room for a reasoning
    # model's thinking.
    max_output_tokens: int = 4_000

    def room(
        self, *, address: str, extra_instructions: str, max_input_tokens: int
    ) -> int:
        """The bytes the page's outline may take, which leave room for the
        answer and for a repair call: it sends the prompt again with the
        first answer. Raises `LimitTooSmall`."""
        empty = self._render(address, "", extra_instructions)
        room = _room(self, max_input_tokens, empty, 2 * self.max_output_tokens)
        room -= REPAIR_TOKENS
        if room < MIN_OUTLINE_TOKENS:
            raise LimitTooSmall("page")
        return math.floor(room * OUTLINE_BYTES_PER_TOKEN)

    def prompt(self, *, address: str, outline: str, extra_instructions: str) -> Prompt:
        """The prompt for the page at `address` and its outline, which was
        built to fit `room`: the outline counted at `OUTLINE_BYTES_PER_TOKEN`,
        the rest as any text."""
        text = self._render(address, outline, extra_instructions)
        rest = estimate_tokens(self._render(address, "", extra_instructions))
        tokens = rest + math.ceil(len(outline.encode()) / OUTLINE_BYTES_PER_TOKEN)
        return Prompt(text, tokens, shortened=False)

    def _render(self, address: str, outline: str, extra_instructions: str) -> str:
        return prompts.render(
            self.template,
            address=_data(_one_line(address)),
            outline=_data(outline),
            extra_instructions=extra_instructions,
        )

    def repair(
        self, prompt: Prompt, answer: str, problems: Sequence[str]
    ) -> list[dict[str, str]]:
        """The messages of the one repair call: the first prompt, its answer
        and what failed for each list, numbered as answered: sent only when
        no list was kept, so `problems` has one line for each."""
        failures = " ".join(
            prompts.part(
                self.template, "failure", number=str(n), problem=_data(problem)
            )
            for n, problem in enumerate(problems, 1)
        )
        return [
            {"role": "user", "content": prompt.text},
            {
                "role": "assistant",
                "content": _data(_json_text(answer)[:ANSWER_LENGTH]),
            },
            {
                "role": "user",
                "content": prompts.part(self.template, "repair", failures=failures),
            },
        ]

    def parse(self, output: str) -> Discovery:
        """The answer's lists, at most `DISCOVERED_FEEDS`, and the numbers of
        its other listings. Raises `DiscoveryUnusable` when the answer isn't
        `{"feeds": [...]}` JSON, after its reasoning block and a code fence
        are dropped."""
        found = _answer_object(_json_text(output), "feeds")
        if found is None:
            raise DiscoveryUnusable
        feeds = [_discovered(entry) for entry in found["feeds"][:DISCOVERED_FEEDS]]
        other = _numbers(found.get("other_listings"))[:OTHER_LISTINGS]
        return Discovery(tuple(feeds), other)


def _discovered(entry: object) -> DiscoveredFeed | None:
    if not isinstance(entry, dict):
        return None
    name, pattern = entry.get("name") or "", entry.get("pattern") or ""
    if not isinstance(name, str) or not isinstance(pattern, str):
        return None
    return DiscoveredFeed(
        name=_shown(name, FEED_NAME_LENGTH),
        pattern=_shown(pattern, FEED_PATTERN_LENGTH),
        rules={key: value for key, value in entry.items() if isinstance(key, str)},
    )


_INVISIBLE = regex.compile(r"[\p{Cc}\p{Cf}\p{Cs}]")


def _shown(text: str, length: int) -> str:
    """A model's line as the app shows it: one line of plain text, without
    control and invisible characters, cut at a word with "…" when longer
    than `length`."""
    shown = _INVISIBLE.sub("", _one_line(text)).strip()
    if len(shown) <= length:
        return shown
    cut = shown.rfind(" ", 0, length)
    return shown[: cut if cut > 0 else length - 1].rstrip(" ,;:") + "…"


SUMMARY = _Summary()
DISCUSSION_SUMMARY = _DiscussionSummary()
CHAT = _Chat()
DIGEST_OPENING = _DigestOpening()
DIGEST_SECTIONS = _DigestSections()
DIGEST_BRIEFS = _DigestBriefs()
AUDIO_SCRIPT = _AudioScript()
SCRIPT_SECTIONS = _ScriptSections()
SCRIPT_BRIEFS = _ScriptBriefs()
SCRIPT_THEMES = _ScriptThemes()
TOPIC_SUGGESTIONS = _TopicSuggestions()
FEED_DISCOVERY = _FeedDiscovery()
TASKS: tuple[LlmTask, ...] = (
    SUMMARY,
    DISCUSSION_SUMMARY,
    CHAT,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    DIGEST_BRIEFS,
    AUDIO_SCRIPT,
    SCRIPT_SECTIONS,
    SCRIPT_BRIEFS,
    SCRIPT_THEMES,
    TOPIC_SUGGESTIONS,
    FEED_DISCOVERY,
)


def _data(text: str) -> str:
    """Untrusted text, unable to open or close a block of the prompt."""
    return _DELIMITER.sub("\u2039", text)  # a single angle quotation mark


# For a caller that measures untrusted text as the prompt will hold it; a
# second pass changes nothing.
neutralized = _data


def _fitted(
    task: LlmTask,
    max_input_tokens: int,
    article: str,
    output: int | None = None,
    **variables: str,
) -> Prompt:
    """The prompt with as much of the article as fits the limit, which also
    leaves room for the task's output (`output` tokens, else the task's):
    models prefill it with their context length, which holds both. Over it,
    the beginning and end are kept."""
    empty = prompts.render(task.template, article="", **variables)
    room = _room(task, max_input_tokens, empty, output)
    article, shortened = _fit(_data(article), room)
    text = prompts.render(task.template, article=article, **variables)
    return Prompt(text, estimate_tokens(text), shortened)


def _room(
    task: LlmTask, max_input_tokens: int, empty: str, output: int | None = None
) -> int:
    """The tokens the limit leaves for the data after the prompt `empty`
    (rendered without it) and the task's output (`output`, else the task's)."""
    if output is None:
        output = task.max_output_tokens
    return max_input_tokens - output - estimate_tokens(empty)


def _fit(text: str, room: int) -> tuple[str, bool]:
    """The text, shortened at its middle when over `room` tokens, and whether
    it was."""
    if estimate_tokens(text) <= room:
        return text, False
    return _shortened(text, room * BYTES_PER_TOKEN), True


def _story_block(other: StoryArticle, text: str) -> str:
    """The article in its block, its title and sources on a line each: a line
    break in them can't fake another heading."""
    title = _data(_one_line(other.title))
    sources = ", ".join(_data(_one_line(source)) for source in other.sources)
    source_line = (
        f"{prompts.part('chat', 'from', sources=sources)}\n" if sources else ""
    )
    return f"\n<story>\n# {title}\n{source_line}\n{text}\n</story>\n"


def _story_line(story: DigestStory) -> str:
    """The story's title, its sources and date on one line, as data."""
    about = [unlinked(_data(_one_line(source))) for source in story.sources]
    about.append(story.date)
    return " · ".join([unlinked(_data(_one_line(story.title))), *about])


def _numbered_block(entry: Numbered, text: str) -> str:
    """The story in its block: its number, its title, its sources and date,
    each on a line, then its text, if any."""
    number = prompts.part("digest", "number", number=str(entry.number))
    title = _one_line(entry.story.title)
    about = " · ".join([*map(_one_line, entry.story.sources), entry.story.date])
    # As one piece of data: a tag can't start on one line and end on the next.
    head = unlinked(_data(f"# {title}\n{about}"))
    body = f"\n{text}\n" if text else ""
    return f"\n<story>\n{number}\n{head}\n{body}</story>\n"


def _opening(text: str, room: int) -> str:
    """The text's beginning, in at most `room` tokens, cut between words when a
    space is near."""
    if estimate_tokens(text) <= room:
        return text
    head = text.encode()[: room * BYTES_PER_TOKEN - 4].decode(errors="ignore")
    head = re.sub(rf"(?<=\s)\S{{1,{_WORD}}}$", "", head)
    return head.rstrip() + " …"


_APP_LINK = re.compile(r"feedora:", re.IGNORECASE)


def unlinked(text: str) -> str:
    """Untrusted text, unable to give a digest's in-app link: only its story's
    own line names one."""
    return _APP_LINK.sub("feedora\u200b:", text)


def _one_line(text: str) -> str:
    return " ".join(text.split())


_WORD = 40
"""The longest word cut back to a space; a longer run of letters is cut where
it is."""


def _shortened(article: str, size: int) -> str:
    """The article's beginning and end, cut between words when a space is
    near (Chinese and Japanese have none), with `OMITTED` between them, in at
    most `size` UTF-8 bytes."""
    gap = f"\n\n{OMITTED}\n\n"
    size -= len(gap.encode())
    if size <= 0:
        raise LimitTooSmall
    data = article.encode()
    head = data[: size // 2].decode(errors="ignore")
    tail = data[len(data) - (size - size // 2) :].decode(errors="ignore")
    head = re.sub(rf"(?<=\s)\S{{1,{_WORD}}}$", "", head)
    tail = re.sub(rf"^\S{{1,{_WORD}}}(?=\s)", "", tail)
    return head.rstrip() + gap + tail.lstrip()
