# SPDX-License-Identifier: AGPL-3.0-only

"""A JSON request to the app, for the tests of its API."""

import json


async def send(app, asgi_get, headers, method, path, body=None):
    """Sends `body`, if any, as JSON. Returns the status and the JSON answer,
    None when it is empty."""
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None
