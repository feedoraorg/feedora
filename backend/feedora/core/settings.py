"""Settings: typed values with defaults, stored as JSON in `settings`, and the
`/api/settings` routes of the Settings page.

A setting is instance-wide (a NULL `user_id`), such as the fetch interval, or
the signed-in user's own, such as the theme. A key without a row has its
default, so only changed values are stored. Every read takes the stored value,
so a change applies at once, without a restart.
"""

import json
import logging
import sqlite3
from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction

router = APIRouter()
log = logging.getLogger(__name__)

# The choices of the Settings page, in minutes: 15 min to 12 h.
FetchInterval = Literal[15, 30, 60, 120, 360, 720]
Theme = Literal["system", "light", "dark"]
# The reader's three text sizes.
ReaderSize = Literal["s", "m", "l"]
# The interface languages with a catalog, or "auto": the browser's first
# language that has one.
InterfaceLanguage = Literal["auto", "en", "fr"]
# "auto" (the browser's region) or an ISO 3166 alpha-2 region, such as "FR".
Region = Literal["auto"] | Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
# "auto" or a Unicode hour cycle: 12-hour (h12) or 24-hour (h23).
HourCycle = Literal["auto", "h12", "h23"]
# The loop woken when the fetch interval changes.
FETCH_JOB = "fetch"


class Settings(BaseModel):
    """Every setting with its default."""

    # Answers always carry every setting.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    # Instance-wide.
    fetch_interval_minutes: FetchInterval = 30
    # The signed-in user's.
    theme: Theme = "system"
    reader_size: ReaderSize = "m"
    # The formatting locale's parts; "auto" is resolved on each device.
    interface_language: InterfaceLanguage = "auto"
    region: Region = "auto"
    hour_cycle: HourCycle = "auto"


# Every key not listed here is per user.
INSTANCE_KEYS = frozenset({"fetch_interval_minutes"})
USER_KEYS = frozenset(Settings.model_fields) - INSTANCE_KEYS


class SettingsChange(BaseModel):
    """The settings to change; the others, left out or null, stay as they are."""

    model_config = ConfigDict(extra="forbid")

    fetch_interval_minutes: FetchInterval | None = None
    theme: Theme | None = None
    reader_size: ReaderSize | None = None
    interface_language: InterfaceLanguage | None = None
    region: Region | None = None
    hour_cycle: HourCycle | None = None


def read_settings(db: sqlite3.Connection, user_id: int) -> Settings:
    """The instance settings and those of `user_id`."""
    rows = db.execute(
        "SELECT user_id, key, value_json FROM settings"
        " WHERE user_id IS NULL OR user_id = ?",
        (user_id,),
    ).fetchall()
    return _valid(
        {
            key: json.loads(value)
            for owner, key, value in rows
            if key in (INSTANCE_KEYS if owner is None else USER_KEYS)
        }
    )


def fetch_interval(db: sqlite3.Connection) -> timedelta:
    """The fetch loop's interval between two fetches of a source."""
    row = db.execute(
        "SELECT value_json FROM settings"
        " WHERE user_id IS NULL AND key = 'fetch_interval_minutes'"
    ).fetchone()
    stored = {"fetch_interval_minutes": json.loads(row[0])} if row else {}
    return timedelta(minutes=_valid(stored).fetch_interval_minutes)


def save_settings(db: sqlite3.Connection, user_id: int, change: SettingsChange) -> None:
    """Store the given settings, in one transaction."""
    values = change.model_dump(exclude_none=True)
    with transaction(db):
        db.executemany(
            "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)"
            " ON CONFLICT (ifnull(user_id, 0), key)"
            " DO UPDATE SET value_json = excluded.value_json",
            (
                (None if key in INSTANCE_KEYS else user_id, key, json.dumps(value))
                for key, value in values.items()
            ),
        )


def _valid(stored: dict[str, Any]) -> Settings:
    """The stored values, each replaced by its default if no longer valid, such as
    a choice a newer Feedora dropped."""
    values = {}
    for key, value in stored.items():
        try:
            Settings.model_validate({key: value})
        except ValidationError:
            log.warning(
                "Stored setting not valid, using its default",
                extra={"fields": {"key": key}},
            )
            continue
        values[key] = value
    return Settings.model_validate(values)


@router.get("/settings")
async def get_settings(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> Settings:
    return read_settings(request.app.state.db.reader, session.user_id)


@router.patch("/settings")
async def change_settings(
    body: SettingsChange,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Settings:
    """Change some settings. Returns every setting after the change."""
    db = request.app.state.db.writer
    before = fetch_interval(db)
    save_settings(db, session.user_id, body)
    if fetch_interval(db) != before:
        request.app.state.jobs.wake(FETCH_JOB)
    return read_settings(db, session.user_id)
