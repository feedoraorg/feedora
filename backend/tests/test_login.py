# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import hashlib
import json
import sqlite3
from base64 import urlsafe_b64decode
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import APIRouter, Depends

from feedora.app import create_app
from feedora.auth import passwords
from feedora.auth.limiter import LoginLimiter
from feedora.auth.passwords import hash_password
from feedora.auth.sessions import require_session
from feedora.core.config import load_config
from feedora.core.db import FILE_NAME, db_time
from feedora.core.problems import Problem

ORIGIN = "https://feedora.example.com"
# The password the sign_in fixture gives the account.
PASSWORD = "feedora at home"
OPEN_ROUTES = {"/api/auth/login", "/api/auth/setup"}


@pytest.fixture
def env(tmp_path):
    return {"FEEDORA_PUBLIC_URL": ORIGIN, "FEEDORA_DATA_DIR": str(tmp_path)}


@pytest.fixture
def run(env):
    """Runs `scenario(app)` in a started Feedora."""

    def run(scenario):
        app = create_app(load_config(env))

        async def started():
            async with app.router.lifespan_context(app):
                return await scenario(app)

        return asyncio.run(started())

    return run


@pytest.fixture
def post(asgi_get):
    async def post(app, path, body=None, headers=None):
        return await asgi_get(
            app,
            path,
            headers={"content-type": "application/json", "origin": ORIGIN}
            | (headers or {}),
            method="POST",
            content=json.dumps(body).encode() if body is not None else b"",
        )

    return post


def _login(username="Reader", password=PASSWORD):
    return {"username": username, "password": password}


def _rows(env, query, parameters=()):
    db = sqlite3.connect(f"{env['FEEDORA_DATA_DIR']}/{FILE_NAME}")
    try:
        with db:
            return db.execute(query, parameters).fetchall()
    finally:
        db.close()


def _problem(reply, status, code):
    assert reply.status == status
    assert reply.headers["content-type"] == "application/problem+json"
    body = json.loads(reply.body)
    assert body["code"] == code
    return body


def _cookie(reply):
    """The session cookie's value and attributes set by a reply."""
    name, _, rest = reply.headers["set-cookie"].partition("=")
    assert name == "feedora_session"
    value, *attributes = rest.split("; ")
    return value.strip('"'), {a.lower() for a in attributes}


def test_login_sets_a_new_session_cookie(env, run, post, sign_in):
    async def scenario(app):
        sign_in(app)
        # Trimmed and case-insensitive.
        return await post(app, "/api/auth/login", _login(username="  rEADER "))

    reply = run(scenario)
    assert reply.status == 204
    token, attributes = _cookie(reply)
    assert attributes == {
        "httponly",
        "max-age=2592000",
        "path=/",
        "samesite=strict",
        "secure",
    }
    raw = urlsafe_b64decode(token + "=" * (-len(token) % 4))
    assert len(raw) == 32
    [(user_id,)] = _rows(
        env,
        "SELECT user_id FROM sessions WHERE token_hash = ?",
        (hashlib.sha256(raw).digest(),),
    )
    assert user_id == 1
    # The one made by sign_in, and this one.
    assert len(_rows(env, "SELECT * FROM sessions")) == 2


@pytest.mark.parametrize(
    "body",
    [
        _login(password="feedora at work"),
        _login(username="Other"),
        _login(username=" "),
        _login(password=""),
    ],
)
def test_wrong_username_or_password_give_the_same_answer(run, post, sign_in, body):
    async def scenario(app):
        sign_in(app)
        return await post(app, "/api/auth/login", body)

    reply = run(scenario)
    assert _problem(reply, 401, "login_failed")["detail"] == (
        "The username or the password is wrong."
    )
    assert "set-cookie" not in reply.headers


