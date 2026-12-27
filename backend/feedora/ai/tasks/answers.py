# SPDX-License-Identifier: AGPL-3.0-only

"""Reading a model's answer: its text, its numbered pieces, its JSON."""

import json
import re
from collections.abc import Sequence

import regex

from feedora.ai.tasks.text import SPACE, SPOKEN_TEXT

_REASONING = re.compile(r"\A\s*<think>.*?(?:</think>|\Z)", re.DOTALL)
"""A reasoning block at the start of an answer, which some local reasoning
models write into it; unclosed when the answer stopped inside it."""


def answer_text(output: str) -> str:
    """What is kept of a model's answer: without its leading reasoning block,
    trimmed."""
    return _REASONING.sub("", output).strip()


_NUMBER = regex.compile(
    rf"^[\s>*_#\-\u2022]*(?:\*\*|__)?(?:Number:{SPACE}*)?(\d{{1,4}})(?:\*\*|__)?"
    rf"{SPACE}*(:|[.)](?={SPACE})){SPACE}*(?:\*\*|__)?"
)
"""A part's start: its number and a colon, after any list mark, bold or
heading marks and the data's own `Number:` label, or a dot or a bracket and a
space in an answer that uses no colon (`2.5 million` is no start)."""


def _counts_on(number: int, after: str, asked: Sequence[int]) -> bool:
    """Whether a numbered line not asked carries the answer's list on past its
    last asked number, by no more than as many again, with a space or the
    line's end after its mark: "6: …" after 1 to 5 does, and a year
    ("2024: a record"), a time ("10:30") or a list in the text doesn't."""
    last = max(asked)
    spaced = not after or after[0].isspace()
    return spaced and last < number <= last + len(asked)


_STOP = rf"(?<=[.!?\u2026)\]\"\u201d\u00bb\u3002]{SPACE}*)"
"""Right after a sentence's end, where a run-together answer's next part may
start: "Part 2: Secret Wars" is no new part."""


def numbered(output: str, asked: Sequence[int]) -> dict[int, str]:
    """An answer read by its numbers (architecture §12, Checks): a line that
    starts with an asked number not answered yet starts that number's part,
    and a run-together line is split where the next asked number follows a
    sentence's end. A number answered twice keeps its first part; a line
    that counts on past the asked numbers (`_counts_on`) ends the part
    before it, and its own goes, as does text before the first part."""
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
            elif match and (
                number in parts
                or _counts_on(int(match[1]), line[match.end(2) :], order)
            ):
                # Answered twice, or the list counted on past what was asked
                # (a model asked for 1 to 5 went on with 6 to 9): that part
                # is dropped.
                current = None
                break
            nxt = following()
            cut = None
            if current is not None and nxt is not None:
                cut = regex.search(rf"{_STOP}\b{nxt}{SPACE}*:{SPACE}", line)
            if cut is None or cut.start() == 0:
                if current is not None:
                    parts[current].append(line)
                break
            assert current is not None
            parts[current].append(line[: cut.start()])
            line = line[cut.start() :]
    return {n: "\n".join(lines).strip() for n, lines in parts.items()}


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
        if len(line) >= LOOP_LINE and SPOKEN_TEXT.search(line)
    ]
    counts: dict[str, int] = {}
    for line in lines:
        counts[line] = counts.get(line, 0) + 1
        if counts[line] >= REPEATED_LINES:
            return True
    return False


_FENCE = re.compile(r"\A```[\w-]*[ \t]*\n?(.*?)\n?```\Z", re.DOTALL)


def json_text(output: str) -> str:
    """The answer where its JSON is: after its reasoning block, which a
    server that opens the reasoning in its chat template sends only the end
    of, and out of its code fence."""
    text = answer_text(output).rpartition("</think>")[2].strip()
    fenced = _FENCE.match(text)
    return fenced[1].strip() if fenced else text


_OBJECT_TRIES = 20


def answer_object(text: str, key: str) -> dict | None:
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


def listed_numbers(found: object) -> tuple[int, ...]:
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
