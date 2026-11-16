import json
import logging
from datetime import UTC, datetime

import pytest
from articles import add_item, add_source, hide

from feedora.core.jobs import Job, JobError, Pass
from feedora.core.logging import RecentProblems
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


def test_loops_show_their_last_run_error_and_backlog(run, app, asgi_get, problems):
    run_at = datetime(2026, 11, 6, 8, 0, tzinfo=UTC)
    failed_at = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)

    async def body(db, headers):
        async def run_pass():
            return Pass()

        job = Job("retrain", run_pass)
        job.last_run, job.backlog = run_at, 4
        job.last_error = JobError(failed_at, "OperationalError")
        job.failing = True
        app.state.jobs.jobs.append(job)
        return await get(app, asgi_get, headers)

    loops = run(body)["loops"]
    assert [loop["name"] for loop in loops] == [
        "fetch",
        "extract",
        "icons",
        "housekeeping",
        "embed",
        "retrain",
    ]
    assert loops[-1] == {
        "name": "retrain",
        "last_run": "2026-11-06T08:00:00Z",
        "last_error": {"at": "2026-11-06T09:00:00Z", "error": "OperationalError"},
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


def test_the_system_page_needs_a_session(run, app, asgi_get, problems):
    async def body(db, headers):
        return await asgi_get(app, "/api/system")

    assert run(body).status == 401