def test_login_without_an_account_asks_for_setup_and_counts_no_failure(run, post):
    async def scenario(app):
        replies = [await post(app, "/api/auth/login", _login()) for _ in range(6)]
        return replies, app.state.login_limiter.wait_seconds()

    replies, wait = run(scenario)
    for reply in replies:
        _problem(reply, 401, "setup_required")
    assert wait == 0


def test_every_api_route_but_login_and_setup_needs_a_session(run, asgi_get, sign_in):
    async def scenario(app):
        sign_in(app)
        routes = [
            (path, method.upper())
            for path, operations in app.openapi()["paths"].items()
            for method in operations
        ]
        assert {path for path, _ in routes} > OPEN_ROUTES | {"/api/status"}
        replies = {}
        for path, method in routes:
            if path not in OPEN_ROUTES:
                replies[path, method] = await asgi_get(
                    app, path, {"origin": ORIGIN}, method
                )
        health = await asgi_get(app, "/healthz")
        return replies, health

    replies, health = run(scenario)
    for reply in replies.values():
        _problem(reply, 401, "not_signed_in")
    assert health.status == 200


@pytest.mark.parametrize(
    "cookie",
    ["", "garbage", "feedora", "A" * 43, "é" * 43],
)
def test_an_unknown_or_malformed_cookie_is_not_signed_in(
    run, asgi_get, sign_in, cookie
):
    async def scenario(app):
        sign_in(app)
        return await asgi_get(
            app, "/api/status", {"cookie": f"feedora_session={cookie}"}
        )

    _problem(run(scenario), 401, "not_signed_in")


def test_without_an_account_every_signed_in_route_asks_for_setup(run, asgi_get):
    async def scenario(app):
        without_cookie = await asgi_get(app, "/api/status")
        with_cookie = await asgi_get(
            app, "/api/sources", {"cookie": f"feedora_session={'A' * 43}"}
        )
        return without_cookie, with_cookie

    for reply in run(scenario):
        _problem(reply, 401, "setup_required")


def _age(env, hours):
    """Move every session's last use, and its expiry with it, back in time."""
    now = datetime.now(UTC)
    _rows(
        env,
        "UPDATE sessions SET last_seen_at = ?, expires_at = ?",
        (
            db_time(now - timedelta(hours=hours)),
            db_time(now - timedelta(hours=hours) + timedelta(days=30)),
        ),
    )


def test_an_expired_session_is_not_signed_in(env, run, asgi_get, sign_in):
    async def scenario(app):
        headers = sign_in(app)
        _age(env, 30 * 24 + 1)
        return await asgi_get(app, "/api/status", headers)

    _problem(run(scenario), 401, "not_signed_in")


def test_a_session_used_after_an_hour_slides_with_its_cookie(
    env, run, asgi_get, sign_in
):
    async def scenario(app):
        headers = sign_in(app)
        _age(env, 2)
        first = await asgi_get(app, "/api/status", headers)
        second = await asgi_get(app, "/api/status", headers)
        return headers, first, second

    headers, first, second = run(scenario)
    assert first.status == 200
    token, attributes = _cookie(first)
    assert headers["cookie"] == f"feedora_session={token}"
    assert "max-age=2592000" in attributes
    [(expires, seen)] = _rows(env, "SELECT expires_at, last_seen_at FROM sessions")
    left = datetime.fromisoformat(expires) - datetime.now(UTC)
    assert timedelta(days=30) - timedelta(minutes=1) < left <= timedelta(days=30)
    assert datetime.now(UTC) - datetime.fromisoformat(seen) < timedelta(minutes=1)
    # Within the hour: neither the database nor the cookie changes.
    assert second.status == 200
    assert "set-cookie" not in second.headers


def test_a_request_never_waits_for_the_writer_within_the_hour(
    env, run, asgi_get, sign_in, tmp_path
):
    async def scenario(app):
        headers = sign_in(app)
        app.state.db.writer.execute("PRAGMA busy_timeout = 0")
        other = sqlite3.connect(tmp_path / FILE_NAME, autocommit=True)
        try:
            # As a command run beside the server holds it.
            other.execute("BEGIN IMMEDIATE")
            return await asgi_get(app, "/api/status", headers)
        finally:
            other.close()

    assert run(scenario).status == 200


