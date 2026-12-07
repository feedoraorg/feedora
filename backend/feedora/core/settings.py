"""Settings: typed values with defaults, stored as JSON in `settings`, and the
`/api/settings` routes of the Settings page.

A setting is instance-wide (a NULL `user_id`), such as the fetch interval, or
the signed-in user's own, such as the interface language. A key without a row has its
default, so only changed values are stored. Every read takes the stored value,
so a change applies at once, without a restart.
"""

import functools
import json
import logging
import sqlite3
import zoneinfo
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    StringConstraints,
    ValidationError,
)

from feedora.ai.tasks import Detail
from feedora.auth.sessions import Session, require_session
from feedora.core.config import Config
from feedora.core.db import db_time, transaction
from feedora.ranking.resets import set_implicit_since

router = APIRouter()
log = logging.getLogger(__name__)

# The choices of the Settings page, in minutes: 15 min to 12 h.
FetchInterval = Literal[15, 30, 60, 120, 360, 720]
# How long old read articles keep their text, in days: 0 for Forever, else
# about 6 months, 1 year or 2 years (items/retention.py).
KeepTextDays = Literal[0, 182, 365, 730]
# How long audio digests keep their MP3, in days: 0 for Forever, else a
# week, a month, 3 months or a year (audio/retention.py).
AudioKeepDays = Literal[0, 7, 30, 91, 365]
# The most automatic summaries in any 24 hours (ai/auto_summaries.py), 0 for
# no limit.
AutoSummariesPerDay = Literal[0, 5, 10, 25, 50, 100]
# A language with an interface catalog: the AI output language's tags
# (ai/language.py names them).
CatalogLanguage = Literal[
    "ar",
    "cs",
    "de",
    "en",
    "es",
    "fr",
    "hi",
    "id",
    "it",
    "ja",
    "ko",
    "nl",
    "pl",
    "pt",
    "ru",
    "sv",
    "tr",
    "vi",
    "zh-Hans",
    "zh-Hant",
]
# An interface language, or "auto": the browser's first language that has a
# catalog.
InterfaceLanguage = Literal["auto"] | CatalogLanguage
# "auto" (the browser's region) or an ISO 3166 alpha-2 region, such as "FR".
Region = Literal["auto"] | Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
# "auto" or a Unicode hour cycle: 12-hour (h12) or 24-hour (h23).
HourCycle = Literal["auto", "h12", "h23"]


@functools.cache
def _time_zones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def _time_zone(value: str) -> str:
    if value not in _time_zones():
        raise ValueError("not an IANA time zone name, such as Europe/Paris")
    return value


# An IANA time zone name of the tz database, such as "Europe/Paris".
TimeZone = Annotated[str, StringConstraints(max_length=100), AfterValidator(_time_zone)]


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("no control characters")
    return value


# A canonical BCP 47 tag of a language, with an optional script and region, as
# `Intl.getCanonicalLocales` writes it: "fr", "pt-BR", "zh-Hans", "es-419".
LanguageTag = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|[0-9]{3}))?$"),
]
LanguageName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(_printable),
]


class OutputLanguage(BaseModel):
    """A language picked for everything the AI writes, with its English name,
    which the prompts use. The client canonicalizes and names the tag."""

    model_config = ConfigDict(extra="forbid")

    tag: LanguageTag
    name: LanguageName


# A picked language, or "interface": the user's interface language, as
# Automatic chose it on a device when it is Automatic (ai/language.py).
AiOutputLanguage = Literal["interface"] | OutputLanguage
# The loop woken when the fetch interval changes.
FETCH_JOB = "fetch"
# The loop woken when the time zone changes, to plan its run again.
HOUSEKEEPING_JOB = "housekeeping"
# The loop woken when automatic summaries or the output language change, and
# when the text model or its provider does.
AUTO_SUMMARY_JOB = "auto-summary"
# The loop of automatic topic suggestions, woken after each scored fetch cycle
# and when its setting is switched on.
TOPIC_SUGGEST_JOB = "topic-suggest"
# The loop of the audio digests, woken when one is asked for and when Keep
# audio files changes, which applies at once.
AUDIO_JOB = "audio"
# The loop of article pictures, woken when Article pictures is switched on, to
# catch up the last 7 days.
PICTURE_JOB = "pictures"


