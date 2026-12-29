# SPDX-License-Identifier: AGPL-3.0-only

"""The size of a request's body is bounded before it is read (architecture
§15), whether its length is declared or not."""

import json

import pytest

from feedora.core.limits import MAX_BODY_BYTES
from feedora.sources.opml import MAX_OPML_LENGTH

JSON = {"content-type": "application/json"}


def body_of(size: int) -> bytes:
    start, end = b'{"username": "', b'", "password": "x"}'
    return start + b"a" * (size - len(start) - len(end)) + end


@pytest.mark.parametrize("is_declared", [True, False])
@pytest.mark.parametrize(
    ("size", "status"), [(MAX_BODY_BYTES, 422), (MAX_BODY_BYTES + 1, 413)]
)
def test_a_body_over_the_limit_is_refused_without_a_session(
    run, asgi_get, app, is_declared, size, status
):
    length = {"content-length": str(size)} if is_declared else {}

    async def login(db, headers):
        headers = {"origin": headers["origin"], **JSON, **length}
        return await asgi_get(
            app, "/api/auth/login", headers, method="POST", content=body_of(size)
        )

    reply = run(login)
    assert reply.status == status


@pytest.mark.parametrize(
    ("path", "body"),
    [
        # As long as the route takes, in characters of 6 bytes each.
        ("/api/opml", {"opml": "\x01" * MAX_OPML_LENGTH}),
        (
            "/api/items/mark-unread",
            {"ids": list(range(1, 200_000)), "read_at": "2026-11-01T09:00:00Z"},
        ),
        (
            "/api/items/restore-picks",
            {
                "picks": [
                    {"id": n, "picked_at": "2026-11-01T09:00:00Z"}
                    for n in range(1, 25_000)
                ]
            },
        ),
        (
            "/api/items/1/translation",
            {"device": {"text_hash": None, "title": "", "runs": ["a" * 1_500_000]}},
        ),
    ],
)
def test_the_large_requests_pass(run, asgi_get, app, path, body):
    async def send(db, headers):
        content = json.dumps(body).encode()
        assert len(content) > MAX_BODY_BYTES
        headers = {**headers, **JSON, "content-length": str(len(content))}
        return await asgi_get(app, path, headers, method="POST", content=content)

    assert run(send).status != 413
