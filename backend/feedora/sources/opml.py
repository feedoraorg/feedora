# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/opml`: import sources from an OPML file, and export them all as one.

Import takes each feed's `xmlUrl` as if it were pasted, so a page URL finds its
feed and an HN URL its search; a feed's folder is its category, and its name
in the file is kept. Export writes plain OPML 2.0, each category a folder,
which Feedora and other readers import back. It keeps the full URLs,
credentials included, so that the sources still work once imported.
"""

import asyncio
import html
import logging
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import NoReturn
from xml.parsers import expat

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from feedora.auth.sessions import SignedIn
from feedora.core.db import transaction
from feedora.core.http import mask_url
from feedora.core.limits import LARGE_BODY_BYTES
from feedora.core.problems import Problem
from feedora.core.settings import app_time_zone
from feedora.items.storage import one_line
from feedora.sources import categories
from feedora.sources.categories import MAX_NAME_LENGTH
from feedora.sources.kinds import Feed, FeedLink, SourceKind, is_web, key_of
from feedora.sources.mail import MAIL
from feedora.sources.registry import BY_NAME
from feedora.sources.routes import (
    MAX_TITLE_LENGTH,
    MAX_URL_LENGTH,
    Source,
    discover,
    load_sources,
    store_source,
)

router = APIRouter(prefix="/opml")
log = logging.getLogger(__name__)

# Far more than the OPML of hundreds of feeds; a bound on what is read.
MAX_OPML_LENGTH = 2_000_000
# Each is fetched once, 8 at a time, while the request waits.
MAX_FEEDS = 500
MEDIA_TYPE = "text/x-opml"
# The characters XML 1.0 can't hold, which a feed's title may carry.
NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


# The outline types of the pages FreshRSS reads with rules of its own, such as
# `HTML+XPath` and `JSON+DotNotation`.
PAGE_RULES = re.compile(r"\+(?:XPath|Dot)", re.IGNORECASE)


@dataclass(frozen=True)
class Outline:
    """A feed of the file."""

    url: str
    # Its category's name, empty for none.
    category: str = ""
    # Its name in the other reader, empty when the file gives none.
    name: str = ""
    # Whether the other reader reads the page with rules of its own.
    page_rules: bool = False


class OpmlFile(BaseModel):
    # The file's text.
    opml: str = Field(max_length=MAX_OPML_LENGTH)


class ImportFailure(BaseModel):
    # Masked, as in problems.
    url: str
    # A problem code, as Add would answer, e.g. `source_unreachable` or
    # `source_refused`.
    code: str
    detail: str
    # The supported site a refused address is on, as in problems.
    site: str | None


class ImportSummary(BaseModel):
    # The new sources, in the file's order.
    added: list[Source]
    # The feeds that are sources already, or listed once more in the file.
    skipped: int
    failed: list[ImportFailure]


@router.post("", max_body_size=LARGE_BODY_BYTES)
async def import_opml(
    body: OpmlFile,
    request: Request,
    session: SignedIn,
) -> ImportSummary:
    """Add each feed of the file as if its URL were pasted. Feeds are checked
    at once, each by the same fetch as Add, and stored together at the end."""
    listed = feed_outlines(body.opml)
    # A feed in several folders goes in the first.
    times = Counter(outline.url for outline in listed)
    by_url: dict[str, Outline] = {}
    for outline in listed:
        by_url.setdefault(outline.url, outline)
    outlines = list(by_url.values())
    if len(outlines) > MAX_FEEDS:
        raise Problem(
            422, "too_many_feeds", f"An OPML file can hold {MAX_FEEDS} feeds at most."
        )
    found = await asyncio.gather(*(_discover(request, outline) for outline in outlines))
    db = request.app.state.db.writer
    added: list[int] = []
    skipped = 0
    failed: list[ImportFailure] = []
    # No await from here: two URLs of the file may lead to the same feed, and
    # another request may have added it meanwhile, so each is checked again.
    with transaction(db):
        keys = _source_keys(db)
        for outline, result in zip(outlines, found, strict=True):
            try:
                kind, feed = _source_of(result)
                key = (kind.name, kind.source_key(feed.url))
                if key in keys:
                    skipped += times[outline.url]
                    continue
                keys.add(key)
                source_id = store_source(db, request.app.state.secrets, kind, feed)
                # A source already there keeps its own name and category.
                if outline.name not in ("", feed.title):
                    db.execute(
                        "UPDATE sources SET custom_title = ? WHERE id = ?",
                        (outline.name, source_id),
                    )
                if outline.category:
                    categories.assign(db, source_id, outline.category)
                added.append(source_id)
                skipped += times[outline.url] - 1
            except Problem as problem:
                if problem.code == "source_exists":
                    skipped += times[outline.url]
                else:
                    failed.append(
                        ImportFailure(
                            url=mask_url(outline.url),
                            code=problem.code,
                            detail=problem.detail,
                            site=problem.site,
                        )
                    )
    if added:
        request.app.state.fetch_job.wake()
        request.app.state.icon_job.wake()
    log.info(
        "OPML imported",
        extra={
            "fields": {"added": len(added), "skipped": skipped, "failed": len(failed)}
        },
    )
    by_id = {source.id: source for source in load_sources(db, session.user_id)}
    return ImportSummary(
        added=[by_id[id] for id in added], skipped=skipped, failed=failed
    )


@router.get(
    "",
    response_class=Response,
    responses={200: {"content": {MEDIA_TYPE: {}}, "description": "The sources."}},
)
async def export_opml(request: Request) -> Response:
    """Every source, by name, as plain OPML 2.0 with full URLs: the sources of
    each category, by name, in a folder named after it, then the others. Saved
    pages is no feed, so it is left out, and so are the pages read with rules,
    which another reader couldn't read, and the mail folders, whose addresses
    hold a password."""
    rows = request.app.state.db.reader.execute(
        "SELECT s.url, coalesce(s.custom_title, s.title), c.id, c.name"
        " FROM sources s LEFT JOIN categories c ON c.id = s.category_id"
        " WHERE s.kind NOT IN ('pages', 'web', 'mail')"
        " ORDER BY c.id IS NULL, c.name COLLATE NOCASE, c.id,"
        " coalesce(s.custom_title, s.title) COLLATE NOCASE, s.id"
    )
    now = datetime.now(UTC)
    opml = ET.Element("opml", version="2.0")
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "Feedora sources"
    ET.SubElement(head, "dateCreated").text = format_datetime(now, usegmt=True)
    feeds = ET.SubElement(opml, "body")
    folders: dict[int, ET.Element] = {}
    for url, title, category_id, category in rows:
        title = NOT_XML.sub("", title)
        parent = feeds
        if category_id is not None:
            if category_id not in folders:
                name = NOT_XML.sub("", category)
                folders[category_id] = ET.SubElement(
                    feeds, "outline", text=name, title=name
                )
            parent = folders[category_id]
        ET.SubElement(
            parent,
            "outline",
            type="rss",
            text=title,
            title=title,
            xmlUrl=NOT_XML.sub("", url),
        )
    ET.indent(opml)
    state = request.app.state
    tz = app_time_zone(state.db.reader, state.config)
    date = now.astimezone(tz).date().isoformat()
    return Response(
        ET.tostring(opml, encoding="utf-8", xml_declaration=True) + b"\n",
        media_type=MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="feedora-{date}.opml"'},
    )


# A bare `&`, an entity XML has no name for (`&nbsp;`) or a character's number.
_AMPERSAND = re.compile(
    r"&(?!(?:amp|lt|gt|quot|apos);)"
    r"(?:#(?P<number>[0-9]{1,9}|[xX][0-9a-fA-F]{1,8});|\w+;)?"
)
# Where a bare `<` can be: in a tag's values, or before no name in a text.
# Comments and CDATA sections hold any.
_LESS_THAN = re.compile(
    r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)"
    r"|(?P<tag><[\w:.-]++(?:\s++[\w:.-]++\s*+=\s*+(?:\"[^\"]*+\"|'[^']*+'))++)"
    r"|(?P<bare><(?![\w:/!?]))",
    re.DOTALL,
)


def _well_formed(text: str) -> str:
    """The file's text without what stops an XML parser but is plain to read:
    other readers write bare `&`s and `<`s, HTML's entities and control
    characters, as such or by their numbers."""

    def ampersand(match: re.Match[str]) -> str:
        if number := match["number"]:
            code = int(number[1:], 16) if number[0] in "xX" else int(number)
            is_xml = 0 < code <= sys.maxunicode and not (
                0xD800 <= code <= 0xDFFF or NOT_XML.match(chr(code))
            )
            return f"&#{code};" if is_xml else ""
        return html.escape(html.unescape(match[0]))

    def less_than(match: re.Match[str]) -> str:
        if match["bare"]:
            return "&lt;"
        tag = match["tag"]
        return f"<{tag[1:].replace('<', '&lt;')}" if tag else match[0]

    text = _AMPERSAND.sub(ampersand, NOT_XML.sub("", text))
    return _LESS_THAN.sub(less_than, text).lstrip("\ufeff \t\r\n")


def feed_outlines(text: str) -> list[Outline]:
    """Each outline with an `xmlUrl`, at any depth, in order. Its category is
    the name of its nearest enclosing outline without one: its `text` else its
    `title`, trimmed and cut to a category's length. What `isComment` marks is
    left out, with all it holds, as OPML asks. Raises the `not_opml` problem
    for a file that isn't OPML."""
    feeds: list[Outline] = []
    root: list[str] = []
    # Each open outline's folder name, None for a feed's.
    folders: list[str | None] = []
    # How many of the open outlines are in a commented one, itself included.
    commented = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal commented
        if not root:
            root.append(name)
        if name != "outline":
            return
        # Some readers write `xmlurl` or `xmlURL`.
        given = {key.lower(): value.strip() for key, value in attributes.items()}
        if commented or given.get("iscomment", "").lower() == "true":
            commented += 1
        url = given.get("xmlurl", "")
        label = given.get("text") or given.get("title", "")
        if not url:
            folders.append(label[:MAX_NAME_LENGTH].strip())
            return
        folders.append(None)
        if commented:
            return
        feeds.append(
            Outline(
                url,
                next((f for f in reversed(folders) if f is not None), ""),
                # An address stands for a name the other reader didn't have.
                "" if is_web(label) else one_line(label)[:MAX_TITLE_LENGTH].strip(),
                PAGE_RULES.search(given.get("type", "")) is not None,
            )
        )

    def end(name: str) -> None:
        nonlocal commented
        if name == "outline":
            folders.pop()
            commented = max(commented - 1, 0)

    def refuse_entities(*_: object) -> NoReturn:
        # Entities could make a small file expand into gigabytes.
        raise ValueError("entity declarations are not allowed")

    # The text is decoded already, whatever encoding the file declares.
    parser = expat.ParserCreate(encoding="UTF-8")
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.EntityDeclHandler = refuse_entities
    parser.UnparsedEntityDeclHandler = refuse_entities
    try:
        parser.Parse(_well_formed(text), True)
    except (expat.ExpatError, ValueError) as error:
        raise _not_opml() from error
    if root != ["opml"]:
        raise _not_opml()
    return feeds


