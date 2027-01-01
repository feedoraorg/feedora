# SPDX-License-Identifier: AGPL-3.0-only

"""The `audio` loop (architecture §12): makes the audio digests' episodes
asked for, one at a time, in their digests' and their own order.

An episode asked for has `status = 'making'` and a new `job` token, which the
job checks at each step; Create all queues the others (`status = 'queued'`),
each made in turn. Its job writes the narration script on the text
model and stores it at once, unless the episode has one from before, then
speaks it segment by segment on the Speech model, saving `progress` (the share
of the calls done, the script one of them) after each call. Cancel sets the
status to 'cancelled', which the job sees after its current call. A failed or
cancelled job keeps no file but keeps the script, so the transcript stays and
starting again, or Re-create audio, speaks it without a new script call; each
call made is in the usage. The MP3 is written whole, then the episode is
marked ready with its voice and length.

A speech call refused for a rate limit, or failing on the provider's side, is
tried again after the provider's pause, up to 3 times, before the job fails:
a background job can wait, and five long calls in a row meet a provider's
limits more often than one. One the provider may have taken (no answer in time,
audio cut mid-way) may be billed, so it isn't sent again unasked: the job fails.
The segments spoken stay in memory for a retry, which speaks only the others.

A job cut short by a restart starts again with the speech of its script."""

import asyncio
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from starlette.datastructures import State

from feedora.ai.calls import speak
from feedora.ai.client import ProviderError, Target, paused_for
from feedora.ai.language import INTERFACE_LANGUAGES, output_language
from feedora.ai.models import read_target, read_voice
from feedora.ai.output_ratios import learn
from feedora.ai.price_factors import learn_factor
from feedora.ai.speech import store_whole
from feedora.ai.tasks.base import Detail, Language
from feedora.ai.tasks.scripts import SCRIPT_SECTIONS
from feedora.ai.tasks.text import spoken_words
from feedora.audio.files import audio_dir, audio_path
from feedora.audio.formats import join, seconds, suffix
from feedora.audio.lengths import learn_length
from feedora.audio.mp3 import segments
from feedora.audio.pace import learn_pace
from feedora.audio.retention import remove_old_audio
from feedora.audio.script import OUTPUT_TASK, planned_script, write_script
from feedora.core.db import db_time, transaction
from feedora.core.jobs import Pass
from feedora.core.problems import Problem
from feedora.core.settings import audio_keep_days

log = logging.getLogger(__name__)

SPEECH_TRIES = 4
"""A speech call and up to 3 more after a rate limit or a server error."""
RETRIED = frozenset({"ai_rate_limited", "ai_unreachable"})
"""Worth trying again: a refusal for now, a server error or no connection."""
SERVER_WAIT_SECONDS = 5.0
"""The first wait after a server error, doubling; a rate limit waits for the
provider's pause."""

# Replaced in tests, with the provider limits' clock.
_sleep = asyncio.sleep
_now = time.monotonic


@dataclass(frozen=True)
class _Asked:
    digest_id: int
    number: int
    job: int
    user_id: int
    lang: str
    text: str
    detail: Detail
    # Written before: spoken again, with no script call.
    script: str | None

    @property
    def key(self) -> tuple[int, int, int]:
        """The values of `_THIS_JOB`."""
        return self.digest_id, self.number, self.job


@dataclass(frozen=True)
class _Spoken:
    """The segments spoken so far of the last episode made, for its retry."""

    # The episode, its segments and what speaks them.
    key: tuple
    audio: list[bytes]


class _Stopped(Exception):
    """Cancelled, or deleted, while it was being made."""


