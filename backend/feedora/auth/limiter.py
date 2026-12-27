# SPDX-License-Identifier: AGPL-3.0-only

"""The login limiter: one for the whole server, in memory, since there is one
account and proxy headers aren't trusted to tell clients apart.

After 5 failures in a row, each further failure makes the next attempt wait:
1 s, 2 s, 4 s… up to 5 minutes. A success resets it, and so does a restart.
"""

import asyncio
import math
import time
from collections.abc import Callable

FREE_FAILURES = 5
FIRST_WAIT_SECONDS = 1.0
MAX_WAIT_SECONDS = 300.0


class LoginLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        # Held through each attempt: concurrent requests can't slip past the
        # limiter while a password is checked, and scrypt's memory stays bounded.
        self.attempt = asyncio.Lock()
        self._clock = clock
        self._failures = 0
        self._next_attempt = 0.0

    def wait_seconds(self) -> int:
        """Whole seconds until the next attempt is allowed, 0 if it is now."""
        return max(0, math.ceil(self._next_attempt - self._clock()))

    def failed(self) -> int:
        """Count a failure; returns the failures in a row."""
        self._failures += 1
        if self._failures >= FREE_FAILURES:
            exponent = self._failures - FREE_FAILURES
            wait = min(FIRST_WAIT_SECONDS * 2 ** min(exponent, 32), MAX_WAIT_SECONDS)
            self._next_attempt = self._clock() + wait
        return self._failures

    def succeeded(self) -> None:
        self._failures = 0
        self._next_attempt = 0.0
