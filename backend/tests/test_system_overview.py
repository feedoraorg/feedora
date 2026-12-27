# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from articles import add_item, add_source, hide

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import db_time
from feedora.core.jobs import Job, JobError, Pass
from feedora.core.logging import RecentProblems
from feedora.embeddings.model import DEFAULT_MODEL_TOML
from feedora.system import overview

LAST_FETCH = "2026-11-06T08:00:00.000Z"


@pytest.fixture
def problems(monkeypatch):
    """A buffer of this test's own, instead of the process-wide one."""
    handler = RecentProblems()
    monkeypatch.setattr(overview, "recent_problems", handler)
    logger = logging.getLogger("feedora.test_system")
    logger.addHandler(handler)
    yield logger
    logger.removeHandler(handler)


async def get(app, asgi_get, headers):
    reply = await asgi_get(app, "/api/system", headers)
    assert reply.status == 200, reply.body
    return json.loads(reply.body)


def paused_source(db, title) -> int:
    """A source the fetch loop leaves alone during the test."""
    source = add_source(db, title)
    db.execute(
        "UPDATE sources SET status = 'paused', last_fetch_at = ? WHERE id = ?",
        (LAST_FETCH, source),
    )
    return source


def test_sources_show_their_last_fetch_and_visible_articles_by_name(
    run, app, asgi_get, problems
):
    async def body(db, headers):
        zebra, alpha = paused_source(db, "Zebra"), paused_source(db, "alpha")
        # Its site refuses Feedora's identity.
        db.execute("UPDATE sources SET as_browser = 1 WHERE id = ?", (zebra,))
        never = add_source(db, "Middle")
        db.execute("UPDATE sources SET status = 'paused' WHERE id = ?", (never,))
        add_item(db, zebra, 1)
        hide(db, add_item(db, zebra, 2))
        # An article in two sources counts in each.
        shared = add_item(db, alpha, 3)
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " SELECT id, ?, 'other', first_seen_at FROM items WHERE id = ?",
            (zebra, shared),
        )
        return alpha, never, zebra, (await get(app, asgi_get, headers))["sources"]

    alpha, never, zebra, sources = run(body)
    assert sources == [
        {"id": alpha, "last_fetch_at": LAST_FETCH, "articles": 1, "as_browser": False},
        {"id": never, "last_fetch_at": None, "articles": 0, "as_browser": False},
        {"id": zebra, "last_fetch_at": LAST_FETCH, "articles": 2, "as_browser": True},
    ]


def test_saved_pages_come_first_as_in_the_sidebar(run, app, asgi_get, problems):
    async def body(db, headers):
        alpha = add_source(db, "alpha")
        [pages] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at)"
            " VALUES ('pages', 'feedora:pages', 'Saved pages', ?) RETURNING id",
            (LAST_FETCH,),
        ).fetchone()
        return [pages, alpha], (await get(app, asgi_get, headers))["sources"]

    expected, sources = run(body)
    assert [s["id"] for s in sources] == expected


def test_started_at_is_when_the_server_started(run, app, asgi_get, problems):
    async def body(db, headers):
        first = (await get(app, asgi_get, headers))["started_at"]
        await asyncio.sleep(0.01)
        return first, (await get(app, asgi_get, headers))["started_at"]

    before = datetime.now(UTC)
    first, second = run(body)
    after = datetime.now(UTC)
    started = datetime.fromisoformat(first)
    assert before <= started <= after
    # Taken once at startup, not at each request.
    assert second == first


def test_loops_show_their_last_run_error_and_backlog(run, app, asgi_get, problems):
    run_at = datetime(2026, 11, 6, 8, 0, tzinfo=UTC)
    failed_at = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)

    async def body(db, headers):
        async def run_pass():
            return Pass()

        job = Job("later", run_pass)
        job.last_run, job.backlog = run_at, 4
        job.last_error = JobError(failed_at, "OperationalError")
        job.failing = True
        app.state.jobs.jobs.append(job)
        return await get(app, asgi_get, headers)

    loops = run(body)["loops"]
    assert [loop["name"] for loop in loops] == [
        "fetch",
        "browser-fetch",
        "extract",
        "icons",
        "housekeeping",
        "embed",
        "retag",
        "retrain",
        "auto-summary",
        "topic-suggest",
        "trends",
        "audio",
        "pictures",
        "later",
    ]
    assert loops[-1] == {
        "name": "later",
        "last_run": "2026-11-06T08:00:00Z",
        "last_error": {
            "at": "2026-11-06T09:00:00Z",
            "error": "OperationalError",
            "detail": None,
        },
        "failing": True,
        "backlog": 4,
    }


