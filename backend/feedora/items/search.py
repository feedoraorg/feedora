"""`GET /api/search`: every visible article whose title or text matches, by match
quality or newest first, 50 rows a page, each with a snippet of its text.

What the user types is turned into an FTS5 expression by `parse`, which quotes
every word, so no input can be an FTS syntax error. The snippets are found again
in Python, in the text of the page's articles, with the index's own folding:
case and accents ignored.
"""

import itertools
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import cache
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import ReadThreads, db_time, transaction
from feedora.core.problems import Problem
from feedora.digests.themes import THEMED_STORIES
from feedora.embeddings.vectors import Vectors
from feedora.items import semantic
from feedora.items.extraction import plain_text
from feedora.items.listing import (
    FUSED,
    MAX_ID,
    PAGE_SIZE,
    ItemRow,
    decode_fused,
    decode_key,
    decode_rank,
    encode_key,
    item_row,
    sources_of,
    story_others_of,
)
from feedora.items.query import Parsed, Term, fold, parse
from feedora.items.state import MarkedItems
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
    LATEST = "latest"  # newest first, by listed_at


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
    topic: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    starred: bool = False,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> SearchPage:
    """One page of the articles matching `q`, read or not. `source` keeps one
    source's articles, `topic` one topic's, `starred` the starred ones, and
    `since` (inclusive) and `until` (exclusive) bound the date their rows
    show (`listed_at`)."""
    db = request.app.state.db.reader
    after: tuple[str | float, int] | None = None
    fused_after = None
    if cursor and order is Order.RELEVANCE:
        fused_after = decode_fused(cursor)
        if fused_after is None:
            after = decode_rank(cursor, "cursor")
    elif cursor:
        after = decode_key(cursor, "cursor")
    if source is not None:
        row = db.execute("SELECT 1 FROM sources WHERE id = ?", (source,))
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This source doesn't exist.")
    if topic is not None:
        row = db.execute(
            "SELECT 1 FROM topics WHERE id = ? AND user_id = ?",
            (topic, session.user_id),
        )
        if row.fetchone() is None:
            raise Problem(404, "not_found", "This topic doesn't exist.")
    query = parse(q)
    if query is None:
        return SearchPage(items=[], next_cursor=None)
    filters = Filters(
        source,
        topic,
        starred,
        db_time(since) if since else None,
        db_time(until) if until else None,
    )
    if order is Order.RELEVANCE and after is None:
        # A next page of fused results waits as long as it takes: its vector is
        # usually kept from the first.
        embeddings = request.app.state.embeddings
        wait = semantic.WAIT if fused_after is None else None
        vector = await semantic.query_vector(embeddings, query.wanted, wait=wait)
        if vector is not None:
            return await fused_page(
                request.app.state.db.reads,
                embeddings.vectors,
                vector,
                session.user_id,
                query,
                filters,
                fused_after,
            )
        if fused_after is not None:
            # Semantic results went away between pages: the list ends.
            return SearchPage(items=[], next_cursor=None)
    # On a read thread: a common word or a phrase by newest takes seconds on a
    # large archive.
    return await request.app.state.db.reads.run(
        find_page, session.user_id, query, order, filters, after
    )


