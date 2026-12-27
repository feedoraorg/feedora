# SPDX-License-Identifier: AGPL-3.0-only

"""Generated text as a voice reads it: without marks, links and the tags that
end an audio script's pieces."""

import re

import regex

from feedora.ai.tasks.answers import answer_text
from feedora.ai.tasks.text import LINK, LINK_TEXT, SPACE, SPOKEN_TEXT, plain

CLOSINGS = ("more", "takeaway", "watch", "next", "end")
"""The closing lines a script call may answer after its parts, each tagged
with its name: the round-up's lead-in, a theme's takeaway, a deep dive's
line on what to watch, the handoff to the next episode, then the sign-off."""

_TAG_BODY = rf"\[\s*({'|'.join(CLOSINGS)}|\d{{1,4}}(?:\s*,\s*\d{{1,4}})*)\s*\]"
_STOPS = r"[.!?\u2026\u3002\uff01\uff1f]"
_TAG = regex.compile(rf"{_TAG_BODY}\s*{_STOPS}*\s*$", regex.IGNORECASE)
# A tag after a stop takes the stops after it; else they end the sentence.
_ANY_TAG = regex.compile(
    rf"(?<={_STOPS}){SPACE}*{_TAG_BODY}{_STOPS}*|{SPACE}*{_TAG_BODY}",
    regex.IGNORECASE,
)
# A comma, semicolon or colon a removed tag left before a stop: "football,."
_MARK = r"[,;:\u3001\uff0c\uff1b\uff1a]"
_STRAY_MARK = regex.compile(rf"(?<!{_MARK}){_MARK}+(?={_STOPS})")
_RUN_ON = regex.compile(rf"({_TAG_BODY}{_STOPS}*){SPACE}+(?=\S)", regex.IGNORECASE)


def untagged(output: str) -> str:
    """The answer without its closing lines."""
    return "\n".join(
        line
        for line in _tag_lines(output)
        if not ((tag := _TAG.search(line)) and tag[1].lower() in CLOSINGS)
    )


def closings(output: str) -> dict[str, str]:
    """The answer's closing lines by tag, the last of each kept; a tag alone
    on its line closes the line before it."""
    found: dict[str, str] = {}
    before: str | None = None
    for line in _tag_lines(output):
        tag = _TAG.search(line)
        text = spoken(line)
        if tag is not None and tag[1].lower() in CLOSINGS:
            text = text or before or ""
            if text:
                found[tag[1].lower()] = text
            before = None
        else:
            before = text or None
    return found


def _tag_lines(output: str) -> list[str]:
    """The answer's lines, a line split after each tag that text follows."""
    return _RUN_ON.sub(r"\1\n", answer_text(output)).split("\n")


def spoken(text: str) -> str:
    """Text as the narrator reads it: no Markdown, links, code fences, lines
    in square brackets (the shortened-article line) or number tags; one line a
    paragraph."""
    lines = []
    for line in plain(text).split("\n"):
        line = _GAP.sub(" ", _STRAY_MARK.sub("", _ANY_TAG.sub("", line))).strip()
        if line.startswith("```") or (line.startswith("[") and line.endswith("]")):
            continue
        if SPOKEN_TEXT.search(line):
            lines.append(line)
    return "\n\n".join(lines)


_ITEM_LINK = regex.compile(
    rf"\[{LINK_TEXT}\]\(\s*<?feedora\p{{Cf}}*:item/\d+>?[^)\n]*\)", regex.IGNORECASE
)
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
        spoken = LINK.sub(r"\1", spoken)
        spoken = _ADDRESS.sub(_address_end, spoken)
        if spoken != line:
            spoken = _GAP.sub(" ", _EMPTY_MARKS.sub("", spoken))
            spoken = _LEFT_OVER.sub("", spoken).rstrip()
            if not SPOKEN_TEXT.search(spoken):
                continue
        lines.append(spoken)
    return _BLANK_LINES.sub("\n\n", "\n".join(lines))
