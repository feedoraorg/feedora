"""The FastAPI app."""

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from feedora.core.config import Config, load_config
from feedora.core.db import open_database
from feedora.core.logging import setup_logging
from feedora.system import health


def create_app(config: Config | None = None) -> FastAPI:
    # `feedora dev`'s reloaded worker passes no config: it comes from the environment.
    if config is None:
        config = load_config(os.environ)
        setup_logging(config.log_level)
    app = FastAPI(title="Feedora", lifespan=_lifespan)
    app.state.config = config
    app.include_router(health.router)
    return app


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    app.state.db = open_database(app.state.config.data_dir)
    try:
        yield
    finally:
        app.state.db.close()
