# SPDX-License-Identifier: AGPL-3.0-only

"""The tasks on one article: its summary, its discussion's summary, chat and
translation."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from feedora import prompts
from feedora.ai.tasks.answers import answer_text
from feedora.ai.tasks.base import (
    Detail,
    DetailedTask,
    Language,
    LlmTask,
    Prompt,
    estimate_tokens,
    fit,
    fitted,
    neutralized,
    one_line,
    room_left,
    source_name,
    whole_prompt,
)
from feedora.items.markdown import without_targets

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


class _Summary(DetailedTask):
    name = "summary"
    max_output_tokens = 1_000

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
        return fitted(
            self,
            max_input_tokens,
            # Told to write no link, it has no use for their addresses, which can
            # be private, such as an unsubscribe link (architecture §11.2).
            without_targets(article),
            output=self.output_room(detail),
            language=language.described(),
            detail=prompts.part(self.name, detail),
            extra_instructions=extra_instructions,
            title=neutralized(title),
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


class _DiscussionSummary(DetailedTask):
    name = "discussion_summary"
    max_output_tokens = 1_500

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
            self.name,
            language=language.described(),
            detail=prompts.part(self.name, detail),
            extra_instructions=extra_instructions,
            title=neutralized(title),
            discussion=neutralized(discussion),
        )
        return whole_prompt(text)


class _Chat(LlmTask):
    name = "chat"
    model = "chat"
    max_output_tokens = 2_000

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
            "title": neutralized(title),
            "summary": neutralized(summary) if summary else NO_SUMMARY,
        }
        empty = prompts.render(self.name, article="", story="", **variables)
        room = math.floor(room_left(self, max_input_tokens, empty) * CHAT_ARTICLE_SHARE)
        article, shortened = fit(neutralized(article), room)
        left = room - estimate_tokens(article)
        blocks = []
        for other in story[:STORY_ARTICLES]:
            heading = _story_block(other, "")
            space = left - estimate_tokens(heading)
            if space < STORY_MIN_TOKENS:
                break
            space = min(space, STORY_ARTICLE_TOKENS)
            block = _story_block(other, fit(neutralized(other.text), space)[0])
            blocks.append(block)
            left -= estimate_tokens(block)
        text = prompts.render(
            self.name, article=article, story="".join(blocks), **variables
        )
        return Prompt(text, estimate_tokens(text), shortened)


class _Translation(LlmTask):
    """One batch of an article's text, translated (ai/translations.py)."""

    name = "translation"
    max_output_tokens = 1_000
    """The least room left for a batch's answer: it is about as long as the
    batch, so each batch leaves twice its own size."""

    def output_room(self, text: str) -> int:
        return max(self.max_output_tokens, 2 * estimate_tokens(text))

    def prompt(
        self, *, text: str, first: bool, language: Language, extra_instructions: str
    ) -> Prompt:
        filled = prompts.render(
            self.name,
            language=language.described(),
            start=prompts.part(self.name, "first" if first else "rest"),
            extra_instructions=extra_instructions,
            text=neutralized(text),
        )
        return whole_prompt(filled)

    def parse(self, output: str) -> str:
        return answer_text(output)


SUMMARY = _Summary()
DISCUSSION_SUMMARY = _DiscussionSummary()
CHAT = _Chat()
TRANSLATION = _Translation()


def _story_block(other: StoryArticle, text: str) -> str:
    """The article in its block, its title and sources on a line each: a line
    break in them can't fake another heading."""
    title = neutralized(one_line(other.title))
    sources = ", ".join(neutralized(source_name(source)) for source in other.sources)
    source_line = (
        f"{prompts.part('chat', 'from', sources=sources)}\n" if sources else ""
    )
    return f"\n<story>\n# {title}\n{source_line}\n{text}\n</story>\n"
