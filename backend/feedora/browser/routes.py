"""`/api/browser` (architecture §7.6, §13): sign-in sessions of the signed-in
browser, and signing it out of every site."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from feedora.auth.sessions import Session, require_session
from feedora.browser.sign_in import Busy, Ended, sign_out_all
from feedora.browser.webdriver import Availability, BrowserError
from feedora.core.http import FetchError, mask_url
from feedora.core.problems import Problem
from feedora.sources.kinds import is_web, with_scheme

router = APIRouter(prefix="/browser")

MAX_URL = 2_000


class ToSignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The site to sign in to, as typed: `reddit.com`.
    url: Annotated[str, Field(max_length=MAX_URL)]


class SigningIn(BaseModel):
    # The address opened, a password or a key in it hidden.
    url: str
    # When the sign-in ends by itself.
    expires_at: datetime


class OpenSignIn(BaseModel):
    # Null while no sign-in is open.
    sign_in: SigningIn | None


@router.get("/sign-in")
async def open_sign_in(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> OpenSignIn:
    sign_in = request.app.state.sign_ins.open
    if sign_in is None:
        return OpenSignIn(sign_in=None)
    return OpenSignIn(
        sign_in=SigningIn(url=mask_url(sign_in.url), expires_at=sign_in.expires_at)
    )


@router.post("/sign-in", status_code=201)
async def sign_in(
    body: ToSignIn,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SigningIn:
    """Opens the browser's window on the site, for 15 minutes at most, once
    any fetch or analysis through it has ended."""
    state = request.app.state
    url = with_scheme(body.url.strip())
    if not is_web(url):
        raise Problem(422, "unsupported_url", "Type the address of a site.")
    if state.sign_ins.open is not None:
        raise _busy()
    if await state.browser.check() is not Availability.READY:
        raise _unreachable()
    try:
        opened = await state.sign_ins.start(url)
    except Busy as error:
        raise _busy() from error
    except Ended as error:
        raise Problem(
            409, "sign_in_ended", "The sign-in ended before it opened."
        ) from error
    except BrowserError as error:
        raise _unreachable() from error
    except FetchError as error:
        raise Problem(
            502, "source_unreachable", f"The site can't be opened: {error}"
        ) from error
    return SigningIn(url=mask_url(opened.url), expires_at=opened.expires_at)


@router.post("/sign-in/done", status_code=204)
async def done(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> None:
    """Ends the open sign-in, if any; the sources of that site that were
    signed out are fetched again at once."""
    await request.app.state.sign_ins.end()


@router.post("/sign-out-all", status_code=204)
async def sign_out(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> None:
    """Clears the browser's sign-ins: every cookie, and the storage of each
    site read through it."""
    state = request.app.state
    if state.sign_ins.open is not None:
        raise _busy()
    if state.browser.availability is not Availability.READY:
        raise _unreachable()
    try:
        await sign_out_all(state.browser, state.db.writer)
    except BrowserError as error:
        if error.code == "busy":
            raise _busy() from error
        raise _unreachable() from error


def _busy() -> Problem:
    return Problem(409, "browser_busy", "A sign-in is open in the browser.")


def _unreachable() -> Problem:
    return Problem(503, "browser_unreachable", "The signed-in browser isn't reachable.")
