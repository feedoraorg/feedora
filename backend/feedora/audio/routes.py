"""The audio digest of a text digest (architecture §12): its estimate,
starting and cancelling its job, and its MP3, served with HTTP Range."""

import json
import sqlite3
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.output_ratios import expected
from feedora.ai.price_factors import factor
from feedora.ai.tasks import SCRIPT_SECTIONS, spoken_words
from feedora.audio.formats import MEDIA_TYPES
from feedora.audio.job import audio_dir, no_voice, remove_audio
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


class DigestAudio(BaseModel):
    # Null until one is asked for.
    status: Literal["making", "ready", "failed", "cancelled"] | None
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


AUDIO_COLUMNS = (
    "d.audio_status, d.audio_progress, d.audio_error, d.script,"
    " d.audio_file IS NOT NULL, d.audio_seconds, d.audio_created_at"
)
"""The columns `digest_audio` reads, of `digests d`."""


def digest_audio(row: tuple) -> DigestAudio:
    status, progress, error, script, file, seconds, created_at = row
    return DigestAudio(
        status=status,
        progress=progress if status == "making" else None,
        error=_error(error) if status == "failed" else None,
        script=script,
        file=bool(file),
        seconds=seconds,
        created_at=None if created_at is None else datetime.fromisoformat(created_at),
    )


def _error(stored: str | None) -> AudioError:
    if stored is None:
        return AudioError(code="internal_error", detail="It failed.")
    return AudioError(**json.loads(stored))


@router.get("/{digest_id}/audio/estimate")
async def estimate_audio(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> AudioEstimate:
    state = request.app.state
    db = state.db.reader
    text = _text(db, session.user_id, digest_id)
    _, script = read_target(db, state.secrets, SCRIPT_SECTIONS.model)
    voice_target, speech = read_target(db, state.secrets, "speech")
    # As starting would: the page then shows the setup link, not a button.
    if speech.voice is None:
        raise no_voice()
    written, detail = db.execute(
        "SELECT script, detail FROM digests WHERE id = ?", (digest_id,)
    ).fetchone()
    words_a_minute = pace(db, voice_target, speech.voice)
    speech_price = speech.price_in
    if written is not None:
        # Spoken again, with no script call.
        cost = None if speech_price is None else len(written) * speech_price / 1e6
        return AudioEstimate(
            seconds=spoken_words(written) / words_a_minute * 60, cost=cost
        )
    planned = planned_script(
        db,
        digest_id,
        text,
        detail=detail,
        language=output_language(db, session.user_id),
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
    return AudioEstimate(seconds=said / words_a_minute * 60, cost=cost)


@router.post("/{digest_id}/audio", status_code=202)
async def start_audio(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> DigestAudio:
    """Starts making the digest's audio; nothing new while it is being made.
    Made before (Re-create audio), its file goes first, and its script stays
    to be spoken again: a job that then fails or is cancelled keeps no file."""
    state = request.app.state
    db = state.db.writer
    _text(db, session.user_id, digest_id)
    read_target(db, state.secrets, SCRIPT_SECTIONS.model)
    _, speech = read_target(db, state.secrets, "speech")
    if speech.voice is None:
        raise no_voice()
    with transaction(db):
        started = db.execute(
            "UPDATE digests SET audio_status = 'making', audio_progress = 0,"
            " audio_error = NULL, audio_job = abs(random()),"
            " voice = NULL, audio_file = NULL, audio_seconds = NULL,"
            " audio_created_at = NULL"
            " WHERE id = ? AND audio_status IS NOT 'making'",
            (digest_id,),
        ).rowcount
    if started:
        remove_audio(state.config.data_dir, digest_id)
        state.jobs.wake(AUDIO_JOB)
    return _audio(db, digest_id)


@router.post("/{digest_id}/audio/cancel", status_code=204)
async def cancel_audio(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Response:
    """Stops after the job's current call; what was spent stays in the usage."""
    db = request.app.state.db.writer
    _text(db, session.user_id, digest_id)
    with transaction(db):
        db.execute(
            "UPDATE digests SET audio_status = 'cancelled'"
            " WHERE id = ? AND audio_status = 'making'",
            (digest_id,),
        )
    return Response(status_code=204)


@router.get(
    "/{digest_id}/audio",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def audio_file(
    digest_id: DigestId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> FileResponse:
    state = request.app.state
    db = state.db.reader
    _text(db, session.user_id, digest_id)
    [name] = db.execute(
        "SELECT audio_file FROM digests WHERE id = ?", (digest_id,)
    ).fetchone()
    path = audio_dir(state.config.data_dir) / (name or "")
    if name is None or path.suffix not in MEDIA_TYPES or not path.is_file():
        raise Problem(404, "not_found", "This digest has no audio.")
    return FileResponse(path, media_type=MEDIA_TYPES[path.suffix])


def _text(db: sqlite3.Connection, user_id: int, digest_id: int) -> str:
    """The digest's text, if it is the user's."""
    row = db.execute(
        "SELECT text FROM digests WHERE id = ? AND user_id = ?", (digest_id, user_id)
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This digest doesn't exist.")
    return row[0]


def _audio(db: sqlite3.Connection, digest_id: int) -> DigestAudio:
    row = db.execute(
        f"SELECT {AUDIO_COLUMNS} FROM digests d WHERE d.id = ?", (digest_id,)
    ).fetchone()
    return digest_audio(row)
