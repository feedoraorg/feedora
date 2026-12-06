"""The audio digest of a text digest (architecture §12), in episodes: each
one's estimate, starting and cancelling its job, and its MP3, served with HTTP
Range."""

import json
import sqlite3
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from feedora.ai.language import output_language
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.output_ratios import expected
from feedora.ai.price_factors import factor
from feedora.ai.tasks import SCRIPT_SECTIONS, Language, spoken_words
from feedora.audio.files import audio_dir, remove_audio
from feedora.audio.formats import MEDIA_TYPES
from feedora.audio.job import no_voice
from feedora.audio.lengths import written_share
from feedora.audio.pace import pace
from feedora.audio.script import OUTPUT_TASK, planned_script
from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.core.problems import Problem
from feedora.core.settings import AUDIO_JOB
from feedora.items.listing import MAX_ID

router = APIRouter(prefix="/digests")

DigestId = Annotated[int, Path(ge=1, le=MAX_ID)]
EpisodeNumber = Annotated[int, Path(ge=1, le=100)]

SPOKEN_WORD_CHARACTERS = 6
"""About the characters a spoken word takes, its space included."""


class AudioEstimate(BaseModel):
    # The narration's expected length: the planned script's words, or the
    # stored script's, at the voice's pace.
    seconds: float
    # USD: the script calls (their prompts, and the planned words at the
    # model's output tokens a word) and the planned words' characters at the
    # Speech price, or with a stored script its characters at the Speech
    # price alone; null when a price isn't set.
    cost: float | None


class AudioError(BaseModel):
    # As a problem's: the frontend's message for the code, else the detail,
    # then the provider's own words, if any.
    code: str
    detail: str
    said: str | None = None


class Episode(BaseModel):
    # From 1, in the order they are played.
    number: int
    # The whole digest, or a themed digest's overview, one theme (its
    # number) or Other stories.
    kind: Literal["whole", "overview", "theme", "other"]
    theme: int | None
    # Null until one is asked for.
    status: Literal["queued", "making", "ready", "failed", "cancelled"] | None
    # While making: the share of its calls done, the script one of them.
    progress: float | None
    # Why it failed.
    error: AudioError | None
    # The last one made: the script, shown as the transcript, and whether
    # its file is still kept (Keep audio files may have deleted it).
    script: str | None
    file: bool
    seconds: float | None
    created_at: datetime | None


_COLUMNS = (
    "number, kind, theme, status, progress, error, script,"
    " audio_file IS NOT NULL, seconds, created_at"
)


def episodes(db: sqlite3.Connection, digest_id: int) -> list[Episode]:
    """The digest's episodes, in order."""
    return [
        _episode_of(row)
        for row in db.execute(
            f"SELECT {_COLUMNS} FROM digest_episodes WHERE digest_id = ?"
            " ORDER BY number",
            (digest_id,),
        )
    ]


def _episode_of(row: tuple) -> Episode:
    number, kind, theme, status, progress, error, script, file, seconds, created = row
    return Episode(
        number=number,
        kind=kind,
        theme=theme,
        status=status,
        progress=progress if status == "making" else None,
        error=_error(error) if status == "failed" else None,
        script=script,
        file=bool(file),
        seconds=seconds,
        created_at=None if created is None else datetime.fromisoformat(created),
    )


def _error(stored: str | None) -> AudioError:
    if stored is None:
        return AudioError(code="internal_error", detail="It failed.")
    return AudioError(**json.loads(stored))


