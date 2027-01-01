# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/sources`: preview a pasted URL, add it as a source, list the sources,
fetch them now, change and delete them.

Preview and add run the same kind detection and one fetch. Nothing is stored
before Add, and Add stores no articles: the fetch loop takes a new source first,
and its first fetch imports what the feed holds then, through the filters. A new
URL for a source is checked by the same fetch, and keeps its articles and name.
"""

import hashlib
import logging
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Literal, LiteralString, NamedTuple

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import State

from feedora.ai.thread_sites import NoPost
from feedora.auth.sessions import SignedIn
from feedora.browser.webdriver import Availability, BrowserError
from feedora.core.db import db_time, snapshot, transaction
from feedora.core.http import MASK, FetchError, mask_url
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.core.secrets import Secrets, clear_secret_change
from feedora.core.settings import AUTO_SUMMARY_JOB
from feedora.filters.rules import Scope
from feedora.items.storage import Entry
from feedora.pages.saving import KIND as PAGES
from feedora.sources import categories, web
from feedora.sources.categories import CategoryName
from feedora.sources.fetching import same_source, schedule_now
from feedora.sources.icons import preview_icon
from feedora.sources.kinds import (
    SOURCE_ORDER,
    Feed,
    FeedLink,
    FetchedKind,
    IsThread,
    MailLoginRefused,
    MailNoFolder,
    NeedsBrowser,
    SiteTurnedOff,
    SourceError,
    SourceKind,
    SourceRefused,
    SourceUnreachable,
    StoredKind,
    UnsupportedUrl,
    key_of,
    with_scheme,
)
from feedora.sources.mail import LOGIN_REFUSED, stored_address
from feedora.sources.registry import (
    BY_NAME,
    is_turned_off,
    kind_for,
    turned_off,
    turned_off_at,
)
from feedora.sources.supported import site_of_kind

router = APIRouter(prefix="/sources")
HEADLINES = 5
# How long Preview and Add wait for the browser, held by another page.
BROWSER_WAIT = 30.0
# Longer than any feed address; a bound on what is read.
MAX_URL_LENGTH = 4096
# As feed titles are cut.
MAX_TITLE_LENGTH = 300

# The policy of a served icon, in place of the app's.
ICON_POLICY = (
    "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
)

SourceStatus = Literal["active", "paused", "gone"]
TextFrom = Literal["page", "feed"]

log = logging.getLogger(__name__)


class Pasted(BaseModel):
    url: str = Field(max_length=MAX_URL_LENGTH)


class ToPreview(Pasted):
    # The source being given a new URL, which may read the same feed already.
    source_id: RowId | None = None


class Headline(BaseModel):
    title: str
    url: str
    published_at: str | None


class SourcePreview(BaseModel):
    # Never `web`: a pasted address gives no page read with rules.
    kind: FetchedKind
    # The URL to add: the feed found, which for a page differs from the one
    # pasted. Unmasked, as it echoes the user's own input.
    url: str
    title: str
    # The feed's own icon, else null: the frontend shows `default_icon`.
    icon_url: str | None
    default_icon: str
    # The newest entries, newest first.
    headlines: list[Headline]


class FeedChoice(BaseModel):
    url: str
    title: str | None


class Preview(BaseModel):
    # One of the two is set: the source, or the feeds of a page that links to
    # several, to pick from and preview in turn.
    source: SourcePreview | None
    feeds: list[FeedChoice]


class PageRules(BaseModel):
    """The rules a `web` source reads its page with."""

    # The model that wrote them, and when.
    model: str
    written_at: str
    # Since when the page gives no article, once that shows it changed.
    changed_since: str | None
    # Whether the last fetches found far fewer articles than the rules did
    # when they were approved.
    finds_fewer: bool
    # Read through the signed-in browser (v0.7), and since when its page asks
    # to sign in again.
    via_browser: bool
    signed_out_since: str | None


class Source(BaseModel):
    id: int
    kind: StoredKind
    # Masked: credentials in the URL are never sent back.
    url: str
    # The custom name if set, else the feed's title.
    title: str
    feed_title: str
    custom_title: str | None
    # Where article text comes from: the article's page, or the feed alone.
    text_from: TextFrom
    status: SourceStatus
    unread: int
    # Since when every fetch has failed, and the last failure.
    error_since: str | None
    last_error: str | None
    # When the source last brought an article it hadn't carried before.
    last_new_at: str | None
    # Whether a fetch has run since it was added, whatever its outcome: until
    # then, its view waits for its first articles.
    fetched: bool
    # Where the site's icon is served, if it has one; without one, the
    # frontend shows the kind's default icon. The URL changes with each fetch
    # of the icon, so that a new icon replaces the one the page shows.
    icon_url: str | None
    # Of a `web` source only.
    rules: PageRules | None
    # Whether Source details offers the Article text choice: its kind's
    # entries link to pages to read (architecture §7.7).
    text_choice: bool
    # Its category (GET /api/categories names it), if it has one.
    category_id: int | None
    # Whether its articles are in Stream and Today (Show in Stream).
    in_stream: bool
    # Whether its articles are summarized in the background (Summarize new
    # articles automatically, ai/auto_summaries.py).
    auto_summaries: bool
    # Whether this version turned its site off: it keeps its articles but is
    # never fetched (architecture §7.7).
    turned_off: bool
    # Whether its mail server refuses its password: nothing comes until it is
    # given another, so its row says so within hours rather than days.
    login_refused: bool


class SourceChange(BaseModel):
    """The fields to change; the others, left out or null, stay as they are."""

    model_config = ConfigDict(extra="forbid")

    # An empty name returns to the feed's title.
    custom_title: str | None = Field(None, max_length=MAX_TITLE_LENGTH)
    text_from: TextFrom | None = None
    paused: bool | None = None
    # Checked by the same fetch as preview. Articles, stars and name are kept.
    url: str | None = Field(None, max_length=MAX_URL_LENGTH)
    # The category's name, found ignoring case and accents or made; empty for
    # none.
    category: CategoryName | None = None
    in_stream: bool | None = None
    auto_summaries: bool | None = None


class DeletePreview(BaseModel):
    # The articles deleted with the source, hidden ones included: those in no
    # other source. Of these, the ones starred, and their highlights.
    articles: int
    starred: int
    highlights: int
    # The names of the saved searches limited to the source, deleted with it.
    searches: list[str]
    # The published feeds that stop: its own, those of these searches, and its
    # category's when no other source is in it.
    feeds: int


class _Stored(NamedTuple):
    """What the checks before a change read of a source."""

    kind: str
    url: str
    status: SourceStatus
    # Its rules read the page through the signed-in browser.
    via_browser: bool
    # A mail folder's password.
    password_enc: bytes | None


@router.post("/preview")
async def preview(
    body: ToPreview,
    request: Request,
    _: SignedIn,
) -> Preview:
    """What adding the pasted URL, or giving it to source `source_id`, would
    give. Stores nothing."""
    found = await discover(request, body.url.strip(), body.source_id)
    if isinstance(found, list):
        return Preview(
            source=None, feeds=[FeedChoice(url=f.url, title=f.title) for f in found]
        )
    kind, feed = found
    return Preview(
        source=SourcePreview(
            kind=kind.name,
            url=feed.url,
            title=feed.title,
            icon_url=preview_icon(kind, feed.url) or feed.icon_url,
            default_icon=kind.default_icon,
            headlines=[_headline(e) for e in _newest(feed.entries)],
        ),
        feeds=[],
    )


@router.post("", status_code=201)
async def add(
    body: Pasted,
    request: Request,
    session: SignedIn,
) -> Source:
    """Add the URL as a source, checked again by the same fetch as preview."""
    kind, feed = _one_feed(await discover(request, body.url.strip()))
    db = request.app.state.db.writer
    # No await since `discover` checked the feed is no source yet, so no other
    # request can add it in between.
    source_id = store_source(db, request.app.state.secrets, kind, feed)
    # Its articles are in this answer: the site may refuse the next request.
    request.app.state.fetching.added(source_id, feed)
    request.app.state.fetch_job.wake()
    request.app.state.icon_job.wake()
    [source] = load_sources(db, session.user_id, source_id)
    return source


@router.post("/refresh", status_code=204)
async def refresh(request: Request) -> None:
    """Refresh all: fetch every active source now, except those fetched in the
    last 2 minutes."""
    schedule_now(request.app.state.db.writer, datetime.now(UTC))
    request.app.state.fetch_job.wake()


@router.post("/{source_id}/fetch", status_code=204)
async def fetch_now(source_id: RowId, request: Request) -> None:
    """Fetch now: the source is fetched at once, unless it is paused or gone, or
    was fetched in the last 2 minutes."""
    db = request.app.state.db.writer
    source = _stored(db, source_id)
    if is_turned_off(source.kind, source.url):
        raise Problem(
            409, "site_turned_off", turned_off(turned_off_at(source.url) or "this site")
        )
    schedule_now(db, datetime.now(UTC), source_id)
    request.app.state.fetch_job.wake()


@router.patch("/{source_id}")
async def change(
    source_id: RowId,
    body: SourceChange,
    request: Request,
    session: SignedIn,
) -> Source:
    """Rename, choose where article text comes from, pause or resume, or give a
    new URL. A new URL makes the source active again if it was gone, and due at
    once."""
    db = request.app.state.db.writer
    source = _stored(db, source_id)
    renames_only = not body.model_dump(exclude={"custom_title"}, exclude_none=True)
    if source.kind == PAGES and not renames_only:
        raise Problem(409, "saved_pages", "Saved pages can only be renamed or deleted.")
    if body.url is not None and source.kind == web.NAME:
        # Its rules were written for this page alone.
        raise Problem(409, "web_source", "A page read with rules keeps its address.")
    if body.text_from not in (None, "feed") and source.via_browser:
        # Its articles' own pages would answer a feed reader with a sign-in
        # or a bot check: their text is what the list shows (§7.6).
        raise Problem(
            409, "browser_source", "A page read through the browser keeps Feed."
        )
    moved = None
    if body.url is not None:
        moved = await _new_address(request, source_id, source, body.url.strip())
    # No await from here: `discover` checked the feed is no other source.
    with transaction(db):
        now = _stored(db, source_id)
        status = now.status
        if moved is not None:
            if (now.url, now.password_enc) != (source.url, source.password_enc):
                raise Problem(
                    409,
                    "source_moved",
                    "Its address was changed elsewhere meanwhile. Check it, then"
                    " try again.",
                )
            status = "active" if status == "gone" else status
            _move(db, request.app.state.secrets, source_id, *moved, status)
        if body.custom_title is not None:
            _set(db, source_id, "custom_title", body.custom_title.strip() or None)
        if body.category is not None:
            categories.assign(db, source_id, body.category)
        if body.in_stream is not None:
            _set(db, source_id, "in_stream", body.in_stream)
        if body.auto_summaries is not None:
            _set(db, source_id, "auto_summaries", body.auto_summaries)
        if body.text_from is not None:
            _set(db, source_id, "text_from", body.text_from)
        if body.paused is not None:
            if status == "gone":
                raise Problem(
                    409,
                    "source_gone",
                    "This feed is gone: give the source a new URL or delete it.",
                )
            _set(db, source_id, "status", "paused" if body.paused else "active")
    # A resumed source is due if its time passed while it was paused.
    request.app.state.fetch_job.wake()
    if moved is not None:
        request.app.state.icon_job.wake()
    if body.auto_summaries:
        request.app.state.jobs.wake(AUTO_SUMMARY_JOB)
    [changed] = load_sources(db, session.user_id, source_id)
    return changed


async def _new_address(
    request: Request, source_id: int, source: _Stored, url: str
) -> tuple[SourceKind, Feed] | None:
    """The feed at the URL typed for a source; None when the source keeps its
    own."""
    # The URL as shown, sent back unchanged: the stored one stays. Without
    # credentials, saving a gone source's own URL checks it again, as when its
    # site is back.
    masked = MASK in url
    if url == mask_url(source.url) and (masked or source.status != "gone"):
        return None
    if masked:
        # Saving it would lose the credentials it hides.
        raise Problem(
            422, "masked_url", "Type the full URL again, with its credentials."
        )
    return _one_feed(await discover(request, url, source_id))


def _move(
    db: sqlite3.Connection,
    secrets: Secrets,
    source_id: int,
    kind: SourceKind,
    feed: Feed,
    status: SourceStatus,
) -> None:
    """Gives the source another feed: the old one's validators, errors and icon
    don't apply to it."""
    url, password_enc = stored_address(kind, feed.url, secrets)
    db.execute(
        "UPDATE sources SET kind = ?, url = ?, password_enc = ?, source_key = ?,"
        " status = ?, etag = NULL,"
        " last_modified = NULL, next_fetch_at = ?, not_before = NULL, error_count = 0,"
        " error_since = NULL, last_error = NULL, icon = NULL,"
        " icon_type = NULL, icon_fetched_at = NULL, as_browser = ?"
        " WHERE id = ?",
        (
            kind.name,
            url,
            password_enc,
            key_of(kind, feed.url),
            status,
            db_time(datetime.now(UTC)),
            feed.as_browser,
            source_id,
        ),
    )
    clear_secret_change(db, secrets)
    log.info(
        "Source URL changed",
        extra={"fields": {"source": source_id, "url": mask_url(url)}},
    )


