# SPDX-License-Identifier: AGPL-3.0-only

"""The rows of `settings`: a JSON value under a key, the instance's own or one
user's. Besides the settings of the Settings page (`core/settings.py`), it holds
what a feature has to remember across restarts."""

import json
import sqlite3


def stored_json(
    db: sqlite3.Connection, key: str, user_id: int | None = None
) -> str | None:
    """The value under `key` as its JSON text, which a hand edit can damage;
    None without a row."""
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS ? AND key = ?",
        (user_id, key),
    ).fetchone()
    return row and row[0]


def store(
    db: sqlite3.Connection, key: str, value: object, user_id: int | None = None
) -> None:
    db.execute(
        "INSERT INTO settings (user_id, key, value_json) VALUES (?, ?, ?)"
        " ON CONFLICT (ifnull(user_id, 0), key)"
        " DO UPDATE SET value_json = excluded.value_json",
        (user_id, key, json.dumps(value)),
    )


def forget(db: sqlite3.Connection, key: str) -> None:
    db.execute("DELETE FROM settings WHERE user_id IS NULL AND key = ?", (key,))
