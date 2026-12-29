# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /api/items/{id}`: one article as the reader shows it."""

import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora.ai.hn_threads import thread
from feedora.ai.language import output_language
from feedora.ai.summaries import (
    ArticleSummary,
    DiscussionSummary,
    article_summary,
    discussion_summary,
)
from feedora.ai.thread_sites import discussion_link, site_of, threads_of
from feedora.ai.translations import ArticleTranslation, article_translations
from feedora.auth.sessions import SignedIn
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.embeddings.vectors import Vectors
from feedora.highlights.routes import Highlight, article_highlights
from feedora.items.access import Blocked
from feedora.items.hn_text import HackerNews, hacker_news
from feedora.items.markdown import plain_text
from feedora.items.storage import decompress
from feedora.sources.registry import KINDS
from feedora.stories.members import StoryMember, story_members
from feedora.topics.article import ItemTopic, article_topics

router = APIRouter()

# NULL: not extracted yet. See the items table.
ContentFrom = Literal["page", "feed", "fallback", "none", "pdf"]
Feedback = Literal[-1, 1]

# Reading speeds in characters a minute (architecture §10.5): letters and
# digits of languages written with spaces, then Han, kana and Hangul.
_LETTERS_PER_MINUTE = 990
_CJK_PER_MINUTE = 300
_CJK = re.compile(
    "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
    "\U00020000-\U0003134f]"
)


# The kinds whose entry text is the post's own words (architecture §7.4).
_OWN_TEXT = frozenset(kind.name for kind in KINDS if kind.posts_own_text)


class ItemSource(BaseModel):
    id: int
    title: str
    # The discussion of this appearance, such as its Hacker News thread.
    comments_url: str | None
    # The name of the discussion site it is on, such as "Hacker News"; null
    # for a comments link on no site Feedora knows.
    comments_site: str | None
    # Who sent it, for an email of a mail folder; null for other sources.
    sender: str | None = None


class ItemMedia(BaseModel):
    """The article's audio or video file, such as a podcast episode's."""

    url: str
    # Its MIME type, such as "audio/mpeg".
    type: str
    # Its length, when the feed says.
    seconds: int | None


class Item(BaseModel):
    id: int
    title: str
    url: str
    author: str | None
    # As the source dates it, when it does.
    published_at: str | None
    first_seen_at: str
    # The article's date, which the reader shows (as rows do, ItemRow), but for
    # a Hacker News story's (`hacker_news.posted_at`).
    listed_at: str
    # Every appearance, in the order the sources brought it.
    sources: list[ItemSource]
    # The readable text as Markdown; null until extracted, or with no text.
    text: str | None
    content_from: ContentFrom | None
    # Keep article text removed the text: Re-fetch article brings it back.
    text_removed: bool
    # Why the page last read gave no text, or only a part.
    page_blocked: Blocked | None
    # Whether the feed carries a text of its own, which "Use feed text" shows.
    has_feed_text: bool
    # The text is its source's own words read from the feed (an email, a post,
    # a video's description): whole however short, so never "Shortened".
    own_text: bool
    # Whose words the text is, for an article with a Hacker News thread.
    hacker_news: HackerNews | None = None
    # The declared language as a primary subtag, such as "fr".
    lang: str | None
    # Its audio or video file, which the reader plays.
    media: ItemMedia | None
    # The time `text` takes to read, 0 without text.
    expected_seconds: int
    read: bool
    starred: bool
    picked: bool
    feedback: Feedback | None
    # The stored summary with its flags, null before the first one.
    summary: ArticleSummary | None
    # It has a Hacker News thread, which Summarize discussion summarizes.
    has_discussion: bool
    # The stored summary of its Hacker News threads, null before the first one.
    discussion_summary: DiscussionSummary | None
    # Its translations, newest first (ai/translations.py).
    translations: list[ArticleTranslation]
    # Its story's other visible articles, the most similar first.
    story: list[StoryMember]
    # The user's topics it has, by name.
    topics: list[ItemTopic]
    # The user's highlights of its text, in reading order as made.
    highlights: list[Highlight]


@router.get("/items/{item_id}")
async def get_item(
    item_id: RowId,
    request: Request,
    session: SignedIn,
) -> Item:
    """The article, its appearances and the user's state. Reading it changes
    nothing: the reader marks it read with its state action."""
    return find_item(
        request.app.state.db.reader,
        request.app.state.embeddings.vectors,
        session.user_id,
        item_id,
    )


