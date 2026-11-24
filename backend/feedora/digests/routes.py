"""The digests API (architecture §12): the estimate of a digest, its writing,
streamed like a summary and stored when it ends, and the stored digests.

Writing one changes no read state and records no ranking signal."""

import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from feedora.ai.client import Usage
from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.summaries import ask, asks, sized, stream_answer
from feedora.ai.tasks import DIGEST, DigestPrompt, Language, unlinked
from feedora.audio.job import remove_audio
from feedora.audio.routes import AUDIO_COLUMNS, DigestAudio, digest_audio
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.settings import summary_detail
from feedora.core.sse import EventStream
from feedora.digests.selection import Selection, select
from feedora.items.listing import (
    MAX_ID,
    ItemRow,
    item_row,
    sources_of,
    story_others_of,
)
from feedora.items.state import MarkedItems

router = APIRouter(prefix="/digests")

DigestId = Annotated[int, Path(ge=1, le=MAX_ID)]
SourceId = Annotated[int | None, Query(ge=1, le=MAX_ID)]
Days = Annotated[int, Query(ge=1, le=30)]

# A link to an article, as Markdown, an autolink or a bare address, its colon
# maybe written as an HTML entity.
_TARGET = r"feedora(?::|&#0*58;|&#x0*3a;|&colon;)item/([0-9]+)"
_LINK = re.compile(
    rf"\[([^\]\n]*)\]\(\s*<?{_TARGET}>?(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)",
    re.IGNORECASE,
)
_ANY_TARGET = re.compile(_TARGET, re.IGNORECASE)


class Estimate(BaseModel):
    # The unread articles found, then the stories they make, one article each.
    articles: int
    stories: int
    # Of those, the stories passed as their headline only (every one past
    # the best 50, and those whose text found no room), and those left out,
    # past the model's max input tokens.
    headlines: int
    left_out: int
    # The prompt's size, and its cost in USD at the input price; null when it
    # isn't set.
    tokens: int
    cost: float | None
    # Writing it asks first (a `confirm` event), as a long summary does.
    asks: bool


class DigestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # None: the Stream.
    source: int | None = Field(default=None, ge=1, le=MAX_ID)
    days: int = Field(default=1, ge=1, le=30)
    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False


class DigestSource(BaseModel):
    id: int
    title: str


class DigestRow(BaseModel):
    id: int
    # Null for the Stream's, and once the source is deleted.
    source: DigestSource | None
    days: int
    # The output language's tag it was written in.
    lang: str
    model: str
    created_at: datetime
    # The articles it covers.
    articles: int
    # Of those, the visible ones still unread, which Mark these as read marks;
    # the list shows a digest with some as unread.
    unread: int
    # The length of its audio file; null without one.
    audio_seconds: float | None


class Digest(DigestRow):
    text: str
    # The articles it covers, in its order.
    items: list[int]
    # The visible ones as list rows, in its order: each story's footer.
    stories: list[ItemRow]
    audio: DigestAudio


class DigestDone(BaseModel):
    """The `done` event's data."""

    tokens_in: int
    tokens_out: int
    # USD; null when unknown.
    cost: float | None
    digest: Digest


@router.get("/estimate")
async def estimate_digest(
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    source: SourceId = None,
    days: Days = 1,
) -> Estimate:
    state = request.app.state
    db = state.db.reader
    _, setting = read_target(db, state.secrets, DIGEST.model)
    language = output_language(db, session.user_id)
    found, prompt = _prepared(db, session.user_id, source, days, setting, language)
    if prompt is None:
        return Estimate(
            articles=0,
            stories=0,
            headlines=0,
            left_out=0,
            tokens=0,
            cost=None,
            asks=False,
        )
    size = sized(setting, prompt.tokens)
    return Estimate(
        articles=found.articles,
        stories=len(found.stories),
        headlines=prompt.headlines,
        left_out=len(found.stories) - len(prompt.covered),
        tokens=size.tokens,
        cost=size.cost,
        asks=asks(size),
    )


