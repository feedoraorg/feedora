# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import sqlite3

import pytest

from feedora.app import create_app
from feedora.core.config import load_config


def make_app(tmp_path):
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    return create_app(load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)}))


def test_healthy_database_answers_200_without_details(tmp_path, asgi_get):
    app = make_app(tmp_path)

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/healthz")

    reply = asyncio.run(run())
    assert (reply.status, reply.body) == (200, b"")


def test_broken_database_answers_503_without_details(tmp_path, asgi_get, caplog):
    app = make_app(tmp_path)

    async def run():
        async with app.router.lifespan_context(app):
            # Stands in for a database that stopped answering.
            app.state.db.reader.close()
            return await asgi_get(app, "/healthz")

    reply = asyncio.run(run())
    assert (reply.status, reply.body) == (503, b"")
    assert "Health check failed" in caplog.text


def test_health_check_is_not_in_the_api_schema(tmp_path):
    assert "/healthz" not in make_app(tmp_path).openapi()["paths"]


def test_startup_opens_and_shutdown_closes_the_database(tmp_path):
    app = make_app(tmp_path)

    async def run():
        async with app.router.lifespan_context(app):
            app.state.db.writer.execute("CREATE TABLE t (x)")
        return app.state.db

    db = asyncio.run(run())
    assert (tmp_path / "feedora.db").is_file()
    assert not (tmp_path / "feedora.db-wal").exists()
    for connection in (db.writer, db.reader):
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
