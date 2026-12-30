# SPDX-License-Identifier: AGPL-3.0-only

"""The image's health check: calls the running server's `/healthz`.

It runs every 30 seconds in a process of its own, so it imports nothing of the
app, whose loading takes most of a second of CPU. For the same reason the image
runs it as `python -m feedora.healthcheck`, not through the `feedora` command.
"""

import http.client
import os
import sys
import urllib.request

# As in core/config.py, which a test compares.
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = "7755"
# A server listening on all addresses is reached via loopback.
LOOPBACK = {"0.0.0.0": "127.0.0.1", "::": "::1"}
TIMEOUT_SECONDS = 5


def healthcheck() -> int:
    """The exit status: 0 if the running server answers 200, else 1, which
    Docker reads as unhealthy. With urllib: the image has no curl."""
    host = os.environ.get("FEEDORA_HOST") or DEFAULT_HOST
    host = LOOPBACK.get(host, host)
    if ":" in host:
        host = f"[{host}]"
    port = os.environ.get("FEEDORA_PORT") or DEFAULT_PORT
    # The server is local: an outbound proxy set in the environment must not apply.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{host}:{port}/healthz", timeout=TIMEOUT_SECONDS):
            return 0
    # Refused, timed out, an error status such as 503, not an HTTP server at all,
    # or a port that isn't one, with which no server runs.
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f"feedora: health check failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(healthcheck())
