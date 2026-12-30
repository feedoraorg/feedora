# SPDX-License-Identifier: AGPL-3.0-only

"""The digests API (architecture §12): the estimate of a digest, its writing,
streamed like a summary and stored when it ends, and the stored digests.

Writing one changes no read state and records no ranking signal."""

import json
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import State

from feedora.ai.client import Usage
from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.output_ratios import expected, learn
from feedora.ai.price_factors import factor, learn_factor
from feedora.ai.summaries import Confirm, ask, asks, sized
from feedora.ai.tasks.base import Language
from feedora.ai.tasks.digests import DIGEST_SECTIONS
from feedora.audio.files import remove_audio
from feedora.audio.routes import Episode, episodes
from feedora.auth.sessions import SignedIn
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.core.settings import Detail, summary_detail
from feedora.core.sse import EventStream, event_route
from feedora.digests.jobs import Choice, DigestJobs
from feedora.digests.selection import Selection, select
from feedora.digests.themes import (
    MOST_THEMES,
    story_themes,
)
from feedora.digests.writing import DigestPlan, plan, write
from feedora.items.listing import (
    ROW_COLUMNS,
    ItemRow,
    View,
    check_view,
    item_row,
    sources_of,
    story_others_of,
)
from feedora.items.state import MarkedRead

router = APIRouter(prefix="/digests")

ScopeId = RowId | None

DigestView = Literal[
    "stream", "today", "picked", "source", "topic", "saved", "category"
]
"""The list views a digest is written from: the Stream, Today, the picked articles,
or a source, topic or saved search named by its id."""

# A link to an article, as Markdown, an autolink or a bare address, its colon
# maybe written as an HTML entity.
OUTPUT_TASK = "digest"
"""The task its output ratio is learned for."""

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
    # Of those, the stories written as a brief (every one past the sections,
    # and the sections whose text found no room), and those left out, past
    # the best 100 or the model's max input tokens.
    headlines: int
    left_out: int
    # The tokens of its calls, input and expected answer, and their cost in
    # USD; null when a price isn't set.
    tokens: int
    cost: float | None
    # Writing it asks first (a `confirm` event), as a long summary does.
    asks: bool


JobName = Annotated[str, Field(max_length=64)]


class DigestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: DigestView = "stream"
    # The source's, topic's or saved search's; none for the Stream.
    id: RowId | None = None
    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False
    # A name the page makes for its writing, which Stop and a page that follows
    # it again send.
    job: JobName = ""


class DigestScope(BaseModel):
    view: DigestView
    # The source's, topic's or saved search's, which may be gone since; null
    # for the Stream, Today and the picked articles.
    id: int | None
    # Its name when the digest was written; empty for the Stream, Today and
    # the picked articles, which the interface names.
    name: str


class DigestRow(BaseModel):
    id: int
    scope: DigestScope
    # The output language's tag it was written in.
    lang: str
    model: str
    created_at: datetime
    # The articles it covers.
    articles: int
    # Of those, the visible ones still unread, which Mark these as read marks;
    # the list shows a digest with some as unread.
    unread: int
    # The length of its episodes' audio files; null without any.
    audio_seconds: float | None


class DigestTheme(BaseModel):
    number: int
    name: str
    # Its stories' articles, in the digest's order.
    items: list[int]


