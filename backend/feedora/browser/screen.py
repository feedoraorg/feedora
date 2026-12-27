# SPDX-License-Identifier: AGPL-3.0-only

"""Keys on the signed-in browser's screen (architecture §7.6): text typed as
key presses through x11vnc, as the person's keyboard in the view types it.

The browser's own bar (the address bar, a browser dialog) is outside the page,
so DevTools can't insert text there: keys on the screen reach whatever holds
the keyboard focus. Only key events are sent; the screen is never read.
"""

import asyncio
import contextlib
import re
import struct
from collections.abc import Iterator

from feedora.browser.webdriver import BrowserError

VNC_PORT = 5900
CONNECT_TIMEOUT = 5.0
# Between two key events: x11vnc gives a character the keymap lacks a key of
# its own on first use, which Chromium reads as the keymap changes.
KEY_GAP = 0.02

RETURN = 0xFF0D
TAB = 0xFF09
# A new line, as any device writes it, is one Return.
NEW_LINE = re.compile(r"\r\n|\r")
# The C0 and C1 controls other than a tab or a new line have no key.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def keysyms(text: str) -> Iterator[int]:
    """The X keysym of each character: Latin-1 is itself, any other
    character its code point plus 0x1000000, a new line Return, a tab Tab."""
    for char in CONTROL.sub("", NEW_LINE.sub("\n", text)):
        if char == "\n":
            yield RETURN
        elif char == "\t":
            yield TAB
        elif ord(char) <= 0xFF:
            yield ord(char)
        else:
            yield 0x1000000 + ord(char)


async def type_keys(host: str, text: str, stop: asyncio.Event) -> None:
    """Presses and releases a key for each character of `text` on the screen
    at `host`, until `stop` is set. A key pressed is always released, even
    when cancelled: x11vnc keeps a key down after its client leaves, and the
    screen would repeat it. Never logged. Raises BrowserError when the screen
    can't be reached or refuses."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, VNC_PORT), CONNECT_TIMEOUT
        )
    except (OSError, TimeoutError) as error:
        raise BrowserError("The browser's screen can't be reached") from error
    pressed: int | None = None
    try:
        await asyncio.wait_for(_greet(reader, writer), CONNECT_TIMEOUT)
        for keysym in keysyms(text):
            if stop.is_set():
                return
            writer.write(_key(1, keysym))
            pressed = keysym
            await writer.drain()
            await asyncio.sleep(KEY_GAP)
            writer.write(_key(0, keysym))
            pressed = None
            await writer.drain()
            await asyncio.sleep(KEY_GAP)
    except (OSError, TimeoutError, asyncio.IncompleteReadError) as error:
        raise BrowserError("The browser's screen can't be reached") from error
    finally:
        if pressed is not None:
            with contextlib.suppress(OSError):
                writer.write(_key(0, pressed))
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


def _key(down: int, keysym: int) -> bytes:
    return struct.pack(">BBxxI", 4, down, keysym)


async def _greet(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """RFB 3.8 without a password, shared as the view connects (x11vnc
    -nopw -shared), up to the server's name."""
    if not (await reader.readexactly(12)).startswith(b"RFB "):
        raise BrowserError("The browser's screen isn't VNC")
    writer.write(b"RFB 003.008\n")
    count = (await reader.readexactly(1))[0]
    # None of them is "None", or none at all: refused.
    if 1 not in await reader.readexactly(count):
        raise BrowserError("The browser's screen refused the connection")
    writer.write(b"\x01")
    if await reader.readexactly(4) != b"\0\0\0\0":
        raise BrowserError("The browser's screen refused the connection")
    writer.write(b"\x01")
    server_init = await reader.readexactly(24)
    await reader.readexactly(struct.unpack(">I", server_init[20:24])[0])
