# SPDX-License-Identifier: AGPL-3.0-only

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest

from feedora.auth.accounts import create_account
from feedora.auth.sessions import COOKIE_NAME, create_session
from feedora.core.db import transaction
from feedora.core.settings import (
    Settings,
    SettingsChange,
    fetch_interval,
    read_settings,
    save_settings,
)

DEFAULTS = {
    "fetch_interval_minutes": 30,
    "keep_text_days": 0,
    "audio_keep_days": 30,
    "use_reading_activity": True,
    "interface_language": "auto",
    "region": "auto",
    "hour_cycle": "auto",
    "ai_output_language": "interface",
    "summary_detail": "short",
    "automatic_summaries_per_day": 50,
    "topic_suggestions_auto": False,
    "article_pictures": True,
    "time_zone": None,
    "automatic_language": None,
    "devices_reset_at": None,
}


async def send(app, asgi_get, headers, method, body=None):
    reply = await asgi_get(
        app,
        "/api/settings",
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body)


def second_user(db) -> tuple[int, dict[str, str]]:
    now = datetime.now(UTC)
    with transaction(db):
        user_id = create_account(db, "Other", "unused-hash", "user", now)
        token = create_session(db, user_id, now)
    return user_id, {
        "cookie": f"{COOKIE_NAME}={token}",
        "origin": "https://feedora.example.com",
    }


def stored(db):
    # Without what every start stores: the check value (test_secrets.py) and
    # the version of the search index (test_search.py).
    return db.execute(
        "SELECT user_id, key, value_json FROM settings"
        " WHERE key NOT IN ('secret_check', 'search_index') ORDER BY key"
    ).fetchall()


def test_every_setting_has_its_default_before_any_change(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET"), fetch_interval(db)

    (status, answer), interval = run(body)
    assert (status, answer) == (200, DEFAULTS)
    assert interval == timedelta(minutes=30)


def test_a_change_is_stored_returned_and_read_back(run, app, asgi_get):
    async def body(db, headers):
        changed = await send(app, asgi_get, headers, "PATCH", {"hour_cycle": "h23"})
        again = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            {"fetch_interval_minutes": 120, "region": "FR"},
        )
        read = await send(app, asgi_get, headers, "GET")
        return changed, again, read, stored(db), fetch_interval(db)

    changed, again, read, rows, interval = run(body)
    assert changed == (200, {**DEFAULTS, "hour_cycle": "h23"})
    expected = {
        **DEFAULTS,
        "fetch_interval_minutes": 120,
        "hour_cycle": "h23",
        "region": "FR",
    }
    assert again == read == (200, expected)
    # The interval is instance-wide, the rest the user's; one row per key.
    assert rows == [
        (None, "fetch_interval_minutes", "120"),
        (1, "hour_cycle", '"h23"'),
        (1, "region", '"FR"'),
    ]
    assert interval == timedelta(hours=2)


def test_user_settings_are_each_users_and_instance_settings_shared(run, app, asgi_get):
    async def body(db, headers):
        _, other = second_user(db)
        await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            {
                "hour_cycle": "h12",
                "fetch_interval_minutes": 60,
                "summary_detail": "long",
            },
        )
        return await send(app, asgi_get, other, "GET")

    assert run(body) == (
        200,
        {
            **DEFAULTS,
            "fetch_interval_minutes": 60,
            "summary_detail": "long",
        },
    )


@pytest.mark.parametrize(
    "change",
    [
        # Kept on each device since 2026-12-07.
        {"theme": "dark"},
        {"reader_size": "l"},
        {"fetch_interval_minutes": 45},
        {"fetch_interval_minutes": "30"},
        {"fetch_interval_minutes": True},
        {"keep_text_days": 100},
        {"automatic_summaries_per_day": 7},
        {"summary_detail": "huge"},
        {"interface_language": "xx"},
        {"region": "fr"},
        {"region": "FRA"},
        {"region": "419"},
        {"hour_cycle": "h24"},
        {"time_zone": "Mars/Olympus"},
        {"time_zone": "europe/paris"},
        {"time_zone": "/etc/localtime"},
        {"time_zone": "../../etc/passwd"},
        {"time_zone": ""},
        {"unread_window": 7},
        # Only Reset all settings sets it.
        {"devices_reset_at": "2026-12-07T12:00:00Z"},
        [],
    ],
)
def test_an_invalid_change_is_refused_and_nothing_stored(run, app, asgi_get, change):
    async def body(db, headers):
        # The valid part of a body with one invalid value is not stored either.
        body = change if isinstance(change, list) else {"region": "FR", **change}
        reply = await send(app, asgi_get, headers, "PATCH", body)
        return reply, stored(db)

    (status, answer), rows = run(body)
    assert status == 422
    assert answer["code"] == "validation_error"
    assert rows == []


