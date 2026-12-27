# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import gzip
from pathlib import Path

import pytest
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from feedora import app as app_module
from feedora.app import create_app
from feedora.core.config import load_config

CSP = (
    "default-src 'self'; style-src 'self' "
    "'sha256-38RhXrc7EdReTKsOm23ZPOCUgniTUUcjky8QOOrQx6o=' "
    "'sha256-gYiS/BvZvRcK27JIXTuwhZ3hs2+VJ1X+2gUlE+farlg='; "
    "img-src 'self' https: data:; media-src 'self' blob: https:; "
    "font-src 'self'; frame-src https://www.youtube-nocookie.com "
    "https://player.vimeo.com https://www.dailymotion.com https://player.twitch.tv "
    "https://clips.twitch.tv https://streamable.com https://open.spotify.com "
    "https://w.soundcloud.com https://embed.podcasts.apple.com; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
INDEX = b"<!doctype html><title>Feedora</title>" + b" " * 2000
SCRIPT = b"console.log('feedora');" * 100
FONT = bytes(range(256)) * 8


@pytest.fixture
def build(tmp_path):
    """A frontend build shaped like Vite's output."""
    build = tmp_path / "static"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_bytes(INDEX)
    (build / "manifest.webmanifest").write_text('{"name": "Feedora"}')
    (build / "assets" / "index-BQKC97Ph.js").write_bytes(SCRIPT)
    (build / "assets" / "noto-sans-latin-BYSzYMf3.woff2").write_bytes(FONT)
    return build


def make_app(tmp_path, static_dir):
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    config = load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)})
    return create_app(config, static_dir=static_dir)


@pytest.fixture
def app(tmp_path, build):
    return make_app(tmp_path, build)


@pytest.fixture
def get(app, asgi_get):
    def get(path, headers=None, method="GET"):
        async def run():
            async with app.router.lifespan_context(app):
                return await asgi_get(app, path, headers, method)

        return asyncio.run(run())

    return get


@pytest.mark.parametrize("path", ["/", "/source/3", "/item/12", "/settings"])
def test_app_paths_serve_index_html_revalidated_on_each_load(get, path):
    reply = get(path)
    assert reply.status == 200
    assert reply.headers["content-type"] == "text/html; charset=utf-8"
    assert reply.headers["cache-control"] == "no-cache"
    assert reply.body == INDEX


def test_hashed_asset_is_cached_for_a_year(get):
    reply = get("/assets/index-BQKC97Ph.js")
    assert reply.status == 200
    assert reply.headers["content-type"].startswith("text/javascript")
    assert reply.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert reply.body == SCRIPT


def test_manifest_is_served_as_a_manifest_revalidated_on_each_load(get):
    reply = get("/manifest.webmanifest")
    assert reply.status == 200
    assert reply.headers["content-type"] == "application/manifest+json"
    assert reply.headers["cache-control"] == "no-cache"
    assert reply.body == b'{"name": "Feedora"}'


@pytest.mark.parametrize(
    "path", ["/assets/missing.js", "/assets/../index.html", "/api/missing"]
)
def test_missing_assets_and_api_paths_are_404_not_index_html(get, path):
    reply = get(path)
    assert reply.status == 404
    assert reply.body != INDEX
    assert reply.headers["cache-control"] == "no-store"


def test_routes_before_the_fallback_still_answer_and_are_never_stored(get):
    reply = get("/healthz")
    assert (reply.status, reply.body) == (200, b"")
    assert reply.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/", "/item/12", "/assets/index-BQKC97Ph.js"])
def test_head_answers_like_get_without_a_body(get, path):
    reply = get(path, method="HEAD")
    assert reply.status == 200
    assert reply.headers["cache-control"] == get(path).headers["cache-control"]
    assert reply.body == b""


@pytest.mark.parametrize("path", ["/", "/assets/index-BQKC97Ph.js"])
def test_responses_over_1_kb_are_gzipped(get, path):
    plain = get(path)
    reply = get(path, {"Accept-Encoding": "gzip, br"})
    assert reply.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in reply.headers["vary"].lower()
    assert gzip.decompress(reply.body) == plain.body


def test_small_responses_and_fonts_are_not_gzipped(get):
    for path in ["/manifest.webmanifest", "/assets/noto-sans-latin-BYSzYMf3.woff2"]:
        reply = get(path, {"Accept-Encoding": "gzip"})
        assert "content-encoding" not in reply.headers


@pytest.mark.parametrize(
    "path", ["/", "/assets/index-BQKC97Ph.js", "/api/missing", "/healthz"]
)
def test_every_response_has_the_security_headers(get, path):
    headers = get(path).headers
    assert headers["content-security-policy"] == CSP
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"


def test_frames_are_allowed_only_from_the_platforms_players(get):
    policy = get("/item/3").headers["content-security-policy"]
    [frames] = [part for part in policy.split("; ") if part.startswith("frame-src")]
    assert frames.split()[1:] == [
        "https://www.youtube-nocookie.com",
        "https://player.vimeo.com",
        "https://www.dailymotion.com",
        "https://player.twitch.tv",
        "https://clips.twitch.tv",
        "https://streamable.com",
        "https://open.spotify.com",
        "https://w.soundcloud.com",
        "https://embed.podcasts.apple.com",
    ]


def test_without_a_build_only_the_api_is_served(tmp_path, asgi_get):
    app = make_app(tmp_path, tmp_path / "no-build")

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/")

    assert asyncio.run(run()).status == 404


def test_static_routes_are_not_in_the_api_schema(app):
    assert all(path.startswith("/api/") for path in app.openapi()["paths"])


def test_event_streams_are_not_gzipped(app, get):
    async def stream():
        yield b"data: " + b"x" * 2000 + b"\n\n"

    def events():
        return StreamingResponse(stream(), media_type="text/event-stream")

    app.router.routes.insert(0, APIRoute("/api/events", events))
    reply = get("/api/events", {"Accept-Encoding": "gzip"})
    assert reply.status == 200
    assert "content-encoding" not in reply.headers


@pytest.mark.parametrize("path", ["/", "/login", "/index.html"])
def test_with_allow_http_the_page_says_so(tmp_path, build, asgi_get, path):
    (build / "index.html").write_text("<html><head></head><body>é</body></html>")
    env = {"FEEDORA_DATA_DIR": str(tmp_path), "FEEDORA_ALLOW_HTTP": "1"}
    app = create_app(load_config(env), static_dir=build)

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, path)

    reply = asyncio.run(run())
    assert reply.headers["cache-control"] == "no-cache"
    # The name the frontend's signIn.ts reads.
    assert reply.body.decode() == (
        '<html><head><meta name="feedora-allow-http"></head><body>é</body></html>'
    )


def test_an_app_made_without_a_folder_serves_the_build_where_static_dir_points(
    tmp_path, build, monkeypatch, asgi_get
):
    monkeypatch.setattr(app_module, "STATIC_DIR", build)
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    app = create_app(load_config({**env, "FEEDORA_DATA_DIR": str(tmp_path)}))

    async def run():
        async with app.router.lifespan_context(app):
            return await asgi_get(app, "/")

    assert asyncio.run(run()).body == INDEX


def test_tests_never_serve_a_build_left_in_the_package():
    # A local Playwright run copies its build there; the backend tests would
    # then answer through the app's fallback (conftest's no_frontend_build).
    package_build = Path(app_module.__file__).parent / "static"
    assert package_build != app_module.STATIC_DIR
    assert not app_module.STATIC_DIR.exists()
