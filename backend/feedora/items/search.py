"""`GET /api/search`: every visible article whose title or text matches, by match
quality or newest first, 50 rows a page, each with a snippet of its text.

What the user types is turned into an FTS5 expression by `parse`, which quotes
every word, so no input can be an FTS syntax error. The snippets are found again
in Python, in the text of the page's articles, with the index's own folding:
case and accents ignored.
"""

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, snapshot
from feedora.core.problems import Problem
from feedora.items.extraction import plain_text
from feedora.items.listing import (
    MAX_ID,
    PAGE_SIZE,
    ItemRow,
    decode_key,
    decode_rank,
    encode_key,
    item_row,
    sources_of,
)
from feedora.items.storage import decompress

router = APIRouter()

# Title matches weigh 5 times as much as matches in the text.
RANK = "bm25(items_fts, 5.0, 1.0)"
# A snippet's length in characters, and how much of it comes before its first
# match.
SNIPPET = 200
LEAD = 50
# The matches of one article looked at for its snippet.
MAX_MATCHES = 100


class Order(StrEnum):
    RELEVANCE = "relevance"  # best match first
    LATEST = "latest"  # newest first, by first_seen_at


class Segment(BaseModel):
    text: str
    # A matching word or phrase, to highlight.
    match: bool


class SearchRow(ItemRow):
    # Part of the text around its best matches; empty for an article without text.
    snippet: list[Segment]


class SearchPage(BaseModel):
    items: list[SearchRow]
    # Passed back as `cursor` for the next page; null on the last page.
    next_cursor: str | None


