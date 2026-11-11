"""`GET /api/ai/usage`: the AI calls per task and month, for the usage table in
Settings and this month's line on the System page, read from `llm_usage`. The
months are the app time zone's. A cost is an estimate (architecture §11.3)."""

import sqlite3
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from pydantic import BaseModel

from feedora import prompts
from feedora.ai.models import read_model
from feedora.ai.tasks import TASKS
from feedora.core.db import db_time

router = APIRouter(prefix="/ai/usage")

MONTHS = 6
"""This month and the previous 5."""


class TaskUsage(BaseModel):
    task: str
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
    # Every task, in the order of the table, with 0 when it made no call.
    tasks: list[TaskUsage]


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
    return monthly_usage(
        request.app.state.db.reader, request.app.state.config.tz, datetime.now(UTC)
    )


def monthly_usage(db: sqlite3.Connection, tz: ZoneInfo, now: datetime) -> AiUsage:
    months = _months(now.astimezone(tz).date())
    since = datetime.combine(months[-1], datetime.min.time(), tz)
    totals: dict[tuple[str, str], TaskUsage] = {}
    for task, created_at, tokens_in, tokens_out, cost in db.execute(
        "SELECT task, created_at, tokens_in, tokens_out, cost FROM llm_usage"
        " WHERE created_at >= ?",
        (db_time(since),),
    ):
        month = datetime.fromisoformat(created_at).astimezone(tz).strftime("%Y-%m")
        total = totals.setdefault((month, task), _none(task))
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
                tasks=[
                    totals.get((f"{first:%Y-%m}", task.name)) or _none(task.name)
                    for task in TASKS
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
                task.template, read_model(db, task.model).extra_instructions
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


def _none(task: str) -> TaskUsage:
    return TaskUsage(
        task=task, calls=0, tokens_in=0, tokens_out=0, cost=None, uncosted_calls=0
    )