class Digest(DigestRow):
    text: str
    # The articles it covers, in its order.
    items: list[int]
    # Its themes, in order; none without themes. Other stories are the
    # articles in no theme.
    themes: list[DigestTheme]
    # One theme holding most of its stories (architecture §12, Themes).
    deep: bool
    # The visible ones as list rows, in its order: each story's footer.
    stories: list[ItemRow]
    # Its audio digest's episodes, in order.
    episodes: list[Episode]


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
    session: SignedIn,
    view: DigestView = "stream",
    id: ScopeId = None,
) -> Estimate:
    state = request.app.state
    db = state.db.reader
    _, setting = read_target(db, state.secrets, DIGEST_SECTIONS.model)
    language = output_language(db, session.user_id)
    covered, digest = await _prepared(
        state, session.user_id, view, id, setting, language
    )
    if digest is None:
        return Estimate(
            articles=0,
            stories=0,
            headlines=0,
            left_out=0,
            tokens=0,
            cost=None,
            asks=False,
        )
    whole = _estimated(db, setting, digest)
    return Estimate(
        articles=covered.found.articles,
        stories=covered.found.found,
        headlines=digest.briefs,
        left_out=covered.found.found - len(digest.covered),
        tokens=whole.tokens,
        cost=whole.cost,
        asks=asks(sized(setting, digest.tokens)),
    )


@event_route(router.post, "")
async def write_digest(
    asked: DigestRequest,
    request: Request,
    session: SignedIn,
) -> EventStream:
    """Starts the digest as the user's job and streams it like a summary:
    `delta` events, then `done` with the stored digest, or `error`. The
    stream's end doesn't stop it. A big input asks first, as a summary does;
    one already being written is `digest_writing` (architecture §12,
    Writing)."""
    state = request.app.state
    jobs: DigestJobs = state.digest_jobs
    jobs.check(session.user_id)
    db = state.db.writer
    target, setting = read_target(db, state.secrets, DIGEST_SECTIONS.model)
    language = output_language(db, session.user_id)
    covered, digest = await _prepared(
        state, session.user_id, asked.view, asked.id, setting, language
    )
    if digest is None:
        what = "picked" if asked.view == "picked" else "unread"
        raise Problem(409, "digest_empty", f"No {what} articles for this digest.")
    if not asked.confirmed and asks(sized(setting, digest.tokens)):
        # The question gives the estimate shown beside Write digest.
        return EventStream(ask(_estimated(db, setting, digest)))

    def done(
        usage: Usage, text: str, whole: bool, named: Mapping[int, str]
    ) -> DigestDone:
        stored = _store(
            db,
            session.user_id,
            asked,
            language,
            digest,
            usage,
            text,
            covered.picks,
            named,
        )
        if whole:
            learn(db, setting, OUTPUT_TASK, digest.words, usage)
        learn_factor(db, setting, usage)
        return DigestDone(
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            cost=usage.cost,
            digest=stored,
        )

    job = jobs.start(
        session.user_id,
        Choice(asked.view, asked.id),
        write(state.ai_client, db, target, digest, done),
        asked.job,
    )
    return EventStream(job.follow())


@event_route(router.get, "/writing")
async def follow_writing(
    request: Request, session: SignedIn, job: JobName | None = None
) -> EventStream:
    """The user's last digest job's events from its first, then each as it
    comes: a page joins one being written, or learns how one ended. With
    `job`, only the one of that name: `digest_writing` once another has
    started since."""
    jobs: DigestJobs = request.app.state.digest_jobs
    found = jobs.last(session.user_id, job)
    if found is None and jobs.last(session.user_id) is not None:
        raise Problem(409, "digest_writing", "Another digest was started since.")
    if found is None:
        raise Problem(404, "not_found", "No digest is being written.")
    return EventStream(found.follow())


@router.delete("/writing", status_code=204)
async def stop_writing(
    request: Request, session: SignedIn, job: JobName | None = None
) -> Response:
    """Stops the digest being written: nothing is stored. One that ended is
    left as it ended, and with `job` so is one of another name, started
    since."""
    request.app.state.digest_jobs.stop(session.user_id, job)
    return Response(status_code=204)


@router.get("")
async def list_digests(request: Request, session: SignedIn) -> list[DigestRow]:
    """The user's digests, newest first."""
    db = request.app.state.db.reader
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM digests d"
        " WHERE d.user_id = ? ORDER BY d.created_at DESC, d.id DESC",
        (session.user_id,),
    ).fetchall()
    return [_row(row) for row in rows]


