# SPDX-License-Identifier: AGPL-3.0-only

"""Server-sent events: the stream the AI answers come in (architecture §11.5)."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing, suppress
from typing import Any

from fastapi.responses import StreamingResponse
from starlette.types import Message, Receive, Scope, Send

# A stream silent this long sends a comment, which clients ignore: a reverse
# proxy cuts a response that sends nothing for a while (Cloudflare after 100
# s), and a big prompt or a reasoning model can take longer than that to write
# its first text.
KEEPALIVE_SECONDS = 15.0
KEEPALIVE = b": keepalive\n\n"


class EventStream(StreamingResponse):
    """A `text/event-stream` of an async generator's events, which is closed
    when the response ends, however it ends. Starlette cancels a stream whose
    client left, but when that happens during a send, the generator would be
    left suspended until garbage collection, with its upstream call open.
    `ended` runs when the response ends, also when its generator never
    started. While the generator is silent, a comment goes out every
    `KEEPALIVE_SECONDS`, so the connection isn't idle."""

    media_type = "text/event-stream"

    def __init__(
        self, events: AsyncGenerator[str], ended: Callable[[], None] | None = None
    ) -> None:
        # An nginx in front would hold the events back in its buffer.
        super().__init__(events, headers={"X-Accel-Buffering": "no"})
        self._events = events
        self._ended = ended

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            async with aclosing(self._events):
                await super().__call__(scope, receive, send)
        finally:
            if self._ended is not None:
                self._ended()

    async def stream_response(self, send: Send) -> None:
        loop = asyncio.get_running_loop()
        streaming = asyncio.current_task()
        lock = asyncio.Lock()
        last, ended = loop.time(), False
        lost: list[OSError] = []

        async def relayed(message: Message) -> None:
            nonlocal last, ended, pinger
            async with lock:
                ended = message["type"] == "http.response.body" and not message.get(
                    "more_body", False
                )
                await send(message)
                last = loop.time()
            if pinger is None and message["type"] == "http.response.start":
                pinger = asyncio.create_task(keep_alive())

        async def keep_alive() -> None:
            nonlocal last
            while True:
                await asyncio.sleep(last + KEEPALIVE_SECONDS - loop.time())
                async with lock:
                    if ended:
                        return
                    if loop.time() - last < KEEPALIVE_SECONDS:
                        continue
                    try:
                        await send(
                            {
                                "type": "http.response.body",
                                "body": KEEPALIVE,
                                "more_body": True,
                            }
                        )
                    except OSError as error:
                        # The client left: the stream stops now, not at its
                        # next event, which may be minutes away.
                        lost.append(error)
                        if streaming is not None:
                            streaming.cancel()
                        return
                    last = loop.time()

        pinger: asyncio.Task[None] | None = None
        try:
            await super().stream_response(relayed)
        except asyncio.CancelledError:
            if lost and streaming is not None and streaming.uncancel() == 0:
                raise lost[0] from None
            raise
        finally:
            if pinger is not None:
                pinger.cancel()
                with suppress(asyncio.CancelledError):
                    await pinger


def event(name: str, data: object) -> str:
    """One event; its JSON data holds no line break, so it can't end early."""
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# Ends an answer that came whole but couldn't be stored.
NOT_SAVED = event("error", {"code": "internal_error", "detail": "Not saved."})


def event_route[F: Callable[..., Any]](
    method: Callable[..., Callable[[F], F]], path: str, **options: Any
) -> Callable[[F], F]:
    """`method(path, **options)`, such as `router.post`, for a route that
    answers with an `EventStream`, documented as one."""
    return method(
        path,
        # Its base class: FastAPI reads the documented status from the signature.
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
        **options,
    )
