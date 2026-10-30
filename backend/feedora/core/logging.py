"""Log lines on stdout: `<UTC ISO time> <LEVEL> <module> <message> key=value…`.

Fields are passed as `log.info("Fetched", extra={"fields": {"source": 3}})`.
"""

import logging
import re
import sys
from datetime import UTC, datetime

_BARE_VALUE = re.compile(r'[^\s"=\\]+')


class LineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created, UTC).isoformat(
            timespec="milliseconds"
        )
        parts = [
            time.replace("+00:00", "Z"),
            record.levelname,
            record.name,
            _one_line(record.getMessage()),
        ]
        fields = getattr(record, "fields", None) or {}
        parts.extend(f"{key}={_value(value)}" for key, value in fields.items())
        line = " ".join(parts)
        # A traceback is the one exception to one line per event: it follows, as is.
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def _value(value: object) -> str:
    text = str(value)
    if _BARE_VALUE.fullmatch(text):
        return text
    return '"' + _one_line(text.replace("\\", "\\\\").replace('"', '\\"')) + '"'


def _one_line(text: str) -> str:
    return text.replace("\r", "\\r").replace("\n", "\\n")


class _SkipHealthChecks(logging.Filter):
    """Keeps the container's periodic `GET /healthz` out of uvicorn's access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn logs (client, method, path with query, HTTP version, status).
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            return str(args[2]).partition("?")[0] != "/healthz"
        return True


_skip_health_checks = _SkipHealthChecks()


def setup_logging(level: int) -> None:
    """Send every logger, uvicorn's included, to stdout in the line format."""
    logging.getLogger("uvicorn.access").addFilter(_skip_health_checks)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(LineFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
