"""Sessions: the cookie holds a random 256-bit token, the database only its
SHA-256, so a copy of the database cannot be used to sign in."""

import base64
import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta

from fastapi import Response

from feedora.core.time import to_text

COOKIE_NAME = "feedora_session"
LIFETIME = timedelta(days=30)
TOKEN_BYTES = 32


def create_session(db: sqlite3.Connection, user_id: int, now: datetime) -> str:
    """Store a new session and return its token, for `set_session_cookie`."""
    token = secrets.token_bytes(TOKEN_BYTES)
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at,"
        " last_seen_at) VALUES (?, ?, ?, ?, ?)",
        (
            hashlib.sha256(token).digest(),
            user_id,
            to_text(now),
            to_text(now + LIFETIME),
            to_text(now),
        ),
    )
    return base64.urlsafe_b64encode(token).decode().rstrip("=")


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(LIFETIME.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
