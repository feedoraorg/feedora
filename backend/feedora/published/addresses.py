"""`/api/list-feeds`: the lists published as feeds, each at the secret address
of its token (architecture §13). A feed reader has no session, so the token is
the only key; it opens only a read-only part of what the database holds, so it
is stored as it is and the address can be shown again."""

import secrets
import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.items.listing import MAX_ID, View, check_view

router = APIRouter(prefix="/list-feeds")
ListFeedId = Annotated[int, Path(ge=1, le=MAX_ID)]
# The lists that can be published.
ListView = Literal["starred", "topic", "saved", "source", "category"]


class FeedList(BaseModel):
    """A list: Starred, or a topic, saved search, `web` source or category
    named by `id`."""

    model_config = ConfigDict(extra="forbid")

    view: ListView
    id: Annotated[int, Field(ge=1, le=MAX_ID)] | None = None


class ListFeed(BaseModel):
    id: int
    view: ListView
    # The topic's, saved search's, source's or category's id; null for Starred.
    list_id: int | None
    # The list's name; null for Starred, which
    # the interface names.
    name: str | None
    # The feed's address, to give a feed reader: relative, unless
    # FEEDORA_PUBLIC_URL is set; the app resolves it against its origin.
    url: str


@router.get("")
async def list_feeds(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[ListFeed]:
    """The published feeds: Starred's first, then by name."""
    rows = request.app.state.db.reader.execute(
        f"{_SELECT} WHERE f.user_id = ?"
        f" ORDER BY {_NAME} IS NOT NULL, {_NAME} COLLATE NOCASE, f.id",
        (session.user_id,),
    )
    base = base_url(request)
    return [_list_feed(row, base) for row in rows]


@router.post("")
async def publish(
    body: FeedList,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> ListFeed:
    """Publishes a list as a feed, or gives its feed when it already has one."""
    db = request.app.state.db.writer
    with transaction(db):
        # The same refusals as the list's: an id only with a topic or saved
        # search, and one of the user's.
        check_view(db, session.user_id, View(body.view), body.id)
        topic_id = body.id if body.view == "topic" else None
        saved_search_id = body.id if body.view == "saved" else None
        source_id = body.id if body.view == "source" else None
        category_id = body.id if body.view == "category" else None
        if source_id is not None:
            _check_published(db, source_id)
        row = db.execute(
            "SELECT id FROM list_feeds WHERE user_id = ?"
            " AND topic_id IS ? AND saved_search_id IS ? AND source_id IS ?"
            " AND category_id IS ?",
            (session.user_id, topic_id, saved_search_id, source_id, category_id),
        ).fetchone()
        if row is None:
            row = db.execute(
                "INSERT INTO list_feeds (user_id, token, topic_id,"
                " saved_search_id, source_id, category_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
                (
                    session.user_id,
                    new_token(),
                    topic_id,
                    saved_search_id,
                    source_id,
                    category_id,
                    db_time(datetime.now(UTC)),
                ),
            ).fetchone()
        return _find(db, session.user_id, row[0], base_url(request))


@router.post("/{list_feed_id}/address")
async def new_address(
    list_feed_id: ListFeedId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> ListFeed:
    """Gives the feed a new address; the old one stops at once."""
    db = request.app.state.db.writer
    with transaction(db):
        changed = db.execute(
            "UPDATE list_feeds SET token = ? WHERE id = ? AND user_id = ?",
            (new_token(), list_feed_id, session.user_id),
        ).rowcount
        if not changed:
            raise _not_found()
        return _find(db, session.user_id, list_feed_id, base_url(request))


@router.delete("/{list_feed_id}", status_code=204)
async def turn_off(
    list_feed_id: ListFeedId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Stops publishing the list: its address answers 404 from now on."""
    db = request.app.state.db.writer
    with transaction(db):
        deleted = db.execute(
            "DELETE FROM list_feeds WHERE id = ? AND user_id = ?",
            (list_feed_id, session.user_id),
        ).rowcount
    if not deleted:
        raise _not_found()
    return Response(status_code=204)


def new_token() -> str:
    """32 random bytes, in base64url: 43 characters."""
    return secrets.token_urlsafe(32)


def base_url(request: Request) -> str:
    """What Feedora's addresses start with: FEEDORA_PUBLIC_URL, else nothing,
    so they are relative.

    TLS ends at the reverse proxy, which may not say so: the app resolves an
    address against its own origin, and a feed reader against the address it
    fetched, each with the scheme it really uses.
    """
    return request.app.state.config.public_url or ""


def feed_url(base: str, token: str) -> str:
    return f"{base}/feeds/{token}"


# The list's name: a source's own, else its feed's title.
_NAME = "coalesce(t.name, s.name, c.name, o.custom_title, o.title)"
_SELECT = (
    "SELECT f.id, f.token, f.topic_id, f.saved_search_id, f.source_id,"
    f" f.category_id, {_NAME}"
    " FROM list_feeds f LEFT JOIN topics t ON t.id = f.topic_id"
    " LEFT JOIN saved_searches s ON s.id = f.saved_search_id"
    " LEFT JOIN sources o ON o.id = f.source_id"
    " LEFT JOIN categories c ON c.id = f.category_id"
)


def _check_published(db: sqlite3.Connection, source_id: int) -> None:
    """Refuses a source that has a feed of its own: only a page read with
    rules (`web`) gets one from Feedora."""
    [kind] = db.execute(
        "SELECT kind FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    if kind != "web":
        raise Problem(
            422, "not_published", "Only a source read from a page gets a feed here."
        )


def _find(db: sqlite3.Connection, user_id: int, list_feed_id: int, base: str):
    row = db.execute(
        f"{_SELECT} WHERE f.id = ? AND f.user_id = ?", (list_feed_id, user_id)
    ).fetchone()
    return _list_feed(row, base)


def _list_feed(row: tuple, base: str) -> ListFeed:
    list_feed_id, token, topic_id, saved_search_id, source_id, category_id, name = row
    view: ListView = (
        "topic"
        if topic_id
        else "saved"
        if saved_search_id
        else "source"
        if source_id
        else "category"
        if category_id
        else "starred"
    )
    return ListFeed(
        id=list_feed_id,
        view=view,
        list_id=topic_id or saved_search_id or source_id or category_id,
        name=name,
        url=feed_url(base, token),
    )


def _not_found() -> Problem:
    return Problem(404, "not_found", "This feed doesn't exist.")
