# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import json
import sqlite3
from base64 import urlsafe_b64decode
from datetime import UTC, datetime, timedelta

import pytest

from feedora.auth import passwords
from feedora.auth.accounts import create_account
from feedora.auth.passwords import hash_password
from feedora.auth.sessions import COOKIE_NAME, create_session
from feedora.core.db import FILE_NAME, db_time, transaction

PASSWORD = "feedora at home"
NEW_PASSWORD = "a new long password"


async def send(app, asgi_get, headers, method, path, body=None):
    return await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )


def answer(reply):
    return reply.status, json.loads(reply.body) if reply.body else None


def code(reply):
    assert reply.headers["content-type"] == "application/problem+json"
    return reply.status, json.loads(reply.body)["code"]


def another_device(db, user_id=1):
    with transaction(db):
        token = create_session(db, user_id, datetime.now(UTC))
    return {"cookie": f"{COOKIE_NAME}={token}", "origin": "https://feedora.example.com"}


def cookie_token(reply):
    [cookie] = reply.headers.getlist("set-cookie")
    name, _, rest = cookie.partition("=")
    assert name == COOKIE_NAME
    return rest.split(";")[0].strip('"')


def change(current, new=NEW_PASSWORD):
    return {"current_password": current, "new_password": new}


async def sign_in_with(app, asgi_get, username, password):
    reply = await send(
        app,
        asgi_get,
        {"origin": "https://feedora.example.com"},
        "POST",
        "/api/auth/login",
        {"username": username, "password": password},
    )
    return reply.status


def test_the_account_shows_its_username(run, app, asgi_get):
    async def body(db, headers):
        return answer(await send(app, asgi_get, headers, "GET", "/api/account"))

    assert run(body) == (200, {"username": "Reader"})


def test_a_new_username_is_trimmed_and_signs_in_from_then_on(run, app, asgi_get):
    async def body(db, headers):
        changed = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            "/api/account",
            {"username": "  Kim ", "current_password": PASSWORD},
        )
        read = await send(app, asgi_get, headers, "GET", "/api/account")
        new = await sign_in_with(app, asgi_get, "kim", PASSWORD)
        old = await sign_in_with(app, asgi_get, "Reader", PASSWORD)
        return answer(changed), answer(read), new, old

    changed, read, new, old = run(body)
    assert changed == read == (200, {"username": "Kim"})
    assert (new, old) == (204, 401)


def test_the_same_username_in_another_case_is_allowed(run, app, asgi_get):
    async def body(db, headers):
        return answer(
            await send(
                app,
                asgi_get,
                headers,
                "PATCH",
                "/api/account",
                {"username": "READER", "current_password": PASSWORD},
            )
        )

    assert run(body) == (200, {"username": "READER"})


@pytest.mark.parametrize("username", ["", "   ", "x" * 65])
def test_an_empty_or_too_long_username_is_refused(run, app, asgi_get, username):
    async def body(db, headers):
        reply = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            "/api/account",
            {"username": username, "current_password": PASSWORD},
        )
        read = await send(app, asgi_get, headers, "GET", "/api/account")
        return code(reply), answer(read)

    refused, read = run(body)
    assert refused == (422, "username_invalid")
    assert read == (200, {"username": "Reader"})


def test_another_accounts_username_is_refused(run, app, asgi_get):
    async def body(db, headers):
        with transaction(db):
            create_account(db, "Other", "unused-hash", "user", datetime.now(UTC))
        return code(
            await send(
                app,
                asgi_get,
                headers,
                "PATCH",
                "/api/account",
                {"username": "oTHER", "current_password": PASSWORD},
            )
        )

    assert run(body) == (409, "username_taken")


def test_a_password_change_signs_out_every_other_device(run, app, asgi_get):
    async def body(db, headers):
        other = another_device(db)
        reply = await send(
            app, asgi_get, headers, "POST", "/api/account/password", change(PASSWORD)
        )
        token = cookie_token(reply)
        this = {**headers, "cookie": f"{COOKIE_NAME}={token}"}
        after = [
            (await send(app, asgi_get, h, "GET", "/api/account")).status
            for h in (this, headers, other)
        ]
        sessions = db.execute("SELECT token_hash FROM sessions").fetchall()
        signs_in = [
            await sign_in_with(app, asgi_get, "Reader", password)
            for password in (NEW_PASSWORD, PASSWORD)
        ]
        return reply.status, token, after, sessions, signs_in

    status, token, after, sessions, signs_in = run(body)
    assert status == 204
    # This device continues with a new session; the old one and the other
    # device's are gone.
    assert after == [200, 401, 401]
    raw = urlsafe_b64decode(token + "=")
    assert sessions == [(hashlib.sha256(raw).digest(),)]
    assert signs_in == [204, 401]


def test_a_session_due_for_renewal_gets_only_the_new_cookie(run, app, asgi_get):
    async def body(db, headers):
        then = datetime.now(UTC) - timedelta(hours=2)
        with transaction(db):
            db.execute("UPDATE sessions SET last_seen_at = ?", (db_time(then),))
        reply = await send(
            app, asgi_get, headers, "POST", "/api/account/password", change(PASSWORD)
        )
        token = cookie_token(reply)
        this = {**headers, "cookie": f"{COOKIE_NAME}={token}"}
        return reply.status, (await send(app, asgi_get, this, "GET", "/api/account"))

    status, after = run(body)
    assert (status, after.status) == (204, 200)