def _source_keys(db: sqlite3.Connection) -> set[tuple[str, str]]:
    """The kind and key of every source read from a URL, as routes compare them
    on Add, read once for the whole file. Saved pages has none."""
    keys = set()
    rows = db.execute("SELECT kind, url, source_key FROM sources WHERE kind != 'pages'")
    for kind_name, url, stored in rows:
        # Computed for a source without one: a URL that maps to no source.
        if key := stored or key_of(BY_NAME[kind_name], url):
            keys.add((kind_name, key))
    return keys


def _not_opml() -> Problem:
    return Problem(422, "not_opml", "This file isn't an OPML file.")


async def _discover(
    request: Request, outline: Outline
) -> tuple[SourceKind, Feed] | list[FeedLink] | Problem:
    url = outline.url
    # Its feed, if the page links one, is another list than the rules gave.
    if outline.page_rules:
        return Problem(
            422, "page_rules", "Another reader read this page with its own rules."
        )
    if len(url) > MAX_URL_LENGTH:
        return Problem(422, "unsupported_url", "This address is too long.")
    # OPML has no mail folders: a file that names one is no reader's export.
    if MAIL.accepts(url):
        return Problem(422, "unsupported_url", "Add a mail folder with Add source.")
    try:
        return await discover(request, url)
    except Problem as problem:
        return problem


def _source_of(
    result: tuple[SourceKind, Feed] | list[FeedLink] | Problem,
) -> tuple[SourceKind, Feed]:
    """The source to add, else raises the problem Add would answer."""
    if isinstance(result, Problem):
        raise result
    if isinstance(result, list):
        raise Problem(
            422, "several_feeds", "This page links to several feeds: add one."
        )
    return result
