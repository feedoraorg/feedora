# SPDX-License-Identifier: AGPL-3.0-only

"""Making, noting, removing and listing highlights (product §5, architecture §14).

The browser anchors a highlight to the article's rendered text and finds it
again there; the server only keeps what it sends, checked for size, and never
reads the article's text.
"""

import sqlite3
import unicodedata
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.items.listing import decode_key, encode_key
from feedora.items.storage import FIRST_SOURCE_SQL, check_item

router = APIRouter()

MAX_QUOTE = 5_000
MAX_CONTEXT = 32
MAX_NOTE = 2_000
# A merge joins the highlights a selection touches: a few, never hundreds.
MAX_MERGED = 100
# An offset in an article's text, in UTF-16 code units.
MAX_START = 100_000_000
PAGE_SIZE = 50

Note = Annotated[str | None, Field(max_length=MAX_NOTE)]

_RETURNED = "id, item_id, quote, prefix, suffix, start, note, created_at"
_COLUMNS = ", ".join(f"h.{column}" for column in _RETURNED.split(", "))


def _encodable(value: str | None) -> str | None:
    """Refuses half a UTF-16 surrogate pair, which JSON allows and SQLite can't
    store: a client cutting context in code units can leave one."""
    if value is not None:
        try:
            value.encode()
        except UnicodeEncodeError:
            raise ValueError("not valid Unicode text") from None
    return value


class Highlight(BaseModel):
    id: int
    item_id: int
    # Its exact text, as the reader's text shows it.
    quote: str
    # Up to 32 characters before and after it, to tell repeats apart.
    prefix: str
    suffix: str
    # Its offset in the article's rendered text when made, in UTF-16 code units.
    start: int
    note: str | None
    created_at: str


class NewHighlight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: Annotated[str, Field(min_length=1, max_length=MAX_QUOTE)]
    prefix: Annotated[str, Field(max_length=MAX_CONTEXT)] = ""
    suffix: Annotated[str, Field(max_length=MAX_CONTEXT)] = ""
    start: Annotated[int, Field(ge=0, le=MAX_START)]
    note: Note = None
    # The article's highlights the selection touched: deleted, their notes
    # joined before this one's, in reading order.
    merges: Annotated[list[RowId], Field(max_length=MAX_MERGED)] = []

    _valid_text = field_validator("quote", "prefix", "suffix", "note")(_encodable)

    @field_validator("quote")
    @classmethod
    def _has_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("quote: only spaces")
        return value


class NoteChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Empty or null removes the note.
    note: Note
    # The note the page showed: one changed since isn't replaced unseen.
    was: Note

    _valid_text = field_validator("note", "was")(_encodable)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The note the page showed: one written since isn't deleted unseen.
    was: Note

    _valid_text = field_validator("was")(_encodable)


class HighlightRow(Highlight):
    """A row of the Highlights view: the highlight and its article."""

    title: str
    # The article's first source's name.
    source: str | None
    # The language the article declares, such as "fr", when known.
    lang: str | None = None


class HighlightPage(BaseModel):
    highlights: list[HighlightRow]
    next_cursor: str | None


def _highlight(row: tuple) -> Highlight:
    id_, item_id, quote, prefix, suffix, start, note, created_at = row
    return Highlight(
        id=id_,
        item_id=item_id,
        quote=quote,
        prefix=prefix,
        suffix=suffix,
        start=start,
        note=note,
        created_at=created_at,
    )


def _note(note: str | None) -> str | None:
    return note if note and note.strip() else None


def article_highlights(
    db: sqlite3.Connection, user_id: int, item_id: int
) -> list[Highlight]:
    """The user's highlights of the article, in reading order as made."""
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM highlights h"
        " WHERE h.item_id = ? AND h.user_id = ? ORDER BY h.start, h.id",
        (item_id, user_id),
    )
    return [_highlight(row) for row in rows]


def highlight_count(db: sqlite3.Connection, user_id: int) -> int:
    return db.execute(
        "SELECT count(*) FROM highlights WHERE user_id = ?", (user_id,)
    ).fetchone()[0]


@router.post("/items/{item_id}/highlights", status_code=201)
async def make_highlight(
    item_id: RowId,
    body: NewHighlight,
    request: Request,
    session: SignedIn,
) -> Highlight:
    """Highlights a passage, merging the highlights it touches into it."""
    return add_highlight(
        request.app.state.db.writer, session.user_id, item_id, body, datetime.now(UTC)
    )