def _set(
    db: sqlite3.Connection,
    source_id: int,
    column: LiteralString,
    value: str | bool | None,
) -> None:
    db.execute(f"UPDATE sources SET {column} = ? WHERE id = ?", (value, source_id))


@router.get("/{source_id}/delete-preview")
async def delete_preview(
    source_id: RowId,
    request: Request,
    session: SignedIn,
) -> DeletePreview:
    """What deleting the source deletes, for the confirmation."""
    db = request.app.state.db.reader
    with snapshot(db):
        _stored(db, source_id)
        [articles, starred] = db.execute(
            "SELECT count(*), count(st.starred_at) FROM items i"
            " LEFT JOIN item_state st ON st.item_id = i.id AND st.user_id = ?"
            f" WHERE i.id IN ({_ONLY_HERE})",
            (session.user_id, source_id, source_id),
        ).fetchone()
        [highlights] = db.execute(
            f"SELECT count(*) FROM highlights WHERE item_id IN ({_ONLY_HERE})",
            (source_id, source_id),
        ).fetchone()
        searches = db.execute(
            "SELECT name FROM saved_searches WHERE source_id = ?"
            " ORDER BY name COLLATE NOCASE",
            (source_id,),
        ).fetchall()
        [feeds] = db.execute(
            "SELECT count(*) FROM list_feeds WHERE source_id = :id"
            " OR saved_search_id IN"
            "  (SELECT id FROM saved_searches WHERE source_id = :id)"
            " OR category_id IN (SELECT category_id FROM sources WHERE id = :id"
            "  AND category_id NOT IN (SELECT category_id FROM sources"
            "   WHERE id != :id AND category_id IS NOT NULL))",
            {"id": source_id},
        ).fetchone()
    return DeletePreview(
        articles=articles,
        starred=starred,
        highlights=highlights,
        searches=[name for [name] in searches],
        feeds=feeds,
    )


