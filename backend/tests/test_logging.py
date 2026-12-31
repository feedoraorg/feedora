# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import logging
import re
import sys
from datetime import UTC, datetime

import httpx2
import pytest

from feedora.core.logging import (
    RECENT_PROBLEMS,
    LineFormatter,
    RecentProblems,
    recent_problems,
    setup_logging,
)


def make_record(message, fields=None, exc_info=None, level=logging.WARNING):
    record = logging.LogRecord(
        "feedora.sources", level, __file__, 1, message, None, exc_info
    )
    record.created = datetime(2026, 10, 29, 11, 34, 34, 500000, UTC).timestamp()
    if fields is not None:
        record.fields = fields
    return record


def test_line_format():
    line = LineFormatter().format(make_record("Fetch failed"))
    assert line == "2026-10-29T11:34:34.500Z WARNING feedora.sources Fetch failed"


def test_fields_as_key_values():
    fields = {
        "source": 3,
        "error": 'timed out "read"',
        "url": "",
        "path": "a\\b",
    }
    line = LineFormatter().format(make_record("Fetch failed", fields))
    assert line.endswith(
        r'Fetch failed source=3 error="timed out \"read\"" url="" path="a\\b"'
    )


def test_message_and_values_stay_on_one_line():
    record = make_record("Bad title:\r\nx", {"title": "a\nb", "x": "k=v"})
    line = LineFormatter().format(record)
    assert "\n" not in line
    assert line.endswith(r'Bad title:\r\nx title="a\nb" x="k=v"')


def test_exception_follows_the_line():
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        line = LineFormatter().format(
            make_record("Loop crashed", exc_info=sys.exc_info())
        )
    first, *rest = line.splitlines()
    assert first.endswith("Loop crashed")
    assert rest[-1] == "RuntimeError: boom"


def test_setup_logging_writes_to_stdout(capsys):
    setup_logging(logging.INFO)
    logging.getLogger("feedora.test").debug("hidden")
    logging.getLogger("feedora.test").info("Started", extra={"fields": {"port": 8080}})
    out = capsys.readouterr().out
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\dT[\d:]{8}\.\d{3}Z INFO feedora\.test Started port=8080\n",
        out,
    )


def test_health_checks_stay_out_of_the_access_log(capsys):
    setup_logging(logging.INFO)
    access = logging.getLogger("uvicorn.access")
    line = '%s - "%s %s HTTP/%s" %d'
    access.info(line, "127.0.0.1:5000", "GET", "/healthz", "1.1", 200)
    access.info(line, "127.0.0.1:5000", "GET", "/healthz?probe=1", "1.1", 503)
    access.info(line, "127.0.0.1:5000", "GET", "/healthzx", "1.1", 404)
    access.info(line, "127.0.0.1:5000", "GET", "/api/status", "1.1", 200)
    lines = capsys.readouterr().out.splitlines()
    assert [line.split('"')[1] for line in lines] == [
        "GET /healthzx HTTP/1.1",
        "GET /api/status HTTP/1.1",
    ]


def collect(handler, record):
    """Through a logger, which applies the handler's level."""
    logger = logging.Logger("feedora.sources", logging.DEBUG)
    logger.addHandler(handler)
    logger.handle(record)


def test_recent_problems_keep_warnings_and_worse():
    handler = RecentProblems()
    for level in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR):
        collect(handler, make_record(logging.getLevelName(level), level=level))
    assert [p.message for p in handler.problems()] == ["WARNING", "ERROR"]


def test_a_recent_problem_keeps_its_fields_as_text_and_the_error():
    try:
        raise TimeoutError("https://user:token@feed.example.com/rss")
    except TimeoutError:
        exc_info = sys.exc_info()
    handler = RecentProblems()
    handler.handle(make_record("Fetch failed", {"source": 3}, exc_info))
    [problem] = handler.problems()
    assert problem.time == datetime(2026, 10, 29, 11, 34, 34, 500000, UTC)
    assert problem.level == "WARNING"
    assert problem.module == "feedora.sources"
    assert problem.message == "Fetch failed"
    assert problem.fields["source"] == "3"
    # Only the type: the message may hold an unmasked URL.
    assert problem.error == "TimeoutError"


def test_only_the_last_recent_problems_are_kept():
    handler = RecentProblems()
    for n in range(RECENT_PROBLEMS + 2):
        handler.handle(make_record(str(n)))
    problems = handler.problems()
    assert len(problems) == RECENT_PROBLEMS == 500
    assert (problems[0].message, problems[-1].message) == (
        "2",
        str(RECENT_PROBLEMS + 1),
    )