def test_settings_need_a_session(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, {}, "GET")

    assert run(body)[0] == 401


def test_an_interval_change_wakes_the_fetch_loop_and_other_changes_dont(
    run, app, asgi_get
):
    async def body(db, headers):
        woken = []
        app.state.jobs.wake = woken.append
        await send(app, asgi_get, headers, "PATCH", {"hour_cycle": "h23"})
        await send(app, asgi_get, headers, "PATCH", {"fetch_interval_minutes": 30})
        after_same = list(woken)
        await send(app, asgi_get, headers, "PATCH", {"fetch_interval_minutes": 15})
        return after_same, woken

    after_same, woken = run(body)
    assert after_same == []
    assert woken == ["fetch"]


def test_a_time_zone_change_is_shared_and_wakes_housekeeping(run, app, asgi_get):
    async def body(db, headers):
        woken = []
        app.state.jobs.wake = woken.append
        reply = await send(
            app, asgi_get, headers, "PATCH", {"time_zone": "America/New_York"}
        )
        return reply, stored(db), woken

    (status, answer), rows, woken = run(body)
    assert status == 200
    assert answer["time_zone"] == "America/New_York"
    assert rows == [(None, "time_zone", '"America/New_York"')]
    assert woken == ["housekeeping"]


def test_a_stored_value_no_longer_valid_reads_as_its_default(run, caplog):
    async def body(db, headers):
        with transaction(db):
            db.executemany(
                "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)",
                [
                    (None, "fetch_interval_minutes", "5"),
                    (1, "hour_cycle", '"h24"'),
                    (1, "region", '"FR"'),
                    # A user key stored instance-wide is not the user's.
                    (None, "region", '"DE"'),
                    # A key this Feedora doesn't know.
                    (1, "removed", "true"),
                ],
            )
        return read_settings(db, 1), fetch_interval(db)

    with caplog.at_level(logging.WARNING, logger="feedora.core.settings"):
        settings, interval = run(body)
    assert settings == Settings(region="FR")
    assert interval == timedelta(minutes=30)
    warnings = [
        (r.getMessage(), r.fields["key"])
        for r in caplog.records
        if r.name == "feedora.core.settings"
    ]
    message = "Stored setting not valid, using its default"
    # Read twice: by read_settings, then by fetch_interval.
    assert sorted(warnings) == [
        (message, "fetch_interval_minutes"),
        (message, "fetch_interval_minutes"),
        (message, "hour_cycle"),
    ]


def test_saving_changes_only_the_given_keys(run):
    async def body(db, headers):
        save_settings(db, 1, SettingsChange(hour_cycle="h12", region="FR"))
        save_settings(db, 1, SettingsChange(hour_cycle=None, region="DE"))
        return read_settings(db, 1)

    assert run(body) == Settings(hour_cycle="h12", region="DE")


def test_the_locale_parts_are_the_users_and_auto_by_default(run, app, asgi_get):
    async def body(db, headers):
        _, other = second_user(db)
        change = {
            "interface_language": "fr",
            "region": "FR",
            "hour_cycle": "h12",
            "automatic_language": "fr",
        }
        changed = await send(app, asgi_get, headers, "PATCH", change)
        return changed, await send(app, asgi_get, other, "GET"), stored(db)

    changed, other, rows = run(body)
    assert changed == (
        200,
        {
            **DEFAULTS,
            "interface_language": "fr",
            "region": "FR",
            "hour_cycle": "h12",
            "automatic_language": "fr",
        },
    )
    assert other == (200, DEFAULTS)
    assert rows == [
        (1, "automatic_language", '"fr"'),
        (1, "hour_cycle", '"h12"'),
        (1, "interface_language", '"fr"'),
        (1, "region", '"FR"'),
    ]


