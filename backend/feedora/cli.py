# SPDX-License-Identifier: AGPL-3.0-only

"""The `feedora` command."""

import argparse
import http.client
import os
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn

from feedora.app import create_app
from feedora.auth.password_reset import reset_password
from feedora.core.config import Config, ConfigError, load_config
from feedora.core.logging import setup_logging
from feedora.embeddings.state import reset_embeddings
from feedora.embeddings.thresholds import print_model_thresholds
from feedora.ranking.quality import print_ranking_quality
from feedora.sources import check_sites
from feedora.system.restore import restore

# `feedora dev` runs next to the Vite dev server, which serves the app and proxies /api.
DEV_DEFAULTS = {
    "FEEDORA_PUBLIC_URL": "http://localhost:5173",
    "FEEDORA_DATA_DIR": "./data",
    "FEEDORA_HOST": "127.0.0.1",
}
# `feedora healthcheck` reaches a server listening on all addresses via loopback.
LOOPBACK = {"0.0.0.0": "127.0.0.1", "::": "::1"}
HEALTHCHECK_TIMEOUT_SECONDS = 5


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="feedora")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the server")
    commands.add_parser("dev", help="run the server with auto-reload, data in ./data")
    commands.add_parser(
        "reset-password",
        help="set a new password for the account and sign out every device",
    )
    restoring = commands.add_parser(
        "restore",
        help="put a copy of the database in place, with Feedora stopped; what it"
        " replaces is kept",
    )
    restoring.add_argument(
        "file",
        metavar="FILE",
        help="the copy, compressed or not; - reads it from standard input",
    )
    commands.add_parser(
        "reset-embeddings",
        help="delete every article vector, to embed them again with the current"
        " model after a restart",
    )
    thresholds = commands.add_parser(
        "model-thresholds",
        help="print the similarity thresholds for another embedding model, from"
        " how the current one compares the stored articles",
    )
    thresholds.add_argument(
        "folder", type=Path, metavar="FOLDER", help="the other model's folder"
    )
    commands.add_parser(
        "ranking-quality",
        help="print how often the top 10%% of stories were read against all"
        " stories, for each of the last 8 weeks",
    )
    check = commands.add_parser(
        "check-sites",
        help="check each site Feedora reads in its own way against the real site,"
        " and exit with 1 if any failed",
    )
    check.add_argument(
        "--save",
        type=Path,
        metavar="DIR",
        help="write each page received to DIR, for new test fixtures",
    )
    commands.add_parser(
        "healthcheck", help="exit with 0 if the running server is healthy, else 1"
    )
    args = parser.parse_args(argv)
    # What Feedora writes, the database first, is for its own user only.
    os.umask(0o077)

    if args.command == "dev":
        for name, value in DEV_DEFAULTS.items():
            os.environ.setdefault(name, value)
    try:
        config = load_config(os.environ)
    except ConfigError as e:
        print(f"feedora: {e}", file=sys.stderr)
        # Docker reads 1 as unhealthy and reserves 2.
        return 1 if args.command == "healthcheck" else 2
    if args.command == "check-sites":
        return check_sites.run(config, args.save, print)
    if args.command == "healthcheck":
        return _healthcheck(config)
    if args.command == "reset-password":
        return reset_password(config)
    if args.command == "restore":
        return restore(config, args.file)
    if args.command == "reset-embeddings":
        return reset_embeddings(config)
    if args.command == "model-thresholds":
        return print_model_thresholds(config, args.folder)
    if args.command == "ranking-quality":
        return print_ranking_quality(config, datetime.now(UTC))
    setup_logging(config.log_level)

    options: dict[str, Any] = {
        "host": config.host,
        "port": config.port,
        "log_config": None,
        "ws": "wsproto",
        # VNC frames are encoded already: compressing them again costs CPU.
        "ws_per_message_deflate": False,
    }
    if args.command == "serve":
        uvicorn.run(create_app(config), **options)
    else:
        uvicorn.run(
            "feedora.app:create_app",
            factory=True,
            reload=True,
            reload_dirs=[str(Path(__file__).parent)],
            **options,
        )
    return 0


def _healthcheck(config: Config) -> int:
    """Call `/healthz` for the image's HEALTHCHECK with urllib: there is no curl."""
    host = LOOPBACK.get(config.host, config.host)
    if ":" in host:
        host = f"[{host}]"
    # The server is local: an outbound proxy set in the environment must not apply.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(
            f"http://{host}:{config.port}/healthz", timeout=HEALTHCHECK_TIMEOUT_SECONDS
        ):
            return 0
    # Refused, timed out, an error status such as 503, or not an HTTP server at all.
    except (OSError, http.client.HTTPException) as e:
        print(f"feedora: health check failed: {e}", file=sys.stderr)
        return 1
