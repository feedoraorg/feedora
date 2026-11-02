import asyncio
import json
from importlib.metadata import version

from feedora.app import create_app
from feedora.core.config import load_config


def test_status_returns_the_server_version_and_the_app_time_zone(
    tmp_path, asgi_get, sign_in
):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
        "TZ": "Europe/Paris",
    }
    app = create_app(load_config(env))

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/api/status", sign_in(app))

    reply = asyncio.run(run())
    assert reply.status == 200
    assert reply.headers["content-type"] == "application/json"
    assert reply.headers["cache-control"] == "no-store"
    assert json.loads(reply.body) == {
        "version": version("feedora"),
        "time_zone": "Europe/Paris",
    }