def test_a_session_used_within_the_hour_is_not_written(env, run, asgi_get, sign_in):
    async def scenario(app):
        headers = sign_in(app)
        _age(env, 0.5)
        before = _rows(env, "SELECT * FROM sessions")
        reply = await asgi_get(app, "/api/status", headers)
        return before, reply

    before, reply = run(scenario)
    assert reply.status == 200
    assert "set-cookie" not in reply.headers
    assert _rows(env, "SELECT * FROM sessions") == before


def test_logout_ends_only_this_session(env, run, post, asgi_get, sign_in):
    async def scenario(app):
        headers = sign_in(app)
        other = await post(app, "/api/auth/login", _login())
        reply = await post(app, "/api/auth/logout", headers=headers)
        after = await asgi_get(app, "/api/status", headers)
        other_cookie = {"cookie": f"feedora_session={_cookie(other)[0]}"}
        other_after = await asgi_get(app, "/api/status", other_cookie)
        return reply, after, other_after

    reply, after, other_after = run(scenario)
    assert reply.status == 204
    value, attributes = _cookie(reply)
    assert value == "" and "max-age=0" in attributes
    _problem(after, 401, "not_signed_in")
    assert other_after.status == 200


def test_allow_http_signs_in_with_a_cookie_that_works_over_http(
    env, run, post, asgi_get, sign_in
):
    del env["FEEDORA_PUBLIC_URL"]
    env["FEEDORA_ALLOW_HTTP"] = "1"
    # As a browser sends over http: no Sec-Fetch-Site, the page's own origin.
    page = {"host": "192.0.2.7:8080", "origin": "http://192.0.2.7:8080"}

    async def signed_in_over_http(app):
        secure = {"cookie": sign_in(app)["cookie"]}
        login = await post(app, "/api/auth/login", _login(), page)
        name_and_token = login.headers["set-cookie"].partition(";")[0]
        cookie = {"cookie": name_and_token}
        _age(env, 2)
        renewed = await asgi_get(app, "/api/status", cookie)
        refused = await asgi_get(app, "/api/status", secure)
        logout = await post(app, "/api/auth/logout", headers=page | cookie)
        again = await post(app, "/api/auth/login", _login(), page)
        kept = again.headers["set-cookie"].partition(";")[0]
        return login, renewed, logout, refused, {"cookie": kept}

    login, renewed, logout, refused, kept = run(signed_in_over_http)
    assert (login.status, renewed.status, logout.status) == (204, 200, 204)
    for reply in (login, renewed, logout):
        name, _, rest = reply.headers["set-cookie"].partition("=")
        # Its own name: over http a browser won't replace a `Secure` cookie.
        assert name == "feedora_http_session"
        attributes = {a.lower() for a in rest.split("; ")[1:]}
        assert "secure" not in attributes
        assert {"httponly", "samesite=strict"} <= attributes
    _problem(refused, 401, "not_signed_in")

    # Turned off again: a cookie that crossed the network readable is refused.
    del env["FEEDORA_ALLOW_HTTP"]
    _problem(run(lambda app: asgi_get(app, "/api/status", kept)), 401, "not_signed_in")


