"""`GET /api/items/{id}`: one article as the reader shows it."""

import re
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem
from feedora.items.listing import MAX_ID
from feedora.items.storage import decompress

router = APIRouter()

ItemId = Annotated[int, Path(ge=1, le=MAX_ID)]
# NULL: not extracted yet. See the items table.
ContentFrom = Literal["page", "feed", "fallback", "none", "pdf"]
Feedback = Literal[-1, 1]

# The target of a Markdown link or image, which is no word of the text.
_LINK_TARGET = re.compile(r"\]\([^)]*\)")
_WORD = re.compile(r"\w")


class ItemSource(BaseModel):
    id: int
    title: str
    # The discussion of this appearance, such as its Hacker News thread.
    comments_url: str | None


class Item(BaseModel):
    id: int
    title: str
    url: str
    author: str | None
    # As the source dates it, when it does.
    published_at: str | None
    first_seen_at: str
    # Every appearance, in the order the sources brought it.
    sources: list[ItemSource]
    # The readable text as Markdown; null until extracted, or with no text.
    text: str | None
    content_from: ContentFrom | None
    # Whether the feed carries a text of its own, which "Use feed text" shows.
    has_feed_text: bool
    # The declared language as a primary subtag, such as "fr".
    lang: str | None
    # Of `text`, for the reading time.
    word_count: int
    read: bool
    starred: bool
    feedback: Feedback | None


@router.get("/items/{item_id}")
async def get_item(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Item:
    """The article, its appearances and the user's state. Reading it changes
    nothing: the reader marks it read with its state action."""
    return find_item(request.app.state.db.reader, session.user_id, item_id)


def find_item(db: sqlite3.Connection, user_id: int, item_id: int) -> Item:
    row = db.execute(
        "SELECT i.title, i.url, i.author, i.published_at, i.first_seen_at,"
        " i.content_md_z, i.content_from, i.feed_content_z IS NOT NULL, i.lang,"
        " s.read_at IS NOT NULL, s.starred_at IS NOT NULL, s.feedback"
        " FROM items i"
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = ?"
        " WHERE i.id = ?",
        (user_id, item_id),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    (
        title,
        url,
        author,
        published_at,
        first_seen_at,
        text_z,
        content_from,
        has_feed_text,
        lang,
        read,
        starred,
        feedback,
    ) = row
    text = decompress(text_z) if text_z is not None else None
    sources = db.execute(
        "SELECT s.id, coalesce(s.custom_title, s.title), a.comments_url"
        " FROM item_sources a JOIN sources s ON s.id = a.source_id"
        " WHERE a.item_id = ? ORDER BY a.first_seen_at, s.id",
        (item_id,),
    )
    return Item(
        id=item_id,
        title=title,
        url=url,
        author=author,
        published_at=published_at,
        first_seen_at=first_seen_at,
        sources=[
            ItemSource(id=source_id, title=source_title, comments_url=comments_url)
            for source_id, source_title, comments_url in sources
        ],
        text=text,
        content_from=content_from,
        has_feed_text=bool(has_feed_text),
        lang=lang,
        word_count=count_words(text) if text else 0,
        read=bool(read),
        starred=bool(starred),
        feedback=feedback,
    )


def count_words(markdown: str) -> int:
    """Words as separated by white space, leaving out link and image targets and
    Markdown's marks (`#`, `-`, `>`, `|`…)."""
    return sum(
        1 for word in _LINK_TARGET.sub("]", markdown).split() if _WORD.search(word)
    )
