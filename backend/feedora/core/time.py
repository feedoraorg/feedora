"""Times as the database stores them: UTC ISO 8601 text with milliseconds, which
sorts and compares in time order, e.g. `2026-11-01T10:50:31.000Z`."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def to_text(moment: datetime) -> str:
    text = moment.astimezone(UTC).isoformat(timespec="milliseconds")
    return text.replace("+00:00", "Z")
