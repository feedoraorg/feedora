# SPDX-License-Identifier: AGPL-3.0-only

"""Per-provider limits: at most 2 calls in flight, user calls ahead of background
work, and a pause after a 429 (architecture §11.1), of the provider or, where its
limits are per model, of the model that got it. In memory: a restart forgets a
pause, which the provider's next 429 sets again."""

import asyncio
import math
import time
from collections import deque
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from enum import IntEnum

CALLS_PER_PROVIDER = 2
# Without Retry-After, a 429 pauses 5 s, then 10, 20… up to 10 minutes, until a
# call succeeds.
FIRST_BACKOFF_SECONDS = 5.0
MAX_BACKOFF_SECONDS = 600.0


class Priority(IntEnum):
    """Lower goes first."""

    USER = 0
    BACKGROUND = 1


class _Slots:
    """A semaphore whose waiters are served by priority, then in order."""

    def __init__(self, size: int) -> None:
        self._free = size
        self._waiting: dict[Priority, deque[asyncio.Future[None]]] = {
            priority: deque() for priority in Priority
        }

    @asynccontextmanager
    async def slot(self, priority: Priority) -> AsyncGenerator[None]:
        if self._free and not any(self._waiting.values()):
            self._free -= 1
        else:
            waiter = asyncio.get_running_loop().create_future()
            self._waiting[priority].append(waiter)
            try:
                await waiter
            except asyncio.CancelledError:
                if waiter.done() and not waiter.cancelled():
                    # Handed a slot just as the call was cancelled: pass it on.
                    self._release()
                else:
                    self._waiting[priority].remove(waiter)
                raise
        try:
            yield
        finally:
            self._release()

    def _release(self) -> None:
        for priority in Priority:
            queue = self._waiting[priority]
            while queue:
                waiter = queue.popleft()
                if not waiter.done():
                    waiter.set_result(None)
                    return
        self._free += 1


type Paused = tuple[int, str | None]
"""What a 429 pauses: a provider, and the model that got it where the
provider's limits are per model, else None."""


class ProviderLimits:
    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._slots: dict[int, _Slots] = {}
        self._paused_until: dict[Paused, float] = {}
        self._backoffs: dict[Paused, int] = {}

    def slot(self, provider_id: int, priority: Priority):
        """Wait for one of the provider's slots, as `async with`."""
        slots = self._slots.setdefault(provider_id, _Slots(CALLS_PER_PROVIDER))
        return slots.slot(priority)

    def paused_for(self, provider_id: int, model: str | None = None) -> int | None:
        """Whole seconds left in the provider's pause, or its model's, rounded
        up so that it is over once they passed; None when not paused."""
        left = self._paused_until.get((provider_id, model), 0.0) - self._clock()
        return math.ceil(left) if left > 0 else None

    def rate_limited(
        self, provider_id: int, retry_after: int | None, model: str | None = None
    ) -> int:
        """Pause the provider, or its model, after a 429, for its Retry-After
        or else the next backoff step. Returns the seconds left. Calls that were
        already out don't step the backoff further, nor shorten the pause: their
        answers may come in any order."""
        key = (provider_id, model)
        paused = self.paused_for(provider_id, model)
        if paused is not None and retry_after is None:
            return paused
        if retry_after is None:
            step = self._backoffs.get(key, 0)
            self._backoffs[key] = step + 1
            seconds = min(FIRST_BACKOFF_SECONDS * 2**step, MAX_BACKOFF_SECONDS)
        else:
            seconds = float(retry_after)
        until = self._clock() + seconds
        self._paused_until[key] = max(until, self._paused_until.get(key, 0.0))
        return self.paused_for(provider_id, model) or 0

    def succeeded(self, provider_id: int, model: str | None = None) -> None:
        self._backoffs.pop((provider_id, model), None)
