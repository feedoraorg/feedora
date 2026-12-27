# SPDX-License-Identifier: AGPL-3.0-only

"""The task that writes the rules of a site without a feed."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import regex

from feedora import prompts
from feedora.ai.tasks.answers import answer_object, json_text, listed_numbers
from feedora.ai.tasks.base import (
    LimitTooSmall,
    LlmTask,
    Prompt,
    estimate_tokens,
    neutralized,
    one_line,
    room_left,
)
from feedora.core.problems import Problem

OUTLINE_BYTES_PER_TOKEN = 1.5
"""The ratio for a page's outline in feed discovery: tags and generated class
names take far more tokens than prose, 1.7 to 2.1 bytes a token on real pages
(a 66 kB outline was 37.5k tokens), so 1.5 stays on the safe side as 3 does
for text."""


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


class _FeedDiscovery(LlmTask):
    name = "feed_discovery"
    model = "discovery"
    # Five lists take about 1,000 tokens; the rest is room for a reasoning
    # model's thinking.
    max_output_tokens = 4_000

    def room(
        self, *, address: str, extra_instructions: str, max_input_tokens: int
    ) -> int:
        """The bytes the page's outline may take, which leave room for the
        answer and for a repair call: it sends the prompt again with the
        first answer. Raises `LimitTooSmall`."""
        empty = self._render(address, "", extra_instructions)
        room = room_left(self, max_input_tokens, empty, 2 * self.max_output_tokens)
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
            self.name,
            address=neutralized(one_line(address)),
            outline=neutralized(outline),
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
                self.name, "failure", number=str(n), problem=neutralized(problem)
            )
            for n, problem in enumerate(problems, 1)
        )
        return [
            {"role": "user", "content": prompt.text},
            {
                "role": "assistant",
                "content": neutralized(json_text(answer)[:ANSWER_LENGTH]),
            },
            {
                "role": "user",
                "content": prompts.part(self.name, "repair", failures=failures),
            },
        ]

    def parse(self, output: str) -> Discovery:
        """The answer's lists, at most `DISCOVERED_FEEDS`, and the numbers of
        its other listings. Raises `DiscoveryUnusable` when the answer isn't
        `{"feeds": [...]}` JSON, after its reasoning block and a code fence
        are dropped."""
        found = answer_object(json_text(output), "feeds")
        if found is None:
            raise DiscoveryUnusable
        feeds = [_discovered(entry) for entry in found["feeds"][:DISCOVERED_FEEDS]]
        other = listed_numbers(found.get("other_listings"))[:OTHER_LISTINGS]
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
    shown = _INVISIBLE.sub("", one_line(text)).strip()
    if len(shown) <= length:
        return shown
    cut = shown.rfind(" ", 0, length)
    return shown[: cut if cut > 0 else length - 1].rstrip(" ,;:") + "…"


FEED_DISCOVERY = _FeedDiscovery()