@router.get("/{digest_id}")
async def get_digest(
    digest_id: RowId,
    request: Request,
    session: SignedIn,
) -> Digest:
    return _digest(request.app.state.db.reader, session.user_id, digest_id)


@router.post("/{digest_id}/mark-read")
async def mark_digest_read(
    digest_id: RowId,
    request: Request,
    session: SignedIn,
    theme: Annotated[int | None, Query(ge=1, le=MOST_THEMES)] = None,
) -> MarkedRead:
    """Mark these as read: the digest's unread, visible articles, or those of
    its `theme`, and the other unread, visible articles of their stories,
    since a digest covers one article a story and reading a row reads its
    story. Marked as Mark all as read marks them (`bulk`), so that its Undo
    applies. Returns the ids it marked and when."""
    now = datetime.now(UTC).replace(microsecond=0)
    db = request.app.state.db.writer
    _digest(db, session.user_id, digest_id)
    with transaction(db):
        rows = db.execute(
            "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
            " SELECT :user, i.id, :at, 'bulk' FROM items i"
            " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = :user"
            " WHERE i.id IN ("
            "SELECT item_id FROM digest_items WHERE digest_id = :digest"
            " AND (:theme IS NULL OR theme = :theme)"
            " UNION SELECT m.id FROM digest_items d"
            " JOIN items c ON c.id = d.item_id"
            " JOIN items m ON m.cluster_id = c.cluster_id"
            " WHERE d.digest_id = :digest"
            " AND (:theme IS NULL OR d.theme = :theme))"
            " AND i.hidden_at IS NULL AND s.read_at IS NULL"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET read_at = excluded.read_at, read_via = excluded.read_via"
            " RETURNING item_id",
            {
                "user": session.user_id,
                "digest": digest_id,
                "theme": theme,
                "at": db_time(now),
            },
        ).fetchall()
    return MarkedRead(ids=sorted(item_id for [item_id] in rows), read_at=now)


