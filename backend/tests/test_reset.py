# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
import sqlite3
from datetime import UTC, datetime

import httpx2
import numpy as np
import pytest
from articles import add_item, add_source
from test_browser import FakeDriver
from test_digests import news, set_up_model, writer
from test_sign_in import add_browser_source, public

from feedora.auth.sessions import COOKIE_NAME
from feedora.browser.sign_in import SignIns
from feedora.browser.webdriver import Availability, Browser
from feedora.core.db import BACKUPS_DIR_NAME, FILE_NAME, MIGRATIONS_DIR, transaction
from feedora.core.jobs import JobError
from feedora.core.problems import Problem
from feedora.sources import discovery_routes
from feedora.sources import routes as source_routes
from feedora.system import reset
from feedora.topics import suggestion_routes

PASSWORD = "feedora at home"
# Text no new database holds, to look for in its files.
MARK = "Distinctive source title 7f3a"


async def send(app, asgi_get, headers, path, body):
    return await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method="POST",
        content=json.dumps(body).encode(),
    )


def count(db, table):
    [[n]] = db.execute(f"SELECT count(*) FROM {table}").fetchall()
    return n


def problem(reply):
    assert reply.headers["content-type"] == "application/problem+json"
    return reply.status, json.loads(reply.body)["code"]


@pytest.fixture
def started(app, sign_in, caplog):
    """Runs a test body in the started app with a source, an article, a changed
    setting, a pre-migration copy, a speech preview and a downloaded model."""

    def started(body):
        data_dir = app.state.config.data_dir
        (data_dir / BACKUPS_DIR_NAME).mkdir()
        (data_dir / BACKUPS_DIR_NAME / "pre-0004.db").write_text(MARK)
        (data_dir / "models").mkdir()
        (data_dir / "models" / "model.onnx").write_text("weights")
        (data_dir / "audio" / "previews").mkdir(parents=True)
        (data_dir / "audio" / "previews" / "a.mp3").write_text("audio")

        async def run():
            async with app.router.lifespan_context(app):
                db = app.state.db.writer
                headers = sign_in(app)
                add_item(db, add_source(db, title=MARK), 1)
                with transaction(db):
                    db.execute(
                        "INSERT INTO settings (key, value_json)"
                        " VALUES ('fetch_interval_minutes', '60')"
                    )
                    db.execute("DELETE FROM filter_rules")
                return await body(app, db, headers)

        with caplog.at_level(logging.INFO):
            return asyncio.run(run())

    return started


def test_reset_deletes_everything_and_returns_to_first_launch(
    started, asgi_get, app, caplog
):
    async def body(app, db, headers):
        embeddings = app.state.embeddings
        embeddings.vectors.add(1, np.ones(embeddings.vectors.dimension, np.float32))
        embeddings.paused = True
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        after = await asgi_get(app, "/api/status", headers)
        vectors = (len(embeddings.vectors), embeddings.paused)
        return reply, after, {t: count(db, t) for t in ("users", "sessions")}, vectors

    reply, after, counts, vectors = started(body)

    assert reply.status == 204
    [cookie] = reply.headers.getlist("set-cookie")
    assert cookie.startswith(f'{COOKIE_NAME}="";')
    # The app opens setup.
    assert problem(after) == (401, "setup_required")
    assert counts == {"users": 0, "sessions": 0}
    # The vectors in memory went with their articles.
    assert vectors == (0, False)
    data_dir = app.state.config.data_dir
    assert not (data_dir / BACKUPS_DIR_NAME).exists()
    assert not (data_dir / "audio").exists()
    assert (data_dir / "models" / "model.onnx").read_text() == "weights"
    # A new setup code, which setup accepts.
    *_, record = [r for r in caplog.records if r.name == "feedora.auth.setup"]
    assert app.state.setup_code is not None
    assert app.state.setup_code.matches(record.fields["code"])


def test_a_reset_that_fails_after_the_copy_still_forgets_the_vectors(
    started, asgi_get, monkeypatch
):
    emptied = reset.empty_database

    def fails_after(db):
        emptied(db)
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(reset, "empty_database", fails_after)

    async def body(app, db, headers):
        embeddings = app.state.embeddings
        embeddings.vectors.add(1, np.ones(embeddings.vectors.dimension, np.float32))
        with pytest.raises(sqlite3.OperationalError):
            await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return len(embeddings.vectors)

    assert started(body) == 0


