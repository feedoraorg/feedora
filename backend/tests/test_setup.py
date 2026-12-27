# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
from base64 import urlsafe_b64decode
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from feedora.app import create_app
from feedora.auth.passwords import verify_password
from feedora.auth.setup import SetupCode
from feedora.core.config import load_config
from feedora.core.db import FILE_NAME
from feedora.core.logging import RecentProblems

LOGGED_CODE = re.compile(
    r"[2-9A-HJKMNP-TV-Z]{4}-[2-9A-HJKMNP-TV-Z]{4}-[2-9A-HJKMNP-TV-Z]{4}"
)


@pytest.fixture
def env(tmp_path):
    return {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }


@pytest.fixture
def run(env, asgi_get, caplog):
    """Starts Feedora, sends the setup requests, and stops it. Returns the replies
    and the setup code the log showed, if any."""

    def run(*bodies):
        app = create_app(load_config(env))
        caplog.clear()

        async def requests():
            async with app.router.lifespan_context(app):
                code = _logged_code(caplog)
                replies = []
                for body in bodies:
                    if callable(body):
                        body = body(code)
                    replies.append(await _post(asgi_get, app, body))
                return code, replies

        with caplog.at_level(logging.INFO):
            return asyncio.run(requests())

    return run


async def _post(asgi_get, app, body):
    return await asgi_get(
        app,
        "/api/auth/setup",
        headers={
            "content-type": "application/json",
            "origin": "https://feedora.example.com",
        },
        method="POST",
        content=json.dumps(body).encode(),
    )


def _logged_code(caplog):
    fields = _logged_fields(caplog)
    if fields is None:
        return None
    assert fields["url"] == "https://feedora.example.com/setup"
    return fields["code"]


def _logged_fields(caplog):
    lines = [r for r in caplog.records if r.name == "feedora.auth.setup"]
    if not lines:
        return None
    [record] = lines
    assert record.levelno == logging.WARNING
    assert LOGGED_CODE.fullmatch(record.fields["code"])
    return record.fields


def _setup(username="  Reader ", password="Feedora1"):
    return lambda code: {"code": code, "username": username, "password": password}


def _rows(env, query):
    db = sqlite3.connect(f"{env['FEEDORA_DATA_DIR']}/{FILE_NAME}")
    try:
        return db.execute(query).fetchall()
    finally:
        db.close()


def _problem(reply, status, code):
    assert reply.status == status
    assert reply.headers["content-type"] == "application/problem+json"
    assert json.loads(reply.body)["code"] == code


def test_setup_creates_the_admin_and_signs_in(env, run):
    code, [reply] = run(_setup())
    assert reply.status == 204
    [(username, password_hash, role, created_at)] = _rows(
        env, "SELECT username, password_hash, role, created_at FROM users"
    )
    # Stored as typed, without the surrounding spaces.
    assert (username, role) == ("Reader", "admin")
    assert verify_password("Feedora1", password_hash)

    cookie = reply.headers["set-cookie"]
    name, _, rest = cookie.partition("=")
    token, *attributes = rest.split("; ")
    assert name == "feedora_session"
    assert {a.lower() for a in attributes} == {
        "httponly",
        "max-age=2592000",
        "path=/",
        "samesite=strict",
        "secure",
    }
    [(token_hash, user_id, created, expires)] = _rows(
        env, "SELECT token_hash, user_id, created_at, expires_at FROM sessions"
    )
    raw = urlsafe_b64decode(token + "=" * (-len(token) % 4))
    assert len(raw) == 32
    assert token_hash == hashlib.sha256(raw).digest()
    assert (user_id, created) == (1, created_at)
    lifetime = datetime.fromisoformat(expires) - datetime.fromisoformat(created)
    assert lifetime == timedelta(days=30)
    # The code itself is nowhere in the database.
    stored = Path(env["FEEDORA_DATA_DIR"], FILE_NAME).read_bytes()
    assert code.encode() not in stored
    assert code.replace("-", "").encode() not in stored


def test_setup_stores_the_browsers_time_zone(env, run):
    _, [reply] = run(lambda code: {**_setup()(code), "time_zone": "Europe/Paris"})
    assert reply.status == 204
    assert _rows(
        env, "SELECT user_id, value_json FROM settings WHERE key = 'time_zone'"
    ) == [(None, '"Europe/Paris"')]


