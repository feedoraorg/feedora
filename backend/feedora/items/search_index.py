# SPDX-License-Identifier: AGPL-3.0-only

"""How the search index holds scripts written without spaces.

FTS5's tokenizer reads a run of letters as one word, so a Chinese, Japanese or
Thai word would be found only at the start of its sentence. Each character of
such a script is written to the index as a word of its own, and a run of them in
a query is a phrase of those words: a word is found wherever it is, with no
dictionary to split the text.

The tokenizer also ends a word at each mark it doesn't know. The vowel signs of
Hindi and the other scripts of India are written as letters, so that तेल isn't
ताल, and the marks their readers often leave out (Arabic and Hebrew vowels, the
dot under ड़) aren't written at all, like accents. Accents and letters stored in
pieces are joined first.
"""

import re
import unicodedata

# The characters, as the inside of a regular expression's class: Han, Hiragana,
# Katakana, Thai, Lao, Burmese and Khmer, without their digits and punctuation.
UNSPACED = (
    "\u3005-\u3007\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
    "\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9f"
    "\u0e01-\u0e3a\u0e40-\u0e4e\u0e81-\u0ecf\u0edc-\u0edf"
    "\u1000-\u103f\u1050-\u108f\u1780-\u17d3\u17d7\u17dc\u17dd"
)
UNSPACED_TEXT = re.compile(f"[{UNSPACED}]")
# The marks left out, as the inside of a class: the points of Hebrew, the vowels
# and the stretching line of Arabic, and the dots below of India's scripts.
UNWRITTEN = (
    "\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7"
    "\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8"
    "\u06ea-\u06ed\u093c\u09bc\u0a3c\u0abc\u0b3c\u0cbc"
)
# The other marks of India's scripts, Devanagari to Sinhala, as the inside of a
# class: vowel signs, the sign that joins two consonants, nasals.
SIGNS = "".join(
    c
    for c in map(chr, range(0x0900, 0x0E00))
    if unicodedata.category(c) in ("Mn", "Mc") and not re.match(f"[{UNWRITTEN}]", c)
)
# The invisible characters that shape the letters of India's scripts.
JOINERS = "\u200c\u200d"
LEFT_OUT = f"[{UNWRITTEN}]|(?<=[\u0900-\u0dff])[{JOINERS}]"
# One class, much faster to look for in the many texts that have none.
_ANY = re.compile(f"[{UNSPACED}{SIGNS}{UNWRITTEN}{JOINERS}]")
_CHANGED = re.compile(f"([{UNSPACED}])|([{SIGNS}])|{LEFT_OUT}")
# The rules above, counted: a database written under others is indexed again.
VERSION = 2
# The first private-use character, less the first of the marks' characters: those
# of the scripts without spaces, then India's.
_MARKS = 0xE000 - 0x0E00
_SIGNS = 0xEA00 - 0x0900


def index_text(text: str) -> str:
    """The text as the index holds it, and as a query is matched to it."""
    if text.isascii():
        return text
    text = unicodedata.normalize("NFC", text)
    return _CHANGED.sub(_written, text) if _ANY.search(text) else text


def _written(match: re.Match[str]) -> str:
    unspaced, sign = match.groups()
    # The tokenizer drops a vowel or tone mark, but keeps private characters.
    if sign:
        return chr(ord(sign) + _SIGNS)
    if not unspaced:
        return ""
    if unspaced < "\u1800" and not unspaced.isalnum():
        unspaced = chr(ord(unspaced) + _MARKS)
    return f" {unspaced} "