class AudioLoop:
    """The pass of the `audio` job, on the app's writer connection."""

    def __init__(self, state: State) -> None:
        self._state = state
        self._spoken: _Spoken | None = None

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    async def run_pass(self) -> Pass:
        # Woken by a change of Keep audio files, which applies at once.
        db = self._db
        folder = audio_dir(self._state.config.data_dir)
        remove_old_audio(db, folder, datetime.now(UTC), audio_keep_days(db))
        rows = self._db.execute(
            "SELECT e.digest_id, e.number, e.job, d.user_id, d.lang, d.text,"
            " d.detail, e.script FROM digest_episodes e"
            " JOIN digests d ON d.id = e.digest_id"
            " WHERE e.status IN ('making', 'queued')"
            # One cut short by a restart first, then the queue in order.
            " ORDER BY e.status != 'making', e.digest_id, e.number"
        ).fetchall()
        if not rows:
            return Pass()
        asked = _Asked(*rows[0])
        # Also for one already being made: on a full disk this fails before
        # anything is paid for, at each try, rather than after it.
        with transaction(db):
            db.execute(
                "UPDATE digest_episodes SET status = 'making', progress = 0"
                f" WHERE {_THIS_JOB} AND status IN ('making', 'queued')",
                asked.key,
            )
        try:
            await self._make(asked)
        except _Stopped:
            self._spoken = None
        except Problem as error:
            self._failed(asked, error)
        except Exception:
            self._failed(asked, Problem(500, "internal_error", "It failed."))
            raise
        return Pass(backlog=len(rows) - 1, next_check=0 if len(rows) > 1 else None)

    async def _make(self, asked: _Asked) -> None:
        db, state = self._db, self._state
        target, _, voice = read_voice(db, state.secrets)
        script = asked.script
        written = 0
        if script is None:
            script = await self._script(asked)
            written = 1
        pieces = segments(script)
        if not pieces:
            raise ProviderError("ai_bad_response", "The model wrote no script.")
        steps = written + len(pieces)
        if written:
            self._progress(asked, 1 / steps, script)
        key = (
            (asked.digest_id, asked.number, pieces),
            (target.base_url, target.model, target.extra_json, voice),
        )
        if self._spoken is None or self._spoken.key != key:
            self._spoken = _Spoken(key, [])
        audio = self._spoken.audio
        left = pieces[len(audio) :]
        for done, piece in enumerate(left, start=written + len(audio) + 1):
            audio.append(await self._speak(asked, target, piece, voice))
            self._progress(asked, done / steps)
        try:
            # Off the event loop: an answer that is no MP3 is searched for one
            # byte by byte.
            data = await asyncio.to_thread(join, audio)
        except ValueError:
            self._spoken = None
            raise ProviderError(
                "ai_bad_response", "Its audio can't be read, or changes format."
            ) from None
        path = audio_path(state.config.data_dir, *asked.key, suffix(data))
        await asyncio.to_thread(store_whole, path, data)
        self._spoken = None
        length = seconds(data)
        with transaction(db):
            stored = db.execute(
                "UPDATE digest_episodes SET status = 'ready', progress = 1,"
                " error = NULL, voice = ?, audio_file = ?, seconds = ?,"
                " created_at = ?"
                f" WHERE {_THIS_JOB} AND status = 'making'",
                (voice, path.name, length, db_time(datetime.now(UTC)), *asked.key),
            ).rowcount
            if stored:
                learn_pace(db, target, voice, spoken_words(script), length)
        if not stored:
            path.unlink(missing_ok=True)

    async def _script(self, asked: _Asked) -> str:
        db, state = self._db, self._state
        target, setting = read_target(db, state.secrets, SCRIPT_SECTIONS.model)
        language = output_language(db, asked.user_id)
        if language.tag != asked.lang:
            # The output language changed since the digest was written.
            language = INTERFACE_LANGUAGES.get(
                asked.lang, Language(asked.lang, asked.lang)
            )
        planned = planned_script(
            db,
            asked.digest_id,
            asked.number,
            asked.text,
            detail=asked.detail,
            language=language,
            setting=setting,
        )
        script = await write_script(
            state.ai_client,
            db,
            target,
            planned,
            check=lambda: self._check(asked),
            **setting.prompt_options(language),
        )
        if script.whole:
            learn(db, setting, OUTPUT_TASK, planned.words, script.usage)
            # The model's words only: the app reads the round-up itself.
            written = spoken_words(script.text) - planned.read_words
            learn_length(db, setting, planned.words, written)
        learn_factor(db, setting, script.usage)
        return script.text

    async def _speak(
        self, asked: _Asked, target: Target, text: str, voice: str
    ) -> bytes:
        """One segment's MP3, tried again after a rate limit or a server
        error, unless the provider may have taken the call."""
        client = self._state.ai_client
        for attempt in range(1, SPEECH_TRIES + 1):
            try:
                return await speak(
                    client,
                    self._db,
                    target,
                    text,
                    voice,
                    check=lambda: self._check(asked),
                )
            except ProviderError as error:
                if (
                    error.code not in RETRIED
                    or error.maybe_taken
                    or attempt == SPEECH_TRIES
                ):
                    raise
                # A rate limit paused the provider: its pause is the wait.
                wait = 0.0
                if error.code != "ai_rate_limited":
                    wait = SERVER_WAIT_SECONDS * 2 ** (attempt - 1)
            until = _now() + wait
            while paused_for(client.limits, target) is not None or _now() < until:
                await _sleep(1.0)
                self._check(asked)
        raise AssertionError("unreachable")

    def _check(self, asked: _Asked) -> None:
        """Raises `_Stopped` once it was cancelled, started again or deleted."""
        if not self._db.execute(
            f"SELECT 1 FROM digest_episodes WHERE {_THIS_JOB} AND status = 'making'",
            asked.key,
        ).fetchone():
            raise _Stopped

    def _progress(self, asked: _Asked, share: float, script: str | None = None) -> None:
        """Saved after each call, with the script once it is written; raises
        `_Stopped` once it was cancelled, started again or deleted meanwhile.
        A script written then is kept all the same: it was paid for."""
        with transaction(self._db):
            if script is not None:
                self._db.execute(
                    f"UPDATE digest_episodes SET script = ? WHERE {_THIS_JOB}",
                    (script, *asked.key),
                )
            saved = self._db.execute(
                "UPDATE digest_episodes SET progress = ?"
                f" WHERE {_THIS_JOB} AND status = 'making'",
                (share, *asked.key),
            ).rowcount
        if not saved:
            raise _Stopped

    def _failed(self, asked: _Asked, error: Problem) -> None:
        log.warning(
            "Audio digest failed",
            extra={
                "fields": {
                    "digest": asked.digest_id,
                    "episode": asked.number,
                    "code": error.code,
                }
            },
        )
        with transaction(self._db):
            self._db.execute(
                "UPDATE digest_episodes SET status = 'failed', error = ?"
                f" WHERE {_THIS_JOB} AND status = 'making'",
                (json.dumps(error.fields()), *asked.key),
            )


_THIS_JOB = "digest_id = ? AND number = ? AND job = ?"
"""An episode, while its job is the one asked for."""
