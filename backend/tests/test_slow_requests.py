# SPDX-License-Identifier: AGPL-3.0-only

import logging

import pytest
from articles import add_item, add_source

import feedora.app
import feedora.system.status


@pytest.fixture
def took(monkeypatch):
    """Makes the next request take the given time, as the app's clock sees it."""

    def took(seconds):
        times = iter([0.0, seconds])
        monkeypatch.setattr(feedora.app, "perf_counter", lambda: next(times))

    return took


def slow_requests(caplog):
    return [r for r in caplog.records if r.getMessage() == "Slow request"]


TARGETS = [
    "/api/items?view=stream&unread=true",
    "/api/items/{item}",
    "/api/status?since=",
]


@pytest.mark.parametrize("path", TARGETS)
def test_a_slow_list_reader_or_status_is_a_warning(
    path, run, app, asgi_get, took, caplog
):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        path_ = path.format(item=item)
        took(0.1005)
        with caplog.at_level(logging.WARNING):
            reply = await asgi_get(app, path_, headers)
        assert reply.status == 200, reply.body
        return path_.partition("?")[0]

    route = run(body)
    [record] = slow_requests(caplog)
    assert record.levelno == logging.WARNING
    assert record.name == "feedora.app"
    # Without the query.
    assert record.fields == {"method": "GET", "path": route, "status": 200, "ms": 101}


@pytest.mark.parametrize("path", TARGETS)
def test_a_request_within_the_target_is_not_logged(
    path, run, app, asgi_get, took, caplog
):
    async def body(db, headers):
        item = add_item(db, add_source(db), 1)
        took(0.1)
        with caplog.at_level(logging.WARNING):
            reply = await asgi_get(app, path.format(item=item), headers)
        assert reply.status == 200, reply.body

    run(body)
    assert slow_requests(caplog) == []


def test_a_slow_error_is_logged_with_its_status(run, app, asgi_get, took, caplog):
    async def body(db, headers):
        took(0.25)
        with caplog.at_level(logging.WARNING):
            reply = await asgi_get(app, "/api/items/999", headers)
        assert reply.status == 404

    run(body)
    [record] = slow_requests(caplog)
    assert record.fields == {
        "method": "GET",
        "path": "/api/items/999",
        "status": 404,
        "ms": 250,
    }


@pytest.mark.parametrize("path", ["/api/settings", "/api/sources", "/healthz"])
def test_routes_without_a_server_target_are_not_timed(
    path, run, app, asgi_get, took, caplog
):
    async def body(db, headers):
        took(5)
        with caplog.at_level(logging.WARNING):
            reply = await asgi_get(app, path, headers)
        assert reply.status == 200, reply.body

    run(body)
    assert slow_requests(caplog) == []


def test_a_slow_request_that_fails_is_logged_too(
    run, app, asgi_get, took, caplog, monkeypatch
):
    def crash(*args):
        raise RuntimeError("bug")

    monkeypatch.setattr(feedora.system.status.counts, "unread_counts", crash)

    async def body(db, headers):
        took(0.2)
        with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError):
            await asgi_get(app, "/api/status", headers)

    run(body)
    [record] = slow_requests(caplog)
    # The error page went out from outside the timing, so no status was seen.
    assert record.fields == {
        "method": "GET",
        "path": "/api/status",
        "status": None,
        "ms": 200,
    }
