import logging
import re
import sys
from datetime import UTC, datetime

from feedora.core.logging import LineFormatter, setup_logging


def make_record(message, fields=None, exc_info=None):
    record = logging.LogRecord(
        "feedora.sources", logging.WARNING, __file__, 1, message, None, exc_info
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
