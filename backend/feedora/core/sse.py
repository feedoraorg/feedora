"""Server-sent events: the stream the AI answers come in (architecture §11.5)."""

import json
from collections.abc import AsyncGenerator
from contextlib import aclosing

from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send


class EventStream(StreamingResponse):
    """A `text/event-stream` of an async generator's events, which is closed
    when the response ends, however it ends. Starlette cancels a stream whose
    client left, but when that happens during a send, the generator would be
    left suspended until garbage collection, with its upstream call open."""

    media_type = "text/event-stream"

    def __init__(self, events: AsyncGenerator[str]) -> None:
        super().__init__(events)
        self._events = events

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async with aclosing(self._events):
            await super().__call__(scope, receive, send)


def event(name: str, data: object) -> str:
    """One event; its JSON data holds no line break, so it can't end early."""
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
