"""The FastAPI app."""

import os

from fastapi import FastAPI

from feedora.core.config import Config, load_config
from feedora.core.logging import setup_logging


def create_app(config: Config | None = None) -> FastAPI:
    # `feedora dev`'s reloaded worker passes no config: it comes from the environment.
    if config is None:
        config = load_config(os.environ)
        setup_logging(config.log_level)
    app = FastAPI(title="Feedora")
    app.state.config = config
    return app
