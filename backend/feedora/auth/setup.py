# SPDX-License-Identifier: AGPL-3.0-only

"""First launch: while no account exists, a one-time setup code printed to the log
allows creating the admin account, which then signs in."""

import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from feedora.auth import passwords
from feedora.auth.accounts import (
    USERNAME_MAX_LENGTH,
    account_exists,
    clean_username,
    create_account,
)
from feedora.auth.sessions import create_session, set_session_cookie
from feedora.core.db import Database, transaction
from feedora.core.problems import Problem
from feedora.core.settings import store_time_zone

# No 0, 1, I, L, O or U, which are easily misread or mistyped. 12 characters of
# 30 give about 59 bits, out of reach of guessing over the network.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_GROUPS = 3
CODE_GROUP_LENGTH = 4

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth")


class SetupCode:
    """Kept only as its SHA-256, so the code itself lives only in the log."""

    def __init__(self, code: str) -> None:
        self._digest = _digest(code)

    def matches(self, entered: str) -> bool:
        return hmac.compare_digest(_digest(entered), self._digest)


def issue_setup_code(db: Database, public_url: str | None) -> SetupCode | None:
    """At startup: a new code, logged, if no account exists yet; else None."""
    if account_exists(db.reader):
        return None
    code = "-".join(
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LENGTH))
        for _ in range(CODE_GROUPS)
    )
    # A warning, so that it shows at every log level but ERROR and CRITICAL. It
    # stays out of the recent problems: they keep no secret.
    log.warning(
        "No account yet: open Feedora and create it with this one-time setup code",
        extra={
            # The page alone when the public URL isn't known.
            "fields": {"url": f"{public_url or ''}/setup", "code": code},
            "stdout_only": True,
        },
    )
    return SetupCode(code)


def _digest(code: str) -> bytes:
    """Lenient on input: case, spaces and dashes don't matter."""
    normalized = "".join(code.split()).replace("-", "").upper()
    return hashlib.sha256(normalized.encode()).digest()


class Setup(BaseModel):
    # Bounds on what is read, wide enough for any valid value: NFKC can lengthen
    # a password, and spaces around a username are trimmed.
    code: str = Field(max_length=64)
    username: str = Field(max_length=4 * USERNAME_MAX_LENGTH)
    password: str = Field(max_length=4 * passwords.MAX_LENGTH)
    # The browser's IANA time zone, stored as the Time zone setting if the tz
    # database has it; anything else is ignored rather than refused (the bound
    # is only on what is read).
    time_zone: str | None = Field(default=None, max_length=1000)


@router.post("/setup", status_code=204)
async def setup(body: Setup, request: Request, response: Response) -> None:
    """Create the admin account and sign in. Only before an account exists."""
    state = request.app.state
    if state.setup_code is None:
        raise _account_exists()
    if not state.setup_code.matches(body.code):
        raise Problem(
            403,
            "setup_code_wrong",
            "This setup code is wrong. The current one is in the server's log.",
        )
    username = clean_username(body.username)
    if username is None:
        raise Problem(
            422, "username_invalid", "The username must have 1 to 64 characters."
        )
    if broken := passwords.broken_rules(body.password, username):
        needs = ", ".join(passwords.RULE_TEXT[rule] for rule in broken)
        raise Problem(422, "password_rejected", f"The password needs {needs}.")
    password_hash = await asyncio.to_thread(passwords.hash_password, body.password)

    # Checked again in the transaction: another setup may have finished meanwhile.
    db = state.db.writer
    now = datetime.now(UTC)
    with transaction(db):
        if account_exists(db):
            raise _account_exists()
        user_id = create_account(db, username, password_hash, "admin", now)
        token = create_session(db, user_id, now)
        if body.time_zone is not None:
            store_time_zone(db, body.time_zone)
    state.setup_code = None
    log.info("Account created")
    set_session_cookie(response, token, state.config)


def _account_exists() -> Problem:
    return Problem(409, "account_exists", "The account already exists: sign in.")