def test_a_wrong_current_password_changes_nothing(run, app, asgi_get):
    async def body(db, headers):
        reply = await send(
            app, asgi_get, headers, "POST", "/api/account/password", change("Wrong1aa")
        )
        still = await send(app, asgi_get, headers, "GET", "/api/account")
        signs_in = await sign_in_with(app, asgi_get, "Reader", PASSWORD)
        return code(reply), reply.headers.getlist("set-cookie"), still.status, signs_in

    assert run(body) == ((403, "password_wrong"), [], 200, 204)


def test_wrong_current_passwords_count_with_failed_sign_ins(run, app, asgi_get):
    async def body(db, headers):
        replies = [
            await send(
                app,
                asgi_get,
                headers,
                "POST",
                "/api/account/password",
                change("Wrong1aa"),
            )
            for _ in range(6)
        ]
        login = await send(
            app,
            asgi_get,
            {"origin": "https://feedora.example.com"},
            "POST",
            "/api/auth/login",
            {"username": "Reader", "password": PASSWORD},
        )
        return [code(reply) for reply in replies], code(login)

    replies, login = run(body)
    assert replies == [(403, "password_wrong")] * 5 + [(429, "login_throttled")]
    assert login == (429, "login_throttled")


@pytest.mark.parametrize(
    ("new", "current"),
    [
        ("Fourteen chars", PASSWORD),
        # The username, in another case.
        ("rEADER OF pAPERS", PASSWORD),
        # The rules come first: a wrong current password isn't even checked.
        ("too short", "Wrong1aa"),
    ],
)
def test_a_new_password_must_follow_the_rules(run, app, asgi_get, new, current):
    async def body(db, headers):
        await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            "/api/account",
            {"username": "Reader of Papers", "current_password": PASSWORD},
        )
        reply = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/account/password",
            change(current, new),
        )
        return code(reply)

    assert run(body) == (422, "password_rejected")


def test_a_new_username_needs_the_current_password(run, app, asgi_get):
    async def body(db, headers):
        reply = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            "/api/account",
            {"username": "Kim", "current_password": "Wrong1aa"},
        )
        read = await send(app, asgi_get, headers, "GET", "/api/account")
        return code(reply), answer(read)

    refused, read = run(body)
    assert refused == (403, "password_wrong")
    assert read == (200, {"username": "Reader"})


def test_the_username_must_differ_from_the_password(run, app, asgi_get):
    async def body(db, headers):
        return code(
            await send(
                app,
                asgi_get,
                headers,
                "PATCH",
                "/api/account",
                {"username": " Feedora At Home ", "current_password": PASSWORD},
            )
        )

    assert run(body) == (422, "username_is_password")


@pytest.mark.parametrize(
    ("method", "path"), [("PATCH", "/api/account"), ("POST", "/api/account/password")]
)
@pytest.mark.parametrize(
    ("signed_in", "origin", "expected"),
    [(False, True, (401, "not_signed_in")), (True, False, (403, "origin_refused"))],
)
def test_changes_need_a_session_and_feedoras_own_origin(
    run, app, asgi_get, method, path, signed_in, origin, expected
):
    async def body(db, headers):
        sent = {
            key: value
            for key, value in headers.items()
            if (key == "cookie" and signed_in) or (key == "origin" and origin)
        }
        if not origin:
            sent["origin"] = "https://elsewhere.example.com"
        return code(await send(app, asgi_get, sent, method, path, {}))

    assert run(body) == expected


RESET_HASH = hash_password("another long password")


@pytest.fixture
def reset_during_check(monkeypatch, app):
    """`feedora reset-password`, run beside the server, commits while the server
    checks the current password."""
    verify = passwords.verify_password
    path = app.state.config.data_dir / FILE_NAME

    def verify_then_reset(password, password_hash):
        matches = verify(password, password_hash)
        other = sqlite3.connect(path)
        with other:
            other.execute("UPDATE users SET password_hash = ?", (RESET_HASH,))
            other.execute("DELETE FROM sessions")
        other.close()
        return matches

    monkeypatch.setattr(passwords, "verify_password", verify_then_reset)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/account/password", change(PASSWORD)),
        ("PATCH", "/api/account", {"username": "Other", "current_password": PASSWORD}),
    ],
)
def test_a_change_overlapping_a_password_reset_is_refused(
    run, app, asgi_get, reset_during_check, method, path, body
):
    async def scenario(db, headers):
        reply = await send(app, asgi_get, headers, method, path, body)
        account = db.execute("SELECT username, password_hash FROM users").fetchone()
        sessions = db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        return reply, account, sessions

    reply, account, sessions = run(scenario)
    # The reset signed this device out too.
    assert code(reply) == (401, "not_signed_in")
    assert "set-cookie" not in reply.headers
    assert account == ("Reader", RESET_HASH)
    assert sessions == 0
