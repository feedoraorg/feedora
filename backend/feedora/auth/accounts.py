"""User accounts. Feedora has one, made at setup, but the schema allows more."""

import sqlite3
import unicodedata
from datetime import datetime
from typing import Literal

from feedora.core.db import db_time

USERNAME_MAX_LENGTH = 64


def clean_username(typed: str) -> str | None:
    """The username to store: as typed, without surrounding spaces. None if it is
    empty or longer than 64 characters. Usernames compare case-insensitively."""
    username = typed.strip()
    return username if 1 <= len(username) <= USERNAME_MAX_LENGTH else None


def username_key(username: str) -> str:
    """What usernames are compared by: case and compatibility forms ignored."""
    return unicodedata.normalize("NFKC", username.strip()).casefold()


def account_exists(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT EXISTS (SELECT 1 FROM users)").fetchone()[0] == 1


def create_account(
    db: sqlite3.Connection,
    username: str,
    password_hash: str,
    role: Literal["admin", "user"],
    now: datetime,
) -> int:
    cursor = db.execute(
        "INSERT INTO users (username, password_hash, role, created_at)"
        " VALUES (?, ?, ?, ?)",
        (username, password_hash, role, db_time(now)),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def find_account(db: sqlite3.Connection, username: str) -> tuple[int, str] | None:
    """The id and password hash of the account with this username, compared like
    `username_key`. In Python, since SQLite's NOCASE covers ASCII only; there is
    one account."""
    key = username_key(username)
    for user_id, stored, password_hash in db.execute(
        "SELECT id, username, password_hash FROM users"
    ):
        if username_key(stored) == key:
            return user_id, password_hash
    return None