@router.delete("/{source_id}", status_code=204)
async def delete(source_id: RowId, request: Request) -> None:
    """Delete the source and the articles in no other source, with their state
    and search rows, and the saved searches limited to it, with their feeds. An
    article also in another source only loses this appearance."""
    db = request.app.state.db.writer
    with transaction(db):
        _stored(db, source_id)
        only_here = (source_id, source_id)
        # No foreign key reaches the search index.
        db.execute(f"DELETE FROM items_fts WHERE rowid IN ({_ONLY_HERE})", only_here)
        # Cascades to their state and appearances.
        articles = db.execute(
            f"DELETE FROM items WHERE id IN ({_ONLY_HERE})", only_here
        ).rowcount
        # Left behind, they would cover every source, published ones too.
        db.execute("DELETE FROM saved_searches WHERE source_id = ?", (source_id,))
        # Cascades to the appearances of articles also in other sources.
        db.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        _remove_from_scopes(db, source_id)
        categories.drop_unused(db)
        clear_secret_change(db, request.app.state.secrets)
    log.info(
        "Source deleted", extra={"fields": {"source": source_id, "articles": articles}}
    )


@router.get(
    "/{source_id}/icon",
    response_class=Response,
    responses={
        200: {"content": {"image/*": {}}, "description": "The site's icon."},
        304: {"description": "The icon the browser has is current."},
    },
)
async def icon(source_id: RowId, request: Request) -> Response:
    """The site's icon, as stored, for `<img>` only. Not found when the source
    has none: the frontend then shows the kind's default icon."""
    row = request.app.state.db.reader.execute(
        "SELECT icon, icon_type FROM sources WHERE id = ? AND icon IS NOT NULL",
        (source_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This source has no icon.")
    body, media_type = row
    etag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
    headers = {
        "ETag": etag,
        # Asked again each time: the icon changes at most every 30 days, but
        # the browser can't know when, and a 304 is cheap.
        "Cache-Control": "private, no-cache",
        # A fetched file, opened on its own, may be an SVG with scripts: it
        # runs sandboxed, with no script, origin or loads, and can't be framed.
        "Content-Security-Policy": ICON_POLICY,
    }
    if etag in _etags(request.headers.get("If-None-Match", "")):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=media_type, headers=headers)


def _etags(header: str) -> set[str]:
    """The ETags of an If-None-Match header, weak ones compared as strong."""
    return {tag.strip().removeprefix("W/") for tag in header.split(",")}


@router.get("")
async def list_sources(request: Request, session: SignedIn) -> list[Source]:
    """Every source, by name, read on a read thread."""
    return await request.app.state.db.reads.run_archive(load_sources, session.user_id)


# How a URL that gives no source is answered: by the first class its error is of.
_REFUSALS: list[tuple[type[SourceError], int, str]] = [
    (UnsupportedUrl, 422, "unsupported_url"),
    (SiteTurnedOff, 422, "site_turned_off"),
    (SourceRefused, 502, "source_refused"),
    (SourceUnreachable, 502, "source_unreachable"),
    (IsThread, 422, "discussion_thread"),
    (MailLoginRefused, 422, "mail_login_refused"),
    (MailNoFolder, 422, "mail_no_folder"),
    # NoFeedFound, NotAFeed.
    (SourceError, 422, "no_feed_found"),
]


async def discover(
    request: Request, url: str, source_id: int | None = None
) -> tuple[SourceKind, Feed] | list[FeedLink]:
    """The source a pasted URL leads to, or the feeds to pick from. Raises the
    problem the frontend shows. `source_id`, the source being given this URL,
    may already read it."""
    db = request.app.state.db.reader
    url = with_scheme(url)
    kind = None
    try:
        kind = kind_for(url)
        # Before fetching: a source already added needs no fetch to be refused.
        _refuse_existing(db, kind, url, source_id)
        try:
            found = await kind.discover(request.app.state.fetcher, url)
        except NeedsBrowser as error:
            found = await _browsed(request.app.state, error)
        if isinstance(found, Feed):
            found = _at_its_new_address(kind, found)
            _refuse_existing(db, kind, found.url, source_id)
            return kind, found
    except NoPost as error:
        raise Problem(422, "no_post", str(error)) from error
    except SourceError as error:
        raise _refusal(error, kind) from error
    return found


def _at_its_new_address(kind: SourceKind, feed: Feed) -> Feed:
    """The feed at the address it moved to for good, as its first fetch would
    store it, so that an old address never adds a source twice."""
    answer = feed.answer
    if answer is None or not answer.moved_to or not key_of(kind, answer.moved_to):
        return feed
    return replace(feed, url=answer.moved_to, answer=replace(answer, moved_to=None))


def _refusal(error: SourceError, kind: SourceKind | None) -> Problem:
    status, code = next(
        (status, code) for of, status, code in _REFUSALS if isinstance(error, of)
    )
    # Its site's own forms of address are then said.
    site = site_of_kind(kind.name) if kind and code == "unsupported_url" else None
    return Problem(status, code, str(error), site=site)


async def _browsed(state: State, needed: NeedsBrowser) -> Feed:
    """The source of a page that came empty, read through the browser. Raises
    Problem or SourceError."""
    if state.browser.availability is not Availability.READY:
        raise Problem(503, "site_needs_browser", str(needed)) from needed
    try:
        return await needed.browse(state.browser, state.db.writer, BROWSER_WAIT)
    except BrowserError as error:
        if error.code == "busy":
            raise Problem(
                409, "browser_busy", "The signed-in browser is busy: try again."
            ) from error
        raise Problem(503, "browser_unreachable", str(error)) from error
    except FetchError as error:
        raise SourceUnreachable(str(error)) from error


def _refuse_existing(
    db: sqlite3.Connection, kind: SourceKind, url: str, source_id: int | None
) -> None:
    """Raises `source_exists` when a source of this kind, other than
    `source_id`, reads the same source."""
    if same_source(db, kind, url, source_id) is not None:
        raise Problem(409, "source_exists", "This is already a source.")


def store_source(
    db: sqlite3.Connection, secrets: Secrets, kind: SourceKind, feed: Feed
) -> int:
    """Stores a new source, due at once, and returns its id."""
    url, password_enc = stored_address(kind, feed.url, secrets)
    now = db_time(datetime.now(UTC))
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, password_enc, source_key, title,"
        " next_fetch_at, created_at, as_browser) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " RETURNING id",
        (
            kind.name,
            url,
            password_enc,
            key_of(kind, feed.url),
            feed.title,
            now,
            now,
            feed.as_browser,
        ),
    ).fetchone()
    return source_id