def test_the_new_database_is_the_one_of_a_first_launch(started, asgi_get, tmp_path):
    async def body(app, db, headers):
        await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return {
            table: db.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("sources", "items", "item_state", "settings")
        }, db.execute("SELECT kind, params_json FROM filter_rules").fetchall()

    tables, rules = started(body)

    assert tables == {"sources": [], "items": [], "item_state": [], "settings": []}
    # No rule is left, as on a first launch.
    assert rules == []
    # Once Feedora stops, the file holds nothing of the old database.
    stored = (tmp_path / FILE_NAME).read_bytes()
    assert MARK.encode() not in stored
    new = sqlite3.connect(tmp_path / FILE_NAME)
    try:
        latest = int(max(p.name for p in MIGRATIONS_DIR.glob("*.sql"))[:4])
        assert new.execute("PRAGMA user_version").fetchone() == (latest,)
        assert new.execute("PRAGMA auto_vacuum").fetchone() == (2,)
        assert new.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert new.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        new.close()


def test_setup_works_again_after_a_reset(started, asgi_get, caplog):
    async def body(app, db, headers):
        await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        *_, record = [r for r in caplog.records if r.name == "feedora.auth.setup"]
        setup = {
            "code": record.fields["code"],
            "username": "Reader",
            "password": PASSWORD,
        }
        origin = {"origin": "https://feedora.example.com"}
        reply = await send(app, asgi_get, origin, "/api/auth/setup", setup)
        return reply.status, count(db, "users")

    assert started(body) == (204, 1)


async def start_again(app, asgi_get, caplog):
    """The setup that follows a reset; its account takes the first id again."""
    *_, record = [r for r in caplog.records if r.name == "feedora.auth.setup"]
    setup = {"code": record.fields["code"], "username": "Reader", "password": PASSWORD}
    origin = {"origin": "https://feedora.example.com"}
    reply = await send(app, asgi_get, origin, "/api/auth/setup", setup)
    cookie = reply.headers["set-cookie"].split(";")[0]
    return {**origin, "cookie": cookie}


async def leave(asking, has_started):
    """The page that asked leaves once the work it started is under way."""
    asking = asyncio.ensure_future(asking)
    while not has_started():
        await asyncio.sleep(0.01)
    asking.cancel()
    await asyncio.gather(asking, return_exceptions=True)


@pytest.mark.parametrize("state", ["running", "ended", "stopped"])
def test_a_digest_never_returns_after_a_reset(started, asgi_get, app, caplog, state):
    async def body(app, db, headers):
        news(db)
        gate = asyncio.Event()
        answer = writer()

        async def held(request):
            await gate.wait()
            return answer(request)

        set_up_model(app, held)
        jobs = app.state.digest_jobs
        writing = send(app, asgi_get, headers, "/api/digests", {})
        await leave(writing, lambda: jobs.running(1) is not None)
        task = jobs.last(1)._task
        if state == "ended":
            gate.set()
            await task
            assert count(db, "digests") == 1
        elif state == "stopped":
            await asgi_get(app, "/api/digests/writing", headers, method="DELETE")
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        headers = await start_again(app, asgi_get, caplog)
        gate.set()
        await asyncio.wait([task])
        joined = await asgi_get(app, "/api/digests/writing", headers)
        left = {t: count(db, t) for t in ("users", "digests", "llm_usage")}
        # The next one is written as usual.
        news(db)
        set_up_model(app, answer)
        await send(app, asgi_get, headers, "/api/digests", {})
        return reply.status, problem(joined), left, count(db, "digests")

    assert started(body) == (
        204,
        (404, "not_found"),
        {"users": 1, "digests": 0, "llm_usage": 0},
        1,
    )


def test_the_work_of_a_dialog_ends_with_a_reset(
    started, asgi_get, app, caplog, monkeypatch
):
    """A page analysis and a call for topic suggestions go on without the
    request that started them."""
    gate = asyncio.Event()

    async def analyze(*_):
        await gate.wait()
        raise Problem(422, "held", "Held.")

    async def suggest(state, *_):
        await gate.wait()
        add_source(state.db.writer, title="Written after the wait")
        return []

    monkeypatch.setattr(discovery_routes, "analyze", analyze)
    monkeypatch.setattr(suggestion_routes, "_suggest", suggest)

    async def body(app, db, headers):
        news(db)
        set_up_model(app, writer())
        page = {"url": "https://news.example.com/latest"}
        for path, asked in (
            ("/api/sources/discover", page),
            ("/api/topics/suggestions", None),
        ):
            assert (await send(app, asgi_get, headers, path, asked)).status == 202
        started = (discovery_routes._running[1], suggestion_routes._calls[1])
        tasks = [run.task for run in started if run.task is not None]
        assert len(tasks) == 2
        await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        headers = await start_again(app, asgi_get, caplog)
        gate.set()
        await asyncio.wait(tasks)
        reply = await asgi_get(app, "/api/topics/suggestions", headers)
        call = json.loads(reply.body)["call"]
        return count(db, "sources"), call, discovery_routes._running

    assert started(body) == (0, {"running": False, "found": None, "error": None}, {})