@router.post("/items/pick-search")
async def pick_search(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    q: Annotated[str, Query(max_length=500)],
    source: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    topic: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    starred: bool = False,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> MarkedItems:
    """Pick these N: picks the search's results as it shows them, most
    relevant first, at most `THEMED_STORIES`; one picked before keeps its
    pick time. Returns the ids it picked, which were not picked before; its
    Undo is `PUT /api/picks` with Picked as it was."""
    ids: list[int] = []
    cursor = None
    while len(ids) < THEMED_STORIES:
        page = await search(
            request,
            session,
            q,
            Order.RELEVANCE,
            source,
            topic,
            starred,
            since,
            until,
            cursor,
        )
        ids += [row.id for row in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    at = db_time(datetime.now(UTC))
    db = request.app.state.db.writer
    with transaction(db):
        picked = db.execute(
            "INSERT INTO item_state (user_id, item_id, picked_at)"
            # An article deleted meanwhile is left out.
            " SELECT ?, id, ? FROM items"
            " WHERE id IN (SELECT value FROM json_each(?))"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET picked_at = excluded.picked_at WHERE picked_at IS NULL"
            " RETURNING item_id",
            (session.user_id, at, json.dumps(ids[:THEMED_STORIES])),
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for (item_id,) in picked))


@dataclass(frozen=True)
class Filters:
    source: int | None
    topic: int | None
    starred: bool
    since: str | None
    until: str | None


NO_FILTERS = Filters(None, None, False, None, None)


def find_page(
    db: sqlite3.Connection,
    user_id: int,
    query: "Parsed",
    order: Order,
    filters: Filters,
    after: tuple[str | float, int] | None,
) -> SearchPage:
    """A page of the full-text matches, by match quality or newest first."""
    # Only fixed fragments are joined into the SQL; values are bound.
    if order is Order.RELEVANCE:
        key, direction, beyond = RANK, "ASC", ">"
    else:
        key, direction, beyond = "i.listed_at", "DESC", "<"
    where = ["items_fts MATCH :match", *_filtered(filters)]
    if after:
        where.append(f"({key}, i.id) {beyond} (:key, :id)")
    rows = db.execute(
        f"SELECT {_COLUMNS}, {key}"
        f" FROM items_fts f JOIN items i ON i.id = f.rowid"
        f" LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        f" WHERE {' AND '.join(where)}"
        f" ORDER BY {key} {direction}, i.id {direction} LIMIT :limit",
        {
            **_bound(user_id, query, filters),
            "key": after[0] if after else None,
            "id": after[1] if after else None,
            # One more row than a page tells whether another page follows.
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    page = rows[:PAGE_SIZE]
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return SearchPage(
        items=_rows(db, page, query, matched={row[0] for row in page}),
        next_cursor=encode_key(last[-1], last[0]) if last else None,
    )


async def fused_page(
    reads: ReadThreads,
    vectors: Vectors,
    vector: np.ndarray,
    user_id: int,
    query: "Parsed",
    filters: Filters,
    after: tuple[float, int] | None,
) -> SearchPage:
    """A page of the full-text matches and the articles nearest the query's
    vector, merged by reciprocal rank fusion, with the same filters. A nearest
    article that doesn't match is left out if it has an excluded term. The
    reads run on a read thread; the nearest are found and fused on the loop,
    which owns the vector matrix."""
    matched, among, without = await reads.run(_candidates, user_id, query, filters)
    near = semantic.nearest(
        vectors, vector, semantic.SEMANTIC, among=among, without=without
    )
    ranked = semantic.fuse(matched, near)
    if after:
        beyond = (-after[0], after[1])
        ranked = itertools.dropwhile(lambda pair: (-pair[0], pair[1]) <= beyond, ranked)
    # One more row than a page tells whether another page follows.
    taken = list(itertools.islice(ranked, PAGE_SIZE + 1))
    page = taken[:PAGE_SIZE]
    last = page[-1] if len(taken) > PAGE_SIZE else None
    items = await reads.run(
        _fused_rows, user_id, query, [item_id for _, item_id in page], set(matched)
    )
    return SearchPage(
        items=items,
        next_cursor=encode_key([FUSED, last[0]], last[1]) if last else None,
    )


def _candidates(
    db: sqlite3.Connection, user_id: int, query: "Parsed", filters: Filters
) -> tuple[list[int], np.ndarray | None, np.ndarray | None]:
    """The full-text matches by rank, and the articles a semantic match may
    be: those `among` the result, or all but those `without` it."""
    bound = _bound(user_id, query, filters)
    joined = (
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
        f" WHERE {' AND '.join(_filtered(filters))}"
    )
    matched = [
        item_id
        for [item_id] in db.execute(
            f"SELECT i.id FROM items_fts f JOIN items i ON i.id = f.rowid{joined}"
            f" AND items_fts MATCH :match ORDER BY {RANK}, i.id",
            bound,
        )
    ]
    excluded = (
        " AND i.id NOT IN (SELECT rowid FROM items_fts WHERE items_fts MATCH :excluded)"
        if query.excluded
        else ""
    )
    # The nearest are counted among the articles a semantic match may be:
    # hidden ones and filters would leave few of the overall nearest. Without
    # filters, the hidden ones are fewer to list.
    if filters == NO_FILTERS and not query.excluded:
        hidden = _ids(db, "SELECT id FROM items WHERE hidden_at IS NOT NULL", {})
        return matched, None, hidden
    allowed = _ids(
        db,
        f"SELECT i.id FROM items i{joined}{excluded}",
        {**bound, "excluded": query.excluded},
    )
    return matched, allowed, None


def _fused_rows(
    db: sqlite3.Connection,
    user_id: int,
    query: "Parsed",
    ids: list[int],
    matched: set[int],
) -> list[SearchRow]:
    """The results `ids`, in that order; one deleted or hidden since the
    first read is left out."""
    rows = {
        row[0]: row
        for row in db.execute(
            f"SELECT {_COLUMNS} FROM items i"
            " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
            " WHERE i.id IN (SELECT value FROM json_each(:ids))"
            " AND i.hidden_at IS NULL",
            {"user": user_id, "ids": json.dumps(ids)},
        )
    }
    return _rows(db, [rows[i] for i in ids if i in rows], query, matched=matched)


def _ids(db: sqlite3.Connection, sql: str, bound: dict[str, object]) -> np.ndarray:
    return np.fromiter((item_id for [item_id] in db.execute(sql, bound)), np.int64)


# The columns of a result's row, then its compressed text.
_COLUMNS = (
    "i.id, i.title, i.url, i.published_at, i.first_seen_at, i.content_from,"
    " s.read_at IS NOT NULL, s.starred_at IS NOT NULL, s.picked_at IS NOT NULL,"
    " (SELECT content_md_z FROM item_texts WHERE item_id = i.id)"
)


def _filtered(filters: Filters) -> list[str]:
    """The conditions of the visible articles that pass the filters, on items
    `i` and the user's item_state `s`."""
    where = ["i.hidden_at IS NULL"]
    if filters.source is not None:
        where.append(
            "EXISTS (SELECT 1 FROM item_sources a"
            " WHERE a.item_id = i.id AND a.source_id = :source)"
        )
    if filters.topic is not None:
        where.append(
            "EXISTS (SELECT 1 FROM item_topics t"
            " WHERE t.item_id = i.id AND t.topic_id = :topic)"
        )
    if filters.starred:
        where.append("s.starred_at IS NOT NULL")
    if filters.since:
        where.append("i.listed_at >= :since")
    if filters.until:
        where.append("i.listed_at < :until")
    return where


def _bound(user_id: int, query: "Parsed", filters: Filters) -> dict[str, object]:
    return {
        "match": query.match,
        "user": user_id,
        "source": filters.source,
        "topic": filters.topic,
        "since": filters.since,
        "until": filters.until,
    }


def _rows(
    db: sqlite3.Connection, rows: list, query: "Parsed", *, matched: set[int]
) -> list[SearchRow]:
    """The results of `_COLUMNS` rows. A semantic match without the query's
    words has its text's beginning as snippet, with nothing highlighted."""
    ids = [row[0] for row in rows]
    sources, more = sources_of(db, ids), story_others_of(db, ids)
    return [
        SearchRow(
            **item_row(
                row, sources.get(row[0], []), more.get(row[0], 0), None
            ).model_dump(),
            snippet=(
                snippet(decompress(row[9]), query if row[0] in matched else None)
                if row[9]
                else []
            ),
        )
        for row in rows
    ]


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


def snippet(markdown: str, query: Parsed | None) -> list[Segment]:
    """About SNIPPET characters of the text where the most different terms match,
    the earliest such place, cut at spaces, with its matches as segments; for
    no query, its beginning."""
    text = readable(markdown)
    matches = []
    if query is not None:
        for found in _pattern(query.terms).finditer(fold(text)):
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