def test_stdout_only_records_are_not_kept():
    handler = RecentProblems()
    record = make_record("Setup code", {"code": "ABCD-EFGH"})
    record.stdout_only = True
    handler.handle(record)
    assert handler.problems() == []


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
def test_the_setup_code_shows_at_every_log_level(level, capsys):
    setup_logging(logging.getLevelNamesMapping()[level])
    log = logging.getLogger("feedora.auth.setup")
    log.warning("No account yet", extra={"stdout_only": True})
    log.warning("Another warning")
    out = capsys.readouterr().out
    assert "No account yet" in out
    assert ("Another warning" in out) == (level not in ("ERROR", "CRITICAL"))


def test_page_readers_problems_are_not_kept():
    handler = RecentProblems()
    record = make_record("parsed tree length: 1, wrong data type", {})
    record.name = "trafilatura.utils"
    handler.handle(record)
    assert handler.problems() == []


@pytest.mark.parametrize("level", [logging.INFO, logging.ERROR])
def test_recent_problems_keep_warnings_whatever_the_log_level(level, capsys):
    setup_logging(level)
    logging.getLogger("feedora.test").warning("Disk %s", "slow")
    logging.getLogger("feedora.test").info("Started")
    assert recent_problems.problems()[-1].message == "Disk slow"
    assert [p.message for p in recent_problems.problems()].count("Started") == 0
    out = capsys.readouterr().out
    assert ("Disk slow" in out) == (level == logging.INFO)


def test_queries_stay_out_of_the_access_log(capsys):
    setup_logging(logging.INFO)
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:5000",
        "GET",
        "/api/items?view=search&q=private",
        "1.1",
        200,
    )
    assert '"GET /api/items HTTP/1.1" 200' in capsys.readouterr().out


def test_feed_tokens_stay_out_of_the_access_log(capsys):
    setup_logging(logging.INFO)
    access = logging.getLogger("uvicorn.access")
    line = '%s - "%s %s HTTP/%s" %d'
    token = "a" * 43
    access.info(line, "127.0.0.1:5000", "GET", f"/feeds/{token}", "1.1", 200)
    access.info(line, "127.0.0.1:5000", "HEAD", f"/feeds/{token}?x=1", "1.1", 304)
    out = capsys.readouterr().out
    assert token not in out
    assert [line.split('"')[1] for line in out.splitlines()] == [
        "GET /feeds/••• HTTP/1.1",
        "HEAD /feeds/••• HTTP/1.1",
    ]


def test_feed_credentials_stay_out_of_httpx_request_lines(capsys):
    setup_logging(logging.INFO)

    async def fetch(url):
        transport = httpx2.MockTransport(lambda request: httpx2.Response(200))
        async with httpx2.AsyncClient(transport=transport) as client:
            await client.get(url)

    asyncio.run(fetch("https://feed.example.com/rss?token=s3cret&page=2"))
    asyncio.run(fetch("https://user:pa55@feed.example.com/rss"))
    out = capsys.readouterr().out
    assert "s3cret" not in out and "pa55" not in out
    assert [line.split(" ", 3)[3] for line in out.splitlines()] == [
        "HTTP Request: GET https://feed.example.com/rss?token=***&page=***"
        ' "HTTP/1.1 200 OK"',
        'HTTP Request: GET https://***@feed.example.com/rss "HTTP/1.1 200 OK"',
    ]


def test_every_query_value_stays_out_of_a_line_and_its_traceback(capsys):
    setup_logging(logging.INFO)
    url = "https://user:pa55@news.example.com/a?code=c0de&bare&empty=#fr4gment"
    try:
        raise ValueError(f"Can't read '{url}'")
    except ValueError:
        logging.getLogger("feedora.test").exception(
            f"Failed at {url}", extra={"fields": {"url": url, "error": f"at {url}"}}
        )
    out = capsys.readouterr().out
    shown = "https://***@news.example.com/a?code=***&***&empty="
    assert out.count(shown) == 4
    for private in ("pa55", "c0de", "bare", "fr4gment"):
        assert private not in out
    problem = recent_problems.problems()[-1]
    assert problem.message == f"Failed at {shown}"
    assert problem.fields == {"url": shown, "error": f"at {shown}"}


def test_an_address_without_a_query_is_logged_as_it_is(capsys):
    setup_logging(logging.INFO)
    logging.getLogger("feedora.test").info("Listening on http://0.0.0.0:7755 (x)")
    assert "Listening on http://0.0.0.0:7755 (x)\n" in capsys.readouterr().out
