import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass

import pytest
from starlette.datastructures import Headers


@pytest.fixture(autouse=True)
def restore_logging():
    """setup_logging replaces the root logger's handlers: undo it after each test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Headers
    body: bytes


@pytest.fixture
def asgi_get():
    """Sends one request straight to an ASGI app, on the caller's event loop."""
    return _asgi_get


async def _asgi_get(
    app,
    path: str,
    headers: Mapping[str, str] | None = None,
    method: str = "GET",
    content: bytes = b"",
) -> Reply:
    path, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [
            (b"host", b"feedora.example.com"),
            *((k.lower().encode(), v.encode()) for k, v in (headers or {}).items()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8080),
    }
    sent = []

    requested = False

    async def receive():
        # The body comes in one message; after it, the client stays connected.
        nonlocal requested
        if requested:
            await asyncio.Future()
        requested = True
        return {"type": "http.request", "body": content, "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    [start, *body] = sent
    return Reply(
        start["status"],
        Headers(raw=start["headers"]),
        b"".join(message.get("body", b"") for message in body),
    )
