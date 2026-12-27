# SPDX-License-Identifier: AGPL-3.0-only

"""The view relay (architecture §7.6): the sign-in's screen between the page
and x11vnc, here a fake VNC server on a local port."""

import asyncio
import contextlib
from datetime import timedelta

import httpx2
import pytest
import uvicorn
from starlette.requests import HTTPConnection
from test_browser import FakeDriver
from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    BytesMessage,
    CloseConnection,
    RejectConnection,
    Request,
)

from feedora.auth.origin import same_origin_websocket
from feedora.browser import view
from feedora.browser.sign_in import SignIns
from feedora.browser.webdriver import Availability, Browser
from feedora.core.db import transaction

SITE = "https://www.reddit.com/"
PATH = "/api/browser/view"
GREETING = b"RFB 003.008\n"


async def public(url: str) -> str:
    return url


class FakeVnc:
    """x11vnc: sends its greeting, then keeps what it receives."""

    def __init__(self) -> None:
        self.received = bytearray()
        self.connections = 0
        self.closed = asyncio.Event()
        self.server: asyncio.Server | None = None

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _serve(self, reader, writer) -> None:
        self.connections += 1
        self.closed.clear()
        writer.write(GREETING)
        await writer.drain()
        while data := await reader.read(1024):
            self.received += data
            writer.write(b"<" + data + b">")
            await writer.drain()
        writer.close()
        self.closed.set()

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()


class Socket:
    """One WebSocket to the app, spoken as ASGI messages."""

    def __init__(self, app, headers: dict[str, str], subprotocols=()) -> None:
        self.to_app: asyncio.Queue[dict] = asyncio.Queue()
        self.from_app: asyncio.Queue[dict] = asyncio.Queue()
        headers = {"host": "feedora.example.com", **headers}
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": PATH,
            "raw_path": PATH.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            "client": ("127.0.0.1", 50000),
            "server": ("feedora.example.com", 80),
            "subprotocols": list(subprotocols),
        }
        self.to_app.put_nowait({"type": "websocket.connect"})
        self.task = asyncio.create_task(app(scope, self.to_app.get, self.from_app.put))

    async def next(self) -> dict:
        return await asyncio.wait_for(self.from_app.get(), 5)

    def send(self, data: bytes) -> None:
        self.to_app.put_nowait({"type": "websocket.receive", "bytes": data})

    async def leave(self) -> None:
        self.to_app.put_nowait({"type": "websocket.disconnect", "code": 1001})
        await asyncio.wait_for(self.task, 5)


@pytest.fixture
def relay(app, sign_in, monkeypatch):
    """Runs `body(headers, vnc)` in the started app, its browser a fake
    chromedriver at 127.0.0.1 whose screen is a fake VNC server."""

    async def run(body, limit=timedelta(minutes=15), start=True):
        vnc = FakeVnc()
        monkeypatch.setattr(view, "VNC_PORT", await vnc.start())
        async with app.router.lifespan_context(app):
            await app.state.browser.aclose()
            browser = Browser(
                "http://127.0.0.1:4444",
                transport=httpx2.MockTransport(FakeDriver().handler),
            )
            browser.availability = Availability.READY
            app.state.browser = browser
            app.state.sign_ins = SignIns(
                browser, app.state.db.writer, check=public, limit=limit
            )
            if start:
                await app.state.sign_ins.start(SITE)
            try:
                return await body(sign_in(app), vnc)
            finally:
                await app.state.sign_ins.close()
                await vnc.stop()

    return lambda body, **options: asyncio.run(run(body, **options))


def test_the_screen_is_relayed_byte_for_byte_until_done(app, relay):
    async def body(headers, vnc):
        socket = Socket(app, headers, subprotocols=["binary"])
        accepted = await socket.next()
        greeting = await socket.next()
        socket.send(b"\x04\x01\x00\x00\x00\x00\xff\xbe")
        echoed = await socket.next()
        await app.state.sign_ins.end()
        closed = await socket.next()
        await asyncio.wait_for(vnc.closed.wait(), 5)
        await socket.leave()
        return accepted, greeting, echoed, closed, bytes(vnc.received)

    accepted, greeting, echoed, closed, received = relay(body)
    assert (accepted["type"], accepted["subprotocol"]) == ("websocket.accept", "binary")
    assert greeting == {"type": "websocket.send", "bytes": GREETING}
    assert echoed["bytes"] == b"<\x04\x01\x00\x00\x00\x00\xff\xbe>"
    assert closed["type"] == "websocket.close"
    assert received == b"\x04\x01\x00\x00\x00\x00\xff\xbe"


@pytest.mark.parametrize(
    "change",
    [
        {"cookie": "feedora_session=not-a-session"},
        {"cookie": ""},
        {"origin": "https://evil.example.net"},
        {"origin": ""},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
    ],
)
def test_a_page_without_a_session_or_from_elsewhere_is_refused(app, relay, change):
    async def body(headers, vnc):
        sent = {k: v for k, v in {**headers, **change}.items() if v}
        socket = Socket(app, sent)
        answer = await socket.next()
        await socket.task
        return answer, vnc.connections

    answer, connections = relay(body)
    assert answer["type"] == "websocket.close"
    assert connections == 0


def test_nothing_is_relayed_while_no_sign_in_is_open(app, relay):
    async def body(headers, vnc):
        socket = Socket(app, headers)
        answer = await socket.next()
        await socket.task
        return answer, vnc.connections

    answer, connections = relay(body, start=False)
    assert answer["type"] == "websocket.close"
    assert connections == 0