def with_browser(app, answer, body):
    """`body` once a browser is ready, whose chromedriver is `answer`."""

    async def ready(app, db, headers):
        browser = Browser("http://browser:4444", transport=httpx2.MockTransport(answer))
        browser.availability = Availability.READY
        app.state.browser = browser
        app.state.sign_ins = SignIns(browser, db, check=public)
        try:
            return await body(app, db, headers)
        finally:
            await browser.aclose()

    return ready


def test_a_reset_signs_the_browser_out_even_with_a_sign_in_open(started, asgi_get, app):
    driver = FakeDriver()

    async def body(app, db, headers):
        add_browser_source(db, "https://www.reddit.com/r/selfhosted")
        await app.state.sign_ins.start("https://x.com/")
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return reply.status, count(db, "sources"), app.state.sign_ins.open

    assert started(with_browser(app, driver.handler, body)) == (204, 0, None)
    commands = [
        (b["cmd"], b["params"].get("origin"))
        for _, p, b in driver.requests
        if p.endswith("/goog/cdp/execute") and b is not None
    ]
    assert ("Storage.clearCookies", None) in commands
    assert ("Storage.clearDataForOrigin", "https://www.reddit.com") in commands
    assert driver.sessions == set()


@pytest.mark.parametrize("fault", ["absent", "down", "opens_slowly", "sign_in_hangs"])
def test_a_browser_that_fails_doesnt_hold_the_reset(
    started, asgi_get, app, monkeypatch, caplog, fault
):
    driver = FakeDriver()

    async def answer(request):
        if fault == "opens_slowly" and request.url.path == "/session":
            await asyncio.Event().wait()
        return driver.handler(request)

    async def body(app, db, headers):
        add_browser_source(db, "https://www.reddit.com/r/selfhosted")
        if fault == "sign_in_hangs":
            await app.state.sign_ins.start("https://x.com/")
            monkeypatch.setattr(app.state.sign_ins, "_stop", lambda _: None)
        if fault == "absent":
            app.state.browser.availability = Availability.ABSENT
        driver.down = fault in ("absent", "down")
        monkeypatch.setattr(reset, "BROWSER_SECONDS", 0.05)
        async with asyncio.timeout(5):
            reply = await send(
                app, asgi_get, headers, "/api/reset", {"password": PASSWORD}
            )
        return reply.status, count(db, "users")

    assert started(with_browser(app, answer, body)) == (204, 0)
    assert "its sign-ins stay until its volume is deleted" in caplog.text


def test_without_a_browser_the_reset_says_nothing_of_it(started, asgi_get, app, caplog):
    async def body(app, db, headers):
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return reply.status

    assert started(body) == 204
    assert "browser" not in caplog.text


def test_a_session_the_browser_didnt_end_is_ended_after_the_reset(
    started, asgi_get, app
):
    driver = FakeDriver()

    async def answer(request):
        if request.method == "DELETE" and not reset_done:
            return httpx2.Response(500, json={"value": {"error": "timeout"}})
        return driver.handler(request)

    reset_done = False

    async def body(app, db, headers):
        nonlocal reset_done
        await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        reset_done = True
        left = set(driver.sessions)
        # As the first check that follows, or the next session.
        async with app.state.browser.session(db):
            pass
        return left

    assert len(started(with_browser(app, answer, body))) == 1
    assert driver.sessions == set()


def test_a_wrong_password_deletes_nothing(started, asgi_get, app):
    async def body(app, db, headers):
        code = app.state.setup_code
        reply = await send(
            app, asgi_get, headers, "/api/reset", {"password": "No1abcdef"}
        )
        return problem(reply), count(db, "sources"), app.state.setup_code is code

    assert started(body) == ((403, "password_wrong"), 1, True)
    assert (app.state.config.data_dir / BACKUPS_DIR_NAME / "pre-0004.db").exists()


def test_wrong_passwords_count_with_failed_sign_ins(started, asgi_get):
    async def body(app, db, headers):
        for _ in range(5):
            await send(app, asgi_get, headers, "/api/reset", {"password": "wrong"})
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return problem(reply), count(db, "sources")

    assert started(body) == ((429, "login_throttled"), 1)


def test_reset_needs_a_session_and_feedoras_own_origin(started, asgi_get):
    async def body(app, db, headers):
        no_session = await send(
            app,
            asgi_get,
            {"origin": headers["origin"]},
            "/api/reset",
            {"password": PASSWORD},
        )
        elsewhere = await send(
            app,
            asgi_get,
            {**headers, "origin": "https://elsewhere.example"},
            "/api/reset",
            {"password": PASSWORD},
        )
        return no_session.status, elsewhere.status, count(db, "sources")

    assert started(body) == (401, 403, 1)


