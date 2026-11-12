"""The `LlmTask` protocol and the built-in tasks: each one's template, the
variables it fills, the room it leaves for its answer, and how its
output is read. Long articles are shortened here to fit the model's limit."""

import math
import re
from dataclasses import dataclass
from typing import Literal, Protocol

import regex

from feedora import prompts
from feedora.core.problems import Problem

ModelKind = Literal["text", "chat"]

BYTES_PER_TOKEN = 3
"""The conservative ratio behind every token estimate. Current tokenizers give
about 4 UTF-8 bytes of English or French a token, and a Chinese or Japanese
character (3 bytes) or less, so bytes over 3 stays on the safe side in every
script, with no tokenizer to ship; characters over any one ratio would either
overflow on Chinese or cut French far too early."""

OMITTED = "[… the middle of the article is left out …]"
"""Put where a long article's middle is cut. The prompts mention it."""

NO_SUMMARY = "No summary has been written yet."

CHAT_ARTICLE_SHARE = 0.75
"""The share of the chat model's room the article may take; the rest is left
to the conversation, so a long article doesn't crowd out every question."""

_HIDDEN = r"[\s\p{Cf}]*"
"""Spaces and invisible characters (zero-width, soft hyphen, bidi controls)."""

_DELIMITER = regex.compile(
    rf"(?:[<\uff1c]|&lt;)(?={_HIDDEN}[/\uff0f]?{_HIDDEN}(?:"
    + "|".join(r"\p{Cf}*".join(name) for name in ("article", "summary", "discussion"))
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
    """The model's max input tokens leave no room for the article."""

    def __init__(self) -> None:
        super().__init__(
            409,
            "ai_limit_too_small",
            "The model's max input tokens leave no room for the article.",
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

    def prompt(
        self,
        *,
        title: str,
        article: str,
        language: Language,
        extra_instructions: str,
        max_input_tokens: int,
    ) -> Prompt:
        return _fitted(
            self,
            max_input_tokens,
            article,
            language=language.described(),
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

    def prompt(
        self,
        *,
        title: str,
        discussion: str,
        language: Language,
        extra_instructions: str,
    ) -> Prompt:
        """The comments are trimmed by their caller, which keeps the earliest."""
        text = prompts.render(
            self.template,
            language=language.described(),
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
    ) -> Prompt:
        """The instructions, the article and its summary, sent first so
        provider prompt caching applies; the conversation follows them."""
        return _fitted(
            self,
            max_input_tokens,
            article,
            article_share=CHAT_ARTICLE_SHARE,
            language=language.described(),
            extra_instructions=extra_instructions,
            title=_data(title),
            summary=_data(summary) if summary else NO_SUMMARY,
        )

    def parse(self, output: str) -> str:
        return output.strip()


SUMMARY = _Summary()
DISCUSSION_SUMMARY = _DiscussionSummary()
CHAT = _Chat()
TASKS: tuple[LlmTask, ...] = (SUMMARY, DISCUSSION_SUMMARY, CHAT)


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
    article_share: float = 1.0,
    **variables: str,
) -> Prompt:
    """The prompt with as much of the article as fits the limit, which also
    leaves room for the task's output: models prefill it with their context
    length, which holds both. Over it, the beginning and end are kept."""
    article = _data(article)
    empty = prompts.render(task.template, article="", **variables)
    room = max_input_tokens - task.max_output_tokens - estimate_tokens(empty)
    room = math.floor(room * article_share)
    shortened = estimate_tokens(article) > room
    if shortened:
        article = _shortened(article, room * BYTES_PER_TOKEN)
    text = prompts.render(task.template, article=article, **variables)
    return Prompt(text, estimate_tokens(text), shortened)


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
