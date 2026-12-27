# SPDX-License-Identifier: AGPL-3.0-only

"""The task that suggests topics."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from feedora import prompts
from feedora.ai.tasks.answers import answer_object, json_text, listed_numbers
from feedora.ai.tasks.base import (
    BYTES_PER_TOKEN,
    Language,
    LimitTooSmall,
    LlmTask,
    Prompt,
    estimate_tokens,
    neutralized,
    one_line,
    source_name,
)
from feedora.core.problems import Problem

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


class _TopicSuggestions(LlmTask):
    name = "topic_suggestions"
    # Eight entries take about 1,500 tokens; the rest is room for a reasoning
    # model's thinking.
    max_output_tokens = 3_000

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
                self.name,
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
        text = json_text(output)
        found = answer_object(text, "topics")
        if found is None:
            raise Unusable
        return [_suggested(entry) for entry in found["topics"]]


def _name(text: str) -> str:
    return neutralized(one_line(text))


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
    name = source_name(headline.source)
    name = _SOURCE_TAIL.sub("", name) or name
    return neutralized(name[:SOURCE_LENGTH].rstrip())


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
        belongs=listed_numbers(entry.get("belongs")),
        excluded=listed_numbers(entry.get("not")),
    )


TOPIC_SUGGESTIONS = _TopicSuggestions()