@router.get("/{digest_id}/episodes/{number}/audio/estimate")
async def estimate_audio(
    digest_id: DigestId,
    number: EpisodeNumber,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> AudioEstimate:
    db = request.app.state.db.reader
    text = _text(db, session.user_id, digest_id, number)
    return _estimate(request, session, digest_id, [(number, text)])


@router.get("/{digest_id}/audio/estimate")
async def estimate_all_audio(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> AudioEstimate:
    """Create all's: the sum of the episodes not made or being made."""
    db = request.app.state.db.reader
    text = _text(db, session.user_id, digest_id, 1)
    numbers = [
        (number, text)
        for (number,) in db.execute(
            "SELECT number FROM digest_episodes WHERE digest_id = ?"
            " AND status IS NOT 'ready' ORDER BY number",
            (digest_id,),
        )
    ]
    return _estimate(request, session, digest_id, numbers)


def _estimate(
    request: Request,
    session: Session,
    digest_id: int,
    episodes: list[tuple[int, str]],
) -> AudioEstimate:
    state = request.app.state
    db = state.db.reader
    _, script = read_target(db, state.secrets, SCRIPT_SECTIONS.model)
    voice_target, speech = read_target(db, state.secrets, "speech")
    # As starting would: the page then shows the setup link, not a button.
    if speech.voice is None:
        raise no_voice()
    words_a_minute = pace(db, voice_target, speech.voice)
    speech_price = speech.price_in
    language = output_language(db, session.user_id)
    words = 0.0
    cost: float | None = 0.0
    for number, text in episodes:
        said, price = _spoken(
            db, script, digest_id, number, text, language, speech_price
        )
        words += said
        cost = None if cost is None or price is None else cost + price
    return AudioEstimate(seconds=words / words_a_minute * 60, cost=cost)


def _spoken(
    db: sqlite3.Connection,
    script: ModelSetting,
    digest_id: int,
    number: int,
    text: str,
    language: Language,
    speech_price: float | None,
) -> tuple[float, float | None]:
    """One episode's spoken words and cost."""
    written, detail = db.execute(
        "SELECT e.script, d.detail FROM digest_episodes e"
        " JOIN digests d ON d.id = e.digest_id"
        " WHERE e.digest_id = ? AND e.number = ?",
        (digest_id, number),
    ).fetchone()
    if written is not None:
        # Spoken again, with no script call.
        cost = None if speech_price is None else len(written) * speech_price / 1e6
        return spoken_words(written), cost
    planned = planned_script(
        db,
        digest_id,
        number,
        text,
        detail=detail,
        language=language,
        setting=script,
    )
    answer = expected(db, script, OUTPUT_TASK, planned.words)
    # Spoken: the words the model writes for those planned, its output
    # tokens learned on the planned ones, and the round-up the app reads.
    said = planned.words * written_share(db, script) + planned.read_words
    cost = None
    if None not in (script.price_in, answer.cost, speech_price):
        script_cost = planned.tokens * (script.price_in or 0) / 1e6
        cost = (script_cost + (answer.cost or 0)) * factor(
            db, script
        ) + said * SPOKEN_WORD_CHARACTERS * (speech_price or 0) / 1e6
    return said, cost


@router.post("/{digest_id}/episodes/{number}/audio", status_code=202)
async def start_audio(
    digest_id: DigestId,
    number: EpisodeNumber,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Episode:
    """Starts making the episode's audio; nothing new while it is being made.
    Made before (Re-create audio), its file goes first, and its script stays
    to be spoken again: a job that then fails or is cancelled keeps no file."""
    state = request.app.state
    db = state.db.writer
    _text(db, session.user_id, digest_id, number)
    read_target(db, state.secrets, SCRIPT_SECTIONS.model)
    _, speech = read_target(db, state.secrets, "speech")
    if speech.voice is None:
        raise no_voice()
    with transaction(db):
        started = db.execute(
            "UPDATE digest_episodes SET status = 'making', progress = 0,"
            " error = NULL, job = abs(random()), voice = NULL,"
            " audio_file = NULL, seconds = NULL, created_at = NULL"
            " WHERE digest_id = ? AND number = ? AND status IS NOT 'making'",
            (digest_id, number),
        ).rowcount
    if started:
        remove_audio(state.config.data_dir, digest_id, number)
        state.jobs.wake(AUDIO_JOB)
    return _episode(db, digest_id, number)


@router.post("/{digest_id}/audio", status_code=202)
async def start_all_audio(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> list[Episode]:
    """Create all: queues every episode not made, or that failed or was
    cancelled, to be made in order, one at a time; a script kept from
    before is spoken again."""
    state = request.app.state
    db = state.db.writer
    _text(db, session.user_id, digest_id, 1)
    read_target(db, state.secrets, SCRIPT_SECTIONS.model)
    _, speech = read_target(db, state.secrets, "speech")
    if speech.voice is None:
        raise no_voice()
    with transaction(db):
        queued = db.execute(
            "UPDATE digest_episodes SET status = 'queued', progress = 0,"
            " error = NULL, job = abs(random()), voice = NULL,"
            " audio_file = NULL, seconds = NULL, created_at = NULL"
            " WHERE digest_id = ?"
            " AND (status IS NULL OR status IN ('failed', 'cancelled'))",
            (digest_id,),
        ).rowcount
    if queued:
        state.jobs.wake(AUDIO_JOB)
    return episodes(db, digest_id)


@router.post("/{digest_id}/episodes/{number}/audio/cancel", status_code=204)
async def cancel_audio(
    digest_id: DigestId,
    number: EpisodeNumber,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Stops after the job's current call, or before a queued one starts;
    what was spent stays in the usage."""
    db = request.app.state.db.writer
    _text(db, session.user_id, digest_id, number)
    with transaction(db):
        db.execute(
            "UPDATE digest_episodes SET status = 'cancelled'"
            " WHERE digest_id = ? AND number = ?"
            " AND status IN ('making', 'queued')",
            (digest_id, number),
        )
    return Response(status_code=204)


@router.get(
    "/{digest_id}/episodes/{number}/audio",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def audio_file(
    digest_id: DigestId,
    number: EpisodeNumber,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> FileResponse:
    state = request.app.state
    db = state.db.reader
    _text(db, session.user_id, digest_id, number)
    [name] = db.execute(
        "SELECT audio_file FROM digest_episodes WHERE digest_id = ? AND number = ?",
        (digest_id, number),
    ).fetchone()
    path = audio_dir(state.config.data_dir) / (name or "")
    if name is None or path.suffix not in MEDIA_TYPES or not path.is_file():
        raise Problem(404, "not_found", "This digest has no audio.")
    return FileResponse(path, media_type=MEDIA_TYPES[path.suffix])


def _text(db: sqlite3.Connection, user_id: int, digest_id: int, number: int) -> str:
    """The digest's text, if it is the user's and has that episode."""
    row = db.execute(
        "SELECT d.text FROM digests d JOIN digest_episodes e ON e.digest_id = d.id"
        " WHERE d.id = ? AND d.user_id = ? AND e.number = ?",
        (digest_id, user_id, number),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This digest or episode doesn't exist.")
    return row[0]


def _episode(db: sqlite3.Connection, digest_id: int, number: int) -> Episode:
    row = db.execute(
        f"SELECT {_COLUMNS} FROM digest_episodes WHERE digest_id = ? AND number = ?",
        (digest_id, number),
    ).fetchone()
    return _episode_of(row)
