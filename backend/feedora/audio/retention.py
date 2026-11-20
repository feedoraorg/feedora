"""Keep audio files (architecture §12): an audio digest's MP3 is deleted once
older than the setting, its script kept as the transcript, with Re-create
audio. The daily housekeeping applies it, and so does the audio loop when the
setting changes, so a lower setting deletes at once. MP3s no digest names,
left by a crash mid-job or a deleted digest, go too, and so do the `.part`
files a crash left mid-write."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, BeforeValidator

from feedora.auth.sessions import require_session
from feedora.core.db import db_time, transaction
from feedora.core.settings import AudioKeepDays

router = APIRouter(dependencies=[Depends(require_session)])

# Longer than any write takes, so a file being written now stays.
_PART_AGE = timedelta(hours=1)

_OLD = "audio_file IS NOT NULL AND audio_created_at < ?"


class AudioRemoval(BaseModel):
    """What a period would delete now."""

    files: int


def _cutoff(now: datetime, days: int) -> str:
    return db_time(now - timedelta(days=days))


def remove_old_audio(
    db: sqlite3.Connection, audio_dir: Path, now: datetime, days: int
) -> int:
    """Delete the MP3s older than `days` (none for 0, Forever), those no
    digest names and old `.part` files, on the writer; how many digests lost
    theirs."""
    removed = 0
    if days:
        with transaction(db):
            removed = db.execute(
                f"UPDATE digests SET audio_file = NULL WHERE {_OLD}",
                (_cutoff(now, days),),
            ).rowcount
    # The digests' files, and those a job is making, which it names once whole.
    kept = {
        f"{digest_id}.mp3"
        for [digest_id] in db.execute(
            "SELECT id FROM digests"
            " WHERE audio_file IS NOT NULL OR audio_status = 'making'"
        )
    }
    if audio_dir.is_dir():
        for path in audio_dir.glob("*.mp3"):
            if path.name not in kept:
                path.unlink(missing_ok=True)
        for path in audio_dir.glob("*.part"):
            try:
                written = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            except FileNotFoundError:
                continue  # Moved into place meanwhile.
            if now - written > _PART_AGE:
                path.unlink(missing_ok=True)
    return removed


@router.get("/settings/audio-removal")
async def get_audio_removal(
    # A query string is text, which a Literal of numbers takes only as a number.
    days: Annotated[AudioKeepDays, Query(), BeforeValidator(int)],
    request: Request,
) -> AudioRemoval:
    """How many MP3s Keep audio files set to `days` would delete at once, for
    the confirmation; none for Forever (0)."""
    if not days:
        return AudioRemoval(files=0)
    [files] = request.app.state.db.reader.execute(
        f"SELECT count(*) FROM digests WHERE {_OLD}",
        (_cutoff(datetime.now(UTC), days),),
    ).fetchone()
    return AudioRemoval(files=files)
