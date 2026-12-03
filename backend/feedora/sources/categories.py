"""Categories: an optional group a source belongs to, at most one, named in
Source details and read together in a list view. A category exists while a
source has it, so there is nothing to create: a name given to a source finds
the category of that name or makes it, and a category no source has left is
deleted."""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.items.listing import (
    IN_A_STORY,
    IN_CATEGORY,
    MAX_ID,
    Scope,
    View,
    story_rows,
)
from feedora.topics.routes import name_key

router = APIRouter(prefix="/categories")
CategoryId = Annotated[int, Path(ge=1, le=MAX_ID)]

MAX_NAME_LENGTH = 100

# A category's name as sent: trimmed, then at most MAX_NAME_LENGTH characters.
CategoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=MAX_NAME_LENGTH)
]


class Category(BaseModel):
    id: int
    name: str


class CategoryChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[CategoryName, StringConstraints(min_length=1)]


@router.get("")
async def list_categories(request: Request) -> list[Category]:
    """Every category, by name."""
    return load_categories(request.app.state.db.reader)


@router.patch("/{category_id}")
async def rename(
    category_id: CategoryId, body: CategoryChange, request: Request
) -> Category:
    """Renames the category; another's name, ignoring case and accents, is
    refused."""
    name = body.name
    db = request.app.state.db.writer
    with transaction(db):
        _get(db, category_id)
        if (other := find(db, name)) is not None and other != category_id:
            raise Problem(409, "category_exists", "Another category has this name.")
        db.execute("UPDATE categories SET name = ? WHERE id = ?", (name, category_id))
    return Category(id=category_id, name=name)


@router.delete("/{category_id}", status_code=204)
async def delete(category_id: CategoryId, request: Request) -> Response:
    """Deletes the category: its sources are left without one, and no article
    goes."""
    db = request.app.state.db.writer
    with transaction(db):
        _get(db, category_id)
        db.execute("DELETE FROM categories WHERE id = ?", (category_id,))
    return Response(status_code=204)


def load_categories(db: sqlite3.Connection) -> list[Category]:
    rows = db.execute(
        "SELECT id, name FROM categories ORDER BY name COLLATE NOCASE, id"
    )
    return [Category(id=id, name=name) for id, name in rows]


def find(db: sqlite3.Connection, name: str) -> int | None:
    """The category named `name`, ignoring case, accents and repeated spaces.
    In Python, since SQLite's NOCASE covers ASCII only; categories are few."""
    key = name_key(name)
    rows = db.execute("SELECT id, name FROM categories ORDER BY id")
    return next((id for id, other in rows if name_key(other) == key), None)


def assign(db: sqlite3.Connection, source_id: int, name: str) -> None:
    """Puts the source in the category named `name` (trimmed), made if there is
    none, or with an empty name in none; then deletes the categories left
    without a source. Within the caller's transaction."""
    category_id = None
    if name:
        category_id = find(db, name)
        if category_id is None:
            [category_id] = db.execute(
                "INSERT INTO categories (name, created_at) VALUES (?, ?) RETURNING id",
                (name, db_time(datetime.now(UTC))),
            ).fetchone()
    db.execute(
        "UPDATE sources SET category_id = ? WHERE id = ?", (category_id, source_id)
    )
    drop_unused(db)


def drop_unused(db: sqlite3.Connection) -> None:
    """Deletes the categories that no source has. Within the caller's
    transaction."""
    db.execute(
        "DELETE FROM categories WHERE id NOT IN"
        " (SELECT category_id FROM sources WHERE category_id IS NOT NULL)"
    )


def unread_counts(db: sqlite3.Connection, user_id: int) -> list[tuple[int, int]]:
    """Each category's unread stories, as (id, count) when not zero: its
    sources' unread articles, each once, a story's members giving way to their
    story."""
    rows = db.execute(
        "SELECT category_id, count(*) - count(CASE WHEN shared THEN 1 END)"
        " + count(DISTINCT CASE WHEN shared THEN cluster_id END)"
        " FROM (SELECT DISTINCT so.category_id, i.id, i.cluster_id,"
        f" {IN_A_STORY} AS shared"
        " FROM sources so JOIN item_sources a ON a.source_id = so.id"
        " JOIN items i ON i.id = a.item_id"
        " WHERE so.category_id IS NOT NULL AND i.hidden_at IS NULL"
        # The read articles are read once, rather than looked up for each
        # article, as for the sources' counts.
        " AND a.item_id NOT IN (SELECT item_id FROM item_state"
        "  WHERE user_id = :user AND read_at IS NOT NULL))"
        " GROUP BY category_id ORDER BY category_id",
        {"user": user_id},
    )
    return [(category_id, count) for category_id, count in rows if count]


def new_counts(
    db: sqlite3.Connection, user_id: int, after: tuple[str, int]
) -> list[tuple[int, int]]:
    """Each category's rows after marker `after`, read or not, as (id, count)
    when not zero: the new articles of its sources that are their story's row
    in the category's view."""
    counts = []
    categories = db.execute("SELECT id FROM categories ORDER BY id").fetchall()
    for [category_id] in categories:
        scope = Scope(category=category_id)
        # Only fixed fragments are joined into the SQL; values are bound.
        where = [
            "(i.first_seen_at, i.id) > (:seen_at, :last)",
            "i.hidden_at IS NULL",
            IN_CATEGORY.format(i="i"),
            *story_rows(View.CATEGORY, scope, unread=False),
        ]
        [count] = db.execute(
            f"SELECT count(*) FROM items i WHERE {' AND '.join(where)}",
            {"user": user_id, **scope.bound(), "seen_at": after[0], "last": after[1]},
        ).fetchone()
        if count:
            counts.append((category_id, count))
    return counts


def _get(db: sqlite3.Connection, category_id: int) -> None:
    row = db.execute("SELECT 1 FROM categories WHERE id = ?", (category_id,))
    if row.fetchone() is None:
        raise Problem(404, "not_found", "This category doesn't exist.")
