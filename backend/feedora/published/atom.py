# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /feeds/<token>`: a published list as an Atom 1.0 feed (architecture
§13). It needs no session: the token in the address is the key. It reads
nothing but the list it names, with the list's own query."""

import hashlib
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Header, Request, Response

from feedora.ai.language import output_language
from feedora.ai.tasks.articles import SUMMARY
from feedora.ai.tasks.base import source_name
from feedora.core.problems import Problem
from feedora.items.listing import (
    ItemRow,
    Listing,
    ListOrder,
    View,
    check_view,
    find_page,
)
from feedora.items.urls import MAIL_SCHEME
from feedora.published.addresses import base_url, feed_url
from feedora.sources.opml import NOT_XML

router = APIRouter()

MEDIA_TYPE = "application/atom+xml"
ATOM = "http://www.w3.org/2005/Atom"
# Feed readers poll; the list changes at most each fetch.
CACHE = "private, max-age=900"
# What a token can be: 43 base64url characters (`new_token`).
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# The year of the feed ids' tag URIs: fixed, so the ids never change.
TAG_YEAR = 2026


@dataclass(frozen=True)
class Entry:
    row: ItemRow
    author: str | None
    # The TL;DR of its summary in the output language, if it has one.
    tldr: str | None


@dataclass(frozen=True)
class Feed:
    id: int
    # Its list's name: the topic's, saved search's, source's or category's, or
    # Starred's in the feed's language.
    name: str
    # The list's path in the app.
    path: str
    created_at: str
    entries: list[Entry]


@router.api_route(
    "/feeds/{token}",
    methods=["GET", "HEAD"],
    response_class=Response,
    responses={200: {"content": {MEDIA_TYPE: {}}, "description": "The feed."}},
    include_in_schema=False,
)
async def feed(
    token: str,
    request: Request,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """The list's 50 newest articles, as the list shows them."""
    if not _TOKEN.fullmatch(token):
        raise _not_found()
    found = await request.app.state.db.reads.run(_read, token)
    if found is None:
        raise _not_found()
    base = base_url(request)
    host = urlsplit(base).hostname if base else request.url.hostname
    body = document(found, base, host or "localhost", feed_url(base, token))
    etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {"ETag": etag, "Cache-Control": CACHE, "X-Robots-Tag": "noindex"}
    if if_none_match and etag in _tags(if_none_match):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=f"{MEDIA_TYPE}; charset=utf-8", headers=headers)


