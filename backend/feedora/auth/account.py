"""The signed-in user's account: username and password changes."""

import asyncio
import logging
import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from starlette.datastructures import State

from feedora.auth import passwords
from feedora.auth.accounts import (
    USERNAME_MAX_LENGTH,
    clean_username,
    find_account,
    get_account,
    has_password_hash,
    rename_account,
    set_password_hash,
)
from feedora.auth.login import throttled
from feedora.auth.sessions import (
    Session,
    create_session,
    delete_user_sessions,
    replace_session_cookie,
    require_session,
)
from feedora.core.db import transaction
from feedora.core.problems import Problem

log = logging.getLogger(__name__)
router = APIRouter(prefix="/account")


class Account(BaseModel):
    username: str


class AccountChange(BaseModel):
    # Bounds on what is read, as for setup.
    username: str = Field(max_length=4 * USERNAME_MAX_LENGTH)
    current_password: str = Field(max_length=4 * passwords.MAX_LENGTH)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=4 * passwords.MAX_LENGTH)
    new_password: str = Field(max_length=4 * passwords.MAX_LENGTH)


@router.get("")
async def read_account(
    session: Annotated[Session, Depends(require_session)], request: Request
) -> Account:
    username, _ = get_account(request.app.state.db.reader, session.user_id)
    return Account(username=username)


@router.patch("")
async def change_account(
    body: AccountChange,
    session: Annotated[Session, Depends(require_session)],
    request: Request,
) -> Account:
    """Change the username, which signs in from then on. Needs the current
    password, so that a stolen session can't lock the owner out."""
    username = clean_username(body.username)
    if username is None:
        raise Problem(
            422, "username_invalid", "The username must have 1 to 64 characters."
        )
    state = request.app.state
    _, password_hash = get_account(state.db.reader, session.user_id)
    await check_current_password(state, body.current_password, password_hash)
    if passwords.PasswordRule.NOT_USERNAME in passwords.broken_rules(
        body.current_password, username
    ):
        raise Problem(
            422, "username_is_password", "The username must differ from the password."
        )
    db = state.db.writer
    with transaction(db):
        check_unchanged(db, session.user_id, password_hash)
        other = find_account(db, username)
        if other is not None and other[0] != session.user_id:
            raise Problem(409, "username_taken", "Another account has this username.")
        rename_account(db, session.user_id, username)
    log.info("Username changed")
    return Account(username=username)


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChange,
    session: Annotated[Session, Depends(require_session)],
    request: Request,
    response: Response,
) -> None:
    """Change the password, given the current one. Every other device is signed
    out; this one gets a new session."""
    state = request.app.state
    username, password_hash = get_account(state.db.reader, session.user_id)
    if broken := passwords.broken_rules(body.new_password, username):
        needs = ", ".join(passwords.RULE_TEXT[rule] for rule in broken)
        raise Problem(422, "password_rejected", f"The password needs {needs}.")
    await check_current_password(state, body.current_password, password_hash)
    new_hash = await asyncio.to_thread(passwords.hash_password, body.new_password)
    db = state.db.writer
    with transaction(db):
        check_unchanged(db, session.user_id, password_hash)
        set_password_hash(db, session.user_id, new_hash)
        delete_user_sessions(db, session.user_id)
        token = create_session(db, session.user_id, datetime.now(UTC))
    log.info("Password changed, other devices signed out")
    replace_session_cookie(request, response, token)


async def check_current_password(
    state: State, password: str, password_hash: str
) -> None:
    """Refuses a wrong current password. Failures count with failed sign-ins, so
    that a session left open doesn't allow guessing the password faster than
    sign-in does."""
    limiter = state.login_limiter
    async with limiter.attempt:
        if wait := limiter.wait_seconds():
            raise throttled(wait)
        matches = await asyncio.to_thread(
            passwords.verify_password, password, password_hash
        )
        if not matches:
            failures = limiter.failed()
            log.warning(
                "Change refused: wrong current password",
                extra={"fields": {"in_a_row": failures}},
            )
            raise Problem(403, "password_wrong", "The current password is wrong.")
        limiter.succeeded()


def check_unchanged(db: sqlite3.Connection, user_id: int, password_hash: str) -> None:
    """In the transaction of a change allowed by the current password: refuses it
    if `feedora reset-password` set another password while that one was checked.
    The reset signed every device out, this one included."""
    if not has_password_hash(db, user_id, password_hash):
        raise Problem(401, "not_signed_in", "Sign in to continue.")