@pytest.mark.parametrize("time_zone", [None, "Etc/Unknown", "europe/paris", ""])
def test_setup_ignores_a_missing_or_unknown_time_zone(env, run, time_zone):
    _, [reply] = run(lambda code: {**_setup()(code), "time_zone": time_zone})
    assert reply.status == 204
    assert _rows(env, "SELECT * FROM settings WHERE key = 'time_zone'") == []


def test_without_a_public_url_the_log_names_the_setup_page(env, asgi_get, caplog):
    del env["FEEDORA_PUBLIC_URL"]
    app = create_app(load_config(env))

    async def started():
        async with app.router.lifespan_context(app):
            fields = _logged_fields(caplog)
            body = _setup()(fields["code"])
            return fields, await _post(asgi_get, app, body)

    with caplog.at_level(logging.INFO):
        fields, reply = asyncio.run(started())
    assert fields["url"] == "/setup"
    assert reply.status == 204


@pytest.mark.parametrize("variant", [str.lower, lambda c: c.replace("-", " ")])
def test_the_code_is_accepted_in_lowercase_and_with_spaces(run, variant):
    _, [reply] = run(
        lambda code: {**_setup()(code), "code": variant(code)},
    )
    assert reply.status == 204


def test_a_wrong_code_is_refused_and_the_right_one_still_works(env, run):
    _, [wrong, right] = run(
        {"code": "AAAA-AAAA-AAAA", "username": "Reader", "password": "Feedora1"},
        _setup(),
    )
    _problem(wrong, 403, "setup_code_wrong")
    assert right.status == 204


def test_a_second_setup_is_refused(env, run):
    _, [first, second] = run(_setup(), _setup(username="Other"))
    assert first.status == 204
    _problem(second, 409, "account_exists")
    assert _rows(env, "SELECT username FROM users") == [("Reader",)]


def test_no_code_after_a_restart_once_the_account_exists(env, run):
    run(_setup())
    code, [reply] = run(
        {"code": "AAAA-AAAA-AAAA", "username": "Other", "password": "Feedora1"}
    )
    assert code is None
    _problem(reply, 409, "account_exists")


def test_each_start_without_an_account_prints_a_new_code(run):
    first, _ = run()
    second, [reply] = run(lambda _: {**_setup()(first), "code": first})
    assert second is not None and second != first
    _problem(reply, 403, "setup_code_wrong")


@pytest.mark.parametrize("username", ["", "   ", "x" * 65])
def test_an_invalid_username_is_refused(env, run, username):
    _, [reply] = run(_setup(username=username))
    _problem(reply, 422, "username_invalid")
    assert _rows(env, "SELECT * FROM users") == []


def test_a_64_character_username_is_accepted(run):
    _, [reply] = run(_setup(username="é" * 64))
    assert reply.status == 204


def test_a_password_breaking_the_rules_is_refused_with_each_rule(env, run):
    _, [reply] = run(_setup(username="Reader", password="reader"))
    _problem(reply, 422, "password_rejected")
    assert json.loads(reply.body)["detail"] == (
        "The password needs 8 to 256 characters, an uppercase letter, a digit,"
        " to differ from the username."
    )
    assert _rows(env, "SELECT * FROM users") == []


def test_the_code_is_checked_before_the_username_and_password(env, run):
    _, [reply] = run({"code": "AAAA-AAAA-AAAA", "username": "", "password": "x"})
    _problem(reply, 403, "setup_code_wrong")


def test_of_two_simultaneous_setups_only_one_creates_the_account(env, asgi_get):
    app = create_app(load_config(env))

    async def requests():
        async with app.router.lifespan_context(app):
            # The code is the only one that matches: put a known one in its place.
            app.state.setup_code = SetupCode("2345-6789-ABCD")
            body = {"code": "2345-6789-ABCD", "password": "Feedora1"}
            return await asyncio.gather(
                _post(asgi_get, app, {**body, "username": "One"}),
                _post(asgi_get, app, {**body, "username": "Two"}),
            )

    replies = asyncio.run(requests())
    assert sorted(reply.status for reply in replies) == [204, 409]
    assert len(_rows(env, "SELECT * FROM users")) == 1


def test_the_setup_code_stays_out_of_the_recent_problems(run):
    handler = RecentProblems()
    logging.getLogger().addHandler(handler)
    try:
        code, _ = run()
    finally:
        logging.getLogger().removeHandler(handler)
    assert code
    assert not any(code in str(p) for p in handler.problems())
