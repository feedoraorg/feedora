# SPDX-License-Identifier: AGPL-3.0-only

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


def admin_account(db: sqlite3.Connection) -> tuple[int, str] | None:
    """The id and username of the account made at setup, None before setup."""
    return db.execute(
        "SELECT id, username FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
    ).fetchone()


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


def get_account(db: sqlite3.Connection, user_id: int) -> tuple[str, str]:
    """The username and password hash of a signed-in user's account."""
    return db.execute(
        "SELECT username, password_hash FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def rename_account(db: sqlite3.Connection, user_id: int, username: str) -> None:
    db.execute("UPDATE users SET username = ? WHERE id = ?", (username, user_id))


def has_password_hash(db: sqlite3.Connection, user_id: int, password_hash: str) -> bool:
    """Whether the account still has this password hash. Run in the transaction
    that acts on a password checked against it: the check takes a while, and
    `feedora reset-password` may change the hash meanwhile."""
    return (
        db.execute(
            "SELECT EXISTS (SELECT 1 FROM users WHERE id = ? AND password_hash = ?)",
            (user_id, password_hash),
        ).fetchone()[0]
        == 1
    )


def set_password_hash(db: sqlite3.Connection, user_id: int, password_hash: str) -> None:
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)
    )
