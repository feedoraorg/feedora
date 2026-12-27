# SPDX-License-Identifier: AGPL-3.0-only

"""What every AI task is made of: `LlmTask`, its prompt and the data put in it.
Long articles are shortened here to fit the model's limit."""

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, TypedDict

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

OMITTED = prompts.part("shared", "omitted")
"""Put where a long article's middle is cut. The prompts mention it."""

Detail = Literal["short", "medium", "long"]
"""How much a summary keeps: the `summary_detail` setting. The summary,
discussion summary and digest prompts each have a part per level for it, in
their parts file, asking for the same shape at every level."""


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


class LimitTooSmall(Problem):
    """The model's max input tokens leave no room for the article, or what
    else the task reads."""

    def __init__(self, what: str = "article") -> None:
        super().__init__(
            409,
            "ai_limit_too_small",
            f"The model's max input tokens leave no room for the {what}.",
        )


def in_batches[T](
    entries: Sequence[T], size: int, prompt: Callable[[Sequence[T]], "Prompt"]
) -> list[tuple[tuple[T, ...], "Prompt"]]:
    """The entries in batches of `size`, each with its prompt; a batch too big
    for the model's room (its extra instructions, long titles) is halved until
    it fits, down to one entry, then `LimitTooSmall`."""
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


@dataclass(frozen=True)
class Language:
    """The AI output language: a BCP 47 tag and its English name."""

    tag: str
    name: str

    def described(self) -> str:
        """As the prompts name it, "French (fr)"."""
        return f"{self.name} ({self.tag})"


class PromptOptions(TypedDict):
    """What the prompts of one run share, whatever the task."""

    language: Language
    extra_instructions: str
    max_input_tokens: int


@dataclass(frozen=True)
class Prompt:
    text: str
    tokens: int
    """Its estimated size (`estimate_tokens`)."""
    shortened: bool
    """The article's middle was left out to fit the limit."""


def whole_prompt(text: str) -> Prompt:
    return Prompt(text, estimate_tokens(text), shortened=False)


class LlmTask:
    name: str
    """The usage rows' task, and its prompt template in `feedora/prompts/`."""
    model: ModelKind = "text"
    """The model setting it runs on (chat with no provider runs on text)."""
    max_output_tokens: int
    """Room left for the answer within the model's limit; never sent."""

    def parse(self, output: str) -> object:
        """What the task keeps of the model's output."""
        return output.strip()


class DetailedTask(LlmTask):
    """A task written at a detail level."""

    def output_room(self, detail: Detail) -> int:
        """The answer's room: twice as much at the long level."""
        return self.max_output_tokens * (2 if detail == "long" else 1)


def estimate_tokens(text: str) -> int:
    """A conservative token count, from the text's UTF-8 size."""
    return math.ceil(len(text.encode()) / BYTES_PER_TOKEN)


def neutralized(text: str) -> str:
    """Untrusted text, unable to open or close a block of the prompt."""
    return _DELIMITER.sub("\u2039", text)  # a single angle quotation mark


def fitted(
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
    empty = prompts.render(task.name, article="", **variables)
    room = room_left(task, max_input_tokens, empty, output)
    article, shortened = fit(neutralized(article), room)
    text = prompts.render(task.name, article=article, **variables)
    return Prompt(text, estimate_tokens(text), shortened)


def room_left(
    task: LlmTask, max_input_tokens: int, empty: str, output: int | None = None
) -> int:
    """The tokens the limit leaves for the data after the prompt `empty`
    (rendered without it) and the task's output (`output`, else the task's)."""
    if output is None:
        output = task.max_output_tokens
    return max_input_tokens - output - estimate_tokens(empty)


def fit(text: str, room: int) -> tuple[str, bool]:
    """The text, shortened at its middle when over `room` tokens, and whether
    it was."""
    if estimate_tokens(text) <= room:
        return text, False
    return _shortened(text, room * BYTES_PER_TOKEN), True


def beginning(text: str, room: int) -> str:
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


def one_line(text: str) -> str:
    return " ".join(text.split())


_INBOX = re.compile(r"\S+@\S+ inbox")


def source_name(title: str) -> str:
    """A source's name, one line, as a prompt shows it. An inbox is named after
    its mailbox's address until the reader renames it (sources/mail.py): the
    provider has no use for the address."""
    name = one_line(title)
    return "Inbox" if _INBOX.fullmatch(name) else name


def data_line(text: str) -> str:
    """Untrusted text as one line of a prompt's data."""
    return unlinked(neutralized(one_line(text)))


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
