# SPDX-License-Identifier: AGPL-3.0-only

"""The ranking quality metric (architecture §10.4): per week, the read rate of
the stories in the user's top 10% by `first_score` against all their scored
stories, printed by `feedora ranking-quality` for the maintainer's checks.

A story, as Top lists it, is counted once: its best `first_score`, the week
its first article was seen (weeks start on Monday in the app's time zone), and
read if one of its articles was. Read means opened in the reader and not
bounced (< 10 s and < 30% of its expected time); an article whose text was
removed counts as read once opened. Hidden articles are left out, and so is a
story with an article opened before its first score, which could have learned
from that. The top 10%
of a week are its best stories, at least one.
"""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from feedora.core.config import Config
from feedora.core.db import DatabaseError, db_time, open_existing
from feedora.core.settings import app_time_zone
from feedora.ranking.labels import with_expected_seconds

WEEKS = 8
_FIELDS = ("top", "top_read", "all", "all_read")

_QUALITY = """
WITH weeks AS (
    SELECT key AS week, value ->> 0 AS start, value ->> 1 AS end
    FROM json_each(:weeks)
),
-- Materialized, or `read` is computed again wherever it is used.
members AS MATERIALIZED (
    SELECT coalesce(i.cluster_id, i.id) AS story, i.first_seen_at, s.first_score,
        s.first_opened,
        coalesce(st.read_via = 'open' OR st.read_seconds > 0, 0)
        -- In a CASE, so that only a short stay reads its text.
        AND NOT coalesce(CASE WHEN st.read_seconds < 10 AND i.text_removed_at IS NULL
            THEN st.read_seconds < 0.3 * expected_seconds_z(
                (SELECT content_md_z FROM item_texts WHERE item_id = i.id)) END, 0)
            AS read
    FROM items i
    JOIN item_scores s ON s.item_id = i.id AND s.user_id = :user
    LEFT JOIN item_state st ON st.item_id = i.id AND st.user_id = :user
    WHERE i.hidden_at IS NULL
        AND i.first_seen_at >= :since AND i.first_seen_at < :until
),
stories AS (
    SELECT story, min(first_seen_at) AS seen, max(first_score) AS score,
        max(read) AS read
    FROM members GROUP BY story HAVING NOT max(first_opened)
),
ranked AS (
    SELECT w.week, s.read,
        row_number() OVER (PARTITION BY w.week ORDER BY s.score DESC, s.story)
            AS rank,
        count(*) OVER (PARTITION BY w.week) AS total
    FROM stories s JOIN weeks w ON s.seen >= w.start AND s.seen < w.end
)
SELECT week, sum(rank <= (total + 9) / 10), sum(rank <= (total + 9) / 10 AND read),
    count(*), sum(read)
FROM ranked GROUP BY week
"""


@dataclass(frozen=True)
class QualityWeek:
    # Its Monday, in the app's time zone.
    start: date
    # The week's stories in the top 10% by first score, and those read.
    top: int
    top_read: int
    # All the week's scored stories, and those read.
    all: int
    all_read: int


def ranking_quality(
    db: sqlite3.Connection, user_id: int, now: datetime, tz: ZoneInfo
) -> list[QualityWeek]:
    """The last WEEKS weeks, this one first; none before the user has a
    score."""
    if not db.execute(
        "SELECT 1 FROM item_scores WHERE user_id = ? LIMIT 1", (user_id,)
    ).fetchone():
        return []
    today = now.astimezone(tz).date()
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=n) for n in range(WEEKS)]

    def instant(day: date) -> str:
        return db_time(datetime.combine(day, time(), tz))

    weeks = [[instant(start), instant(start + timedelta(weeks=1))] for start in starts]
    counts = {
        week: rest
        for week, *rest in with_expected_seconds(db).execute(
            _QUALITY,
            {
                "weeks": json.dumps(weeks),
                "since": weeks[-1][0],
                "until": weeks[0][1],
                "user": user_id,
            },
        )
    }
    return [
        QualityWeek(
            start=start,
            **dict(zip(_FIELDS, counts.get(n, (0, 0, 0, 0)), strict=True)),
        )
        for n, start in enumerate(starts)
    ]


def print_ranking_quality(config: Config, now: datetime) -> int:
    """`feedora ranking-quality`: the table of the last WEEKS weeks for each
    account. The exit status: 0, else 1 without a database."""
    try:
        db = open_existing(config.data_dir)
    except DatabaseError as e:
        print(f"feedora: {e}", file=sys.stderr)
        return 1
    with closing(db):
        tz = app_time_zone(db, config)
        users = db.execute("SELECT id, username FROM users ORDER BY id").fetchall()
        print(
            f"Ranking quality by the week stories arrived ({tz.key}): read"
            " means opened and not left right away; stories opened before they were"
            " ranked are left out. At 1.5x or more, Most relevant puts"
            " what you read first."
        )
        for user_id, username in users:
            if len(users) > 1:
                print(f"\n{username}")
            weeks = ranking_quality(db, user_id, now, tz)
            print("\n".join(_table(weeks)) if weeks else _NO_DATA)
    return 0


_NO_DATA = "Not enough data yet: this starts once articles have scores."


def _table(weeks: list[QualityWeek]) -> list[str]:
    """The weeks as aligned text lines, a header first."""
    rows = [("Week of", "Top 10%", "All", "Ratio")]
    for week in weeks:
        ratio = (
            f"{week.top_read / week.top / (week.all_read / week.all):.1f}x"
            if week.top and week.all_read
            else "-"
        )
        rows.append(
            (
                week.start.isoformat(),
                _rate(week.top_read, week.top),
                _rate(week.all_read, week.all),
                ratio,
            )
        )
    widths = [max(len(row[n]) for row in rows) for n in range(4)]
    return [
        "  ".join(
            cell.ljust(width) if n == 0 else cell.rjust(width)
            for n, (cell, width) in enumerate(zip(row, widths, strict=True))
        )
        for row in rows
    ]


def _rate(read: int, count: int) -> str:
    return f"{read}/{count} ({read / count:.0%})" if count else "-"
