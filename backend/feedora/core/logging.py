# SPDX-License-Identifier: AGPL-3.0-only

"""Log lines on stdout: `<UTC ISO time> <LEVEL> <module> <message> key=value…`.

Fields are passed as `log.info("Fetched", extra={"fields": {"source": 3}})`.
The last WARNING+ records are also kept in memory for the System page. One
logged with `extra={"stdout_only": True}`, the setup code, isn't kept, and
shows on stdout at every log level.

The URLs in a line, its fields and its traceback, are shown as `log_url` does,
on stdout and on the System page (architecture §16).
"""

import logging
import re
import sys
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx2

from feedora.core.http import log_url

_BARE_VALUE = re.compile(r'[^\s"=\\]+')
_URL = re.compile(r'\b[A-Za-z][A-Za-z0-9+.-]{0,20}://[^\s"<>]+')


class LineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created, UTC).isoformat(
            timespec="milliseconds"
        )
        parts = [
            time.replace("+00:00", "Z"),
            record.levelname,
            record.name,
            _one_line(_hidden(record.getMessage())),
        ]
        fields = getattr(record, "fields", None) or {}
        parts.extend(f"{key}={_value(value)}" for key, value in fields.items())
        line = " ".join(parts)
        # A traceback is the one exception to one line per event: it follows, as is.
        if record.exc_info:
            line += "\n" + _hidden(self.formatException(record.exc_info))
        return line


def _hidden(text: str) -> str:
    return _URL.sub(lambda url: log_url(url[0]), text)


def _value(value: object) -> str:
    text = _hidden(str(value))
    if _BARE_VALUE.fullmatch(text):
        return text
    return '"' + _one_line(text.replace("\\", "\\\\").replace('"', '\\"')) + '"'


def _one_line(text: str) -> str:
    return text.replace("\r", "\\r").replace("\n", "\\n")


class _AccessLog(logging.Filter):
    """Keeps the container's periodic `GET /healthz` out of uvicorn's access
    log, and out of every line the query, which can hold a search or a saved
    page's address, and the token of a feed's address (architecture §13),
    which is its key."""

    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn logs (client, method, path with query, HTTP version, status).
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            path = str(args[2]).partition("?")[0]
            shown = "/feeds/•••" if path.startswith("/feeds/") else path
            record.args = (*args[:2], shown, *args[3:])
            return path != "/healthz"
        return True


_access_log = _AccessLog()


class _RequestLog(logging.Filter):
    """Hides what is private in the URL httpx logs each request with at INFO.
    Here it is still whole: in the line, a quote in a password would end it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                log_url(str(arg)) if isinstance(arg, httpx2.URL) else arg
                for arg in record.args
            )
        return True


_request_log = _RequestLog()


class _Level(logging.Filter):
    """The log level on stdout, and the `stdout_only` records whatever it is:
    without the setup code, no account can be created."""

    def __init__(self, level: int) -> None:
        super().__init__()
        self._level = level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= self._level or getattr(record, "stdout_only", False)


RECENT_PROBLEMS = 500
# The libraries that read article pages, whose warnings and errors are about a
# page, such as "not valid HTML", and name none: they go to stdout only.
# Feedora logs its own extraction failures, with the article.
PAGE_READERS = frozenset({"trafilatura", "htmldate", "courlan", "justext"})


@dataclass(frozen=True)
class Problem:
    time: datetime
    level: str
    module: str
    message: str
    # Values as text, as on stdout: a record keeps no object alive.
    fields: dict[str, str]
    # The exception's type, e.g. `TimeoutError`. Its message may hold anything,
    # such as an unmasked URL, so only stdout has it, with the traceback.
    error: str | None


class RecentProblems(logging.Handler):
    """The last WARNING+ records, oldest first. They are lost on restart."""

    def __init__(self, size: int = RECENT_PROBLEMS) -> None:
        super().__init__(logging.WARNING)
        self._problems: deque[Problem] = deque(maxlen=size)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, "stdout_only", False):
            return
        if record.name.partition(".")[0] in PAGE_READERS:
            return
        error = None
        if record.exc_info and record.exc_info[1] is not None:
            error = type(record.exc_info[1]).__qualname__
        fields = getattr(record, "fields", None) or {}
        self._problems.append(
            Problem(
                time=datetime.fromtimestamp(record.created, UTC),
                level=record.levelname,
                module=record.name,
                message=_hidden(record.getMessage()),
                fields={key: _hidden(str(value)) for key, value in fields.items()},
                error=error,
            )
        )

    def problems(self) -> list[Problem]:
        # emit() runs under the same lock, so the copy never sees one half done.
        self.acquire()
        try:
            return list(self._problems)
        finally:
            self.release()


# One per process, like the loggers it collects from.
recent_problems = RecentProblems()


def setup_logging(level: int) -> None:
    """Send every logger, uvicorn's included, to stdout in the line format, and
    keep the recent problems even when stdout shows only errors."""
    logging.getLogger("uvicorn.access").addFilter(_access_log)
    logging.getLogger("httpx2").addFilter(_request_log)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(LineFormatter())
    handler.addFilter(_Level(level))
    root = logging.getLogger()
    root.handlers[:] = [handler, recent_problems]
    root.setLevel(min(level, logging.WARNING))