@router.get("/search")
async def search(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    q: Annotated[str, Query(max_length=500)],
    order: Order = Order.RELEVANCE,
    source: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    starred: bool = False,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> SearchPage:
    """One page of the articles matching `q`, read or not. `source` keeps one
    source's articles, `starred` the starred ones, and `since` (inclusive) and
    `until` (exclusive) bound when they were first seen."""
    db = request.app.state.db.reader
    after: tuple[str | float, int] | None = None
    if cursor:
        decode = decode_rank if order is Order.RELEVANCE else decode_key
        after = decode(cursor, "cursor")
    if source is not None:
        row = db.execute("SELECT 1 FROM sources WHERE id = ?", (source,))
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This source doesn't exist.")
    query = parse(q)
    if query is None:
        return SearchPage(items=[], next_cursor=None)
    filters = Filters(
        source,
        starred,
        db_time(since) if since else None,
        db_time(until) if until else None,
    )
    with snapshot(db):
        return find_page(db, session.user_id, query, order, filters, after)


@dataclass(frozen=True)
class Filters:
    source: int | None
    starred: bool
    since: str | None
    until: str | None


def find_page(
    db: sqlite3.Connection,
    user_id: int,
    query: "Parsed",
    order: Order,
    filters: Filters,
    after: tuple[str | float, int] | None,
) -> SearchPage:
    # Only fixed fragments are joined into the SQL; values are bound.
    if order is Order.RELEVANCE:
        key, direction, beyond = RANK, "ASC", ">"
    else:
        key, direction, beyond = "i.first_seen_at", "DESC", "<"
    where = ["items_fts MATCH :match", "i.hidden_at IS NULL"]
    if filters.source is not None:
        where.append(
            "EXISTS (SELECT 1 FROM item_sources a"
            " WHERE a.item_id = i.id AND a.source_id = :source)"
        )
    if filters.starred:
        where.append("s.starred_at IS NOT NULL")
    if filters.since:
        where.append("i.first_seen_at >= :since")
    if filters.until:
        where.append("i.first_seen_at < :until")
    if after:
        where.append(f"({key}, i.id) {beyond} (:key, :id)")
    rows = db.execute(
        f"SELECT i.id, i.title, i.url, i.published_at, i.first_seen_at,"
        f" i.content_from, s.read_at IS NOT NULL, s.starred_at IS NOT NULL, {key},"
        f" i.content_md_z"
        f" FROM items_fts f JOIN items i ON i.id = f.rowid"
        f" LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        f" WHERE {' AND '.join(where)}"
        f" ORDER BY {key} {direction}, i.id {direction} LIMIT :limit",
        {
            "match": query.match,
            "user": user_id,
            "source": filters.source,
            "since": filters.since,
            "until": filters.until,
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            # One more row than a page tells whether another page follows.
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    page = rows[:PAGE_SIZE]
    sources = sources_of(db, [row[0] for row in page])
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return SearchPage(
        items=[
            SearchRow(
                **item_row(row, sources.get(row[0], [])).model_dump(),
                snippet=snippet(decompress(row[9]), query) if row[9] else [],
            )
            for row in page
        ],
        next_cursor=encode_key(last[8], last[0]) if last else None,
    )


# The query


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


# A plain word, "a phrase" (to the end when its quote isn't closed), either one
# excluded with a leading -.
_PART = re.compile(r'(-?)(?:"([^"]*)"?|(\S+))')
# A character the index keeps in its words: a letter or a digit.
_WORD = re.compile(r"[^\W_]+")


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
        words = tuple(_WORD.findall(fold(part)))
        # A term without words would be an empty phrase, which matches nothing.
        if words:
            parts.append((minus == "-", not phrase, part, words))
    included: list[str] = []
    excluded: list[str] = []
    terms: list[Term] = []
    for n, (minus, plain, part, words) in enumerate(parts):
        # A space after the last word ends it.
        prefix = plain and not minus and n == len(parts) - 1 and not text[-1:].isspace()
        quoted = '"' + part.replace('"', '""') + '"' + ("*" if prefix else "")
        if minus:
            excluded.append(quoted)
        else:
            included.append(quoted)
            terms.append(Term(words, prefix))
    if not included:
        return None
    match = " AND ".join(included)
    if excluded:
        match = f"({match}) NOT ({' OR '.join(excluded)})"
    return Parsed(match, tuple(terms))


def fold(text: str) -> str:
    """Lower case without accents, character for character, so that positions in
    the folded text are positions in the text."""
    return text.translate({ord(c): _fold_char(c) for c in set(text)})


@cache
def _fold_char(c: str) -> str:
    base = "".join(
        d for d in unicodedata.normalize("NFKD", c) if not unicodedata.combining(d)
    ).lower()
    if len(base) == 1:
        return base
    lower = c.lower()
    return lower if len(lower) == 1 else c


# Snippets

_ESCAPE = re.compile(r"\\([^\w\s])")
# Line marks: headings, quotes, list items, and table separator lines.
_LINE_MARK = re.compile(r"(?m)^[ \t]*(?:#{1,6}|>|[-*+]|\d+[.)])[ \t]+|^[ \t:|-]+$")
# Inline marks: emphasis, strikethrough, code, link and image brackets, table pipes.
_INLINE_MARK = re.compile(r"\*+|_{2,}|~~|`+|!?\[|\]|\|")
_SPACE = re.compile(r"\s+")


def readable(markdown: str) -> str:
    """The text without Markdown's marks or link targets, on one line."""
    text = _ESCAPE.sub(r"\1", plain_text(unicodedata.normalize("NFC", markdown)))
    text = _INLINE_MARK.sub(" ", _LINE_MARK.sub(" ", text))
    return _SPACE.sub(" ", text).strip()


@cache
def _pattern(terms: tuple[Term, ...]) -> re.Pattern[str]:
    """One group per term, longer ones first where two begin alike. A term's
    words are whole words, apart from a prefix, with any separators between."""
    alternatives = []
    for term in terms:
        body = r"[\W_]+".join(re.escape(word) for word in term.words)
        end = "" if term.prefix else r"(?![^\W_])"
        alternatives.append((len(body), rf"(?<![^\W_])({body}){end}"))
    alternatives.sort(key=lambda alternative: -alternative[0])
    return re.compile("|".join(pattern for _, pattern in alternatives))


def snippet(markdown: str, query: Parsed) -> list[Segment]:
    """About SNIPPET characters of the text where the most different terms match,
    the earliest such place, cut at spaces, with its matches as segments."""
    text = readable(markdown)
    pattern = _pattern(query.terms)
    matches = []
    for found in pattern.finditer(fold(text)):
        # The group that matched tells the term.
        matches.append((found.start(), found.end(), found.lastindex))
        if len(matches) == MAX_MATCHES:
            break
    start = 0
    if matches:
        best = max(
            range(len(matches)),
            key=lambda n: (
                len(
                    {
                        term
                        for begin, _, term in matches[n:]
                        if begin < matches[n][0] + SNIPPET - LEAD
                    }
                ),
                -n,
            ),
        )
        first = matches[best][0]
        start = max(0, first - LEAD)
        if start:
            space = text.find(" ", start, first)
            start = space + 1 if space != -1 else start
        matches = matches[best:]
    end = start + SNIPPET
    if end < len(text):
        space = text.rfind(" ", start, end)
        end = space if space > start else end
    segments = []
    at = start
    for begin, finish, _ in matches:
        if begin >= end:
            break
        # A match the cut falls inside is shown whole.
        end = max(end, finish)
        if begin > at:
            segments.append(Segment(text=text[at:begin], match=False))
        segments.append(Segment(text=text[begin:finish], match=True))
        at = finish
    if at < min(end, len(text)):
        segments.append(Segment(text=text[at:end], match=False))
    if segments and start > 0:
        segments.insert(0, Segment(text="…", match=False))
    if segments and end < len(text):
        segments.append(Segment(text="…", match=False))
    return segments
