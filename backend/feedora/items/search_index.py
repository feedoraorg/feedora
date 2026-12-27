# SPDX-License-Identifier: AGPL-3.0-only

"""How the search index holds scripts written without spaces.

FTS5's tokenizer reads a run of letters as one word, so a Chinese, Japanese or
Thai word would be found only at the start of its sentence. Each character of
such a script is written to the index as a word of its own, and a run of them in
a query is a phrase of those words: a word is found wherever it is, with no
dictionary to split the text.
"""

import re

# The characters, as the inside of a regular expression's class: Han, Hiragana,
# Katakana, Thai, Lao, Burmese and Khmer, without their digits and punctuation.
UNSPACED = (
    "\u3005-\u3007\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
    "\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9f"
    "\u0e01-\u0e3a\u0e40-\u0e4e\u0e81-\u0ecf\u0edc-\u0edf"
    "\u1000-\u103f\u1050-\u108f\u1780-\u17d3\u17d7\u17dc\u17dd"
)
UNSPACED_TEXT = re.compile(f"[{UNSPACED}]")
# The rules above, counted: a database written under others is indexed again.
VERSION = 1
# The first private-use character, less the first of the marks' characters.
_MARKS = 0xE000 - 0x0E00


def index_text(text: str) -> str:
    """The text as the index holds it, and as a query is matched to it."""
    if UNSPACED_TEXT.search(text) is None:
        return text
    return UNSPACED_TEXT.sub(_word, text)


def _word(match: re.Match[str]) -> str:
    character = match[0]
    # The tokenizer drops a vowel or tone mark, but keeps private characters.
    if character < "\u1800" and not character.isalnum():
        character = chr(ord(character) + _MARKS)
    return f" {character} "
