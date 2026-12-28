# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import functools
import ipaddress
import logging
import shutil
import socket
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import httpx2
import numpy as np
import pytest
from starlette.datastructures import Headers

from feedora import app as app_module
from feedora.ai import thread_sites
from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.auth.passwords import hash_password
from feedora.auth.sessions import COOKIE_NAME, create_session
from feedora.browser import webdriver
from feedora.core import http
from feedora.core.config import load_config
from feedora.core.db import FILE_NAME, start_database, transaction
from feedora.core.jobs import Pass
from feedora.embeddings.vectors import Vectors
from feedora.sources import layouts

PASSWORD = "feedora at home"


@pytest.fixture(autouse=True)
def no_frontend_build(tmp_path_factory, monkeypatch):
    """A local Playwright run leaves its build in feedora/static, which the app
    would serve: every test's app serves none unless it passes its own."""
    monkeypatch.setattr(
        app_module, "STATIC_DIR", tmp_path_factory.getbasetemp() / "no-frontend-build"
    )


@pytest.fixture(autouse=True)
def restore_logging():
    """setup_logging replaces the root logger's handlers: undo it after each test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def reddit_off(monkeypatch):
    """This version turns Reddit off."""
    off = tuple(
        replace(site, enabled=False) if site.name == "Reddit" else site
        for site in thread_sites.SITES
    )
    monkeypatch.setattr(thread_sites, "SITES", off)


@pytest.fixture(autouse=True)
def no_downloaded_layouts():
    """What a test downloaded isn't used by the next one."""
    yield
    layouts.use_downloaded(None)


def _is_loopback(address) -> bool:
    if not isinstance(address, tuple):
        return True  # A Unix socket.
    try:
        return ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return False  # A host name: a real lookup.


async def _never(host: str, port: int) -> list[str]:
    await asyncio.Event().wait()
    return []


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test can't reach the internet: a connection to anything but a loopback
    address fails, and fails the test, even when the code under test reports
    it as a network error. A missing mock shows at once, not as a slow test."""
    attempts = []
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex

    def refuse(address):
        attempts.append(address)
        raise ConnectionRefusedError(f"Tests don't reach the network: {address}")

    def guarded_connect(sock, address):
        if not _is_loopback(address):
            refuse(address)
        return connect(sock, address)

    def guarded_connect_ex(sock, address):
        if not _is_loopback(address):
            refuse(address)
        return connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    # A proxy on this machine would carry requests out through loopback.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    # A fetch without a mock, such as a background loop's in a started app,
    # never gets an answer, as on a slow network: whatever the machine's
    # network, it can't change what a test reads.
    monkeypatch.setattr(
        http, "PinnedTransport", functools.partial(http.PinnedTransport, resolve=_never)
    )
    yield
    assert not attempts, f"The test tried to reach the network: {attempts}"


@pytest.fixture(autouse=True)
def no_wait_between_requests(monkeypatch):
    """Tests ask one host many times in a row: without the politeness wait,
    which test_http.py tests on a clock of its own."""
    monkeypatch.setattr(http, "HOST_INTERVAL", 0.0)


class _NoEmbedding:
    """The app's embed loop in tests: idle, so no test downloads or loads the
    model. test_embed_loop.py runs the real loop on a stub embedder."""

    def __init__(
        self,
        state,
        on_topics_changed=None,
        on_scored=None,
        on_labels_embedded=None,
    ) -> None:
        pass

    async def run_pass(self) -> Pass:
        return Pass()


class _NoBrowser(webdriver.Browser):
    """The app's signed-in browser in tests: nothing answers, as without its
    container. test_browser.py drives a fake chromedriver."""

    def __init__(self, url: str, **options: Any) -> None:
        super().__init__(url, transport=_NoBrowserTransport(), **options)


class _NoBrowserTransport(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request):
        raise httpx2.ConnectError("No browser in tests", request=request)


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    monkeypatch.setattr(app_module, "Browser", _NoBrowser)


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(app_module, "EmbedLoop", _NoEmbedding)


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Headers
    body: bytes


@pytest.fixture
def uncentered(monkeypatch):
    """Topic cosines equal plain cosines: tests built on a few hand-placed
    vectors reason about their cosines alone. Centering has tests of its
    own."""
    monkeypatch.setattr(
        Vectors, "center", property(lambda self: np.zeros(self.dimension, np.float32))
    )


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
    # The Host of every request, unless the test sends its own.
    headers = {"host": "feedora.example.com", **(headers or {})}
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
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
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


@pytest.fixture
def sign_in():
    """Creates the account in a started app. Returns the headers of a signed-in
    browser on Feedora's own pages."""
    return _sign_in


def _sign_in(app) -> dict[str, str]:
    db = app.state.db.writer
    now = datetime.now(UTC)
    with transaction(db):
        user_id = create_account(db, "Reader", _password_hash(), "admin", now)
        token = create_session(db, user_id, now)
    return {
        "cookie": f"{COOKIE_NAME}={token}",
        "origin": "https://feedora.example.com",
    }


@functools.cache
def _password_hash() -> str:
    # scrypt takes about 0.1 s: once for the whole run.
    return hash_password(PASSWORD)


@pytest.fixture(scope="session")
def migrated_database(tmp_path_factory):
    """A database file with every migration applied, made once for the run: a
    fresh one per test spent about 30 ms migrating. It holds no secret check,
    so each test's app starts with a key of its own."""
    data_dir = tmp_path_factory.mktemp("migrated")
    start_database(data_dir).close()
    return data_dir / FILE_NAME


@pytest.fixture
def app(tmp_path, migrated_database):
    shutil.copyfile(migrated_database, tmp_path / FILE_NAME)
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, with the writer connection and the
    headers of a signed-in browser."""

    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run
