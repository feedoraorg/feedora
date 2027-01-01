# SPDX-License-Identifier: AGPL-3.0-only

"""The search box's query language, shared by search and saved searches.

`parse` turns what the user types into an FTS5 expression. It quotes every word,
so no input can be an FTS syntax error.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import cache

from feedora.items.search_index import (
    LEFT_OUT,
    SIGNS,
    UNSPACED,
    UNSPACED_TEXT,
    index_text,
)


@dataclass(frozen=True)
class Term:
    # The term's words, folded as the index folds them.
    words: tuple[str, ...]
    # The last word matches any word it begins.
    prefix: bool


@dataclass(frozen=True)
class Parsed:
    # The FTS5 expression.
    match: str
    # What must match, which the snippets highlight.
    terms: tuple[Term, ...]
    # The FTS5 expression of what is excluded, if anything is.
    excluded: str | None = None
    # What must match as typed, one space apart: what semantic search embeds.
    wanted: str = ""


# A plain word, "a phrase" (to the end when its quote isn't closed), either one
# excluded with a leading -.
_PART = re.compile(r'(-?)(?:"([^"]*)"?|(\S+))')
# A word: a character of a script without spaces, as in the index, else letters
# and digits, and the signs that go with them.
_WORD = re.compile(rf"[{UNSPACED}]|(?:[^\W_{UNSPACED}]|[{SIGNS}])+")
_LEFT_OUT = re.compile(LEFT_OUT)


def parse(text: str) -> Parsed | None:
    """The FTS5 expression for a typed query: words and phrases all must match,
    `-` excludes one, and the last plain word is a prefix while it's typed. Every
    term is quoted, so any other character is text. None when nothing must
    match, such as a query of exclusions only."""
    parts = []
    # FTS5 reads a NUL as the end of the expression.
    # Accents as separate marks are joined to their letter, as the index ignores
    # them inside a word.
    text = unicodedata.normalize("NFC", text.replace("\0", " "))
    for minus, phrase, word in _PART.findall(text):
        part = word or phrase
        words = tuple(_WORD.findall(fold(_LEFT_OUT.sub("", part))))
        # A term without words would be an empty phrase, which matches nothing.
        if words:
            parts.append((minus == "-", not phrase, part, words))
    included: list[str] = []
    excluded: list[str] = []
    terms: list[Term] = []
    wanted: list[str] = []
    for n, (minus, plain, part, words) in enumerate(parts):
        # A space after the last word ends it.
        prefix = plain and not minus and n == len(parts) - 1 and not text[-1:].isspace()
        written = index_text(part).replace('"', '""')
        quoted = f'"{written}"' + ("*" if prefix else "")
        if minus:
            excluded.append(quoted)
        else:
            included.append(quoted)
            terms.append(Term(words, prefix))
            wanted.append(" ".join(part.split()))
    if not included:
        return None
    match = " AND ".join(included)
    if not excluded:
        return Parsed(match, tuple(terms), wanted=" ".join(wanted))
    exclusions = " OR ".join(excluded)
    return Parsed(
        f"({match}) NOT ({exclusions})", tuple(terms), exclusions, " ".join(wanted)
    )


def fold(text: str) -> str:
    """Lower case without accents, character for character, so that positions in
    the folded text are positions in the text."""
    return text.translate({ord(c): _fold_char(c) for c in set(text)})


@cache
def _fold_char(c: str) -> str:
    # が is another letter than か, not one with an accent.
    if UNSPACED_TEXT.match(c):
        return c
    base = "".join(
        d for d in unicodedata.normalize("NFKD", c) if not unicodedata.combining(d)
    ).lower()
    if len(base) == 1:
        return base
    lower = c.lower()
    return lower if len(lower) == 1 else c
