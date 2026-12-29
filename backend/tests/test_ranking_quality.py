# SPDX-License-Identifier: AGPL-3.0-only

"""The ranking quality metric: per week, the read rate of the top 10% of
stories by first score against all scored stories."""

from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import numpy as np
from articles import add_item, add_source, hide, set_text

from feedora import cli
from feedora.core.config import load_config
from feedora.core.db import transaction
from feedora.embeddings.vectors import Vectors
from feedora.ranking import labels
from feedora.ranking.quality import WEEKS, print_ranking_quality, ranking_quality
from feedora.ranking.scores import score_items

PARIS = ZoneInfo("Europe/Paris")
# A Wednesday: this week started on Monday 16 November.
NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
LONG = "Une phrase sur la loi votée mardi au parlement. " * 100


def scored(db, source, n, score, seen, user_id=1):
    item_id = add_item(db, source, n, seen=seen)
    db.execute(
        "INSERT INTO item_scores (user_id, item_id, score, first_score,"
        " model_version) VALUES (?, ?, ?, ?, 0)",
        # Today's score ranks them the other way: only the first one counts.
        (user_id, item_id, 1 - score, score),
    )
    return item_id


def state(db, item_id, read_via=None, seconds=None, user_id=1):
    db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, read_seconds,"
        " read_seconds_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            user_id,
            item_id,
            read_via and "2026-11-17T10:00:00Z",
            read_via,
            seconds,
            seconds and "2026-11-17T10:00:00Z",
        ),
    )


def weeks(db):
    return {
        week.start: (week.top, week.top_read, week.all, week.all_read)
        for week in ranking_quality(db, 1, NOW, PARIS)
    }


def test_nothing_before_any_score(run, app, capsys):
    async def body(db, headers):
        add_item(db, add_source(db), 1, seen=NOW)
        printed = print_ranking_quality(app.state.config, NOW)
        return ranking_quality(db, 1, NOW, PARIS), printed

    assert run(body) == ([], 0)
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Not enough data yet: this starts once articles have scores."
    ]


def test_the_command_prints_each_week_with_its_ratio(run, app, capsys):
    async def body(db, headers):
        source = add_source(db)
        seen = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
        items = [scored(db, source, n, 1 - n / 100, seen) for n in range(20)]
        for item_id in items[:3]:
            state(db, item_id, "open", 120)
        earlier = scored(db, source, 30, 0.5, datetime(2026, 11, 10, tzinfo=UTC))
        state(db, earlier, "open", 120)
        return print_ranking_quality(replace(app.state.config, tz=PARIS), NOW)

    assert run(body) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Ranking quality by the week stories arrived (Europe/Paris): read means"
        " opened and not left right away; stories opened before they were"
        " ranked are left out. At 1.5x or more, Most relevant puts"
        " what you read first.",
        "Week of        Top 10%         All  Ratio",
        "2026-11-16  2/2 (100%)  3/20 (15%)   6.7x",
        "2026-11-09  1/1 (100%)  1/1 (100%)   1.0x",
        "2026-11-02           -           -      -",
        "2026-10-26           -           -      -",
        "2026-10-19           -           -      -",
        "2026-10-12           -           -      -",
        "2026-10-05           -           -      -",
        "2026-09-28           -           -      -",
    ]


def test_the_command_reads_the_database_beside_the_server(
    run, app, capsys, monkeypatch
):
    async def body(db, headers):
        scored(db, add_source(db), 1, 0.9, datetime.now(UTC))
        monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
        monkeypatch.setenv("FEEDORA_DATA_DIR", str(app.state.config.data_dir))
        monkeypatch.setenv("TZ", "Europe/Paris")
        return cli.main(["ranking-quality"])

    assert run(body) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "(Europe/Paris)" in lines[0]
    assert len(lines) == 2 + WEEKS
    assert lines[2].endswith("0/1 (0%)  0/1 (0%)      -")


def test_the_command_needs_a_database(tmp_path, capsys):
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )
    assert print_ranking_quality(config, NOW) == 1
    assert "No database" in capsys.readouterr().err


def test_weeks_start_on_monday_in_the_app_time_zone(run):
    async def body(db, headers):
        source = add_source(db)
        # Monday 16 November, 00:00 in Paris, is 23:00 UTC the day before.
        scored(db, source, 1, 0.9, datetime(2026, 11, 15, 22, 59, 59, tzinfo=UTC))
        scored(db, source, 2, 0.9, datetime(2026, 11, 15, 23, 0, tzinfo=UTC))
        # Summer time ended on 25 October: Monday 26 October starts at 23:00
        # UTC, the week before at 22:00.
        scored(db, source, 3, 0.9, datetime(2026, 10, 25, 22, 30, tzinfo=UTC))
        scored(db, source, 4, 0.9, datetime(2026, 10, 18, 21, 59, tzinfo=UTC))
        # 00:30 on Monday 19 October in Paris, still summer time.
        scored(db, source, 6, 0.9, datetime(2026, 10, 18, 22, 30, tzinfo=UTC))
        # Before the 8 weeks.
        scored(db, source, 5, 0.9, datetime(2026, 9, 27, 21, 59, tzinfo=UTC))
        return [week.start for week in ranking_quality(db, 1, NOW, PARIS)], weeks(db)

    starts, found = run(body)
    assert len(starts) == WEEKS
    assert starts[0] == date(2026, 11, 16)
    assert starts[-1] == date(2026, 9, 28)
    assert {start: counts[2] for start, counts in found.items() if counts[2]} == {
        date(2026, 11, 16): 1,
        date(2026, 11, 9): 1,
        date(2026, 10, 19): 2,
        date(2026, 10, 12): 1,
    }


