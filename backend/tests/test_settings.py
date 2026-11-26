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
    "theme": "system",
    "reader_size": "m",
    "use_reading_activity": True,
    "interface_language": "auto",
    "region": "auto",
    "hour_cycle": "auto",
    "ai_output_language": "interface",
    "summary_detail": "medium",
    "automatic_summaries": False,
    "automatic_summaries_per_day": 25,
    "reader_embeds": False,
    "topic_suggestions_auto": False,
    "time_zone": None,
    "automatic_language": None,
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
    # Without the check value every start stores (test_secrets.py).
    return db.execute(
        "SELECT user_id, key, value_json FROM settings"
        " WHERE key != 'secret_check' ORDER BY key"
    ).fetchall()


def test_every_setting_has_its_default_before_any_change(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET"), fetch_interval(db)

    (status, answer), interval = run(body)
    assert (status, answer) == (200, DEFAULTS)
    assert interval == timedelta(minutes=30)


def test_a_change_is_stored_returned_and_read_back(run, app, asgi_get):
    async def body(db, headers):
        changed = await send(app, asgi_get, headers, "PATCH", {"theme": "dark"})
        again = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            {"fetch_interval_minutes": 120, "reader_size": "l"},
        )
        read = await send(app, asgi_get, headers, "GET")
        return changed, again, read, stored(db), fetch_interval(db)

    changed, again, read, rows, interval = run(body)
    assert changed == (200, {**DEFAULTS, "theme": "dark"})
    expected = {
        **DEFAULTS,
        "fetch_interval_minutes": 120,
        "theme": "dark",
        "reader_size": "l",
    }
    assert again == read == (200, expected)
    # The interval is instance-wide, the rest the user's; one row per key.
    assert rows == [
        (None, "fetch_interval_minutes", "120"),
        (1, "reader_size", '"l"'),
        (1, "theme", '"dark"'),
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
                "theme": "light",
                "fetch_interval_minutes": 60,
                "summary_detail": "long",
                "reader_embeds": True,
            },
        )
        return await send(app, asgi_get, other, "GET")

    assert run(body) == (
        200,
        {
            **DEFAULTS,
            "fetch_interval_minutes": 60,
            "summary_detail": "long",
            "reader_embeds": True,
        },
    )


@pytest.mark.parametrize(
    "change",
    [
        {"theme": "blue"},
        {"reader_size": "xl"},
        {"fetch_interval_minutes": 45},
        {"fetch_interval_minutes": "30"},
        {"fetch_interval_minutes": True},
        {"keep_text_days": 100},
        {"automatic_summaries_per_day": 7},
        {"summary_detail": "huge"},
        {"reader_embeds": "maybe"},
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
        [],
    ],
)
def test_an_invalid_change_is_refused_and_nothing_stored(run, app, asgi_get, change):
    async def body(db, headers):
        # The valid part of a body with one invalid value is not stored either.
        body = change if isinstance(change, list) else {"reader_size": "s", **change}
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
        await send(app, asgi_get, headers, "PATCH", {"theme": "dark"})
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
                    (1, "theme", '"sepia"'),
                    (1, "reader_size", '"l"'),
                    # A user key stored instance-wide is not the user's.
                    (None, "theme", '"dark"'),
                    # A key this Feedora doesn't know.
                    (1, "removed", "true"),
                ],
            )
        return read_settings(db, 1), fetch_interval(db)

    with caplog.at_level(logging.WARNING, logger="feedora.core.settings"):
        settings, interval = run(body)
    assert settings == Settings(reader_size="l")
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
        (message, "theme"),
    ]


def test_saving_changes_only_the_given_keys(run):
    async def body(db, headers):
        save_settings(db, 1, SettingsChange(theme="light", reader_size="s"))
        save_settings(db, 1, SettingsChange(theme=None, reader_size="m"))
        return read_settings(db, 1)

    assert run(body) == Settings(theme="light", reader_size="m")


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
