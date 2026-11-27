"""Recently hidden: the articles the filter rules hid in the last 30 days, with
the rule, and Restore, which shows an article again as a new arrival.

Housekeeping purges hidden articles older than that, so the list is all of them
once the purge runs.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from feedora.core.db import db_time, snapshot, transaction
from feedora.core.problems import Problem
from feedora.filters.rules import Filters, source_filters
from feedora.items.extraction import EXTRACT_JOB
from feedora.items.listing import RowSource, decode_key, encode_key, sources_of
from feedora.items.reader import ItemId
from feedora.items.storage import Entry

router = APIRouter()
RECENT_DAYS = 30
PAGE_SIZE = 50


class HiddenItem(BaseModel):
    id: int
    title: str
    url: str
    sources: list[RowSource]
    hidden_at: str
    # The rule that hid it; null once that rule is deleted.
    rule_id: int | None


class HiddenPage(BaseModel):
    items: list[HiddenItem]
    # Passed back as `cursor` for the next page; null on the last page.
    next_cursor: str | None
    # How many articles were hidden in the last 30 days, on every page.
    total: int


def now() -> datetime:
    return datetime.now(UTC)


def recent_cutoff(at: datetime | None = None) -> str:
    """The oldest hiding time that counts as recent, now or `at`."""
    return db_time((at or now()) - timedelta(days=RECENT_DAYS))


def purge_hidden(db: sqlite3.Connection, at: datetime) -> int:
    """Delete the articles hidden before the last 30 days, with their appearances,
    state and search index rows. How many were deleted."""
    cutoff = recent_cutoff(at)
    with transaction(db):
        # No foreign key reaches the search index.
        db.execute(
            "DELETE FROM items_fts WHERE rowid IN"
            " (SELECT id FROM items WHERE hidden_at < ?)",
            (cutoff,),
        )
        return db.execute("DELETE FROM items WHERE hidden_at < ?", (cutoff,)).rowcount


@router.get("/filters/hidden")
async def list_hidden(
    request: Request,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> HiddenPage:
    """The articles hidden in the last 30 days, last hidden first."""
    db = request.app.state.db.reader
    after = decode_key(cursor, "cursor") if cursor else None
    # Only fixed fragments are joined into the SQL; values are bound. The
    # cursor is a bound of the index only when written on its own.
    where = "hidden_at >= :cutoff"
    if after:
        where += " AND (hidden_at, id) < (:key, :id)"
    with snapshot(db):
        rows = db.execute(
            "SELECT id, title, url, hidden_at, hidden_by_rule_id FROM items"
            f" WHERE {where} ORDER BY hidden_at DESC, id DESC LIMIT :limit",
            {
                "cutoff": recent_cutoff(),
                "key": after[0] if after else None,
                "id": after[1] if after else None,
                # One more row than a page tells whether another page follows.
                "limit": PAGE_SIZE + 1,
            },
        ).fetchall()
        page = rows[:PAGE_SIZE]
        sources = sources_of(db, [row[0] for row in page])
        # Read from the partial index on hidden_at alone.
        (total,) = db.execute(
            "SELECT count(*) FROM items WHERE hidden_at >= ?", (recent_cutoff(),)
        ).fetchone()
    last = page[-1] if len(rows) > PAGE_SIZE else None
    return HiddenPage(
        items=[
            HiddenItem(
                id=item_id,
                title=title,
                url=url,
                sources=sources.get(item_id, []),
                hidden_at=hidden_at,
                rule_id=rule_id,
            )
            for item_id, title, url, hidden_at, rule_id in page
        ],
        next_cursor=encode_key(last[3], last[0]) if last else None,
        total=total,
    )


@router.post("/items/{item_id}/restore", status_code=204)
async def restore(item_id: ItemId, request: Request) -> None:
    """Show a hidden article again. The loops then process it as a new arrival;
    an article already shown stays as it is."""
    db = request.app.state.db.writer
    with transaction(db):
        restored = restore_items(db, "id = ?", (item_id,))
        if (
            not restored
            and not db.execute(
                "SELECT 1 FROM items WHERE id = ?", (item_id,)
            ).fetchone()
        ):
            raise Problem(404, "not_found", "This article doesn't exist.")
    if restored:
        request.app.state.jobs.wake(EXTRACT_JOB)


def restore_items(db: sqlite3.Connection, where: str, params: tuple) -> int:
    """Shows the hidden items that `where` selects; returns how many. `where`
    is a fixed fragment, its values bound through `params`. The caller wakes the
    extract loop once committed."""
    return db.execute(
        "UPDATE items SET hidden_by_rule_id = NULL, hidden_at = NULL"
        f" WHERE hidden_at IS NOT NULL AND {where}",
        params,
    ).rowcount


def restore_rule_items(db: sqlite3.Connection, rule_id: int) -> int | None:
    """Deletes rule `rule_id` and shows the articles it hid again, except those
    another enabled rule matches: they stay hidden under the first one, with
    their hiding time, checked as on arrival under the scope of the source that
    brought them first. Returns how many were shown, or None if there is no
    such rule. Call inside a transaction; the caller wakes the extract loop."""
    rows = db.execute(
        "SELECT id, url, url_key, title, published_at, first_seen_at,"
        " (SELECT source_id FROM item_sources WHERE item_id = items.id"
        "  ORDER BY first_seen_at, source_id LIMIT 1)"
        " FROM items WHERE hidden_at IS NOT NULL AND hidden_by_rule_id = ?",
        (rule_id,),
    ).fetchall()
    if not db.execute("DELETE FROM filter_rules WHERE id = ?", (rule_id,)).rowcount:
        return None
    filters: dict[int, Filters] = {}
    restored = 0
    for item_id, url, key, title, published_at, first_seen_at, source_id in rows:
        other = None
        if source_id is not None:
            if source_id not in filters:
                filters[source_id] = source_filters(db, source_id)
            entry = Entry(
                guid="",
                url=url,
                title=title,
                published_at=_time(published_at) if published_at else None,
            )
            other = filters[source_id].hiding_rule(key, entry, _time(first_seen_at))
        if other is None:
            restored += restore_items(db, "id = ?", (item_id,))
        else:
            db.execute(
                "UPDATE items SET hidden_by_rule_id = ? WHERE id = ?", (other, item_id)
            )
    return restored


def _time(stored: str) -> datetime:
    return datetime.fromisoformat(stored)


def hidden_counts(db: sqlite3.Connection) -> dict[int, int]:
    """How many articles each rule hid in the last 30 days."""
    return dict(
        db.execute(
            "SELECT hidden_by_rule_id, count(*) FROM items"
            " WHERE hidden_by_rule_id IS NOT NULL AND hidden_at >= ?"
            " GROUP BY hidden_by_rule_id",
            (recent_cutoff(),),
        ).fetchall()
    )
