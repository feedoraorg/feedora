# SPDX-License-Identifier: AGPL-3.0-only

import asyncio

import pytest
from starlette.requests import ClientDisconnect

from feedora.core import sse
from feedora.core.sse import EventStream, event

SCOPE = {"type": "http", "asgi": {"spec_version": "2.4"}}
# Uvicorn's: Starlette listens for the disconnect beside the stream.
OLDER = {"type": "http", "asgi": {"spec_version": "2.3"}}
SCOPES = pytest.mark.parametrize("scope", [SCOPE, OLDER], ids=["2.4", "2.3"])


def run_stream(events, ended=None, scope=SCOPE) -> list[bytes]:
    """The body chunks the response sends, in order."""
    sent: list[bytes] = []

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        if message["type"] == "http.response.body" and message["body"]:
            sent.append(message["body"])

    asyncio.run(EventStream(events, ended)(scope, receive, send))
    return sent


@SCOPES
def test_a_silent_stream_sends_keepalive_comments(monkeypatch, scope):
    # Behind a proxy that cuts a silent response (Cloudflare after 100 s), a
    # big prompt's long wait for the first token must not end the stream.
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.02)

    async def events():
        await asyncio.sleep(0.15)
        yield event("delta", {"text": "Hi"})

    sent = run_stream(events(), scope=scope)
    assert sent[-1] == event("delta", {"text": "Hi"}).encode()
    assert len(sent) >= 3
    assert set(sent[:-1]) == {b": keepalive\n\n"}


@SCOPES
def test_no_keepalive_while_events_flow(monkeypatch, scope):
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.2)

    async def events():
        for text in "abc":
            await asyncio.sleep(0.01)
            yield event("delta", {"text": text})

    assert run_stream(events(), scope=scope) == [
        event("delta", {"text": text}).encode() for text in "abc"
    ]


def test_a_client_gone_while_silent_ends_the_stream_at_once(monkeypatch):
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.01)
    closed, ended = [], []

    async def events():
        try:
            await asyncio.sleep(10)
            yield event("delta", {"text": "never"})
        finally:
            closed.append(True)

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("client left")

    # The keepalive's failed send stops the stream at once, not at the
    # generator's next event.
    with pytest.raises(ClientDisconnect):
        asyncio.run(
            asyncio.wait_for(
                EventStream(events(), lambda: ended.append(True))(SCOPE, receive, send),
                1,
            )
        )
    assert closed == [True]
    assert ended == [True]


def test_a_disconnect_still_ends_a_silent_stream(monkeypatch):
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.01)
    closed, ended = [], []

    async def events():
        try:
            await asyncio.sleep(10)
            yield event("delta", {"text": "never"})
        finally:
            closed.append(True)

    async def receive():
        await asyncio.sleep(0.05)
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    asyncio.run(
        asyncio.wait_for(
            EventStream(events(), lambda: ended.append(True))(OLDER, receive, send), 1
        )
    )
    assert closed == [True]
    assert ended == [True]