def _read(db: sqlite3.Connection, token: str) -> Feed | None:
    """The feed of `token`, on a read thread: all its reads on one snapshot."""
    row = db.execute(
        "SELECT f.id, f.user_id, f.topic_id, f.saved_search_id, f.source_id,"
        " f.category_id, f.created_at,"
        " coalesce(t.name, s.name, c.name, o.custom_title, o.title)"
        " FROM list_feeds f LEFT JOIN topics t ON t.id = f.topic_id"
        " LEFT JOIN saved_searches s ON s.id = f.saved_search_id"
        " LEFT JOIN sources o ON o.id = f.source_id"
        " LEFT JOIN categories c ON c.id = f.category_id"
        " WHERE f.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        return None
    feed_id, user_id, topic_id, saved_search_id, source_id, category_id = row[:6]
    created_at, name = row[6:]
    if category_id:
        view, list_id, path = View.CATEGORY, category_id, f"/category/{category_id}"
    elif source_id:
        view, list_id, path = View.SOURCE, source_id, f"/source/{source_id}"
    elif topic_id:
        view, list_id, path = View.TOPIC, topic_id, f"/topic/{topic_id}"
    elif saved_search_id:
        view, list_id, path = View.SAVED, saved_search_id, f"/saved/{saved_search_id}"
    else:
        view, list_id, path = View.STARRED, None, "/starred"
    scope = check_view(db, user_id, view, list_id)
    page = find_page(db, Listing(user_id, view, scope), ListOrder.NEWEST, None)
    language = output_language(db, user_id).tag
    extras = {
        item_id: (author, text if lang == language else None)
        for item_id, author, text, lang in db.execute(
            "SELECT i.id, i.author, s.text, s.lang FROM items i"
            " LEFT JOIN summaries s ON s.item_id = i.id AND s.kind = 'article'"
            " WHERE i.id IN (SELECT value FROM json_each(?))",
            (json.dumps([item.id for item in page.items]),),
        )
    }
    entries = []
    for item in page.items:
        author, summary = extras.get(item.id, (None, None))
        tldr = SUMMARY.parse(summary).tldr if summary else None
        entries.append(Entry(item, author, tldr))
    return Feed(feed_id, name or starred_name(language), path, created_at, entries)


# Starred's name in the interface's catalogs, for its feed's title in the
# feed's language, the AI output language.
STARRED = {
    "ar": "المفضلة",
    "cs": "Oblíbené",
    "de": "Favoriten",
    "en": "Starred",
    "es": "Favoritos",
    "fr": "Favoris",
    "hi": "पसंदीदा",
    "id": "Favorit",
    "it": "Preferiti",
    "ja": "お気に入り",
    "ko": "즐겨찾기",
    "nl": "Favorieten",
    "pl": "Ulubione",
    "pt": "Favoritos",
    "ru": "Избранное",
    "sv": "Favoriter",
    "tr": "Favoriler",
    "vi": "Yêu thích",
    "zh-Hans": "收藏",
    "zh-Hant": "收藏",
}
_TRADITIONAL = {"Hant", "TW", "HK", "MO"}


def starred_name(tag: str) -> str:
    """Starred in the language `tag` names, by its primary language (and
    script, for Chinese: `zh-TW` is Traditional), else in English."""
    language, *rest = tag.split("-")
    if language == "zh":
        language = "zh-Hant" if _TRADITIONAL.intersection(rest) else "zh-Hans"
    return STARRED.get(language, STARRED["en"])


def document(feed: Feed, base: str, host: str, self_url: str) -> bytes:
    """The Atom document, its links on `base` (empty: relative, resolved
    against the address the reader fetched) and its id on `host`. Built only
    from these, so the same feed gives the same bytes, which the ETag hashes."""
    root = ET.Element("feed", xmlns=ATOM)
    # With its creation time: a feed turned off and on again may get the id
    # of another that was deleted.
    _text(root, "id", f"tag:{host},{TAG_YEAR}:feed/{feed.id}/{feed.created_at}")
    _text(root, "title", f"{feed.name} · Feedora")
    dates = [_date(entry.row) for entry in feed.entries]
    _text(root, "updated", max(dates, default=feed.created_at))
    ET.SubElement(root, "link", rel="self", href=self_url)
    ET.SubElement(
        root, "link", rel="alternate", type="text/html", href=base + feed.path
    )
    # Atom needs an author for every entry; the feed's stands in for those
    # without one.
    _text(ET.SubElement(root, "author"), "name", "Feedora")
    _text(root, "generator", "Feedora")
    for entry, updated in zip(feed.entries, dates, strict=True):
        item = entry.row
        element = ET.SubElement(root, "entry")
        in_app = f"{base}{feed.path}/item/{item.id}"
        # Its address, which no other article has: an item id can be given
        # again once its article is deleted. An email's holds its Message-ID,
        # which opens nothing in a feed reader: its hash stands in for it,
        # under the project's own domain, so that Feedora can change address
        # without its emails coming back as new.
        if item.url.startswith(MAIL_SCHEME):
            digest = hashlib.sha256(item.url.encode()).hexdigest()[:32]
            _text(element, "id", f"tag:feedora.org,{TAG_YEAR}:email/{digest}")
            _text(element, "title", item.title)
            ET.SubElement(
                element, "link", rel="alternate", type="text/html", href=in_app
            )
        else:
            _text(element, "id", item.url)
            _text(element, "title", item.title)
            ET.SubElement(element, "link", rel="alternate", href=_clean(item.url))
            ET.SubElement(
                element,
                "link",
                rel="related",
                type="text/html",
                title="Feedora",
                href=in_app,
            )
        if item.published_at:
            _text(element, "published", item.published_at)
        _text(element, "updated", updated)
        if entry.author:
            _text(ET.SubElement(element, "author"), "name", entry.author)
        for source in item.sources:
            ET.SubElement(element, "category", term=_clean(source_name(source.title)))
        if entry.tldr:
            _text(element, "summary", entry.tldr).set("type", "text")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def _date(row: ItemRow) -> str:
    """The date the list's row shows: the publisher's, else the arrival."""
    return row.published_at or row.first_seen_at


def _text(parent: ET.Element, tag: str, text: str) -> ET.Element:
    element = ET.SubElement(parent, tag)
    element.text = _clean(text)
    return element


def _clean(text: str) -> str:
    return NOT_XML.sub("", text)


def _tags(if_none_match: str) -> set[str]:
    """The entity tags of an If-None-Match header, weak ones as strong."""
    return {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}


def _not_found() -> Problem:
    return Problem(404, "not_found", "This feed doesn't exist.")
