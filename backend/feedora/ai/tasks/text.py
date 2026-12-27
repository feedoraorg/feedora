# SPDX-License-Identifier: AGPL-3.0-only

"""Generated Markdown as plain text, its sentences and its length in words."""

import regex

SPACE = r"[ \t\u00a0\u202f]"
"""A space within a line, no-break ones included: French puts one before a
colon (`31\u202f: text`)."""

LINK_TEXT = r"(?:[^\[\]\n]|\[[^\[\]\n]*\])*"
"""A link's text, which may hold one level of brackets, as `Reuters [EN]`."""
LINK = regex.compile(rf"!?\[({LINK_TEXT})\]\((?:[^()\n]|\([^()\n]*\))*\)")
SPOKEN_TEXT = regex.compile(r"[\p{L}\p{N}]")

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
        line = LINK.sub(r"\1", line)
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

SENTENCE_WORDS = 3
"""The fewest words a sentence ends after with `!` or `?`: one after fewer is
part of a name ("Godspeed You! Black Emperor", "Jeopardy! champion")."""


def first_sentence(text: str) -> str:
    """The text's first sentence: up to where a sentence ends and another
    begins with a capital, a digit or a quote, not after an abbreviation, an
    initial or a dotted acronym ("Dr. Smith", "J. Doe", "the U.S. Senate"),
    nor a `!` or `?` before `SENTENCE_WORDS` words."""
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
        if before.endswith(("!", "?")) and spoken_words(before) < SENTENCE_WORDS:
            continue
        return before.strip()
    return text.strip()


_CJK_LETTERS = r"\p{Han}\p{Hiragana}\p{Katakana}"
CJK = regex.compile(rf"[{_CJK_LETTERS}]")
_SPOKEN_WORD = regex.compile(rf"[{_CJK_LETTERS}]|[^\s{_CJK_LETTERS}]+")
"""A word, or a Chinese or Japanese character, which have no spaces between
words: counted one each, 4,500 of them make about 18 minutes."""


def spoken_words(text: str) -> int:
    """The text's words, a Chinese or Japanese character counting as one."""
    return len(_SPOKEN_WORD.findall(text))