def find_item(
    db: sqlite3.Connection, vectors: Vectors, user_id: int, item_id: int
) -> Item:
    row = db.execute(
        "SELECT i.title, i.url, i.author, i.published_at, i.first_seen_at,"
        " i.listed_at, t.content_md_z, i.content_from,"
        " t.feed_content_z IS NOT NULL, i.lang,"
        " i.text_hash, i.text_removed_at IS NOT NULL, s.read_at IS NOT NULL,"
        " s.starred_at IS NOT NULL, s.feedback, i.page_blocked,"
        " s.picked_at IS NOT NULL,"
        " i.media_url, i.media_type, i.media_seconds, i.page_tries > 0"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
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
        listed_at,
        text_z,
        content_from,
        has_feed_text,
        lang,
        text_hash,
        text_removed,
        read,
        starred,
        feedback,
        page_blocked,
        picked,
        media_url,
        media_type,
        media_seconds,
        page_failed,
    ) = row
    text = decompress(text_z) if text_z is not None else None
    language = output_language(db, user_id)
    detail = summary_detail(db)
    # Once each, a feed can list one article under two entries: the first
    # entry's discussion that has one.
    sources = db.execute(
        "SELECT s.id, coalesce(s.custom_title, s.title), s.kind, s.text_from,"
        " (SELECT c.comments_url FROM item_sources c WHERE c.item_id = a.item_id"
        "  AND c.source_id = s.id AND c.comments_url IS NOT NULL"
        "  ORDER BY c.first_seen_at, c.guid LIMIT 1),"
        " min(a.first_seen_at) AS seen"
        " FROM item_sources a JOIN sources s ON s.id = a.source_id"
        " WHERE a.item_id = ? GROUP BY s.id ORDER BY seen, s.id",
        (item_id,),
    )
    shown = []
    kinds = []
    texts_from = []
    for source_id, source_title, kind, text_from, comments_url, _ in sources:
        shown.append((source_id, source_title, discussion_link(comments_url, url)))
        kinds.append(kind)
        texts_from.append(text_from)
    sender = author if "mail" in kinds else None
    own_kind = bool(kinds) and kinds[0] in _OWN_TEXT
    on_hacker_news = any(link and thread(link) for _, _, link in shown)
    return Item(
        id=item_id,
        title=title,
        url=url,
        author=author,
        published_at=published_at,
        first_seen_at=first_seen_at,
        listed_at=listed_at,
        sources=[
            ItemSource(
                id=source_id,
                title=source_title,
                comments_url=comments_url,
                comments_site=site_of(comments_url) if comments_url else None,
                sender=sender if kind == "mail" else None,
            )
            for (source_id, source_title, comments_url), kind in zip(
                shown, kinds, strict=True
            )
        ],
        text=text,
        content_from=content_from,
        text_removed=bool(text_removed),
        page_blocked=page_blocked,
        has_feed_text=bool(has_feed_text),
        # A saved page has no feed text but its post's.
        own_text=content_from == "feed" and (own_kind or set(kinds) == {"pages"}),
        hacker_news=hacker_news(
            url,
            author,
            published_at,
            text,
            content_from,
            kinds,
            # As the extract loop decides it.
            asks_page=texts_from[0] != "feed" and not (own_kind and has_feed_text),
            page_failed=bool(page_failed),
        )
        if on_hacker_news
        else None,
        lang=lang,
        media=ItemMedia(url=media_url, type=media_type, seconds=media_seconds)
        if media_url
        else None,
        expected_seconds=expected_seconds(text) if text else 0,
        read=bool(read),
        starred=bool(starred),
        picked=bool(picked),
        feedback=feedback,
        summary=article_summary(db, item_id, text_hash, language, detail),
        has_discussion=bool(threads_of(db, item_id)),
        discussion_summary=discussion_summary(db, item_id, language, detail),
        translations=article_translations(db, item_id, text_hash),
        story=story_members(db, user_id, item_id, vectors),
        topics=article_topics(db, user_id, item_id),
        highlights=article_highlights(db, user_id, item_id),
    )


def expected_seconds(markdown: str) -> int:
    """The time the text takes to read: its letters and digits, leaving out link
    and image targets, at the speed of their script."""
    letters = cjk = 0
    for char in plain_text(markdown):
        if not char.isalnum():
            continue
        if _CJK.match(char):
            cjk += 1
        else:
            letters += 1
    return round(60 * (letters / _LETTERS_PER_MINUTE + cjk / _CJK_PER_MINUTE))
