# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import timedelta

import pytest
from articles import NOW, add_item, add_source, set_text

from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import db_time, start_database, transaction
from feedora.core.settings import SettingsChange, save_settings
from feedora.items.reader import expected_seconds
from feedora.ranking.labels import Label, ranking_labels
from feedora.ranking.resets import implicit_since, set_implicit_since

# 1,650 letters: 100 s at 990 a minute, so a read needs 30 s.
TEXT = "abcdefghij " * 165
LATER = NOW + timedelta(hours=1)


@pytest.fixture
def config(tmp_path):
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )


@pytest.fixture
def db(config):
    database = start_database(config.data_dir)
    with transaction(database.writer):
        create_account(database.writer, "Reader", "hash", "admin", NOW)
    yield database.writer
    database.close()


@pytest.fixture
def article(db):
    source = add_source(db)
    count = iter(range(1, 1000))

    def article(text=TEXT, **state) -> int:
        item = add_item(db, source, next(count))
        if text:
            set_text(db, item, text)
        # Read with reading activity on, since the last reset.
        if "read_seconds" in state:
            state = {"learned_seconds": state["read_seconds"], **state}
        columns = {
            key: db_time(v) if key.endswith("_at") else v for key, v in state.items()
        }
        db.execute(
            f"INSERT INTO item_state (user_id, item_id, {', '.join(columns)})"
            f" VALUES (1, ?, {', '.join('?' * len(columns))})",
            (item, *columns.values()),
        )
        return item

    return article


def labels(db, now=LATER):
    return ranking_labels(db, 1, now)


def weights(db, now=LATER):
    return {
        label.item_id: (label.liked, round(label.weight, 3))
        for label in labels(db, now)
    }


def test_the_text_takes_the_time_the_tests_expect():
    assert expected_seconds(TEXT) == 100


def test_each_signal_gives_its_label_and_weight(db, article):
    liked = article(feedback=1, feedback_at=NOW)
    disliked = article(feedback=-1, feedback_at=NOW)
    asked = article(ai_action_at=NOW)
    read = article(read_seconds=30, read_seconds_at=NOW)
    # A quick look, as when stepping through articles, teaches nothing.
    article(read_seconds=6, read_seconds_at=NOW)
    # Short of a read.
    article(read_seconds=20, read_seconds_at=NOW)
    # Under 20 s, though over 30% of a short text.
    article(text="Short.", read_seconds=15, read_seconds_at=NOW)
    # 20 s of a text without letters reads it.
    titled = article(text=None, read_seconds=20, read_seconds_at=NOW)
    # Opened by Mark all as read only.
    article(read_at=NOW)

    assert weights(db, now=NOW) == {
        liked: (True, 1.0),
        disliked: (False, 1.0),
        asked: (True, 0.6),
        read: (True, 0.5),
        titled: (True, 0.5),
    }


def test_explicit_beats_ai_action_which_beats_reading_time(db, article):
    disliked = article(
        feedback=-1,
        feedback_at=NOW,
        ai_action_at=NOW,
        read_seconds=90,
        read_seconds_at=NOW,
    )
    asked = article(ai_action_at=NOW, read_seconds=2, read_seconds_at=NOW)

    assert labels(db, now=NOW) == [Label(disliked, False, 1.0), Label(asked, True, 0.6)]


def test_each_weight_halves_every_year_of_its_signals_age(db, article):
    liked = article(feedback=1, feedback_at=NOW - timedelta(days=365))
    read = article(read_seconds=60, read_seconds_at=NOW - timedelta(days=730))
    asked = article(ai_action_at=NOW - timedelta(days=182.5))

    assert weights(db, now=NOW) == {
        liked: (True, 0.5),
        read: (True, 0.125),
        asked: (True, round(0.6 * 0.5**0.5, 3)),
    }


def test_without_reading_activity_only_feedback_counts(db, article):
    liked = article(feedback=1, feedback_at=NOW, read_seconds=2, read_seconds_at=NOW)
    article(ai_action_at=NOW)
    article(read_seconds=60, read_seconds_at=NOW)
    save_settings(db, 1, SettingsChange(use_reading_activity=False))

    assert weights(db, now=NOW) == {liked: (True, 1.0)}


