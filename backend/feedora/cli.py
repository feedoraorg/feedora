"""The `feedora` command."""

import argparse
import os
import sys
from pathlib import Path

import uvicorn

from feedora.app import create_app
from feedora.core.config import ConfigError, load_config
from feedora.core.logging import setup_logging

# `feedora dev` runs next to the Vite dev server, which serves the app and proxies /api.
DEV_DEFAULTS = {
    "FEEDORA_PUBLIC_URL": "http://localhost:5173",
    "FEEDORA_DATA_DIR": "./data",
    "FEEDORA_HOST": "127.0.0.1",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="feedora")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the server")
    commands.add_parser("dev", help="run the server with auto-reload, data in ./data")
    args = parser.parse_args(argv)

    if args.command == "dev":
        for name, value in DEV_DEFAULTS.items():
            os.environ.setdefault(name, value)
    try:
        config = load_config(os.environ)
    except ConfigError as e:
        print(f"feedora: {e}", file=sys.stderr)
        return 2
    setup_logging(config.log_level)

    if args.command == "serve":
        uvicorn.run(
            create_app(config), host=config.host, port=config.port, log_config=None
        )
    else:
        uvicorn.run(
            "feedora.app:create_app",
            factory=True,
            reload=True,
            reload_dirs=[str(Path(__file__).parent)],
            host=config.host,
            port=config.port,
            log_config=None,
        )
    return 0