class Settings(BaseModel):
    """Every setting with its default."""

    # Answers always carry every setting.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    # Instance-wide.
    fetch_interval_minutes: FetchInterval = 30
    keep_text_days: KeepTextDays = 0
    audio_keep_days: AudioKeepDays = 30
    ai_output_language: AiOutputLanguage = "interface"
    # How much summaries, discussion summaries and digests keep.
    summary_detail: Detail = "medium"
    # Top articles summarized in the background (ai/auto_summaries.py).
    automatic_summaries: bool = False
    automatic_summaries_per_day: AutoSummariesPerDay = 25
    # The app time zone unless TZ is set (`app_time_zone`); null: UTC. Account
    # setup stores the browser's.
    time_zone: TimeZone | None = None
    # The signed-in user's. The theme and reader size are each device's own
    # (the client's app/boot.ts).
    # Reading time and AI actions teach the ranking; off, only 👍/👎 do.
    use_reading_activity: bool = True
    # The formatting locale's parts; "auto" is resolved on each device.
    interface_language: InterfaceLanguage = "auto"
    region: Region = "auto"
    hour_cycle: HourCycle = "auto"
    # The language Automatic chose on the device that started last; null
    # until one has. The AI follows it while the interface language is
    # Automatic (ai/language.py).
    automatic_language: CatalogLanguage | None = None
    # A topic suggestions call after a fetch, at most weekly (v0.5,
    # topics/suggest_loop.py).
    topic_suggestions_auto: bool = False
    # A picture in each Comfortable list row that has one (items/pictures.py);
    # the server downloads them, so it is the whole instance's.
    article_pictures: bool = False
    # When Reset all settings last ran: a device that kept another time
    # forgets its own choices (the client's app/deviceReset.ts). Only the
    # reset sets it.
    devices_reset_at: str | None = None


# Every key not listed here is per user.
INSTANCE_KEYS = frozenset(
    {
        "fetch_interval_minutes",
        "keep_text_days",
        "audio_keep_days",
        "ai_output_language",
        "summary_detail",
        "automatic_summaries",
        "automatic_summaries_per_day",
        "time_zone",
        "article_pictures",
    }
)
USER_KEYS = frozenset(Settings.model_fields) - INSTANCE_KEYS
# What Reset all settings leaves as it is: the defaults would move schedules
# to UTC, or delete article text or audio at the next housekeeping.
KEPT_BY_RESET = frozenset({"time_zone", "keep_text_days", "audio_keep_days"})


class SettingsChange(BaseModel):
    """The settings to change; the others, left out or null, stay as they are."""

    model_config = ConfigDict(extra="forbid")

    fetch_interval_minutes: FetchInterval | None = None
    keep_text_days: KeepTextDays | None = None
    audio_keep_days: AudioKeepDays | None = None
    ai_output_language: AiOutputLanguage | None = None
    summary_detail: Detail | None = None
    automatic_summaries: bool | None = None
    automatic_summaries_per_day: AutoSummariesPerDay | None = None
    time_zone: TimeZone | None = None
    use_reading_activity: bool | None = None
    interface_language: InterfaceLanguage | None = None
    region: Region | None = None
    hour_cycle: HourCycle | None = None
    automatic_language: CatalogLanguage | None = None
    topic_suggestions_auto: bool | None = None
    article_pictures: bool | None = None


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
    return timedelta(minutes=_instance(db, "fetch_interval_minutes"))


def keep_text_days(db: sqlite3.Connection) -> KeepTextDays:
    """How many days old read articles keep their text, 0 for Forever."""
    return _instance(db, "keep_text_days")


def audio_keep_days(db: sqlite3.Connection) -> AudioKeepDays:
    """How many days audio digests keep their MP3, 0 for Forever."""
    return _instance(db, "audio_keep_days")


def summary_detail(db: sqlite3.Connection) -> Detail:
    return _instance(db, "summary_detail")


def automatic_summaries(db: sqlite3.Connection) -> bool:
    return _instance(db, "automatic_summaries")


def automatic_summaries_per_day(db: sqlite3.Connection) -> AutoSummariesPerDay:
    return _instance(db, "automatic_summaries_per_day")


def article_pictures(db: sqlite3.Connection) -> bool:
    return _instance(db, "article_pictures")