@router.post(
    "",
    # Its base class: FastAPI reads the documented status from the signature.
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def write_digest(
    asked: DigestRequest,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> EventStream:
    """The digest, streamed like a summary: `delta` events, then `done` with
    the stored digest, its links to articles it doesn't cover dropped, or
    `error`. A big prompt asks first, as a summary does."""
    state = request.app.state
    db = state.db.writer
    target, setting = read_target(db, state.secrets, DIGEST.model)
    language = output_language(db, session.user_id)
    _, prompt = _prepared(
        db, session.user_id, asked.source, asked.days, setting, language
    )
    if prompt is None:
        raise Problem(409, "digest_empty", "No unread articles for this digest.")
    size = sized(setting, prompt.tokens)
    if not asked.confirmed and asks(size):
        return EventStream(ask(size))

    def done(usage: Usage, text: str) -> DigestDone:
        digest = _store(
            db, session.user_id, asked, language, prompt, usage, DIGEST.parse(text)
        )
        return DigestDone(
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            cost=usage.cost,
            digest=digest,
        )

    return EventStream(
        stream_answer(state.ai_client, db, DIGEST, target, prompt.text, done)
    )


@router.get("")
async def list_digests(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> list[DigestRow]:
    """The user's digests, newest first."""
    db = request.app.state.db.reader
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM digests d LEFT JOIN sources s ON s.id = d.source_id"
        " WHERE d.user_id = ? ORDER BY d.created_at DESC, d.id DESC",
        (session.user_id,),
    ).fetchall()
    return [_row(row) for row in rows]


@router.get("/{digest_id}")
async def get_digest(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Digest:
    return _digest(request.app.state.db.reader, session.user_id, digest_id)


@router.post("/{digest_id}/mark-read")
async def mark_digest_read(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> MarkedItems:
    """Mark these as read: the digest's unread, visible articles and the
    other unread, visible articles of their stories, since a digest covers
    one article a story and reading a row reads its story. Marked as Mark all
    as read marks them (`bulk`), so that its Undo applies. Returns the ids it
    marked."""
    db = request.app.state.db.writer
    _digest(db, session.user_id, digest_id)
    with transaction(db):
        rows = db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
            " SELECT :user, i.id, :at, 'bulk' FROM items i"
            " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
            " WHERE i.id IN ("
            "SELECT item_id FROM digest_items WHERE digest_id = :digest"
            " UNION SELECT m.id FROM digest_items d"
            " JOIN items c ON c.id = d.item_id"
            " JOIN items m ON m.cluster_id = c.cluster_id"
            " WHERE d.digest_id = :digest)"
            " AND i.hidden_at IS NULL AND s.read_at IS NULL"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET read_at = excluded.read_at, read_via = excluded.read_via"
            " RETURNING item_id",
            {
                "user": session.user_id,
                "digest": digest_id,
                "at": db_time(datetime.now(UTC)),
            },
        ).fetchall()
    return MarkedItems(ids=sorted(item_id for [item_id] in rows))


@router.delete("/{digest_id}", status_code=204)
async def delete_digest(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    db = request.app.state.db.writer
    with transaction(db):
        deleted = db.execute(
            "DELETE FROM digests WHERE id = ? AND user_id = ?",
            (digest_id, session.user_id),
        ).rowcount
    if not deleted:
        raise _not_found()
    remove_audio(request.app.state.config.data_dir, digest_id)
    return Response(status_code=204)


def _prepared(
    db: sqlite3.Connection,
    user_id: int,
    source: int | None,
    days: int,
    setting: ModelSetting,
    language: Language,
) -> tuple[Selection, DigestPrompt | None]:
    """The selection and its prompt, at the current detail level, none when it
    found nothing. Too small a limit for one headline: LimitTooSmall, a 409."""
    name = None
    if source is not None:
        row = db.execute(
            "SELECT coalesce(custom_title, title) FROM sources WHERE id = ?", (source,)
        ).fetchone()
        if row is None:
            raise Problem(404, "not_found", "This source doesn't exist.")
        name = row[0]
    detail = summary_detail(db)
    found = select(db, user_id, source, days, datetime.now(UTC), detail)
    if not found.stories:
        return found, None
    prompt = DIGEST.prompt(
        source=name,
        days=days,
        stories=found.stories,
        language=language,
        detail=detail,
        extra_instructions=setting.extra_instructions,
        max_input_tokens=setting.max_input_tokens,
    )
    return found, prompt


def _store(
    db: sqlite3.Connection,
    user_id: int,
    asked: DigestRequest,
    language: Language,
    prompt: DigestPrompt,
    usage: Usage,
    text: str,
) -> Digest:
    """Stored with the model that answered, set once the call ended, and the
    articles it covers that weren't deleted while it was written."""
    assert usage.model is not None
    with transaction(db):
        [digest_id] = db.execute(
            "INSERT INTO digests (user_id, source_id, days, lang, text, model,"
            " created_at) SELECT ?, (SELECT id FROM sources WHERE id = ?), ?, ?, '',"
            " ?, ? RETURNING id",
            (
                user_id,
                asked.source,
                asked.days,
                language.tag,
                usage.model,
                db_time(datetime.now(UTC)),
            ),
        ).fetchone()
        db.executemany(
            "INSERT INTO digest_items (digest_id, item_id, position)"
            " SELECT ?, id, ? FROM items WHERE id = ?",
            (
                (digest_id, position, item_id)
                for position, item_id in enumerate(prompt.covered)
            ),
        )
        covered = {
            item_id
            for (item_id,) in db.execute(
                "SELECT item_id FROM digest_items WHERE digest_id = ?", (digest_id,)
            )
        }
        listed = with_headlines(db, text, prompt.covered)
        db.execute(
            "UPDATE digests SET text = ? WHERE id = ?",
            (own_links(listed, covered), digest_id),
        )
    return _digest(db, user_id, digest_id)


# The characters that would make a title Markdown.
_MARKDOWN = re.compile(r"([\\`*_\[\]()<>#|~!])")


def with_headlines(db: sqlite3.Connection, text: str, covered: Sequence[int]) -> str:
    """The text with a headline line for each covered story it doesn't link,
    in their order (architecture §12): the headline-only stories, and any the
    model skipped, under their articles' own titles, so the digest names every
    story it covers and its narration script reads them too."""
    linked = {
        int(found[1]) for found in _ANY_TARGET.finditer(text) if len(found[1]) < 20
    }
    missing = [item_id for item_id in covered if item_id not in linked]
    if not missing:
        return text
    titles = dict(
        db.execute(
            f"SELECT id, title FROM items WHERE id IN ({','.join('?' * len(missing))})",
            missing,
        )
    )
    lines = [
        f"- {_headline(titles[item_id])} [·](feedora:item/{item_id})"
        for item_id in missing
        if item_id in titles
    ]
    return f"{text.rstrip()}\n\n" + "\n".join(lines) if lines else text


def _headline(title: str) -> str:
    """An article's title as plain text on one Markdown line, unable to give
    a link of its own."""
    return _MARKDOWN.sub(r"\\\1", unlinked(" ".join(title.split())))


def unread_digests(db: sqlite3.Connection, user_id: int) -> int:
    """The user's digests with a visible article still unread: the rows the
    list shows as unread, which the sidebar counts."""
    return db.execute(
        f"SELECT count(*) FROM digests d WHERE d.user_id = ?"
        f" AND EXISTS (SELECT 1{_UNREAD})",
        (user_id,),
    ).fetchone()[0]


def own_links(text: str, covered: set[int]) -> str:
    """The text without its links to articles the digest doesn't cover: a
    Markdown link keeps its text, and any other form of the address (an
    autolink, a reference, an encoded colon) is broken."""

    def own(item_id: str) -> bool:
        return len(item_id) < 20 and int(item_id) in covered

    def link(found: re.Match[str]) -> str:
        return found[0] if own(found[2]) else found[1]

    def other(found: re.Match[str]) -> str:
        return found[0] if own(found[1]) else f"feedora\u200b:item/{found[1]}"

    return _ANY_TARGET.sub(other, _LINK.sub(link, text))


# A digest's visible articles still unread, from `digest_items c` of `digests d`.
_UNREAD = (
    " FROM digest_items c JOIN items i ON i.id = c.item_id"
    " LEFT JOIN item_state t ON t.item_id = i.id AND t.user_id = d.user_id"
    " WHERE c.digest_id = d.id AND i.hidden_at IS NULL AND t.read_at IS NULL"
)
_COLUMNS = (
    "d.id, d.source_id, coalesce(s.custom_title, s.title), d.days, d.lang,"
    " d.model, d.created_at,"
    " (SELECT count(*) FROM digest_items WHERE digest_id = d.id),"
    f" (SELECT count(*){_UNREAD}),"
    " CASE WHEN d.audio_file IS NOT NULL THEN d.audio_seconds END"
)
_COLUMN_COUNT = 10


def _row(row: tuple) -> DigestRow:
    (
        digest_id,
        source_id,
        title,
        days,
        lang,
        model,
        created_at,
        articles,
        unread,
        audio_seconds,
    ) = row
    return DigestRow(
        id=digest_id,
        source=None if source_id is None else DigestSource(id=source_id, title=title),
        days=days,
        lang=lang,
        model=model,
        created_at=datetime.fromisoformat(created_at),
        articles=articles,
        unread=unread,
        audio_seconds=audio_seconds,
    )


def _digest(db: sqlite3.Connection, user_id: int, digest_id: int) -> Digest:
    row = db.execute(
        f"SELECT {_COLUMNS}, {AUDIO_COLUMNS}, d.text FROM digests d"
        " LEFT JOIN sources s ON s.id = d.source_id"
        " WHERE d.id = ? AND d.user_id = ?",
        (digest_id, user_id),
    ).fetchone()
    if row is None:
        raise _not_found()
    items = [
        item_id
        for (item_id,) in db.execute(
            "SELECT item_id FROM digest_items WHERE digest_id = ? ORDER BY position",
            (digest_id,),
        )
    ]
    visible = db.execute(
        "SELECT i.id, i.title, i.url, i.published_at, i.first_seen_at,"
        " i.content_from, s.read_at IS NOT NULL, s.starred_at IS NOT NULL"
        " FROM digest_items d JOIN items i ON i.id = d.item_id"
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = ?"
        " WHERE d.digest_id = ? AND i.hidden_at IS NULL ORDER BY d.position",
        (user_id, digest_id),
    ).fetchall()
    ids = [found[0] for found in visible]
    sources, others = sources_of(db, ids), story_others_of(db, ids)
    return Digest(
        **_row(row[:_COLUMN_COUNT]).model_dump(),
        audio=digest_audio(row[_COLUMN_COUNT:-1]),
        text=row[-1],
        items=items,
        stories=[
            item_row(found, sources.get(found[0], []), others.get(found[0], 0))
            for found in visible
        ],
    )


def _not_found() -> Problem:
    return Problem(404, "not_found", "This digest doesn't exist.")