def test_logout_all_ends_every_session(env, run, post, asgi_get, sign_in):
    async def scenario(app):
        headers = sign_in(app)
        other = await post(app, "/api/auth/login", _login())
        reply = await post(app, "/api/auth/logout-all", headers=headers)
        other_cookie = {"cookie": f"feedora_session={_cookie(other)[0]}"}
        return reply, await asgi_get(app, "/api/status", other_cookie)

    reply, other_after = run(scenario)
    assert reply.status == 204
    assert "max-age=0" in _cookie(reply)[1]
    _problem(other_after, 401, "not_signed_in")
    assert _rows(env, "SELECT * FROM sessions") == []


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_limiter_waits_after_5_failures_doubling_up_to_5_minutes():
    clock = Clock()
    limiter = LoginLimiter(clock)
    waits = []
    for _ in range(15):
        assert limiter.wait_seconds() == 0
        limiter.failed()
        waits.append(limiter.wait_seconds())
        clock.now += waits[-1]
    assert waits == [0, 0, 0, 0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 300, 300]


def test_the_limiter_counts_down_and_a_success_resets_it():
    clock = Clock()
    limiter = LoginLimiter(clock)
    for _ in range(7):
        limiter.failed()
    assert limiter.wait_seconds() == 4
    clock.now += 2.5
    assert limiter.wait_seconds() == 2
    limiter.succeeded()
    assert limiter.wait_seconds() == 0
    for _ in range(4):
        limiter.failed()
    assert limiter.wait_seconds() == 0


def test_after_5_failures_even_the_right_password_waits(run, post, sign_in):
    clock = Clock()

    async def scenario(app):
        sign_in(app)
        app.state.login_limiter = LoginLimiter(clock)
        failures = [
            await post(app, "/api/auth/login", _login(password="Wrong123"))
            for _ in range(5)
        ]
        throttled = await post(app, "/api/auth/login", _login())
        clock.now += 1
        allowed = await post(app, "/api/auth/login", _login())
        again = await post(app, "/api/auth/login", _login(password="Wrong123"))
        return failures, throttled, allowed, again

    failures, throttled, allowed, again = run(scenario)
    for reply in failures:
        _problem(reply, 401, "login_failed")
    _problem(throttled, 429, "login_throttled")
    assert throttled.headers["retry-after"] == "1"
    assert "set-cookie" not in throttled.headers
    # The refused attempt didn't count as a failure, and a success resets.
    assert allowed.status == 204
    _problem(again, 401, "login_failed")


def test_concurrent_attempts_cannot_slip_past_the_limiter(run, post, sign_in):
    async def scenario(app):
        sign_in(app)
        return await asyncio.gather(
            *(
                post(app, "/api/auth/login", _login(password="Wrong123"))
                for _ in range(7)
            )
        )

    statuses = sorted(reply.status for reply in run(scenario))
    assert statuses == [401] * 5 + [429] * 2


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "https://evil.example.org"},
        {"origin": "null"},
        {"origin": "http://feedora.example.com"},
        {"origin": "https://feedora.example.com:8443"},
        {"referer": "https://evil.example.org/https://feedora.example.com/"},
        # Origin wins over Referer.
        {"origin": "https://evil.example.org", "referer": ORIGIN + "/"},
    ],
)
def test_unsafe_requests_from_elsewhere_are_refused(run, asgi_get, sign_in, headers):
    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        replies = [
            await asgi_get(app, path, cookie | headers, "POST")
            for path in ["/api/auth/logout", "/api/auth/login", "/api/auth/setup"]
        ]
        return replies, await asgi_get(app, "/api/status", cookie)

    replies, still_signed_in = run(scenario)
    for reply in replies:
        _problem(reply, 403, "origin_refused")
    assert still_signed_in.status == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": ORIGIN},
        {"referer": ORIGIN + "/settings#account"},
        {"referer": "https://FEEDORA.example.com:443/"},
    ],
)
def test_unsafe_requests_from_feedora_pass(run, asgi_get, sign_in, headers):
    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        return await asgi_get(app, "/api/auth/logout", cookie | headers, "POST")

    assert run(scenario).status == 204


