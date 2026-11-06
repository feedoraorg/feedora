"""`/api/vitals`: Core Web Vitals measured on the user's own devices.

The frontend sends each page view's LCP, INP and CLS, as far as the browser
measures them, with `sendBeacon` when the page is first hidden. The System page
shows their 75th percentiles over the last 28 days, per metric and device.
Housekeeping deletes the rows older than 90 days.
"""

import math
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from feedora.core.db import db_time, transaction

router = APIRouter(prefix="/vitals")
SUMMARY_DAYS = 28
KEEP_DAYS = 90
# Longer than any page load or interaction a person waits for: a larger value is
# a broken measurement.
MAX_MILLISECONDS = 600_000
# The worst CLS pages reach is a few units.
MAX_CLS = 100

Metric = Literal["LCP", "INP", "CLS"]
Device = Literal["phone", "desktop"]
# `list` covers the stream, a source, a topic and Starred; `article` is any of
# them, or search, opened on an article.
Page = Literal["list", "search", "article", "settings", "system", "audio"]
METRICS: tuple[Metric, ...] = ("LCP", "INP", "CLS")
DEVICES: tuple[Device, ...] = ("phone", "desktop")
Milliseconds = Annotated[float, Field(ge=0, le=MAX_MILLISECONDS, allow_inf_nan=False)]


class PageView(BaseModel):
    """The metrics of one page view; a browser that measures some of them only
    sends those."""

    model_config = ConfigDict(extra="forbid")

    page: Page
    # The layout the page loaded in: phone below 768 px, desktop above.
    device: Device
    LCP: Milliseconds | None = None
    INP: Milliseconds | None = None
    CLS: Annotated[float, Field(ge=0, le=MAX_CLS, allow_inf_nan=False)] | None = None


class FieldVital(BaseModel):
    metric: Metric
    device: Device
    p75: float


class FieldVitals(BaseModel):
    # By metric (LCP, INP, CLS), then phone before desktop; a metric with no
    # measurement on a device is left out.
    vitals: list[FieldVital]


def now() -> datetime:
    return datetime.now(UTC)


@router.post("", status_code=204)
async def add_page_view(body: PageView, request: Request) -> None:
    """Stores a page view's metrics. The beacon's body must be a Blob typed
    `application/json`: browsers send a plain string as text/plain."""
    at = db_time(now())
    rows = [
        (metric, value, body.device, body.page, at)
        for metric in METRICS
        if (value := getattr(body, metric)) is not None
    ]
    db = request.app.state.db.writer
    with transaction(db):
        db.executemany(
            "INSERT INTO web_vitals (metric, value, device, page, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            rows,
        )


@router.get("")
async def field_vitals(request: Request) -> FieldVitals:
    """The 75th percentile of each metric per device over the last 28 days."""
    cutoff = db_time(now() - timedelta(days=SUMMARY_DAYS))
    rows = request.app.state.db.reader.execute(
        "SELECT metric, device, value FROM web_vitals WHERE created_at >= ?"
        " ORDER BY value",
        (cutoff,),
    ).fetchall()
    values: defaultdict[tuple[str, str], list[float]] = defaultdict(list)
    for metric, device, value in rows:
        values[metric, device].append(value)
    return FieldVitals(
        vitals=[
            FieldVital(
                metric=metric,
                device=device,
                p75=p75(values[metric, device]),
            )
            for metric in METRICS
            for device in DEVICES
            if values[metric, device]
        ]
    )


def p75(ordered: list[float]) -> float:
    """The 75th percentile of ascending values, by nearest rank: a value that was
    measured, the one that 75% of the values are at or below."""
    return ordered[math.ceil(len(ordered) * 0.75) - 1]


def purge_vitals(db: sqlite3.Connection, at: datetime) -> int:
    """Delete the measurements older than 90 days. How many were deleted."""
    cutoff = db_time(at - timedelta(days=KEEP_DAYS))
    with transaction(db):
        return db.execute(
            "DELETE FROM web_vitals WHERE created_at < ?", (cutoff,)
        ).rowcount
