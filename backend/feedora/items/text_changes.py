"""The reader's text changes: "Use feed text" and "Re-fetch article" replace an
article's text, and only when the new one comes. The search row, length and
hash follow in the same write; nothing AI-made is made again."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.core.problems import Problem
from feedora.embeddings.loop import EMBED_JOB
from feedora.items.extraction import (
    Text,
    feed_text,
    fetch_page,
    page_as_browser,
    write_text,
)
from feedora.items.reader import Item, ItemId, find_item

router = APIRouter()


@router.post("/items/{item_id}/refetch")
async def refetch(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Item:
    """Fetches the article's page again and keeps its text, whatever its
    length. A page that fails, is a PDF or gives no text changes nothing."""
    state = request.app.state
    url, key, title, _ = _article(state.db.writer, item_id)
    as_browser = page_as_browser(state.db.writer, item_id, url)
    page = await fetch_page(state.fetcher, item_id, url, as_browser)
    if page is None or not page.markdown:
        raise Problem(502, "page_unavailable", "The page gave no text.")
    return _write(
        request,
        session,
        item_id,
        key,
        title,
        Text(
            "page",
            page.markdown,
            page.lang,
            blocked=page.blocked,
            published_at=page.published_at,
            picture=page.picture,
        ),
    )


@router.post("/items/{item_id}/use-feed-text")
async def use_feed_text(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Item:
    """Shows the text the feed carries instead of the page's."""
    url, key, title, feed_z = _article(request.app.state.db.writer, item_id)
    markdown = await feed_text(item_id, url, feed_z)
    if not markdown:
        raise Problem(422, "no_feed_text", "The feed carries no text for it.")
    return _write(request, session, item_id, key, title, Text("feed", markdown))


def _article(
    db: sqlite3.Connection, item_id: int
) -> tuple[str, str, str, bytes | None]:
    """The article's address, URL key, title and feed text."""
    row = db.execute(
        "SELECT i.url, i.url_key, i.title, t.feed_content_z"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    return row


def _write(
    request: Request, session: Session, item_id: int, key: str, title: str, text: Text
) -> Item:
    db = request.app.state.db.writer
    with transaction(db):
        if not write_text(db, item_id, title, text, pending_only=False, key=key):
            # Deleted with its source while the page was fetched, its id
            # perhaps another article's since.
            raise Problem(404, "not_found", "This article doesn't exist.")
        item = find_item(
            db, request.app.state.embeddings.vectors, session.user_id, item_id
        )
    request.app.state.jobs.wake(EMBED_JOB)
    return item