def test_use_reading_activity_round_trips(run, app, asgi_get):
    async def body(db, headers):
        off = await send(
            app, asgi_get, headers, "PATCH", {"use_reading_activity": False}
        )
        return off, await send(app, asgi_get, headers, "GET")

    off, read = run(body)
    assert off == read == (200, {**DEFAULTS, "use_reading_activity": False})


async def reset(app, asgi_get, headers):
    reply = await asgi_get(
        app,
        "/api/settings/reset",
        {**headers, "content-type": "application/json"},
        method="POST",
    )
    return reply.status, json.loads(reply.body)


def test_reset_all_settings_keeps_the_time_zone_retention_and_internal_keys(
    run, app, asgi_get
):
    async def body(db, headers):
        other_id, other = second_user(db)
        changed = {
            "fetch_interval_minutes": 120,
            "keep_text_days": 365,
            "audio_keep_days": 0,
            "time_zone": "Europe/Paris",
            "summary_detail": "long",
            "automatic_summaries_per_day": 10,
            "article_pictures": False,
            "interface_language": "fr",
            "region": "FR",
            "hour_cycle": "h23",
            "automatic_language": "fr",
            "topic_suggestions_auto": True,
            "ai_output_language": {"tag": "de", "name": "German"},
        }
        await send(app, asgi_get, headers, "PATCH", changed)
        await send(app, asgi_get, other, "PATCH", {"region": "DE"})
        with transaction(db):
            db.execute(
                "INSERT INTO settings (user_id, key, value_json)"
                " VALUES (1, 'implicit_since', '\"2026-12-01T00:00:00Z\"')"
            )
        woken = []
        app.state.jobs.wake = woken.append
        answer = await reset(app, asgi_get, headers)
        return (
            answer,
            await send(app, asgi_get, headers, "GET"),
            await send(app, asgi_get, other, "GET"),
            stored(db),
            woken,
            other_id,
        )

    (status, answer), read, other, rows, woken, other_id = run(body)
    assert status == 200
    reset_at = answer["devices_reset_at"]
    assert datetime.fromisoformat(reset_at) > datetime.now(UTC) - timedelta(minutes=1)
    expected = {
        **DEFAULTS,
        "keep_text_days": 365,
        "audio_keep_days": 0,
        "time_zone": "Europe/Paris",
        "automatic_summaries_per_day": 10,
        "automatic_language": "fr",
        "devices_reset_at": reset_at,
    }
    assert answer == expected
    assert read == (200, expected)
    # Another user's own settings are theirs.
    assert other[1]["region"] == "DE"
    assert rows == [
        (None, "audio_keep_days", "0"),
        (1, "automatic_language", '"fr"'),
        (None, "automatic_summaries_per_day", "10"),
        (1, "devices_reset_at", json.dumps(reset_at)),
        (1, "implicit_since", '"2026-12-01T00:00:00Z"'),
        (None, "keep_text_days", "365"),
        (other_id, "region", '"DE"'),
        (None, "time_zone", '"Europe/Paris"'),
    ]
    assert sorted(woken) == ["fetch", "pictures"]


def test_reset_all_settings_keeps_reading_activity_off(run, app, asgi_get):
    # A privacy choice: its default would turn reading activity back on.
    async def body(db, headers):
        await send(app, asgi_get, headers, "PATCH", {"use_reading_activity": False})
        due = app.state.retrain
        due.times.clear()
        (_, answer) = await reset(app, asgi_get, headers)
        since = db.execute(
            "SELECT value_json FROM settings WHERE key = 'implicit_since'"
        ).fetchone()
        return answer, since, dict(due.times)

    answer, since, retrain = run(body)
    assert answer["use_reading_activity"] is False
    # Nothing to learn again from.
    assert since is None
    assert retrain == {}


def test_a_second_reset_moves_the_reset_time_and_needs_a_session(run, app, asgi_get):
    async def body(db, headers):
        first = await reset(app, asgi_get, headers)
        with transaction(db):
            db.execute(
                "UPDATE settings SET value_json = '\"2026-01-01T00:00:00Z\"'"
                " WHERE key = 'devices_reset_at'"
            )
        second = await reset(app, asgi_get, headers)
        signed_out = await asgi_get(app, "/api/settings/reset", {}, method="POST")
        return first, second, signed_out.status

    (_, first), (_, second), signed_out = run(body)
    assert first["devices_reset_at"] is not None
    assert second["devices_reset_at"] > "2026-01-01T00:00:00Z"
    assert signed_out in (401, 403)
