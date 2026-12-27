# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /api/ai/usage`: the AI calls per model setting and month, for the usage
table in Settings and this month's line on the System page, read from
`llm_usage`. Each call counts under the model setting its task runs on, so the
table follows the model settings. The months are the app time zone's. A cost is
an estimate (architecture §11.3)."""

import sqlite3
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora import prompts
from feedora.ai.calls import SPEECH_TASK
from feedora.ai.models import read_model
from feedora.ai.tasks import TASKS
from feedora.ai.tasks.base import ModelKind
from feedora.core.db import db_time
from feedora.core.settings import app_time_zone

router = APIRouter(prefix="/ai/usage")

MONTHS = 6
"""This month and the previous 5."""

KINDS: dict[str, ModelKind] = {
    **{task.name: task.model for task in TASKS},
    SPEECH_TASK: "speech",
    # A digest's and an audio script's one call, before their batches
    # (architecture §12).
    "digest": "text",
    "audio_script": "text",
    # An older audio script's calls on its briefs, then on the rest's themes.
    "audio_briefs": "text",
    "audio_themes": "text",
}
"""Each task's model setting, in the order of the tasks. Speech counts
characters as its input tokens."""


class ModelUsage(BaseModel):
    # The model setting: chat counts under chat even when it is Same as Text.
    kind: ModelKind
    calls: int
    tokens_in: int
    tokens_out: int
    # USD, the sum of the calls whose cost is known; null when none is.
    cost: float | None
    # Calls with no provider-reported cost and no prices set: their cost is
    # unknown, so `cost` is a lower bound when this is not 0.
    uncosted_calls: int


class MonthUsage(BaseModel):
    # "2026-11", in the app time zone.
    month: str
    # Every model setting, in the order of the table, with 0 when it made no
    # call.
    models: list[ModelUsage]


class AiUsage(BaseModel):
    # Newest first.
    months: list[MonthUsage]


class PromptVersion(BaseModel):
    task: str
    # Its template's hash with the extra instructions of its model, as
    # stored with each summary.
    hash: str


@router.get("")
async def get_usage(request: Request) -> AiUsage:
    db = request.app.state.db.reader
    tz = app_time_zone(db, request.app.state.config)
    return monthly_usage(db, tz, datetime.now(UTC))


def monthly_usage(db: sqlite3.Connection, tz: ZoneInfo, now: datetime) -> AiUsage:
    months = _months(now.astimezone(tz).date())
    since = datetime.combine(months[-1], datetime.min.time(), tz)
    totals: dict[tuple[str, ModelKind], ModelUsage] = {}
    for task, created_at, tokens_in, tokens_out, cost in db.execute(
        "SELECT task, created_at, tokens_in, tokens_out, cost FROM llm_usage"
        " WHERE created_at >= ?",
        (db_time(since),),
    ):
        kind = KINDS.get(task)
        if kind is None:
            continue  # A task no longer listed.
        month = datetime.fromisoformat(created_at).astimezone(tz).strftime("%Y-%m")
        total = totals.setdefault((month, kind), _none(kind))
        total.calls += 1
        total.tokens_in += tokens_in
        total.tokens_out += tokens_out
        if cost is None:
            total.uncosted_calls += 1
        else:
            total.cost = (total.cost or 0.0) + cost
    return AiUsage(
        months=[
            MonthUsage(
                month=f"{first:%Y-%m}",
                models=[
                    totals.get((f"{first:%Y-%m}", kind)) or _none(kind)
                    for kind in dict.fromkeys(KINDS.values())
                ],
            )
            for first in months
        ]
    )


def prompt_versions(db: sqlite3.Connection) -> list[PromptVersion]:
    """Each task's current prompt hash, with its model's extra instructions."""
    return [
        PromptVersion(
            task=task.name,
            hash=prompts.prompt_hash(
                task.name, read_model(db, task.model).extra_instructions
            ),
        )
        for task in TASKS
    ]


def _months(today: date) -> list[date]:
    """The first days of this month and the previous ones, newest first."""
    year, month = today.year, today.month
    firsts = []
    for _ in range(MONTHS):
        firsts.append(date(year, month, 1))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return firsts


def _none(kind: ModelKind) -> ModelUsage:
    return ModelUsage(
        kind=kind, calls=0, tokens_in=0, tokens_out=0, cost=None, uncosted_calls=0
    )