def store_time_zone(db: sqlite3.Connection, name: str) -> None:
    """Store `name` as the Time zone setting if the tz database has it, in the
    caller's transaction; else nothing."""
    try:
        change = SettingsChange(time_zone=name)
    except ValidationError:
        return
    _store(db, None, change)


def app_time_zone(db: sqlite3.Connection, config: Config) -> ZoneInfo:
    """The zone of schedules and dates: TZ, else the Time zone setting, else
    UTC. Read at each use, so a change applies at once."""
    if config.tz is not None:
        return config.tz
    return ZoneInfo(_instance(db, "time_zone") or "UTC")


def _instance(db: sqlite3.Connection, key: str) -> Any:
    """The instance setting `key`, or its default."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?", (key,)
    ).fetchone()
    return getattr(_valid({key: json.loads(row[0])} if row else {}), key)


def save_settings(db: sqlite3.Connection, user_id: int, change: SettingsChange) -> None:
    """Store the given settings, in one transaction."""
    with transaction(db):
        if (
            change.use_reading_activity
            and not read_settings(db, user_id).use_reading_activity
        ):
            # Turned back on: what was recorded while off doesn't count.
            set_implicit_since(db, user_id, datetime.now(UTC))
        _store(db, user_id, change)


def _store(db: sqlite3.Connection, user_id: int | None, change: SettingsChange) -> None:
    """Store each given setting, the instance-wide ones with a NULL user."""
    values = change.model_dump(mode="json", exclude_none=True)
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
    was_on = automatic_summaries(db)
    suggested = read_settings(db, session.user_id).topic_suggestions_auto
    save_settings(db, session.user_id, body)
    if not was_on and automatic_summaries(db):
        # Switched off and on: a pause ends, as after a topped-up credit.
        request.app.state.auto_summaries.resume()
    if not suggested and read_settings(db, session.user_id).topic_suggestions_auto:
        request.app.state.topic_suggest.resume()
        request.app.state.jobs.wake(TOPIC_SUGGEST_JOB)
    if fetch_interval(db) != before:
        request.app.state.jobs.wake(FETCH_JOB)
    if body.time_zone is not None:
        request.app.state.jobs.wake(HOUSEKEEPING_JOB)
    if body.audio_keep_days is not None:
        request.app.state.jobs.wake(AUDIO_JOB)
    if body.article_pictures:
        request.app.state.jobs.wake(PICTURE_JOB)
    if (
        body.automatic_summaries is not None
        or body.automatic_summaries_per_day is not None
        or body.ai_output_language is not None
        or body.interface_language is not None
        or body.automatic_language is not None
    ):
        # Turned on, a new daily limit, or the output language may have changed.
        request.app.state.jobs.wake(AUTO_SUMMARY_JOB)
    if body.use_reading_activity is not None:
        # The labels from reading time and AI actions come or go.
        request.app.state.retrain.now(session.user_id)
    return read_settings(db, session.user_id)


@router.post("/settings/reset")
async def reset_settings(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> Settings:
    """Every setting back to its default but those in KEPT_BY_RESET, and every
    device's own choices at its next start. Returns every setting after it."""
    state = request.app.state
    db = state.db.writer
    before = read_settings(db, session.user_id)
    interval = fetch_interval(db)
    keys = sorted(frozenset(Settings.model_fields) - KEPT_BY_RESET)
    now = datetime.now(UTC)
    with transaction(db):
        db.execute(
            "DELETE FROM settings WHERE (user_id IS NULL OR user_id = ?)"
            f" AND key IN ({', '.join('?' * len(keys))})",
            (session.user_id, *keys),
        )
        db.execute(
            "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)",
            (session.user_id, "devices_reset_at", json.dumps(db_time(now))),
        )
        if not before.use_reading_activity:
            # Back on: what was recorded while off doesn't count.
            set_implicit_since(db, session.user_id, now)
    after = read_settings(db, session.user_id)
    if fetch_interval(db) != interval:
        state.jobs.wake(FETCH_JOB)
    # Automatic summaries are off; the output language may have changed.
    state.jobs.wake(AUTO_SUMMARY_JOB)
    if after.use_reading_activity != before.use_reading_activity:
        state.retrain.now(session.user_id)
    log.info("Settings reset to their defaults")
    return after
