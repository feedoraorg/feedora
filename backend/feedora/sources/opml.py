"""`/api/opml`: import sources from an OPML file, and export them all as one.

Import takes each feed's `xmlUrl` as if it were pasted, so a page URL finds its
feed and an HN URL its search; folders are ignored. Export writes plain OPML
2.0, which Feedora and other readers import back. It keeps the full URLs,
credentials included, so that the sources still work once imported.
"""

import asyncio
import logging
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Annotated, NoReturn
from xml.parsers import expat

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.core.http import mask_url
from feedora.core.problems import Problem
from feedora.core.settings import app_time_zone
from feedora.sources.kinds import Feed, FeedLink, SourceError, SourceKind
from feedora.sources.registry import BY_NAME
from feedora.sources.routes import (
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
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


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


class ImportSummary(BaseModel):
    # The new sources, in the file's order.
    added: list[Source]
    # The feeds that are sources already, or are twice in the file.
    skipped: int
    failed: list[ImportFailure]


@router.post("")
async def import_opml(
    body: OpmlFile,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> ImportSummary:
    """Add each feed of the file as if its URL were pasted. Feeds are checked
    at once, each by the same fetch as Add, and stored together at the end."""
    urls = feed_urls(body.opml)
    if len(urls) > MAX_FEEDS:
        raise Problem(
            422, "too_many_feeds", f"An OPML file can hold {MAX_FEEDS} feeds at most."
        )
    found = await asyncio.gather(*(_discover(request, url) for url in urls))
    db = request.app.state.db.writer
    added: list[int] = []
    skipped = 0
    failed: list[ImportFailure] = []
    # No await from here: two URLs of the file may lead to the same feed, and
    # another request may have added it meanwhile, so each is checked again.
    with transaction(db):
        keys = _source_keys(db)
        for url, result in zip(urls, found, strict=True):
            try:
                kind, feed = _source_of(result)
                key = (kind.name, kind.source_key(feed.url))
                if key in keys:
                    skipped += 1
                    continue
                keys.add(key)
                added.append(store_source(db, kind, feed))
            except Problem as problem:
                if problem.code == "source_exists":
                    skipped += 1
                else:
                    failed.append(
                        ImportFailure(
                            url=mask_url(url), code=problem.code, detail=problem.detail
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
    """Every source, by name, as plain OPML 2.0 with full URLs. Saved pages is
    no feed, so it is left out, and so are the pages read with rules, which
    another reader couldn't read."""
    rows = request.app.state.db.reader.execute(
        "SELECT kind, url, coalesce(custom_title, title) FROM sources"
        " WHERE kind NOT IN ('pages', 'web')"
        " ORDER BY coalesce(custom_title, title) COLLATE NOCASE, id"
    )
    now = datetime.now(UTC)
    opml = ET.Element("opml", version="2.0")
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "Feedora sources"
    ET.SubElement(head, "dateCreated").text = format_datetime(now, usegmt=True)
    feeds = ET.SubElement(opml, "body")
    for kind, url, title in rows:
        title = _NOT_XML.sub("", title)
        ET.SubElement(
            feeds,
            "outline",
            type="rss",
            text=title,
            title=title,
            xmlUrl=_NOT_XML.sub("", BY_NAME[kind].opml_url(url)),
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


def feed_urls(text: str) -> list[str]:
    """The `xmlUrl` of each outline, at any depth, once each and in order.
    Raises the `not_opml` problem for a file that isn't OPML."""
    urls: dict[str, None] = {}
    root: list[str] = []

    def start(name: str, attributes: dict[str, str]) -> None:
        if not root:
            root.append(name)
        if name == "outline" and (url := attributes.get("xmlUrl", "").strip()):
            urls[url] = None

    def refuse_entities(*_: object) -> NoReturn:
        # Entities could make a small file expand into gigabytes.
        raise ValueError("entity declarations are not allowed")

    # The text is decoded already, whatever encoding the file declares.
    parser = expat.ParserCreate(encoding="UTF-8")
    parser.StartElementHandler = start
    parser.EntityDeclHandler = refuse_entities
    parser.UnparsedEntityDeclHandler = refuse_entities
    try:
        parser.Parse(text, True)
    except (expat.ExpatError, ValueError) as error:
        raise _not_opml() from error
    if root != ["opml"]:
        raise _not_opml()
    return list(urls)


def _source_keys(db: sqlite3.Connection) -> set[tuple[str, str]]:
    """The kind and key of every source read from a URL, as routes compare them
    on Add, computed once for the whole file. Saved pages has none."""
    keys = set()
    rows = db.execute("SELECT kind, url FROM sources WHERE kind != 'pages'")
    for kind_name, url in rows:
        try:
            keys.add((kind_name, BY_NAME[kind_name].source_key(url)))
        except SourceError:
            # A stored URL that no longer maps to a source, after an update.
            continue
    return keys


def _not_opml() -> Problem:
    return Problem(422, "not_opml", "This file isn't an OPML file.")


async def _discover(
    request: Request, url: str
) -> tuple[SourceKind, Feed] | list[FeedLink] | Problem:
    if len(url) > MAX_URL_LENGTH:
        return Problem(422, "unsupported_url", "This address is too long.")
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
