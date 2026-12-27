# SPDX-License-Identifier: AGPL-3.0-only

"""`feedora reset-password`: a new password typed in the container's terminal,
for when the current one is forgotten. It works beside the running server."""

import getpass
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing

from feedora.auth import passwords
from feedora.auth.accounts import admin_account, set_password_hash
from feedora.auth.sessions import delete_user_sessions
from feedora.core.config import Config
from feedora.core.db import DatabaseError, open_existing, transaction


def reset_password(config: Config, prompt: Callable[[str], str] | None = None) -> int:
    """Ask for the new password twice, without echo (`prompt` replaces getpass),
    then set it and delete every session. The exit status: 0 once it is set,
    else 1, with nothing changed."""
    prompt = prompt or getpass.getpass
    try:
        db = open_existing(config.data_dir)
    except DatabaseError as e:
        return _fail(str(e))
    with closing(db):
        try:
            return _reset(db, prompt)
        # Such as a write lock held past the busy timeout, or a file not migrated.
        except sqlite3.Error as e:
            return _fail(f"The database refused the change ({e}). Nothing changed.")


def _reset(db: sqlite3.Connection, prompt: Callable[[str], str]) -> int:
    """`reset_password` on an open database."""
    account = admin_account(db)
    if account is None:
        return _fail(
            "No account yet: create it on the setup page, with the setup code"
            " in Feedora's log."
        )
    user_id, username = account
    print(f"Account: {_printable(username)}")
    try:
        password = prompt("New password: ")
        if broken := passwords.broken_rules(password, username):
            needs = ", ".join(passwords.RULE_TEXT[rule] for rule in broken)
            return _fail(f"The password needs {needs}. It is unchanged.")
        if prompt("Repeat the new password: ") != password:
            return _fail("The two passwords differ. The password is unchanged.")
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return _fail("Cancelled. The password is unchanged.")
    password_hash = passwords.hash_password(password)
    with transaction(db):
        set_password_hash(db, user_id, password_hash)
        delete_user_sessions(db, user_id)
    print("Password changed. Every device is signed out: sign in with the new one.")
    return 0


def _fail(message: str) -> int:
    print(f"feedora: {message}", file=sys.stderr)
    return 1


def _printable(text: str) -> str:
    """The username without the control characters it may hold, which a terminal
    would act on."""
    return "".join(c if c.isprintable() else "?" for c in text)