def test_an_automatic_summary_never_counts(db, article):
    item = article(read_at=NOW)
    db.execute(
        "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
        " shortened, created_at) VALUES (?, 'article', 'en', 'A summary.', 'm',"
        " 'h', 0, ?)",
        (item, db_time(NOW)),
    )

    assert labels(db) == []


def test_an_article_whose_text_was_removed_gives_no_reading_verdict(db, article):
    item = article(read_seconds=60, read_seconds_at=NOW)
    db.execute(
        "UPDATE items SET text_removed_at = ? WHERE id = ?", (db_time(NOW), item)
    )
    db.execute("DELETE FROM item_texts WHERE item_id = ?", (item,))

    assert labels(db) == []


def test_reset_preferences_ignores_reading_time_and_ai_actions_before_it(
    app, run, asgi_get
):
    async def body(db, headers):
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(4)]
        before = db_time(NOW)
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, feedback, feedback_at,"
            " ai_action_at, read_seconds, read_seconds_at, learned_seconds)"
            " VALUES (1, ?1, ?2, ?3, ?4, ?5, ?6, ?5)",
            [
                (items[0], 1, before, None, None, None),
                (items[1], None, None, before, None, None),
                (items[2], None, None, None, 60, before),
                # A 👎 from before still counts, over the reading time after.
                (items[3], -1, before, None, 60, "2999-01-01T00:00:00Z"),
            ],
        )
        reply = await asgi_get(
            app, "/api/settings/reset-preferences", headers, method="POST"
        )
        assert reply.status == 204, reply.body
        return items, implicit_since(db, 1), ranking_labels(db, 1, LATER)

    items, implicit, result = run(body)
    assert implicit is not None
    assert [label.item_id for label in result] == [items[0], items[3]]
    assert not result[1].liked


def test_a_signal_after_a_reset_counts(db, article):
    article(read_seconds=60, read_seconds_at=NOW)
    set_implicit_since(db, 1, NOW + timedelta(minutes=1))
    read = article(read_seconds=60, read_seconds_at=LATER)

    assert [label.item_id for label in labels(db)] == [read]


@pytest.mark.parametrize("ends", ["reset", "off and on"])
def test_reading_before_a_reset_never_counts_again(app, run, asgi_get, ends):
    async def body(db, headers):
        headers = {**headers, "content-type": "application/json"}

        async def send(method, path, change=None):
            content = json.dumps(change).encode() if change else b""
            reply = await asgi_get(app, f"/api/{path}", headers, method, content)
            assert reply.status in (200, 204), reply.body

        async def read(item, seconds):
            await send("PUT", f"items/{item}/state", {"read": False})
            opened = {"read": True, "read_via": "open"}
            await send("PUT", f"items/{item}/state", opened)
            await send("POST", f"items/{item}/reading-time", {"seconds": seconds})

        def learned():
            return [label.item_id for label in ranking_labels(db, 1, LATER)]

        source = add_source(db)
        item = add_item(db, source, 1)
        set_text(db, item, TEXT)
        if ends == "reset":
            await read(item, 45)
            assert learned() == [item]
            await send("POST", "settings/reset-preferences")
        else:
            await send("PATCH", "settings", {"use_reading_activity": False})
            await read(item, 45)
            await send("PATCH", "settings", {"use_reading_activity": True})
        # The reset as of an earlier second: every date after it is later.
        db.execute(
            "UPDATE settings SET value_json = ? WHERE key = 'implicit_since'",
            (json.dumps(db_time(NOW)),),
        )
        found = [learned()]
        await read(item, 1)
        found.append(learned())
        # Read in earnest since, it teaches again.
        await read(item, 45)
        found.append(learned())
        [total] = db.execute("SELECT read_seconds FROM item_state").fetchone()
        return item, found, total

    item, found, total = run(body)
    assert found == [[], [], [item]]
    assert total == 91


def test_an_ai_action_that_no_longer_counts_leaves_the_reading_time(db, article):
    read = article(
        ai_action_at=NOW, read_at=LATER, read_seconds=60, read_seconds_at=LATER
    )
    db.execute(
        "INSERT INTO settings (user_id, key, value_json)"
        " VALUES (1, 'implicit_since', ?)",
        (json.dumps(db_time(NOW + timedelta(minutes=1))),),
    )

    assert weights(db) == {read: (True, 0.5)}


