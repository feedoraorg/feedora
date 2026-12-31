# SPDX-License-Identifier: AGPL-3.0-only

"""Keep audio files (architecture §12): an audio digest episode's file (MP3 or
WAV) is deleted once older than the setting, its script kept as the
transcript, with Re-create audio. The daily housekeeping applies it, and so
does the audio loop when the setting changes, so a lower setting deletes at
once. Files no episode names, left by a crash mid-job or a deleted digest, go
too, and so do the `.part` files a crash left mid-write, a preview's as well. An
episode whose file is missing, as after restoring a copy of the database, which
has no audio, gets Re-create audio as well."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, BeforeValidator

from feedora.audio.files import audio_path
from feedora.audio.formats import SUFFIXES
from feedora.auth.sessions import require_session
from feedora.core.db import db_time, transaction
from feedora.core.settings import AudioKeepDays

router = APIRouter(dependencies=[Depends(require_session)])

# Longer than any write takes, so a file being written now stays.
_PART_AGE = timedelta(hours=1)

_OLD = "audio_file IS NOT NULL AND created_at < ?"


class AudioRemoval(BaseModel):
    """What a period would delete now."""

    files: int


def _cutoff(now: datetime, days: int) -> str:
    return db_time(now - timedelta(days=days))


def remove_old_audio(
    db: sqlite3.Connection, audio_dir: Path, now: datetime, days: int
) -> int:
    """Delete the audio files older than `days` (none for 0, Forever), those no
    episode names and old `.part` files, on the writer; how many episodes no
    longer name one."""
    removed = 0
    if days:
        with transaction(db):
            removed = db.execute(
                f"UPDATE digest_episodes SET audio_file = NULL WHERE {_OLD}",
                (_cutoff(now, days),),
            ).rowcount
    # The episodes' files, and those a job is making, which it names once
    # whole.
    kept = set()
    missing = []
    for digest_id, number, job, name, status in db.execute(
        "SELECT digest_id, number, job, audio_file, status FROM digest_episodes"
        " WHERE audio_file IS NOT NULL OR status = 'making'"
    ):
        if status == "making":
            kept |= {
                audio_path(audio_dir.parent, digest_id, number, job, kind).name
                for kind in SUFFIXES
            }
        if name is not None:
            kept.add(name)
            if not (audio_dir / name).is_file():
                missing.append((name,))
    if missing:
        with transaction(db):
            db.executemany(
                "UPDATE digest_episodes SET audio_file = NULL WHERE audio_file = ?",
                missing,
            )
        removed += len(missing)
    if audio_dir.is_dir():
        for kind in SUFFIXES:
            for path in audio_dir.glob(f"*{kind}"):
                if path.name not in kept:
                    path.unlink(missing_ok=True)
        # The previews' too, in a folder of it.
        for path in audio_dir.rglob("*.part"):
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
    """How many audio files Keep audio files set to `days` would delete at once, for
    the confirmation; none for Forever (0)."""
    if not days:
        return AudioRemoval(files=0)
    [files] = request.app.state.db.reader.execute(
        f"SELECT count(*) FROM digest_episodes WHERE {_OLD}",
        (_cutoff(datetime.now(UTC), days),),
    ).fetchone()
    return AudioRemoval(files=files)