def test_one_page_at_a_time_shows_the_screen(app, relay):
    async def body(headers, vnc):
        first = Socket(app, headers)
        assert (await first.next())["type"] == "websocket.accept"
        await first.next()
        second = Socket(app, headers)
        refused = await second.next()
        await first.leave()
        # The page reloaded: it shows the screen again.
        third = Socket(app, headers)
        again = await third.next()
        await third.leave()
        return refused, again

    refused, again = relay(body)
    assert refused["type"] == "websocket.close"
    assert again["type"] == "websocket.accept"


# Its limit runs from the moment the window shows, before the view opens: with
# other tests on the same cores, a short one can end before the view greets.
@pytest.mark.timing
def test_the_view_closes_at_the_sign_ins_limit(app, relay):
    async def body(headers, vnc):
        socket = Socket(app, headers)
        await socket.next()
        await socket.next()
        closed = await socket.next()
        await socket.leave()
        return closed, app.state.sign_ins.open

    closed, still_open = relay(body, limit=timedelta(seconds=1))
    assert closed["type"] == "websocket.close"
    assert still_open is None


def test_the_view_closes_when_the_session_ends(app, relay, monkeypatch):
    monkeypatch.setattr(view, "SESSION_CHECK", 0.05)

    async def body(headers, vnc):
        socket = Socket(app, headers)
        await socket.next()
        await socket.next()
        db = app.state.db.writer
        with transaction(db):
            db.execute("DELETE FROM sessions")
        closed = await socket.next()
        await socket.leave()
        return closed, app.state.sign_ins.open is not None

    closed, sign_in_open = relay(body)
    assert closed["type"] == "websocket.close"
    # The sign-in itself goes on: Done or its limit ends it.
    assert sign_in_open


def test_a_reset_closes_the_view_and_refuses_another(app, relay, monkeypatch):
    monkeypatch.setattr(view, "SESSION_CHECK", 0.05)

    async def body(headers, vnc):
        socket = Socket(app, headers)
        await socket.next()
        await socket.next()
        app.state.requests.resetting = True
        try:
            closed = await socket.next()
            await socket.leave()
            again = Socket(app, headers)
            refused = await again.next()
            await again.task
        finally:
            app.state.requests.resetting = False
        return closed, refused

    closed, refused = relay(body)
    assert closed["type"] == "websocket.close"
    assert refused["type"] == "websocket.close"


def test_a_text_frame_closes_the_view(app, relay):
    async def body(headers, vnc):
        socket = Socket(app, headers)
        await socket.next()
        await socket.next()
        socket.to_app.put_nowait({"type": "websocket.receive", "text": "hello"})
        closed = await socket.next()
        await socket.leave()
        return closed, bytes(vnc.received)

    closed, received = relay(body)
    assert closed["type"] == "websocket.close"
    assert received == b""


def test_an_unreachable_screen_refuses_the_view(app, relay, monkeypatch):
    async def body(headers, vnc):
        await vnc.stop()
        await vnc.server.wait_closed()
        socket = Socket(app, headers)
        answer = await socket.next()
        await socket.task
        return answer, app.state.sign_ins.open.viewed

    answer, viewed = relay(body)
    assert answer["type"] == "websocket.close"
    assert viewed is False


def test_uvicorn_serves_the_view_over_wsproto(app, relay):
    """The real server, as `feedora serve` runs it, and a WebSocket client."""

    async def body(headers, vnc):
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            ws="wsproto",
            ws_per_message_deflate=False,
            lifespan="off",
            log_config=None,
        )
        server = uvicorn.Server(config)
        serving = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        try:
            return await _talk(port, headers)
        finally:
            server.should_exit = True
            await serving

    events = relay(body)
    assert isinstance(events[0], AcceptConnection)
    assert events[1] == GREETING
    assert events[2] == b"<ping>"


async def _talk(port: int, headers: dict[str, str]) -> list:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    client = WSConnection(ConnectionType.CLIENT)
    writer.write(
        client.send(
            Request(
                host="feedora.example.com",
                target=PATH,
                extra_headers=[(k.encode(), v.encode()) for k, v in headers.items()],
            )
        )
    )
    events: list = []
    try:
        while len(events) < 3:
            data = await asyncio.wait_for(reader.read(4096), 5)
            client.receive_data(data or None)
            for event in client.events():
                if isinstance(event, AcceptConnection):
                    events.append(event)
                elif isinstance(event, BytesMessage):
                    events.append(bytes(event.data))
                    if len(events) == 2:
                        writer.write(client.send(BytesMessage(data=b"ping")))
                elif isinstance(event, RejectConnection | CloseConnection):
                    raise AssertionError(event)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
    return events


@pytest.mark.parametrize(
    ("public_url", "headers", "same"),
    [
        (None, {"origin": "https://feedora.lan", "host": "feedora.lan"}, True),
        (None, {"origin": "http://feedora.lan:8080", "host": "feedora.lan:8080"}, True),
        (None, {"origin": "https://evil.example", "host": "feedora.lan"}, False),
        (None, {"host": "feedora.lan"}, False),
        (None, {"origin": "null", "host": "feedora.lan"}, False),
        (
            "https://feedora.example.com",
            {"origin": "https://feedora.lan", "host": "feedora.lan"},
            False,
        ),
        (
            None,
            {
                "origin": "https://feedora.lan",
                "host": "feedora.lan",
                "sec-fetch-site": "none",
            },
            False,
        ),
    ],
)
def test_a_websockets_origin_must_be_feedoras(public_url, headers, same):
    scope = {
        "type": "websocket",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
    }
    assert same_origin_websocket(HTTPConnection(scope), public_url) is same