@pytest.mark.parametrize("public_url", [ORIGIN, None])
@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"sec-fetch-site": "same-origin"}, 204),
        # A bookmark or typed URL: the person's own action.
        ({"sec-fetch-site": "none"}, 204),
        # A sibling site of the same domain, which SameSite cookies let through.
        ({"sec-fetch-site": "same-site", "origin": ORIGIN}, 403),
        ({"sec-fetch-site": "cross-site", "origin": ORIGIN}, 403),
        ({"sec-fetch-site": "unknown-value", "origin": ORIGIN}, 403),
        ({"sec-fetch-site": "Same-Origin"}, 403),
    ],
)
def test_sec_fetch_site_decides_when_sent(
    env, run, asgi_get, sign_in, public_url, headers, status
):
    if public_url is None:
        del env["FEEDORA_PUBLIC_URL"]

    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        return await asgi_get(app, "/api/auth/logout", cookie | headers, "POST")

    reply = run(scenario)
    assert reply.status == status
    if status == 403:
        _problem(reply, 403, "origin_refused")


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"origin": ORIGIN}, 204),
        # TLS ends at the reverse proxy: the scheme isn't the request's.
        ({"origin": "http://feedora.example.com"}, 204),
        ({"origin": "https://FEEDORA.example.com"}, 204),
        ({"referer": ORIGIN + "/settings#account"}, 204),
        ({"origin": ORIGIN + ":8443", "host": "feedora.example.com:8443"}, 204),
        ({"origin": "http://192.168.1.10:8080", "host": "192.168.1.10:8080"}, 204),
        ({"origin": ORIGIN, "host": "feedora.example.com:443"}, 204),
        ({"origin": "http://[fd00::1]:8080", "host": "[FD00::1]:8080"}, 204),
        # An empty Origin isn't one: the Referer decides.
        ({"origin": "", "referer": ORIGIN + "/"}, 204),
        ({}, 403),
        ({"origin": "null"}, 403),
        ({"origin": "https://evil.example.org"}, 403),
        ({"origin": "https://sub.feedora.example.com"}, 403),
        ({"origin": ORIGIN + ":8443"}, 403),
        ({"origin": ORIGIN, "host": "feedora.example.com:8443"}, 403),
        ({"origin": ORIGIN, "host": "feedora.example.com/evil"}, 403),
        ({"origin": ORIGIN, "host": "user@feedora.example.com"}, 403),
        ({"origin": "https://evil.example.org", "referer": ORIGIN + "/"}, 403),
    ],
)
def test_without_a_public_url_the_origin_must_name_the_host(
    env, run, asgi_get, sign_in, headers, status
):
    del env["FEEDORA_PUBLIC_URL"]

    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        return await asgi_get(app, "/api/auth/logout", cookie | headers, "POST")

    reply = run(scenario)
    assert reply.status == status
    if status == 403:
        _problem(reply, 403, "origin_refused")


def test_a_public_url_pins_the_origin_whatever_the_host(env, run, asgi_get, sign_in):
    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        return [
            await asgi_get(app, "/api/auth/logout", cookie | headers, "POST")
            for headers in [
                # A proxy that sends its own Host.
                {"origin": ORIGIN, "host": "feedora:8080"},
                {"origin": "http://feedora:8080", "host": "feedora:8080"},
            ]
        ]

    pinned, by_host = run(scenario)
    assert pinned.status == 204
    _problem(by_host, 403, "origin_refused")


def test_a_public_url_refuses_another_origin_even_said_same_origin(
    run, asgi_get, sign_in
):
    """A domain name rebound to Feedora's address: its pages are same-origin
    with the requests they send, but not Feedora's."""

    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        headers = {
            "sec-fetch-site": "same-origin",
            "origin": "https://evil.example.org",
            "host": "evil.example.org",
        }
        return await asgi_get(app, "/api/auth/logout", cookie | headers, "POST")

    _problem(run(scenario), 403, "origin_refused")