def add_highlight(
    db: sqlite3.Connection,
    user_id: int,
    item_id: int,
    new: NewHighlight,
    now: datetime,
) -> Highlight:
    at = db_time(now)
    with transaction(db):
        check_item(db, item_id)
        same = db.execute(
            f"SELECT {_RETURNED} FROM highlights WHERE item_id = ? AND user_id = ?"
            " AND start = ? AND quote = ? ORDER BY id LIMIT 1",
            (item_id, user_id, new.start, new.quote),
        ).fetchone()
        touched = [*new.merges]
        if same is not None:
            made = _highlight(same)
            if made.id not in touched:
                touched.append(made.id)
        notes: list[str] = []
        if touched:
            marks = ", ".join("?" * len(touched))
            # Merged elsewhere or removed meanwhile: gone, nothing to join.
            merged = db.execute(
                f"SELECT id, note FROM highlights WHERE id IN ({marks})"
                " AND user_id = ? AND item_id = ? ORDER BY start, id",
                (*touched, user_id, item_id),
            ).fetchall()
            if (
                same is not None
                and len(merged) == 1
                and _note(new.note) in (None, made.note)
            ):
                # Sent again, or made in another tab too: already there.
                return made
            notes = [note for _, note in merged if _note(note)]
            db.executemany(
                "DELETE FROM highlights WHERE id = ?", [(id_,) for id_, _ in merged]
            )
        if _note(new.note):
            notes.append(new.note or "")
        note = "\n".join(notes) or None
        if note and len(note) > MAX_NOTE:
            # Cutting would lose what was just written, the merged rows gone.
            raise Problem(
                422,
                "notes_too_long",
                f"The joined notes are over {MAX_NOTE} characters.",
            )
        row = db.execute(
            "INSERT INTO highlights (user_id, item_id, quote, prefix, suffix, start,"
            " note, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            f" RETURNING {_RETURNED}",
            (
                user_id,
                item_id,
                new.quote,
                new.prefix,
                new.suffix,
                new.start,
                note,
                at,
                at,
            ),
        ).fetchone()
    return _highlight(row)


@router.patch("/highlights/{highlight_id}")
async def change_note(
    highlight_id: RowId,
    body: NoteChange,
    request: Request,
    session: SignedIn,
) -> Highlight:
    """Sets or removes the highlight's note, unless it was changed since the
    page showed it."""
    note = _note(body.note)
    db = request.app.state.db.writer
    with transaction(db):
        row = db.execute(
            "UPDATE highlights SET note = :note, updated_at = :at"
            " WHERE id = :id AND user_id = :user"
            # Also as asked already: the same request sent again.
            " AND (note IS :was OR note IS :note)"
            f" RETURNING {_RETURNED}",
            {
                "note": note,
                "was": _note(body.was),
                "at": db_time(datetime.now(UTC)),
                "id": highlight_id,
                "user": session.user_id,
            },
        ).fetchone()
        if (
            row is None
            and not db.execute(
                "SELECT 1 FROM highlights WHERE id = ? AND user_id = ?",
                (highlight_id, session.user_id),
            ).fetchone()
        ):
            raise _gone()
    if row is None:
        raise _note_changed()
    return _highlight(row)


@router.delete("/highlights/{highlight_id}", status_code=204)
async def remove_highlight(
    highlight_id: RowId,
    body: Removal,
    request: Request,
    session: SignedIn,
) -> Response:
    """Removes the highlight with its note, unless the note was changed since
    the page showed it."""
    db = request.app.state.db.writer
    with transaction(db):
        row = db.execute(
            "SELECT note FROM highlights WHERE id = ? AND user_id = ?",
            (highlight_id, session.user_id),
        ).fetchone()
        if row is None:
            raise _gone()
        if _note(row[0]) != _note(body.was):
            raise _note_changed()
        db.execute("DELETE FROM highlights WHERE id = ?", (highlight_id,))
    return Response(status_code=204)


@router.get("/highlights")
async def list_highlights(
    request: Request,
    session: SignedIn,
    q: Annotated[str, Query(max_length=500)] = "",
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> HighlightPage:
    """The Highlights view, newest first: those whose text, note or article
    title has every word of `q`, case and accents ignored."""
    after = decode_key(cursor, "cursor") if cursor else None
    return await request.app.state.db.reads.run(
        highlight_page, session.user_id, q, after
    )


def highlight_page(
    db: sqlite3.Connection, user_id: int, q: str, after: tuple[str, int] | None
) -> HighlightPage:
    words = [_folded(word) for word in q.split()]
    rows: list[HighlightRow] = []
    for row in _newest(db, user_id, after):
        if words:
            haystack = _folded(" ".join((row.quote, row.note or "", row.title)))
            if not all(word in haystack for word in words):
                continue
        rows.append(row)
        if len(rows) > PAGE_SIZE:
            break
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    return HighlightPage(
        highlights=rows,
        next_cursor=encode_key(rows[-1].created_at, rows[-1].id) if more else None,
    )


def _newest(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int] | None
) -> Iterator[HighlightRow]:
    """The user's highlights after the cursor, newest first. A search reads on
    until a page matches: a person's highlights are thousands, not millions."""
    rows = db.execute(
        f"SELECT {_COLUMNS}, i.title, i.lang, coalesce(s.custom_title, s.title)"
        " FROM highlights h JOIN items i ON i.id = h.item_id"
        f" LEFT JOIN sources s ON s.id = {FIRST_SOURCE_SQL}"
        " WHERE h.user_id = ?"
        + (" AND (h.created_at, h.id) < (?, ?)" if after else "")
        + " ORDER BY h.created_at DESC, h.id DESC",
        (user_id, *after) if after else (user_id,),
    )
    for *highlight, title, lang, source in rows:
        yield HighlightRow(
            **_highlight(tuple(highlight)).model_dump(),
            title=title,
            source=source,
            lang=lang,
        )


def _folded(text: str) -> str:
    """`text` with case and accents left out, so that "Ecole" finds "école"."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )


def _note_changed() -> Problem:
    return Problem(409, "note_changed", "This note was changed meanwhile.")


def _gone() -> Problem:
    return Problem(404, "not_found", "This highlight doesn't exist.")