@router.delete("/{digest_id}", status_code=204)
async def delete_digest(
    digest_id: RowId,
    request: Request,
    session: SignedIn,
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


def _estimated(
    db: sqlite3.Connection, setting: ModelSetting, digest: DigestPlan
) -> Confirm:
    """The tokens of the digest's calls, input and expected answer, and their
    cost at the model's prices times its price factor (architecture §12,
    Estimate); the cost is null when a price isn't set."""
    size = sized(setting, digest.tokens)
    answer = expected(db, setting, OUTPUT_TASK, digest.words)
    # What the model's provider really bills, against its stored prices.
    cost = None
    if size.cost is not None and answer.cost is not None:
        cost = (size.cost + answer.cost) * factor(db, setting)
    return Confirm(tokens=size.tokens + answer.tokens, cost=cost)


@dataclass(frozen=True)
class _Covered:
    """What a digest covers, as read at one moment."""

    found: Selection
    # The articles picked, for a digest of Picked: a pick made or made again
    # since stays for the next digest.
    picks: dict[int, str]
    # The scope's name and the summaries' detail level.
    name: str
    detail: Detail


def _covered(
    db: sqlite3.Connection, user_id: int, view: DigestView, view_id: int | None
) -> _Covered:
    """Read on a read thread: the selection sorts every unread article."""
    scope = check_view(db, user_id, View(view), view_id)
    return _Covered(
        found=select(db, user_id, View(view), scope),
        picks=_picks(db, user_id) if view == "picked" else {},
        name=scope_name(db, view, view_id),
        detail=summary_detail(db),
    )


async def _prepared(
    state: State,
    user_id: int,
    view: DigestView,
    view_id: int | None,
    setting: ModelSetting,
    language: Language,
) -> tuple[_Covered, DigestPlan | None]:
    """What the digest covers and its calls, at the current detail level, none
    when it found nothing: the best 100 stories, grouped into themes when they
    make at least 2 (architecture §12, Themes). A scope that doesn't exist
    is a 404, an id given or missing wrongly a 422; too small a limit for one
    story: LimitTooSmall, a 409."""
    covered = await state.db.reads.run_archive(_covered, user_id, view, view_id)
    stories = covered.found.stories
    if not stories:
        return covered, None
    grouping = story_themes(
        state.db.reader, user_id, state.embeddings, [s.item_id for s in stories]
    )
    digest = plan(
        stories,
        grouping=grouping,
        scope=view,
        name=covered.name,
        detail=covered.detail,
        **setting.prompt_options(language),
    )
    return covered, digest


def _episodes(digest: DigestPlan) -> list[tuple[str, int | None]]:
    """A digest's audio episodes (architecture §12, Audio digest): the whole
    digest, or for a themed one an overview, each theme, then its other
    stories if it has any."""
    if not digest.grouping.themed:
        return [("whole", None)]
    count = len(digest.grouping.themes)
    episodes: list[tuple[str, int | None]] = [("overview", None)]
    episodes += [("theme", number) for number in range(1, count + 1)]
    if None in digest.themes:
        episodes.append(("other", None))
    return episodes


def _store(
    db: sqlite3.Connection,
    user_id: int,
    asked: DigestRequest,
    language: Language,
    digest: DigestPlan,
    usage: Usage,
    text: str,
    picks: Mapping[int, str],
    named: Mapping[int, str],
) -> Digest:
    """Stored with the model that answered, set once the call ended, and the
    articles it covers that weren't deleted while it was written. A digest of
    the picked articles unpicks those it covers of the `picks` it started
    with, unless picked again since. Its themes take the names the naming call
    gave them, by number."""
    assert usage.model is not None
    with transaction(db):
        [digest_id] = db.execute(
            "INSERT INTO digests (user_id, scope, scope_id, scope_name, lang,"
            " detail, text, model, created_at) VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)"
            " RETURNING id",
            (
                user_id,
                asked.view,
                asked.id,
                digest.name,
                language.tag,
                digest.detail,
                usage.model,
                db_time(datetime.now(UTC)),
            ),
        ).fetchone()
        db.executemany(
            "INSERT INTO digest_items (digest_id, item_id, position, rank, theme)"
            " SELECT ?, id, ?, ?, ? FROM items WHERE id = ?",
            (
                (digest_id, position, rank, theme, item_id)
                for position, (item_id, rank, theme) in enumerate(
                    zip(digest.covered, digest.ranks, digest.themes, strict=True)
                )
            ),
        )
        db.executemany(
            "INSERT INTO digest_themes (digest_id, number, name, topic_id)"
            " SELECT ?, ?, ?, (SELECT id FROM topics WHERE id = ?)",
            (
                (digest_id, number, name, topic_id)
                for number, (name, topic_id) in enumerate(digest.theme_names(named), 1)
            ),
        )
        if digest.grouping.deep:
            db.execute("UPDATE digests SET deep = 1 WHERE id = ?", (digest_id,))
        db.executemany(
            "INSERT INTO digest_episodes (digest_id, number, kind, theme)"
            " VALUES (?, ?, ?, ?)",
            (
                (digest_id, number, kind, theme)
                for number, (kind, theme) in enumerate(_episodes(digest), 1)
            ),
        )
        covered = {
            item_id
            for (item_id,) in db.execute(
                "SELECT item_id FROM digest_items WHERE digest_id = ?", (digest_id,)
            )
        }
        db.execute(
            "UPDATE digests SET text = ? WHERE id = ?",
            (own_links(text, covered), digest_id),
        )
        if asked.view == "picked":
            # Its stories' other picked articles too, so the next digest
            # doesn't tell a story again.
            db.execute(
                "UPDATE item_state SET picked_at = NULL WHERE user_id = ?"
                " AND (item_id, picked_at) IN"
                " (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
                " AND item_id IN (SELECT m.id FROM items i"
                " JOIN items m ON coalesce(m.cluster_id, m.id)"
                " = coalesce(i.cluster_id, i.id)"
                " WHERE i.id IN (SELECT value FROM json_each(?)))",
                (user_id, json.dumps([*picks.items()]), json.dumps(sorted(covered))),
            )
    return _digest(db, user_id, digest_id)


def _picks(db: sqlite3.Connection, user_id: int) -> dict[int, str]:
    """The articles picked, each with its pick time."""
    return dict(
        db.execute(
            "SELECT item_id, picked_at FROM item_state"
            " WHERE user_id = ? AND picked_at IS NOT NULL",
            (user_id,),
        )
    )


def scope_name(db: sqlite3.Connection, view: str, view_id: int | None) -> str:
    """The name of a source, topic, saved search or category as the sidebar
    shows it, ""
    for the Stream, Today, Picked or one deleted meanwhile."""
    query = {
        "source": "SELECT coalesce(custom_title, title) FROM sources WHERE id = ?",
        "topic": "SELECT name FROM topics WHERE id = ?",
        "saved": "SELECT name FROM saved_searches WHERE id = ?",
        "category": "SELECT name FROM categories WHERE id = ?",
    }.get(view)
    if query is None:
        return ""
    row = db.execute(query, (view_id,)).fetchone()
    return "" if row is None else row[0]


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
    "d.id, d.scope, d.scope_id, d.scope_name, d.lang,"
    " d.model, d.created_at,"
    " (SELECT count(*) FROM digest_items WHERE digest_id = d.id),"
    f" (SELECT count(*){_UNREAD}),"
    " (SELECT sum(seconds) FROM digest_episodes"
    " WHERE digest_id = d.id AND audio_file IS NOT NULL)"
)
_COLUMN_COUNT = 10


