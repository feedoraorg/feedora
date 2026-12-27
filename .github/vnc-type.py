# SPDX-License-Identifier: AGPL-3.0-only

"""Types text into the signed-in browser's screen over VNC, one key per
character, as the Sign in page does: `novnc` spells each character as noVNC's
keyboard does (a legacy keysym where X has one), `type-box` as Feedora types
its Type or paste box's text into the browser's own bar (screen.py: Latin-1 as
itself, any other character its code point plus 0x1000000), a new line as
Return. It clicks the middle of the screen first,
unless --no-click; with --bar it then presses Ctrl+L, which puts the keyboard
in the address bar, as a click on it does.

Usage: vnc-type.py HOST PORT novnc|type-box TEXT [--bar] [--no-click]
"""

import socket
import struct
import sys
import time

# The legacy keysyms noVNC sends for the characters beyond Latin-1 that the
# check types (X11 keysymdef.h); any other one is its code point + 0x1000000.
LEGACY = {
    "œ": 0x13BD,
    "Œ": 0x13BC,
    "Ÿ": 0x13BE,
    "€": 0x20AC,
    "‘": 0xAD0,
    "’": 0xAD1,
    "‚": 0xAFD,
    "“": 0xAD2,
    "”": 0xAD3,
    "„": 0xAFE,
    "…": 0xAAE,
    "–": 0xAAA,
    "—": 0xAA9,
    "•": 0xAE6,
    "™": 0xAC9,
    "†": 0xAF1,
    "‡": 0xAF2,
}


RETURN = 0xFF0D
CONTROL_L = 0xFFE3


def keysym(char: str, spelling: str) -> int:
    if char == "\n":
        return RETURN
    code = ord(char)
    if code <= 0xFF:
        return code
    if spelling == "novnc" and char in LEGACY:
        return LEGACY[char]
    return 0x1000000 + code


def receive(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("VNC closed the connection")
        data += chunk
    return data


def main() -> None:
    host, port, spelling, text = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    flags = set(sys.argv[5:])
    if not flags <= {"--bar", "--no-click"}:
        raise SystemExit(f"unknown flags: {' '.join(flags)}")
    if spelling not in ("novnc", "type-box"):
        raise SystemExit(f"unknown spelling: {spelling}")
    with socket.create_connection((host, port), timeout=10) as sock:
        receive(sock, 12)
        sock.sendall(b"RFB 003.008\n")
        types = receive(sock, receive(sock, 1)[0])
        if not types:
            raise SystemExit("VNC refused the connection")
        if 1 not in types:
            raise SystemExit("VNC asks for a password")
        sock.sendall(b"\x01")
        if receive(sock, 4) != b"\0\0\0\0":
            raise SystemExit("VNC refused the connection")
        sock.sendall(b"\x01")  # Shared, as the Sign in page connects.
        server_init = receive(sock, 24)
        width, height = struct.unpack(">HH", server_init[:4])
        receive(sock, struct.unpack(">I", server_init[20:24])[0])
        # A click in the middle of the screen first, as a person clicks the
        # field: the window may not hold the X keyboard focus until then.
        if "--no-click" not in flags:
            for buttons in (0, 1, 0):
                sock.sendall(struct.pack(">BBHH", 5, buttons, width // 2, height // 2))
                time.sleep(0.05)
            time.sleep(0.5)
        if "--bar" in flags:
            for down, key in ((1, CONTROL_L), (1, ord("l")), (0, ord("l")), (0, CONTROL_L)):
                sock.sendall(struct.pack(">BBxxI", 4, down, key))
                time.sleep(0.02)
            time.sleep(0.5)
        for char in text:
            for down in (1, 0):
                sock.sendall(struct.pack(">BBxxI", 4, down, keysym(char, spelling)))
                time.sleep(0.02)


if __name__ == "__main__":
    main()