def test_the_loops_start_again_with_no_record_of_earlier_passes(started, asgi_get):
    async def body(app, db, headers):
        jobs = app.state.jobs.jobs
        jobs[0].last_error = JobError(datetime.now(UTC), "OperationalError")
        jobs[0].failing = True
        jobs[0].backlog = 3
        await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        running = [t for t in asyncio.all_tasks() if t.get_name().startswith("job-")]
        job = jobs[0]
        return len(running), len(jobs), job.last_error, job.failing, job.backlog

    running, jobs, error, failing, backlog = started(body)
    assert running == jobs > 0
    assert (error, failing, backlog) == (None, False, 0)


@pytest.fixture
def held(app, monkeypatch):
    """Holds Add source at its fetch until released; then it writes a source,
    as a request paused at an await does once it goes on."""
    release = asyncio.Event()
    reached = asyncio.Event()

    async def discover(request, url, source_id=None):
        reached.set()
        await release.wait()
        add_source(request.app.state.db.writer, title="Written after the wait")
        raise Problem(422, "held", "Held.")

    monkeypatch.setattr(source_routes, "discover", discover)
    return reached, release


def test_reset_waits_for_running_requests_and_refuses_new_ones(started, asgi_get, held):
    reached, release = held

    async def body(app, db, headers):
        url = {"url": "https://example.com/feed"}
        adding = asyncio.create_task(send(app, asgi_get, headers, "/api/sources", url))
        await reached.wait()
        resetting = asyncio.create_task(
            send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        )
        while not app.state.requests.resetting:
            await asyncio.sleep(0)
        refused = await asgi_get(app, "/api/status", headers)
        again = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        release.set()
        await adding
        reset = await resetting
        return problem(refused), problem(again), reset.status, count(db, "sources")

    refused, again, reset, sources = started(body)
    assert refused == again == (503, "resetting")
    assert reset == 204
    # The source written after the wait went with the rest.
    assert sources == 0


def test_a_reset_that_waits_too_long_deletes_nothing(
    started, asgi_get, held, monkeypatch
):
    reached, release = held
    monkeypatch.setattr(reset, "WAIT_SECONDS", 0.05)

    async def body(app, db, headers):
        url = {"url": "https://example.com/feed"}
        adding = asyncio.create_task(send(app, asgi_get, headers, "/api/sources", url))
        await reached.wait()
        reply = await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        release.set()
        await adding
        after = await asgi_get(app, "/api/status", headers)
        return problem(reply), after.status, count(db, "users")

    assert started(body) == ((503, "reset_waited"), 200, 1)


@pytest.mark.parametrize("name", [BACKUPS_DIR_NAME, "audio"])
def test_a_folder_that_cant_be_deleted_stops_the_reset(
    started, asgi_get, app, monkeypatch, caplog, name
):
    rmtree = reset.shutil.rmtree

    def refuse(path):
        if path.name == name:
            raise PermissionError(13, "Permission denied", str(path))
        rmtree(path)

    async def body(app, db, headers):
        password = {"password": PASSWORD}
        with monkeypatch.context() as patch:
            patch.setattr(reset.shutil, "rmtree", refuse)
            stopped = await send(app, asgi_get, headers, "/api/reset", password)
        after = await asgi_get(app, "/api/status", headers)
        kept = [count(db, table) for table in ("users", "sources", "items")]
        loops = [task.done() for task in app.state.jobs._tasks]
        # Once the folder can be deleted, it works.
        again = await send(app, asgi_get, headers, "/api/reset", password)
        return problem(stopped), after.status, kept, loops, again.status

    stopped, after, kept, loops, again = started(body)
    assert stopped == (500, "reset_folder_left")
    assert (after, kept) == (200, [1, 1, 1])
    assert loops and not any(loops)
    assert again == 204
    [warning] = [r for r in caplog.records if r.getMessage().startswith("Reset stop")]
    assert warning.fields["path"].name == name


def test_setup_can_follow_even_if_the_reset_fails_after_the_copy(
    started, asgi_get, app, monkeypatch
):
    emptied = reset.empty_database

    def fails_after(db):
        emptied(db)
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(reset, "empty_database", fails_after)

    async def body(app, db, headers):
        app.state.setup_code = None
        with pytest.raises(sqlite3.OperationalError):
            await send(app, asgi_get, headers, "/api/reset", {"password": PASSWORD})
        return count(db, "users"), app.state.setup_code

    users, code = started(body)
    assert users == 0
    assert code is not None