def test_a_refusal_without_a_public_url_logs_what_to_compare(
    env, run, asgi_get, caplog
):
    del env["FEEDORA_PUBLIC_URL"]

    async def scenario(app):
        headers = {"origin": ORIGIN, "host": "feedora:8080"}
        return await asgi_get(app, "/api/auth/logout", headers, "POST")

    _problem(run(scenario), 403, "origin_refused")
    [record] = [r for r in caplog.records if r.name == "feedora.auth.origin"]
    assert record.fields == {
        "host": "feedora:8080",
        "origin": ORIGIN,
        "sec_fetch_site": None,
    }


def test_reading_needs_no_origin(run, asgi_get, sign_in):
    async def scenario(app):
        cookie = {"cookie": sign_in(app)["cookie"]}
        return await asgi_get(app, "/api/status", cookie)

    assert run(scenario).status == 200


def test_a_renewed_cookie_also_comes_with_an_error(env, run, asgi_get, sign_in):
    failing = APIRouter(dependencies=[Depends(require_session)])

    @failing.get("/api/failing")
    async def fail() -> None:
        raise Problem(409, "conflict_for_test", "Fails after the session check.")

    async def scenario(app):
        app.include_router(failing)
        headers = sign_in(app)
        _age(env, 2)
        return headers, await asgi_get(app, "/api/failing", headers)

    headers, reply = run(scenario)
    _problem(reply, 409, "conflict_for_test")
    token, attributes = _cookie(reply)
    assert headers["cookie"] == f"feedora_session={token}"
    assert "max-age=2592000" in attributes


def test_logout_of_a_session_due_for_renewal_only_clears_it(env, run, post, sign_in):
    async def scenario(app):
        headers = sign_in(app)
        _age(env, 2)
        return await post(app, "/api/auth/logout", headers=headers)

    reply = run(scenario)
    assert reply.status == 204
    [cookie] = reply.headers.getlist("set-cookie")
    assert "max-age=0" in cookie.lower()
    assert _rows(env, "SELECT * FROM sessions") == []


def test_failures_with_an_unknown_username_count_too(run, post, sign_in):
    async def scenario(app):
        sign_in(app)
        return [
            await post(app, "/api/auth/login", _login(username="Other"))
            for _ in range(6)
        ]

    *failures, throttled = run(scenario)
    for reply in failures:
        _problem(reply, 401, "login_failed")
    _problem(throttled, 429, "login_throttled")


def test_the_origin_includes_a_port_that_is_not_the_default(env, run, asgi_get):
    env["FEEDORA_PUBLIC_URL"] = "https://feedora.example.com:8443"

    async def scenario(app):
        return [
            await asgi_get(app, "/api/auth/logout", {"origin": origin}, "POST")
            for origin in [ORIGIN, ORIGIN + ":8443"]
        ]

    other_port, same = run(scenario)
    _problem(other_port, 403, "origin_refused")
    # Past the origin check, to the session check.
    _problem(same, 401, "setup_required")


@pytest.fixture
def reset_during_check(monkeypatch, env):
    """`feedora reset-password`, run beside the server, commits while the server
    checks a password. Returns the hash it sets."""
    new_hash = hash_password("another long password")
    verify = passwords.verify_password

    def verify_then_reset(password, password_hash):
        matches = verify(password, password_hash)
        if password_hash != new_hash:
            _rows(env, "UPDATE users SET password_hash = ?", (new_hash,))
            _rows(env, "DELETE FROM sessions")
        return matches

    monkeypatch.setattr(passwords, "verify_password", verify_then_reset)
    return new_hash


def test_a_sign_in_overlapping_a_password_reset_gets_no_session(
    env, run, post, sign_in, reset_during_check
):
    async def scenario(app):
        sign_in(app)
        return await post(app, "/api/auth/login", _login())

    reply = run(scenario)
    _problem(reply, 401, "login_failed")
    assert "set-cookie" not in reply.headers
    assert _rows(env, "SELECT * FROM sessions") == []