def _row(row: tuple) -> DigestRow:
    (
        digest_id,
        view,
        view_id,
        name,
        lang,
        model,
        created_at,
        articles,
        unread,
        audio_seconds,
    ) = row
    return DigestRow(
        id=digest_id,
        scope=DigestScope(view=view, id=view_id, name=name),
        lang=lang,
        model=model,
        created_at=datetime.fromisoformat(created_at),
        articles=articles,
        unread=unread,
        audio_seconds=audio_seconds,
    )


def _digest(db: sqlite3.Connection, user_id: int, digest_id: int) -> Digest:
    row = db.execute(
        f"SELECT {_COLUMNS}, d.text, d.deep FROM digests d"
        " WHERE d.id = ? AND d.user_id = ?",
        (digest_id, user_id),
    ).fetchone()
    if row is None:
        raise _not_found()
    placed = db.execute(
        "SELECT item_id, theme FROM digest_items WHERE digest_id = ? ORDER BY position",
        (digest_id,),
    ).fetchall()
    themes = [
        DigestTheme(
            number=number,
            name=name,
            items=[item_id for item_id, theme in placed if theme == number],
        )
        for number, name in db.execute(
            "SELECT number, name FROM digest_themes WHERE digest_id = ?"
            " ORDER BY number",
            (digest_id,),
        )
    ]
    visible = db.execute(
        f"SELECT {ROW_COLUMNS}"
        " FROM digest_items d JOIN items i ON i.id = d.item_id"
        " LEFT JOIN item_state s ON s.item_id = i.id AND s.user_id = ?"
        " WHERE d.digest_id = ? AND i.hidden_at IS NULL ORDER BY d.position",
        (user_id, digest_id),
    ).fetchall()
    ids = [found[0] for found in visible]
    sources, others = sources_of(db, ids), story_others_of(db, ids)
    return Digest(
        **_row(row[:_COLUMN_COUNT]).model_dump(),
        episodes=episodes(db, digest_id),
        text=row[-2],
        items=[item_id for item_id, _ in placed],
        themes=themes,
        deep=bool(row[-1]),
        stories=[
            item_row(found, sources.get(found[0], []), others.get(found[0], 0), None)
            for found in visible
        ],
    )


def _not_found() -> Problem:
    return Problem(404, "not_found", "This digest doesn't exist.")
