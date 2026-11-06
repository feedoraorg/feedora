"""Sign in, sign out, and sign out everywhere."""

import asyncio
import functools
import logging
import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from feedora.auth import passwords
from feedora.auth.accounts import (
    USERNAME_MAX_LENGTH,
    account_exists,
    clean_username,
    find_account,
    has_password_hash,
)
from feedora.auth.sessions import (
    Session,
    clear_session_cookie,
    create_session,
    delete_session,
    delete_user_sessions,
    require_session,
    set_session_cookie,
)
from feedora.core.db import transaction
from feedora.core.problems import Problem

log = logging.getLogger(__name__)
# Open to everyone, unlike `signed_in_router`.
router = APIRouter(prefix="/auth")
signed_in_router = APIRouter(prefix="/auth")


class Login(BaseModel):
    # Bounds on what is read, as for setup.
    username: str = Field(max_length=4 * USERNAME_MAX_LENGTH)
    password: str = Field(max_length=4 * passwords.MAX_LENGTH)


@router.post("/login", status_code=204)
async def login(body: Login, request: Request, response: Response) -> None:
    """Sign in. A wrong username and a wrong password give the same answer."""
    state = request.app.state
    if not account_exists(state.db.reader):
        # As every signed-in route, so that the app opens setup.
        raise Problem(401, "setup_required", "Create the account to continue.")
    limiter = state.login_limiter
    async with limiter.attempt:
        if wait := limiter.wait_seconds():
            raise throttled(wait)
        username = clean_username(body.username)
        account = find_account(state.db.reader, username) if username else None
        matches = await asyncio.to_thread(_verify, body.password, account)
        token = _create_session(state.db.writer, account) if matches else None
        if token is None:
            failures = limiter.failed()
            log.warning("Sign-in failed", extra={"fields": {"in_a_row": failures}})
            raise Problem(401, "login_failed", "The username or the password is wrong.")
        limiter.succeeded()
    log.info("Signed in")
    set_session_cookie(response, token)


@signed_in_router.post("/logout", status_code=204)
async def logout(
    session: Annotated[Session, Depends(require_session)],
    request: Request,
    response: Response,
) -> None:
    """Sign out this device."""
    delete_session(request.app.state.db.writer, session)
    clear_session_cookie(request, response)


@signed_in_router.post("/logout-all", status_code=204)
async def logout_all(
    session: Annotated[Session, Depends(require_session)],
    request: Request,
    response: Response,
) -> None:
    """Sign out every device, this one included."""
    delete_user_sessions(request.app.state.db.writer, session.user_id)
    log.info("Signed out everywhere")
    clear_session_cookie(request, response)


def throttled(wait: int) -> Problem:
    return Problem(
        429,
        "login_throttled",
        f"Too many failed attempts: try again in {wait} s.",
        headers={"Retry-After": str(wait)},
    )


def _create_session(
    db: sqlite3.Connection, account: tuple[int, str] | None
) -> str | None:
    """A session for the account whose password was just verified, None if the
    password changed during the check: then the one typed is no longer right."""
    if account is None:
        return None
    user_id, password_hash = account
    with transaction(db):
        if not has_password_hash(db, user_id, password_hash):
            return None
        return create_session(db, user_id, datetime.now(UTC))


def _verify(password: str, account: tuple[int, str] | None) -> bool:
    if account is None:
        # A missing account costs a hash check too, so timing doesn't tell.
        passwords.verify_password(password, _unused_hash())
        return False
    return passwords.verify_password(password, account[1])


@functools.cache
def _unused_hash() -> str:
    return passwords.hash_password("unused")


async def prepare() -> None:
    """At startup, so that even the first check of a missing account costs one
    hash, like any other."""
    await asyncio.to_thread(_unused_hash)