def test_turning_reading_activity_back_on_ignores_what_came_before(db, article):
    article(read_seconds=60, read_seconds_at=NOW)
    save_settings(db, 1, SettingsChange(use_reading_activity=False))
    save_settings(db, 1, SettingsChange(use_reading_activity=True))
    assert implicit_since(db, 1) is not None
    assert labels(db) == []


def test_turning_on_reading_activity_that_was_on_resets_nothing(db, article):
    read = article(read_seconds=60, read_seconds_at=NOW)
    save_settings(db, 1, SettingsChange(use_reading_activity=True))

    assert implicit_since(db, 1) is None
    assert [label.item_id for label in labels(db)] == [read]


def test_reset_preferences_leaves_other_accounts_alone(app, run, asgi_get):
    async def body(db, headers):
        with transaction(db):
            create_account(db, "Other", "hash", "user", NOW)
        reply = await asgi_get(
            app, "/api/settings/reset-preferences", headers, method="POST"
        )
        assert reply.status == 204, reply.body
        return implicit_since(db, 2)

    assert run(body) is None


def test_erase_ranking_signals_counts_then_clears_them_and_keeps_the_rest(
    app, run, asgi_get
):
    async def body(db, headers):
        with transaction(db):
            create_account(db, "Other", "hash", "user", NOW)
        source = add_source(db)
        items = [add_item(db, source, n) for n in range(3)]
        at = db_time(NOW)
        db.executemany(
            "INSERT INTO item_state (user_id, item_id, read_at, starred_at,"
            " feedback, feedback_at, ai_action_at, read_seconds, read_seconds_at,"
            " learned_seconds) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?8)",
            [
                (1, items[0], at, at, 1, at, at, 60, at),
                (1, items[1], at, None, -1, at, None, 0, at),
                (1, items[2], None, None, None, None, None, 5, at),
                (2, items[0], at, None, 1, at, at, 60, at),
            ],
        )
        for user in (1, 2):
            db.execute(
                "INSERT INTO item_scores (user_id, item_id, score, first_score,"
                " model_version) VALUES (?, ?, 0.5, 0.5, 1)",
                (user, items[0]),
            )
            db.execute(
                "INSERT INTO ranking_models (user_id, version, weights, meta_json,"
                " trained_at) VALUES (?, 1, x'', '{}', ?)",
                (user, at),
            )
        counts = await asgi_get(app, "/api/settings/ranking-signals", headers)
        erased = await asgi_get(
            app, "/api/settings/ranking-signals", headers, method="DELETE"
        )
        assert erased.status == 204, erased.body
        after = await asgi_get(app, "/api/settings/ranking-signals", headers)
        rows = db.execute(
            "SELECT user_id, item_id, read_at IS NOT NULL, starred_at IS NOT NULL,"
            " feedback, feedback_at, ai_action_at, read_seconds, read_seconds_at,"
            " learned_seconds FROM item_state ORDER BY user_id, item_id"
        ).fetchall()
        learned = [
            db.execute(f"SELECT user_id FROM {table}").fetchall()
            for table in ("item_scores", "ranking_models")
        ]
        return items, counts, after, rows, learned, ranking_labels(db, 1, LATER)

    items, counts, after, rows, learned, result = run(body)
    assert counts.status == 200
    assert json.loads(counts.body) == {"feedback": 2, "reading": 2, "ai_actions": 1}
    assert json.loads(after.body) == {"feedback": 0, "reading": 0, "ai_actions": 0}
    # Read and starred state stay, and the other account's signals too.
    assert rows == [
        (1, items[0], 1, 1, None, None, None, None, None, None),
        (1, items[1], 1, 0, None, None, None, None, None, None),
        (1, items[2], 0, 0, None, None, None, None, None, None),
        (2, items[0], 1, 0, 1, db_time(NOW), db_time(NOW), 60, db_time(NOW), 60),
    ]
    assert result == []
    # What was learned goes at once; the other account's stays.
    assert learned == [[(2,)], [(2,)]]