# The articles of source `?` in no other source `?`.
_ONLY_HERE = (
    "SELECT item_id FROM item_sources WHERE source_id = ?"
    " EXCEPT SELECT item_id FROM item_sources WHERE source_id != ?"
)


def _stored(db: sqlite3.Connection, source_id: int) -> _Stored:
    row = db.execute(
        "SELECT s.kind, s.url, s.status, coalesce(r.via_browser, 0),"
        " s.password_enc FROM sources s"
        " LEFT JOIN source_rules r ON r.source_id = s.id WHERE s.id = ?",
        (source_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This source doesn't exist.")
    return _Stored(*row)


def _one_feed(
    found: tuple[SourceKind, Feed] | list[FeedLink],
) -> tuple[SourceKind, Feed]:
    if isinstance(found, list):
        raise Problem(
            422, "several_feeds", "This page links to several feeds: pick one."
        )
    return found


def _remove_from_scopes(db: sqlite3.Connection, source_id: int) -> None:
    """Removes the source from the filter rules' scopes, since SQLite may give
    its id to the next source. A rule limited to it alone is deleted: with an
    empty scope, it would apply to every source."""
    scoped = db.execute(
        "SELECT id, scope_json FROM filter_rules WHERE ? IN"
        " (SELECT value FROM json_each(scope_json, '$.sources'))",
        (source_id,),
    ).fetchall()
    for rule_id, scope_json in scoped:
        scope = Scope.model_validate_json(scope_json)
        left = Scope(
            kinds=scope.kinds, sources=[s for s in scope.sources if s != source_id]
        )
        if left.kinds or left.sources:
            db.execute(
                "UPDATE filter_rules SET scope_json = ? WHERE id = ?",
                (left.model_dump_json(), rule_id),
            )
        else:
            db.execute("DELETE FROM filter_rules WHERE id = ?", (rule_id,))


def _newest(entries: tuple[Entry, ...]) -> list[Entry]:
    """Newest first; undated entries keep their place in the feed, after them."""
    undated = datetime.min.replace(tzinfo=UTC)
    dated = sorted(entries, key=lambda e: e.published_at or undated, reverse=True)
    return dated[:HEADLINES]


def _headline(entry: Entry) -> Headline:
    published = entry.published_at
    return Headline(
        title=entry.title,
        url=entry.url,
        published_at=db_time(published) if published else None,
    )


def load_sources(
    db: sqlite3.Connection, user_id: int, source_id: int | None = None
) -> list[Source]:
    # Its columns are named as the fields of Source and PageRules they fill.
    found = db.execute(
        "SELECT s.id, s.kind, s.url, coalesce(s.custom_title, s.title) AS title,"
        " s.title AS feed_title, s.custom_title, s.text_from, s.status,"
        " (SELECT count(DISTINCT a.item_id) FROM item_sources a"
        "  LEFT JOIN item_state st ON st.item_id = a.item_id AND st.user_id = :user"
        "  WHERE a.source_id = s.id AND st.read_at IS NULL"
        "  AND a.item_id NOT IN (SELECT id FROM items WHERE hidden_at IS NOT NULL))"
        " AS unread, s.error_since, s.last_error,"
        " (SELECT max(a.first_seen_at) FROM item_sources a WHERE a.source_id = s.id)"
        " AS last_new_at, s.last_fetch_at IS NOT NULL AS fetched,"
        " CASE WHEN s.icon IS NOT NULL THEN s.icon_fetched_at END AS icon_fetched_at,"
        " s.category_id, s.in_stream, s.auto_summaries,"
        " r.model, r.created_at AS written_at, r.broken_since AS changed_since,"
        " r.low_fetches >= :broken AS finds_fewer, r.via_browser, r.signed_out_since"
        " FROM sources s LEFT JOIN source_rules r ON r.source_id = s.id"
        " WHERE :id IS NULL OR s.id = :id"
        f" ORDER BY {SOURCE_ORDER}",
        {"user": user_id, "id": source_id, "broken": web.BROKEN_FETCHES},
    )
    names = [column[0] for column in found.description]
    return [_source(dict(zip(names, row, strict=True))) for row in found]


def _source(row: dict[str, Any]) -> Source:
    kind = BY_NAME.get(row["kind"])
    return Source.model_validate(
        row
        | {
            "url": mask_url(row["url"]),
            "icon_url": _icon_url(row["id"], row["icon_fetched_at"]),
            "rules": row if row["model"] is not None else None,
            "text_choice": kind is not None and kind.text_choice,
            "turned_off": is_turned_off(row["kind"], row["url"]),
            "login_refused": row["last_error"] == LOGIN_REFUSED,
        }
    )


def _icon_url(source_id: int, fetched_at: str | None) -> str | None:
    if fetched_at is None:
        return None
    version = "".join(c for c in fetched_at if c.isdigit())
    return f"/api/sources/{source_id}/icon?v={version}"
