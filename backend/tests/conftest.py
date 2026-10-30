import logging

import pytest


@pytest.fixture(autouse=True)
def restore_logging():
    """setup_logging replaces the root logger's handlers: undo it after each test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def asgi_get():
    """Sends one GET request straight to an ASGI app, on the caller's event loop."""
    return _asgi_get


async def _asgi_get(app, path: str) -> tuple[int, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"feedora.example.com")],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8080),
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    [start, *body] = sent
    return start["status"], b"".join(message.get("body", b"") for message in body)
