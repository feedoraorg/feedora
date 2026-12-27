# SPDX-License-Identifier: AGPL-3.0-only

"""The view relay (architecture §7.6): `GET /api/browser/view`, the one
WebSocket route, relays the open sign-in's screen between the person's page
and x11vnc in the browser's container, byte for byte.

Nothing of the stream is read: no frame, key or pointer event is parsed,
stored or logged. The route checks the session cookie and the `Origin` itself,
as a WebSocket gets neither the signed-in routes' dependencies nor the CSRF
rule; it is open only while a sign-in's window shows, to one page at a time,
and closes when the sign-in ends, the session does or a reset starts.
"""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from feedora.auth.origin import same_origin_websocket
from feedora.auth.sessions import cookie_name, find_session
from feedora.browser.screen import VNC_PORT
from feedora.browser.sign_in import SignIn

router = APIRouter(prefix="/api/browser")

CONNECT_TIMEOUT = 5.0
# How often the session is checked again while the view is open: signing out
# or a reset closes the view within this.
SESSION_CHECK = 2.0
CHUNK = 64 * 1024
# What a page refused here is told: the handshake is answered 403 either way.
POLICY_VIOLATION = 1008

log = logging.getLogger(__name__)


@router.websocket("/view")
async def view(websocket: WebSocket) -> None:
    state = websocket.app.state
    token = websocket.cookies.get(cookie_name(websocket.app.state.config))
    sign_in: SignIn | None = state.sign_ins.open
    if (
        token is None
        or find_session(state.db.reader, token, datetime.now(UTC)) is None
        or not same_origin_websocket(websocket, state.config.public_url)
        or state.requests.resetting
        or sign_in is None
        or not sign_in.shown
        or sign_in.done.is_set()
        or sign_in.viewed
    ):
        await websocket.close(POLICY_VIOLATION)
        return
    # Claimed before any wait, so a second page is refused at once.
    sign_in.viewed = True
    try:
        await _relay(websocket, sign_in, token)
    finally:
        sign_in.viewed = False


async def _relay(websocket: WebSocket, sign_in: SignIn, token: str) -> None:
    state = websocket.app.state
    host = urlsplit(state.browser.url).hostname or ""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, VNC_PORT), CONNECT_TIMEOUT
        )
    except (OSError, TimeoutError) as error:
        log.warning(
            "The browser's screen can't be reached",
            extra={"fields": {"error": type(error).__name__}},
        )
        await websocket.close(POLICY_VIOLATION)
        return
    try:
        await _pump(websocket, sign_in, token, reader, writer)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def _pump(
    websocket: WebSocket,
    sign_in: SignIn,
    token: str,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    state = websocket.app.state
    # noVNC may ask for the `binary` subprotocol; it changes nothing here.
    offered = websocket.scope.get("subprotocols", [])
    try:
        await websocket.accept("binary" if "binary" in offered else None)
    except (OSError, WebSocketDisconnect, RuntimeError):
        # The page went away while the screen was reached.
        return

    async def to_screen() -> None:
        while True:
            message = await websocket.receive()
            data = message.get("bytes")
            # A disconnect, or a text frame: VNC is binary only.
            if message["type"] != "websocket.receive" or data is None:
                return
            writer.write(data)
            await writer.drain()

    async def to_page() -> None:
        while chunk := await reader.read(CHUNK):
            await websocket.send_bytes(chunk)

    async def session_ends() -> None:
        while True:
            await asyncio.sleep(SESSION_CHECK)
            if state.requests.resetting or (
                find_session(state.db.reader, token, datetime.now(UTC)) is None
            ):
                return

    pumps = [
        asyncio.create_task(to_screen()),
        asyncio.create_task(to_page()),
        asyncio.create_task(session_ends()),
        asyncio.create_task(sign_in.done.wait()),
    ]
    # The sign-in's own task ends it too, at its time limit or a failure; it
    # is waited for, never cancelled here.
    ended = [*pumps, sign_in.task] if sign_in.task is not None else pumps
    try:
        await asyncio.wait(ended, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for pump in pumps:
            pump.cancel()
        for pump in pumps:
            with contextlib.suppress(
                asyncio.CancelledError, OSError, WebSocketDisconnect, RuntimeError
            ):
                await pump
        # Already closed when the page went away.
        with contextlib.suppress(RuntimeError, OSError, WebSocketDisconnect):
            await websocket.close()