def test_read_means_opened_and_not_bounced(run, monkeypatch):
    measured = []
    expected = labels._expected_seconds_z
    monkeypatch.setattr(
        labels,
        "_expected_seconds_z",
        lambda text_z: measured.append(1) or expected(text_z),
    )

    async def body(db, headers):
        source = add_source(db)
        seen = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
        items = [scored(db, source, n, 1 - n / 100, seen) for n in range(20)]
        for item_id in items:
            set_text(db, item_id, LONG)
        # The top 10%: the first two.
        state(db, items[0], "open", 120)
        # A bounce: under 10 s and under 30% of its expected time.
        state(db, items[1], "open", 5)
        # Opened, its time not reported yet.
        state(db, items[2], "open")
        # 5 s of a short text is not a bounce.
        set_text(db, items[3], "Court.")
        state(db, items[3], "open", 5)
        # Marked read without opening.
        state(db, items[4], "bulk")
        state(db, items[5], "cluster")
        state(db, items[6], "manual")
        # Left out: hidden, or without a score.
        hidden = scored(db, source, 50, 0.99, seen)
        state(db, hidden, "open", 120)
        hide(db, hidden)
        unscored = add_item(db, source, 51, seen=seen)
        state(db, unscored, "open", 120)
        # Another user's reading and scores change nothing.
        db.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (2, 'other', 'x', 'user', '2026-11-01T00:00:00Z')"
        )
        for item_id in items[4:]:
            state(db, item_id, "open", 120, user_id=2)
        scored(db, source, 52, 0.99, seen, user_id=2)
        return weeks(db)[date(2026, 11, 16)]

    assert run(body) == (2, 1, 20, 3)
    # Only the short stays read their text.
    assert len(measured) == 2


def test_the_top_10_percent_is_at_least_one_article(run):
    async def body(db, headers):
        source = add_source(db)
        seen = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
        best = scored(db, source, 1, 0.9, seen)
        scored(db, source, 2, 0.8, seen)
        state(db, best, "open", 120)
        return weeks(db)[date(2026, 11, 16)]

    assert run(body) == (1, 1, 2, 1)


def test_the_top_10_percent_rounds_up(run):
    async def body(db, headers):
        source = add_source(db)
        seen = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
        items = [scored(db, source, n, 1 - n / 100, seen) for n in range(15)]
        state(db, items[1], "open", 120)
        return weeks(db)[date(2026, 11, 16)]

    assert run(body) == (2, 1, 15, 1)


def test_a_story_counts_once_read_if_one_of_its_articles_was(run):
    async def body(db, headers):
        source = add_source(db)
        seen = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
        items = [scored(db, source, n, 1 - n / 100, seen) for n in range(12)]
        # A story of the first three: its best score, read through its third.
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?, ?)",
            (items[0], *items[:3]),
        )
        state(db, items[2], "open", 120)
        state(db, items[0], "cluster")
        state(db, items[1], "cluster")
        # Its first article seen the week before: the story is that week's.
        late = scored(db, source, 20, 0.95, seen)
        early = scored(db, source, 21, 0.1, datetime(2026, 11, 12, tzinfo=UTC))
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id IN (?, ?)", (early, late, early)
        )
        found = weeks(db)
        return found[date(2026, 11, 16)], found[date(2026, 11, 9)]

    # 10 stories: the top one is the story, read.
    assert run(body) == ((1, 1, 10, 1), (1, 0, 1, 0))


def test_a_story_opened_before_its_first_score_is_left_out(run):
    """Ten articles read, then the first ranking, learned from them: it foresaw
    none of it. What is opened after it counts."""

    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n, seen=NOW) for n in range(30)]
        vectors = Vectors(4)
        for n, item_id in enumerate(items):
            vectors.add(item_id, np.eye(4, dtype=np.float32)[0 if n < 15 else 1])
        for item_id in items[:10]:
            state(db, item_id, read_via="open")
        db.execute(
            "INSERT INTO item_state (user_id, item_id, feedback) VALUES (1, ?, 1)",
            (items[10],),
        )
        # Its story was read through another article.
        db.execute(
            "UPDATE items SET cluster_id = ? WHERE id = ?", (items[0], items[11])
        )
        with transaction(db):
            score_items(db, vectors, items)
        first = weeks(db)
        state(db, items[12], read_via="open")
        # A rescore changes nothing of it.
        with transaction(db):
            score_items(db, vectors, items)
        return next(iter(first.values())), next(iter(weeks(db).values()))

    first, later = run(body)
    # The 19 stories left: the 10 opened are out, with the article of one.
    assert first == (2, 0, 19, 0)
    assert later == (2, 1, 19, 1)
