# SPDX-License-Identifier: AGPL-3.0-only

"""Sessions: the cookie holds a random 256-bit token, the database only its
SHA-256, so a copy of the database cannot be used to sign in.

A session lasts 30 days from its last use. Its expiry is pushed back at most
once an hour, and the cookie renewed with it: any other request only reads, so
that it never waits for the database's one writer.
"""

import base64
import hashlib
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request, Response
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from feedora.auth.accounts import account_exists
from feedora.core.config import Config
from feedora.core.db import db_time
from feedora.core.problems import Problem

COOKIE_NAME = "feedora_session"
# With FEEDORA_ALLOW_HTTP, a name of its own: over plain HTTP a browser refuses
# to replace a `Secure` cookie, and once the setting is off again, a cookie that
# crossed the network readable no longer signs in.
HTTP_COOKIE_NAME = "feedora_http_session"
LIFETIME = timedelta(days=30)
EXTEND_AFTER = timedelta(hours=1)
TOKEN_BYTES = 32
# 32 bytes in unpadded URL-safe base64.
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# Where `require_session` leaves the token of a cookie to renew.
_RENEW = "renew_session_cookie"


@dataclass(frozen=True)
class Session:
    token_hash: bytes
    user_id: int
    last_seen_at: str


def create_session(db: sqlite3.Connection, user_id: int, now: datetime) -> str:
    """Store a new session and return its token, for `set_session_cookie`."""
    token = secrets.token_bytes(TOKEN_BYTES)
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at,"
        " last_seen_at) VALUES (?, ?, ?, ?, ?)",
        (
            hashlib.sha256(token).digest(),
            user_id,
            db_time(now),
            db_time(now + LIFETIME),
            db_time(now),
        ),
    )
    return base64.urlsafe_b64encode(token).decode().rstrip("=")


def find_session(db: sqlite3.Connection, token: str, now: datetime) -> Session | None:
    """The unexpired session of a cookie's token."""
    raw = _decode(token)
    if raw is None:
        return None
    token_hash = hashlib.sha256(raw).digest()
    row = db.execute(
        "SELECT user_id, last_seen_at FROM sessions"
        " WHERE token_hash = ? AND expires_at > ?",
        (token_hash, db_time(now)),
    ).fetchone()
    return Session(token_hash, *row) if row else None


def extend_session(db: sqlite3.Connection, session: Session, now: datetime) -> bool:
    """Push the expiry back to 30 days from now, unless that was done in the last
    hour. Whether it was."""
    due = db_time(now - EXTEND_AFTER)
    if session.last_seen_at > due:
        return False
    # Asked again: another request may have done it since the session was read.
    cursor = db.execute(
        "UPDATE sessions SET expires_at = ?, last_seen_at = ?"
        " WHERE token_hash = ? AND last_seen_at <= ?",
        (
            db_time(now + LIFETIME),
            db_time(now),
            session.token_hash,
            due,
        ),
    )
    return cursor.rowcount == 1


def delete_session(db: sqlite3.Connection, session: Session) -> None:
    db.execute("DELETE FROM sessions WHERE token_hash = ?", (session.token_hash,))


def delete_user_sessions(db: sqlite3.Connection, user_id: int) -> None:
    """Sign out everywhere: also run by a password change and `reset-password`."""
    db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def delete_expired_sessions(db: sqlite3.Connection, now: datetime) -> int:
    """Delete the sessions that can no longer sign in. How many were deleted."""
    return db.execute(
        "DELETE FROM sessions WHERE expires_at <= ?", (db_time(now),)
    ).rowcount


def cookie_name(config: Config) -> str:
    return HTTP_COOKIE_NAME if config.allow_http else COOKIE_NAME


def set_session_cookie(response: Response, token: str, config: Config) -> None:
    response.set_cookie(
        cookie_name(config),
        token,
        max_age=int(LIFETIME.total_seconds()),
        path="/",
        secure=not config.allow_http,
        httponly=True,
        samesite="strict",
    )


def replace_session_cookie(request: Request, response: Response, token: str) -> None:
    """For a new session of a signed-in browser, instead of any renewal of the
    old session's cookie."""
    _drop_renewal(request)
    set_session_cookie(response, token, request.app.state.config)


def clear_session_cookie(request: Request, response: Response) -> None:
    """At sign-out, instead of any renewal of the cookie."""
    _drop_renewal(request)
    config = request.app.state.config
    response.delete_cookie(
        cookie_name(config),
        path="/",
        secure=not config.allow_http,
        httponly=True,
        samesite="strict",
    )


async def require_session(request: Request) -> Session:
    """The dependency of every signed-in route: 401 without a valid session,
    `setup_required` while no account exists, so that the app opens setup."""
    db = request.app.state.db
    now = datetime.now(UTC)
    token = request.cookies.get(cookie_name(request.app.state.config))
    session = find_session(db.reader, token, now) if token else None
    if token is None or session is None:
        if not account_exists(db.reader):
            raise Problem(401, "setup_required", "Create the account to continue.")
        raise Problem(401, "not_signed_in", "Sign in to continue.")
    if extend_session(db.writer, session, now):
        setattr(request.state, _RENEW, token)
    return session


# A route parameter of this type refuses a request that isn't signed in.
SignedIn = Annotated[Session, Depends(require_session)]


class RenewSessionCookie:
    """Sends the cookie of a session that `require_session` extended, with the
    route's answer or its error: the cookie must not expire before the session."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                token = scope.get("state", {}).get(_RENEW)
                if token:
                    cookie = Response()
                    set_session_cookie(cookie, token, scope["app"].state.config)
                    headers = MutableHeaders(scope=message)
                    headers.append("set-cookie", cookie.headers["set-cookie"])
            await send(message)

        await self.app(scope, receive, send_with_cookie)


def _drop_renewal(request: Request) -> None:
    if hasattr(request.state, _RENEW):
        delattr(request.state, _RENEW)


def _decode(token: str) -> bytes | None:
    if not _TOKEN.fullmatch(token):
        return None
    return base64.urlsafe_b64decode(token + "=")
