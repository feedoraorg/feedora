# SPDX-License-Identifier: AGPL-3.0-only

"""`call()`, which every AI completion goes through: it streams the task's
answer and writes one `llm_usage` row when the call ends, once the provider
accepted it: finished, stopped by its consumer, or broken mid-way, since the
provider bills each. A call refused before its answer started writes none.
`speak()` does the same for one speech call, its characters as `tokens_in`.
"""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime

from starlette.datastructures import State

from feedora.ai.client import Client, ProviderError, Target, Usage, paused_for
from feedora.ai.limits import Priority
from feedora.ai.tasks.answers import looping
from feedora.ai.tasks.base import LlmTask
from feedora.audio.formats import seconds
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
    check: Callable[[], None] = lambda: None,
) -> AsyncGenerator[str]:
    """The answer's text as it comes, on the writer connection `db`. Close it
    with `contextlib.aclosing`; `usage`, new for each call, then holds what
    was used. An `automatic` call is one no person asked for, such as an
    automatic summary. `check` runs once the call's turn comes: what it raises
    leaves it unsent."""
    if usage != Usage():
        raise ValueError("Each call needs a new Usage")
    try:
        async with aclosing(
            client.stream_chat(
                target, messages, usage=usage, priority=priority, check=check
            )
        ) as stream:
            async for delta in stream:
                yield delta
    finally:
        _record(db, task.name, target, usage, item_id, automatic)


async def whole_answer(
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
    check: Callable[[], None] = lambda: None,
) -> str:
    """The answer of a `call` that no one watches being written."""
    async with aclosing(
        call(
            client,
            db,
            task,
            target,
            messages,
            usage=usage,
            item_id=item_id,
            priority=priority,
            automatic=automatic,
            check=check,
        )
    ) as deltas:
        return "".join([delta async for delta in deltas])


SENT_AGAIN = frozenset({"ai_rate_limited", "ai_incomplete"})
"""The failures a call of a digest or an audio script is sent once more after:
one 429 or one cut answer would otherwise lose every other call's work."""

MAX_PAUSE_WAITED = 60.0
"""The longest pause waited for before sending again; a longer one fails."""


@dataclass(frozen=True)
class Answered:
    text: str
    whole: bool
    """Answered on its first try and to its end: neither cut short and sent
    again nor stopped as it looped, so its usage measures the plan."""


async def answer(
    client: Client,
    db: sqlite3.Connection,
    task: LlmTask,
    target: Target,
    prompt: str,
    usages: list[Usage],
    *,
    check: Callable[[], None] = lambda: None,
    seen: Callable[[str], None] = lambda text: None,
) -> Answered:
    """One call of a digest or an audio script (architecture §12, Writing):
    its answer, stopped once it loops, sent once more after a failure in
    `SENT_AGAIN` (a rate limit once its pause ends). Each try first waits
    out a pause of `MAX_PAUSE_WAITED` at most. Each try's usage goes to
    `usages`; `check` runs before each try, while it waits and as it goes out;
    `seen` gets the try's answer so far as each chunk comes."""
    whole = True
    for tried in (False, True):
        # A pause another call set is waited out first: refused before it
        # goes out, this call would spend its one retry unsent.
        await _pause_waited(client, target, check)
        check()
        usage, parts = Usage(), []
        usages.append(usage)
        messages = [{"role": "user", "content": prompt}]
        try:
            async with aclosing(
                call(client, db, task, target, messages, usage=usage, check=check)
            ) as deltas:
                async for delta in deltas:
                    parts.append(delta)
                    so_far = "".join(parts)
                    if "\n" in delta and looping(so_far):
                        whole = False
                        break
                    seen(so_far)
            return Answered("".join(parts), whole)
        except ProviderError as error:
            if tried or error.code not in SENT_AGAIN:
                raise
            if error.code == "ai_incomplete":
                whole = False
            elif not await _pause_waited(client, target, check):
                raise
    raise AssertionError("unreachable")


async def _pause_waited(
    client: Client, target: Target, check: Callable[[], None]
) -> bool:
    """Waits for the pause that holds the target's calls to end; False, at
    once, when it is longer than `MAX_PAUSE_WAITED`."""
    left = paused_for(client.limits, target)
    if left is not None and left > MAX_PAUSE_WAITED:
        return False
    while (left := paused_for(client.limits, target)) is not None:
        await _sleep(min(1.0, left))
        check()
    return True


_sleep = asyncio.sleep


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
    check: Callable[[], None] = lambda: None,
) -> bytes:
    """The audio of `text` (MP3, or WAV from a PCM-only model), with its usage
    row on the writer connection `db`. Audio that can't be read is an error
    here, before it is stored or the next segment is paid for. `check` is as
    for `call`."""
    usage = Usage()
    try:
        audio = await client.speech(
            target, text, voice, usage=usage, priority=priority, check=check
        )
    finally:
        _record(db, SPEECH_TASK, target, usage)
    # Off the event loop: an answer that is no MP3 is searched for one byte by
    # byte.
    if not await asyncio.to_thread(seconds, audio):
        raise ProviderError("ai_bad_response", "Its audio can't be read.")
    return audio


def mark_ai_action(state: State, user_id: int, item_id: int) -> None:
    """A ranking signal (`item_state.ai_action_at`), set by each user-initiated
    AI action on an article once its call goes out, whatever its outcome. It
    teaches the ranking only with reading activity on."""
    db = state.db.writer
    with transaction(db):
        db.execute(
            "INSERT INTO item_state (user_id, item_id, ai_action_at) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, item_id) DO UPDATE"
            " SET ai_action_at = excluded.ai_action_at",
            (user_id, item_id, db_time(datetime.now(UTC))),
        )
        teaches = read_settings(db, user_id).use_reading_activity
    if teaches:
        state.retrain.soon(user_id)


def _record(
    db: sqlite3.Connection,
    task: str,
    target: Target,
    usage: Usage,
    item_id: int | None = None,
    automatic: bool = False,
) -> None:
    """The usage row of a call the provider accepted. A provider or an article
    deleted during the call leaves its place empty: the money was spent."""
    if not usage.accepted:
        return
    try:
        with transaction(db):
            db.execute(
                "INSERT INTO llm_usage (task, provider_id, model, item_id, tokens_in,"
                " tokens_out, cost, created_at, automatic)"
                " VALUES (?, (SELECT id FROM providers WHERE id = ?), ?,"
                " (SELECT id FROM items WHERE id = ?), ?, ?, ?, ?, ?)",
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
    except sqlite3.Error as error:
        # The answer was delivered, or its stop or error must go on.
        usage.unrecorded = True
        log.error(
            "AI usage not recorded",
            extra={"fields": {"task": task, "error": error}},
        )
