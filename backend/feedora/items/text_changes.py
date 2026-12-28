# SPDX-License-Identifier: AGPL-3.0-only

"""The reader's text changes: "Use feed text" and "Re-fetch article" replace an
article's text, and only when the new one comes. The page a Hacker News post
links to is added after the post's own text instead. The search row, length and
hash follow in the same write; nothing AI-made is made again."""

import json
import sqlite3

from fastapi import APIRouter, Request

from feedora.auth.sessions import Session, SignedIn
from feedora.core.db import transaction
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.embeddings.loop import EMBED_JOB
from feedora.items.extraction import feed_text, fetch_page, page_as_browser
from feedora.items.hn_text import post_and_page
from feedora.items.reader import Item, find_item
from feedora.items.texts import Text, write_text

router = APIRouter()


@router.post("/items/{item_id}/refetch")
async def refetch(
    item_id: RowId,
    request: Request,
    session: SignedIn,
) -> Item:
    """Fetches the article's page again and keeps its text, whatever its
    length. The page a Hacker News post with its own text links to follows that
    text. A page that fails, is a PDF or gives no text changes nothing."""
    state = request.app.state
    url, key, title, feed_z, discussions = _article(state.db.writer, item_id)
    shown = find_item(
        state.db.writer, state.embeddings.vectors, session.user_id, item_id
    ).hacker_news
    as_browser = page_as_browser(state.db.writer, item_id, url)
    page = await fetch_page(state.fetcher, item_id, url, as_browser)
    if page is None or not page.markdown:
        raise Problem(502, "page_unavailable", "The page gave no text.")
    markdown = page.markdown
    if shown and (shown.text == "both" or (shown.text == "post" and shown.link)):
        post = await feed_text(item_id, url, feed_z, discussions)
        if post:
            markdown = post_and_page(post, markdown, title, url)
    return _write(
        request,
        session,
        item_id,
        key,
        title,
        Text(
            "page",
            markdown,
            page.lang,
            blocked=page.blocked,
            published_at=page.published_at,
            picture=page.picture,
        ),
    )


@router.post("/items/{item_id}/use-feed-text")
async def use_feed_text(
    item_id: RowId,
    request: Request,
    session: SignedIn,
) -> Item:
    """Shows the text the feed carries instead of the page's."""
    url, key, title, feed_z, discussions = _article(
        request.app.state.db.writer, item_id
    )
    markdown = await feed_text(item_id, url, feed_z, discussions)
    if not markdown:
        raise Problem(422, "no_feed_text", "The feed carries no text for it.")
    return _write(request, session, item_id, key, title, Text("feed", markdown))


def _article(
    db: sqlite3.Connection, item_id: int
) -> tuple[str, str, str, bytes | None, list[str]]:
    """The article's address, URL key, title, feed text and discussions."""
    row = db.execute(
        "SELECT i.url, i.url_key, i.title, t.feed_content_z,"
        " (SELECT json_group_array(a.comments_url) FROM item_sources a"
        "  WHERE a.item_id = i.id AND a.comments_url IS NOT NULL)"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    *article, comments = row
    return (*article, json.loads(comments))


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
