# SPDX-License-Identifier: AGPL-3.0-only

"""Keys on the signed-in browser's screen (architecture §7.6), sent to a fake
x11vnc on a local port."""

import asyncio
import struct

import pytest

from feedora.browser import screen
from feedora.browser.screen import keysyms, type_keys
from feedora.browser.webdriver import BrowserError


class FakeX11vnc:
    """x11vnc -nopw -shared: greets as RFB 3.8, then keeps the key events."""

    def __init__(self, security: bytes = b"\x01\x01", result: bytes = bytes(4)) -> None:
        self.security = security
        self.result = result
        self.left = asyncio.Event()
        self.version = b""
        self.shared = b""
        self.keys: list[tuple[int, int]] = []
        self.server: asyncio.Server | None = None

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _serve(self, reader, writer) -> None:
        writer.write(b"RFB 003.008\n")
        self.version = await reader.readexactly(12)
        writer.write(self.security)
        if b"\x01" not in self.security[1:]:
            writer.close()
            return
        assert await reader.readexactly(1) == b"\x01"
        writer.write(self.result)
        if self.result != bytes(4):
            writer.close()
            return
        self.shared = await reader.readexactly(1)
        name = b"feedora:99"
        writer.write(struct.pack(">HH16sI", 1280, 800, bytes(16), len(name)) + name)
        while message := await reader.read(8):
            kind, down, keysym = struct.unpack(">BBxxI", message)
            assert kind == 4
            self.keys.append((down, keysym))
        writer.close()
        self.left.set()


def run_keys(monkeypatch, text: str, vnc: FakeX11vnc) -> None:
    monkeypatch.setattr(screen, "KEY_GAP", 0)

    async def run():
        monkeypatch.setattr(screen, "VNC_PORT", await vnc.start())
        try:
            await type_keys("127.0.0.1", text, asyncio.Event())
            # The fake reads what was sent before the connection closed.
            await asyncio.sleep(0.05)
        finally:
            assert vnc.server is not None
            vnc.server.close()

    asyncio.run(run())


def test_each_character_is_a_key_pressed_and_released(monkeypatch):
    vnc = FakeX11vnc()
    run_keys(monkeypatch, "ab", vnc)
    assert (vnc.version, vnc.shared) == (b"RFB 003.008\n", b"\x01")
    assert vnc.keys == [(1, 0x61), (0, 0x61), (1, 0x62), (0, 0x62)]


def test_any_character_has_a_keysym():
    text = "é \u2019中😀\tx\r\ny\rz\n\x00\x1b\x85!"
    assert list(keysyms(text)) == [
        0xE9,
        0x20,
        0x1002019,
        0x1004E2D,
        0x101F600,
        0xFF09,
        0x78,
        # A new line as any device writes it is one Return.
        0xFF0D,
        0x79,
        0xFF0D,
        0x7A,
        0xFF0D,
        # Controls without a key are left out.
        0x21,
    ]


def test_a_screen_asking_for_a_password_is_refused(monkeypatch):
    # VNC authentication (2) only.
    with pytest.raises(BrowserError):
        run_keys(monkeypatch, "a", FakeX11vnc(security=b"\x01\x02"))


def test_a_screen_that_cant_be_reached_is_a_browser_error(monkeypatch):
    async def run():
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        monkeypatch.setattr(screen, "VNC_PORT", port)
        await type_keys("127.0.0.1", "a", asyncio.Event())

    with pytest.raises(BrowserError):
        asyncio.run(run())


def test_a_screen_refusing_the_connection_is_refused(monkeypatch):
    with pytest.raises(BrowserError):
        run_keys(monkeypatch, "a", FakeX11vnc(result=b"\0\0\0\x01"))


def test_keys_stop_when_asked_and_a_pressed_key_is_always_released(monkeypatch):
    monkeypatch.setattr(screen, "KEY_GAP", 0.2)

    async def run():
        stopped, cancelled = FakeX11vnc(), FakeX11vnc()
        for vnc in (stopped, cancelled):
            monkeypatch.setattr(screen, "VNC_PORT", await vnc.start())
            stop = asyncio.Event()
            typing = asyncio.create_task(type_keys("127.0.0.1", "abcdef", stop))
            # Within the first key, while it is down.
            await asyncio.sleep(0.1)
            if vnc is stopped:
                stop.set()
                await typing
            else:
                typing.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await typing
            await asyncio.wait_for(vnc.left.wait(), 5)
            assert vnc.server is not None
            vnc.server.close()
        return stopped.keys, cancelled.keys

    stopped, cancelled = asyncio.run(run())
    # Stopped while "a" is down: it is released, and nothing more is typed.
    assert stopped == [(1, 0x61), (0, 0x61)]
    # Cancelled while "a" is down: it is released before the screen is left.
    assert cancelled == [(1, 0x61), (0, 0x61)]
