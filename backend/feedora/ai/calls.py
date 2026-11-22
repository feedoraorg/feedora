"""`call()`, which every AI completion goes through: it streams the task's
answer and writes one `llm_usage` row when the call ends, once the provider
accepted it: finished, stopped by its consumer, or broken mid-way, since the
provider bills each. A call refused before its answer started writes none.
`speak()` does the same for one speech call, its characters as `tokens_in`.
"""

import logging
import sqlite3
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from datetime import UTC, datetime

from feedora.ai.client import Client, Target, Usage
from feedora.ai.limits import Priority
from feedora.ai.tasks import LlmTask
from feedora.core.db import db_time, transaction
from feedora.core.settings import read_settings

log = logging.getLogger(__name__)


async def call(
    client: Client,
    db: sqlite3.Connection,
    task: LlmTask,
    target: Target,
    messages: Sequence[Mapping[str, str]],
    *,
    usage: Usage,
    item_id: int | None = None,
    priority: Priority = Priority.USER,
    automatic: bool = False,
) -> AsyncGenerator[str]:
    """The answer's text as it comes, on the writer connection `db`. Close it
    with `contextlib.aclosing`; `usage`, new for each call, then holds what
    was used. An `automatic` call is one no person asked for, such as an
    automatic summary."""
    if usage != Usage():
        raise ValueError("Each call needs a new Usage")
    try:
        async with aclosing(
            client.stream_chat(target, messages, usage=usage, priority=priority)
        ) as stream:
            async for delta in stream:
                yield delta
    finally:
        if usage.accepted:
            try:
                _record(db, task.name, target, item_id, usage, automatic)
            except sqlite3.Error as error:
                # The answer was delivered, or its stop or error must go on.
                log.error(
                    "AI usage not recorded",
                    extra={"fields": {"task": task.name, "error": error}},
                )


SPEECH_TASK = "speech"
"""The usage rows' task of a speech call, Preview included."""


async def speak(
    client: Client,
    db: sqlite3.Connection,
    target: Target,
    text: str,
    voice: str,
    *,
    priority: Priority = Priority.USER,
) -> bytes:
    """The audio of `text` (MP3, or WAV from a PCM-only model), with its usage
    row on the writer connection `db`."""
    usage = Usage()
    try:
        return await client.speech(target, text, voice, usage=usage, priority=priority)
    finally:
        if usage.accepted:
            try:
                _record(db, SPEECH_TASK, target, None, usage, False)
            except sqlite3.Error as error:
                log.error(
                    "AI usage not recorded",
                    extra={"fields": {"task": SPEECH_TASK, "error": error}},
                )


def mark_ai_action(db: sqlite3.Connection, user_id: int, item_id: int) -> bool:
    """A ranking signal (`item_state.ai_action_at`), set by each user-initiated
    AI action on an article once its call goes out, whatever its outcome.
    Whether it teaches the ranking: only with reading activity on."""
    with transaction(db):
        db.execute(
            "INSERT INTO item_state (user_id, item_id, ai_action_at) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET ai_action_at = excluded.ai_action_at",
            (user_id, item_id, db_time(datetime.now(UTC))),
        )
        return read_settings(db, user_id).use_reading_activity


def _record(
    db: sqlite3.Connection,
    task: str,
    target: Target,
    item_id: int | None,
    usage: Usage,
    automatic: bool,
) -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO llm_usage (task, provider_id, model, item_id, tokens_in,"
            " tokens_out, cost, created_at, automatic)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task,
                target.provider_id,
                usage.model,
                item_id,
                usage.tokens_in,
                usage.tokens_out,
                usage.cost,
                db_time(datetime.now(UTC)),
                automatic,
            ),
        )