def test_recent_problems_come_newest_first(run, app, asgi_get, problems):
    async def body(db, headers):
        problems.warning("First", extra={"fields": {"source": 3}})
        try:
            raise TimeoutError("https://user:secret@example.com")
        except TimeoutError:
            problems.exception("Second")
        return (await get(app, asgi_get, headers))["problems"]

    first, second = reversed(run(body))
    assert (first["message"], first["level"], first["fields"]) == (
        "First",
        "WARNING",
        {"source": "3"},
    )
    assert first["module"] == "feedora.test_system"
    assert first["error"] is None
    # Only the exception's type: its message may hold an unmasked URL.
    assert (second["message"], second["level"], second["error"]) == (
        "Second",
        "ERROR",
        "TimeoutError",
    )
    assert second["time"] >= first["time"]


def test_the_built_in_model_shows_its_name_license_and_vectors(
    run, app, asgi_get, problems
):
    async def body(db, headers):
        vectors = app.state.embeddings.vectors
        for item_id in (1, 2):
            vectors.add(item_id, np.zeros(vectors.dimension, np.float32))
        return (await get(app, asgi_get, headers))["embedding_model"]

    model = run(body)
    assert model["name"] == "Granite Embedding 97M Multilingual R2 (int8)"
    assert model["folder"] is None
    assert "Apache License, Version 2.0" in model["license"]
    assert model["vectors"] == 2


def test_another_model_shows_its_folder_and_no_license(
    tmp_path, asgi_get, sign_in, problems
):
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "model.onnx").write_bytes(b"model")
    (folder / "tokenizer.json").write_bytes(b"{}")
    (folder / "feedora-model.toml").write_text(
        DEFAULT_MODEL_TOML.read_text().replace(
            'name = "Granite Embedding 97M Multilingual R2 (int8)"', 'name = "Mine"'
        )
    )
    app = create_app(
        load_config(
            {
                "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
                "FEEDORA_DATA_DIR": str(tmp_path),
                "FEEDORA_EMBEDDING_MODEL": str(folder),
            }
        )
    )

    async def body():
        async with app.router.lifespan_context(app):
            return (await get(app, asgi_get, sign_in(app)))["embedding_model"]

    assert asyncio.run(body()) == {
        "name": "Mine",
        "folder": str(folder),
        "license": None,
        "vectors": 0,
    }


def test_the_system_page_needs_a_session(run, app, asgi_get, problems):
    async def body(db, headers):
        return await asgi_get(app, "/api/system")

    assert run(body).status == 401


def test_automatic_summaries_say_how_many_were_written_in_the_last_24_hours(
    run, app, asgi_get
):
    async def body(db, headers):
        now = datetime.now(UTC)
        rows = [
            ("summary", 1, now - timedelta(hours=1)),
            ("summary", 1, now - timedelta(hours=23)),
            # Too old for the daily limit, asked for, or another task.
            ("summary", 1, now - timedelta(hours=25)),
            ("summary", 0, now - timedelta(hours=1)),
            ("discussion_summary", 1, now - timedelta(hours=1)),
        ]
        db.executemany(
            "INSERT INTO llm_usage (task, model, tokens_in, tokens_out,"
            " created_at, automatic) VALUES (?, 'm', 1, 1, ?, ?)",
            [(task, db_time(at), automatic) for task, automatic, at in rows],
        )
        return (await get(app, asgi_get, headers))["auto_summaries"]

    assert run(body)["written"] == 2


def test_automatic_summaries_say_until_when_the_daily_limit_holds(run, app, asgi_get):
    async def body(db, headers):
        loop = app.state.auto_summaries
        before = (await get(app, asgi_get, headers))["auto_summaries"]
        # A stand-in: the running loop starts each pass by clearing its own
        # limited_until, which it may do between these two lines.
        app.state.auto_summaries = SimpleNamespace(
            paused=None,
            limited_until=datetime(2026, 11, 6, 9, tzinfo=UTC),
            skipped=loop.skipped,
        )
        return before, (await get(app, asgi_get, headers))["auto_summaries"]

    before, after = run(body)
    assert before["limited_until"] is None
    assert after["limited_until"] == "2026-11-06T09:00:00Z"
