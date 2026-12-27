# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import errno
import json
import sqlite3

import pytest
from fastapi import HTTPException, Query
from fastapi.routing import APIRoute

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.disk import is_disk_full
from feedora.core.problems import Problem

CSP_START = "default-src 'self'"


@pytest.fixture
def app(tmp_path):
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    app = create_app(load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)}))

    def conflict():
        raise Problem(409, "source_exists", "This feed is already a source.")

    def refused():
        raise Problem(502, "ai_spending_limit", "It refused.", said="No credit.")

    def page(limit: int = Query(le=50)):
        return {"limit": limit}

    def odd(status: int):
        raise HTTPException(status, detail={"not": "a string"})

    def crash():
        raise RuntimeError("boom")

    app.router.routes[:0] = [
        APIRoute("/api/conflict", conflict),
        APIRoute("/api/refused", refused),
        APIRoute("/api/page", page),
        APIRoute("/api/odd/{status}", odd),
        APIRoute("/api/crash", crash),
    ]
    return app


@pytest.fixture
def get(app, asgi_get):
    def get(path, method="GET"):
        async def run():
            async with app.router.lifespan_context(app):
                return await asgi_get(app, path, method=method)

        reply = asyncio.run(run())
        assert reply.headers["content-type"] == "application/problem+json"
        assert reply.headers["cache-control"] == "no-store"
        assert reply.headers["content-security-policy"].startswith(CSP_START)
        return reply

    return get


def test_a_raised_problem_keeps_its_status_code_and_detail(get):
    reply = get("/api/conflict")
    assert reply.status == 409
    assert json.loads(reply.body) == {
        "title": "Conflict",
        "status": 409,
        "code": "source_exists",
        "detail": "This feed is already a source.",
    }


def test_another_service_s_own_words_come_as_said(get):
    reply = get("/api/refused")
    assert json.loads(reply.body) == {
        "title": "Bad Gateway",
        "status": 502,
        "code": "ai_spending_limit",
        "detail": "It refused.",
        "said": "No credit.",
    }


@pytest.mark.parametrize("path", ["/api/missing", "/api/status/extra"])
def test_unknown_api_paths_are_not_found_problems(get, path):
    reply = get(path)
    assert reply.status == 404
    assert json.loads(reply.body) == {
        "title": "Not Found",
        "status": 404,
        "code": "not_found",
        "detail": "Not Found",
    }


def test_a_wrong_method_is_a_problem_that_keeps_the_allow_header(get):
    reply = get("/api/status", method="DELETE")
    assert reply.status == 405
    assert json.loads(reply.body)["code"] == "method_not_allowed"
    assert reply.headers["allow"] == "GET"


def test_validation_errors_are_problems_naming_each_field(get):
    reply = get("/api/page?limit=abc")
    assert reply.status == 422
    body = json.loads(reply.body)
    assert (body["code"], body["title"]) == (
        "validation_error",
        "Unprocessable Content",
    )
    assert body["detail"].startswith("query.limit: ")
    # The interface's message is general, and quotes the detail.
    assert body["said"] == body["detail"]


def test_the_problem_response_documents_its_fields(app):
    operation = app.openapi()["paths"]["/api/status"]["get"]
    schema = operation["responses"]["default"]["content"]["application/problem+json"]
    assert schema["schema"]["required"] == ["title", "status", "code", "detail"]


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_docs_pages_and_the_schema_are_not_served(asgi_get, app, path):
    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, path)

    assert asyncio.run(run()).status == 404


def test_a_non_standard_status_or_detail_is_still_a_problem(get):
    reply = get("/api/odd/499")
    assert reply.status == 499
    assert json.loads(reply.body) == {
        "title": "HTTP 499",
        "status": 499,
        "code": "http_499",
        "detail": "HTTP 499",
    }


def test_not_modified_has_no_body(app, asgi_get):
    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/api/odd/304")

    reply = asyncio.run(run())
    assert (reply.status, reply.body) == (304, b"")


def test_an_unexpected_error_is_a_problem_with_the_security_headers(app, asgi_get):
    async def server(scope, receive, send):
        # Starlette re-raises after answering, so the server logs it.
        with pytest.raises(RuntimeError, match="boom"):
            await app(scope, receive, send)

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(server, "/api/crash")

    reply = asyncio.run(run())
    assert reply.status == 500
    assert reply.headers["content-type"] == "application/problem+json"
    assert reply.headers["cache-control"] == "no-store"
    assert reply.headers["content-security-policy"].startswith(CSP_START)
    body = json.loads(reply.body)
    assert body["code"] == "internal_error"
    assert "boom" not in body["detail"]


@pytest.fixture
def full_disk(tmp_path):
    """A write to a database that can't grow."""
    db = sqlite3.connect(tmp_path / "full.db", autocommit=True, check_same_thread=False)
    db.execute("CREATE TABLE padding (data BLOB)")
    db.execute("PRAGMA max_page_count = 2")
    yield lambda: db.execute("INSERT INTO padding VALUES (zeroblob(100000))")
    db.close()


def test_a_full_disk_is_named(app, asgi_get, full_disk):
    def no_room():
        raise OSError(errno.ENOSPC, "No space left on device")

    app.router.routes[:0] = [
        APIRoute("/api/database-full", full_disk),
        APIRoute("/api/folder-full", no_room),
    ]

    async def server(scope, receive, send):
        # Still raised again, so the server logs it.
        with pytest.raises((sqlite3.OperationalError, OSError)):
            await app(scope, receive, send)

    async def run():
        async with app.router.lifespan_context(app):
            return [
                await asgi_get(server, path)
                for path in ("/api/database-full", "/api/folder-full")
            ]

    for reply in asyncio.run(run()):
        assert reply.status == 507
        assert json.loads(reply.body)["code"] == "disk_full"


@pytest.mark.parametrize(
    ("error", "full"),
    [
        (OSError(errno.EDQUOT, "Disk quota exceeded"), True),
        (OSError(errno.EACCES, "Permission denied"), False),
        (sqlite3.OperationalError("database is locked"), False),
        (RuntimeError("database or disk is full"), False),
    ],
)
def test_only_a_lack_of_room_is_a_full_disk(error, full):
    assert is_disk_full(error) is full


def test_every_api_route_declares_problem_responses(tmp_path):
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    app = create_app(load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)}))
    for path, item in app.openapi()["paths"].items():
        for operation in item.values():
            assert (
                "application/problem+json"
                in operation["responses"]["default"]["content"]
            ), path


def test_every_id_in_a_path_is_one_sqlite_can_hold(tmp_path):
    """Past 64 bits, SQLite refuses the number and the answer was a 500."""
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    app = create_app(load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)}))
    ids = [
        (path, parameter["schema"])
        for path, item in app.openapi()["paths"].items()
        for operation in item.values()
        for parameter in operation.get("parameters", [])
        if parameter["in"] == "path" and parameter["schema"].get("type") == "integer"
    ]
    assert len(ids) > 10
    assert [path for path, schema in ids if "maximum" not in schema] == []
