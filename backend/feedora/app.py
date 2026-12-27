# SPDX-License-Identifier: AGPL-3.0-only

"""The FastAPI app."""

import asyncio
import contextlib
import logging
import math
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from feedora import prompts
from feedora.ai import (
    chats,
    discussion,
    models,
    outputs,
    providers,
    speech,
    summaries,
    translations,
    usage,
)
from feedora.ai.auto_summaries import MAX_RETRY_AFTER_ERROR as AUTO_SUMMARY_MAX_RETRY
from feedora.ai.auto_summaries import AutoSummaryLoop
from feedora.ai.client import Client as AiClient
from feedora.audio import retention as audio_retention
from feedora.audio import routes as audio
from feedora.audio.job import AudioLoop
from feedora.auth import account, login, setup
from feedora.auth.limiter import LoginLimiter
from feedora.auth.origin import check_origin
from feedora.auth.sessions import RenewSessionCookie, require_session
from feedora.browser import routes as browser_routes
from feedora.browser import view as browser_view
from feedora.browser.sign_in import SignIns
from feedora.browser.webdriver import Browser
from feedora.core import problems, settings
from feedora.core.config import Config, load_config
from feedora.core.db import DatabaseError, start_database
from feedora.core.http import Fetcher
from feedora.core.jobs import Pass, Runner
from feedora.core.limits import MAX_BODY_BYTES
from feedora.core.logging import setup_logging
from feedora.core.secrets import SecretError, start_secrets
from feedora.digests import routes as digests
from feedora.digests.jobs import DigestJobs
from feedora.embeddings.loop import (
    EMBED_JOB,
    MAX_RETRY_AFTER_ERROR,
    RETRY_AFTER_ERROR,
    EmbedLoop,
)
from feedora.embeddings.state import start_embeddings
from feedora.filters import hidden
from feedora.filters import routes as filters
from feedora.highlights import routes as highlights
from feedora.items import (
    listing,
    picture_loop,
    reader,
    retention,
    saved_searches,
    search,
    text_changes,
)
from feedora.items import state as item_state
from feedora.items.extraction import EXTRACT_JOB, ExtractLoop
from feedora.items.texts import update_search_index
from feedora.pages import routes as pages
from feedora.published import addresses, atom
from feedora.ranking import resets, similar, why
from feedora.ranking.retrain import RETRAIN_JOB, Due, RetrainLoop
from feedora.sources import categories, discovery_routes, opml
from feedora.sources import routes as sources
from feedora.sources import stats as source_stats
from feedora.sources import supported as supported_sites
from feedora.sources.fetching import BROWSER_FETCH_JOB, FetchLoop, fill_source_keys
from feedora.sources.icons import ICON_JOB, IconLoop
from feedora.sources.mail import encrypt_passwords
from feedora.sources.site_fixes import SiteFixes
from feedora.stories import routes as stories
from feedora.system import database, health, overview, reset, status
from feedora.system.housekeeping import RETRY_AFTER_ERROR_SECONDS, HousekeepingLoop
from feedora.topics import examples as topic_examples
from feedora.topics import routes as topics
from feedora.topics import suggestion_routes as topic_suggestions
from feedora.topics.loop import RETAG_JOB, RetagLoop
from feedora.topics.suggest_loop import MAX_RETRY_AFTER_ERROR as TOPIC_SUGGEST_MAX_RETRY
from feedora.topics.suggest_loop import RETRY_AFTER_ERROR as TOPIC_SUGGEST_RETRY
from feedora.topics.suggest_loop import TopicSuggestLoop
from feedora.trends import routes as trend_routes
from feedora.trends.loop import TRENDS_JOB, TrendsLoop

log = logging.getLogger(__name__)

# The image copies the frontend build here. In development Vite serves it instead.
STATIC_DIR = Path(__file__).parent / "static"
# React Aria injects two fixed <style> blocks (touch scrolling on pressable
# elements; the iOS scroll lock under dialogs), allowed by their hashes. The
# frontend's csp.test.ts checks them against the installed React Aria.
STYLE_HASHES = (
    "'sha256-38RhXrc7EdReTKsOm23ZPOCUgniTUUcjky8QOOrQx6o='",
    "'sha256-gYiS/BvZvRcK27JIXTuwhZ3hs2+VJ1X+2gUlE+farlg='",
)
# The hosts of the platforms' players (architecture §14), the only frames:
# the renderer makes them on Play, on the addresses it rebuilds. The
# frontend's platformPlayers.test.ts checks them against its patterns.
PLAYER_HOSTS = (
    "https://www.youtube-nocookie.com",
    "https://player.vimeo.com",
    "https://www.dailymotion.com",
    "https://player.twitch.tv",
    "https://clips.twitch.tv",
    "https://streamable.com",
    "https://open.spotify.com",
    "https://w.soundcloud.com",
    "https://embed.podcasts.apple.com",
)
POLICY = (
    f"default-src 'self'; style-src 'self' {' '.join(STYLE_HASHES)}; "
    "img-src 'self' https: data:; media-src 'self' blob: https:; "
    f"font-src 'self'; frame-src {' '.join(PLAYER_HOSTS)}; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
# With FEEDORA_ALLOW_HTTP, in the page: sign-in and setup then show their form
# over plain HTTP too (the frontend's features/auth/signIn.ts).
ALLOW_HTTP = '<meta name="feedora-allow-http">'
# Vite puts a content hash in every file name under assets/.
IMMUTABLE = "public, max-age=31536000, immutable"
# Starlette's defaults already leave out event streams and compressed formats.
GZIP_MINIMUM_BYTES = 1024
# The list, reader and status answer within this at p95 (§14); slower requests
# are logged as WARNING, so they show in the recent problems.
SERVER_TARGET_SECONDS = 0.1
SERVER_TARGETS = frozenset({listing.list_items, reader.get_item, status.status})

# The API behind a session, in the order the paths are matched.
SIGNED_IN_ROUTERS = (
    login.signed_in_router,
    account.router,
    status.router,
    database.router,
    overview.router,
    reset.router,
    listing.router,
    reader.router,
    picture_loop.router,
    item_state.router,
    highlights.router,
    stories.router,
    text_changes.router,
    retention.router,
    search.router,
    saved_searches.router,
    addresses.router,
    topic_examples.router,
    # Before topics, so /suggestions is never read as a topic id.
    topic_suggestions.router,
    discovery_routes.router,
    browser_routes.router,
    topics.router,
    trend_routes.router,
    source_stats.router,
    supported_sites.router,
    sources.router,
    categories.router,
    opml.router,
    pages.router,
    hidden.router,
    filters.router,
    settings.router,
    resets.router,
    why.router,
    similar.router,
    providers.router,
    models.router,
    summaries.router,
    translations.router,
    discussion.router,
    chats.router,
    usage.router,
    speech.router,
    outputs.router,
    digests.router,
    audio.router,
    audio_retention.router,
)


def create_app(config: Config | None = None, static_dir: Path | None = None) -> FastAPI:
    # `feedora dev`'s reloaded worker passes no config: it comes from the environment.
    if config is None:
        config = load_config(os.environ)
        setup_logging(config.log_level)
    # The OpenAPI document is generated offline for the frontend's types, so the
    # server publishes neither it nor the docs pages, which the CSP would break.
    app = FastAPI(
        title="Feedora",
        openapi_url=None,
        responses=problems.RESPONSES,
        lifespan=_lifespan,
        dependencies=[Depends(check_origin)],
        max_body_size=MAX_BODY_BYTES,
    )
    app.state.config = config
    problems.install(app, {**SECURITY_HEADERS, "Cache-Control": "no-store"})
    app.add_middleware(_ResponseHeaders)
    app.add_middleware(RenewSessionCookie)
    app.add_middleware(GZipMiddleware, minimum_size=GZIP_MINIMUM_BYTES)
    # Last, so that it times what every other layer adds.
    app.add_middleware(_SlowRequests)
    app.include_router(health.router)
    # A published list's feed: the token in its address is the key.
    app.include_router(atom.router)
    # Login and setup are the only API routes open without a session.
    app.include_router(setup.router, prefix="/api")
    app.include_router(login.router, prefix="/api")
    signed_in = APIRouter(
        prefix="/api",
        dependencies=[Depends(require_session), Depends(reset.count_request)],
    )
    for router in SIGNED_IN_ROUTERS:
        signed_in.include_router(router)
    app.include_router(signed_in)
    # The one WebSocket: it checks the session and the Origin itself.
    app.include_router(browser_view.router)
    # Last, since its fallback answers every path the routes above don't.
    # STATIC_DIR is read here, so tests can point it away from a local build.
    if static_dir is None:
        static_dir = STATIC_DIR
    if static_dir.is_dir():
        _serve_frontend(app, static_dir, allow_http=app.state.config.allow_http)
    else:
        log.info(
            "No frontend build, serving the API only",
            extra={"fields": {"path": static_dir}},
        )
    return app


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    state, config = app.state, app.state.config
    # The System page's "Running since".
    state.started_at = datetime.now(UTC)
    try:
        state.db = start_database(config.data_dir)
    except DatabaseError as e:
        log.critical(
            "Database not usable, Feedora stops", extra={"fields": {"error": e}}
        )
        raise
    fill_source_keys(state.db.writer)
    try:
        state.secrets = start_secrets(state.db.writer, config)
    except SecretError as e:
        log.critical(
            "Secret key not usable, Feedora stops", extra={"fields": {"error": e}}
        )
        state.db.close()
        raise
    encrypt_passwords(state.db.writer, state.secrets)
    update_search_index(state.db.writer)
    prompts.load()
    discovery_routes.interrupt(state.db.writer)
    state.embeddings = start_embeddings(state.db.writer, config)
    state.database_lock = database.start(config.data_dir)
    state.login_limiter = LoginLimiter()
    state.requests = reset.Requests()
    await login.prepare()
    state.setup_code = setup.issue_setup_code(state.db, config.public_url)
    # Feeds, pages and icons, for requests and loops alike.
    if config.test_loopback:
        log.warning(
            "FEEDORA_TEST_LOOPBACK is on: feeds and pages on this machine, Feedora's"
            " own port included, can be fetched. It is for the end-to-end tests"
            " only: never set it on a deployment"
        )
    state.fetcher = Fetcher(
        fallback_user_agent=config.fallback_user_agent,
        allow_loopback=config.test_loopback,
    )
    # The layouts downloaded when X or Facebook changes its page.
    state.site_fixes = SiteFixes(
        state, on_due=lambda: state.jobs.wake(settings.FETCH_JOB)
    )
    # The signed-in browser, checked in the background: nothing waits on it.
    # Chromium runs in Feedora's time zone.
    state.browser = Browser(
        config.browser_url,
        time_zone=lambda db: settings.app_time_zone(db, config).key,
    )
    # AI providers, which may be on the home network.
    state.ai_client = AiClient()
    # Discussion threads awaiting the reader's go-ahead for a big call.
    state.discussions = discussion.Fetched()
    state.jobs = Runner()
    # Each user's retrain, due after their label changes.
    state.retrain = Due(wake=lambda: state.jobs.wake(RETRAIN_JOB))
    fetching = FetchLoop(
        state,
        interval=lambda: settings.fetch_interval(state.db.writer),
        on_new=lambda: state.jobs.wake(EXTRACT_JOB),
        wake_browser=lambda: state.jobs.wake(BROWSER_FETCH_JOB),
    )
    fetching.spread_overdue()
    state.fetch_job = state.jobs.add(settings.FETCH_JOB, fetching.run_pass)
    state.jobs.add(BROWSER_FETCH_JOB, fetching.run_browser_pass)
    extracting = ExtractLoop(state)

    async def extract_then_embed() -> Pass:
        done = await extracting.run_pass()
        state.jobs.wake(EMBED_JOB)
        # New texts may name pictures.
        state.jobs.wake(settings.PICTURE_JOB)
        return done

    state.jobs.add(EXTRACT_JOB, extract_then_embed)
    state.icon_job = state.jobs.add(ICON_JOB, IconLoop(state).run_pass)
    state.jobs.add(
        settings.HOUSEKEEPING_JOB,
        HousekeepingLoop(state).run_pass,
        retry_after_error=RETRY_AFTER_ERROR_SECONDS,
    )

    def wake_after_scoring() -> None:
        state.jobs.wake(settings.AUTO_SUMMARY_JOB)
        state.jobs.wake(settings.TOPIC_SUGGEST_JOB)
        state.jobs.wake(TRENDS_JOB)

    state.jobs.add(
        EMBED_JOB,
        EmbedLoop(
            state,
            on_topics_changed=lambda: state.jobs.wake(RETAG_JOB),
            on_scored=wake_after_scoring,
            on_labels_embedded=state.retrain.now,
        ).run_pass,
        retry_after_error=RETRY_AFTER_ERROR,
        max_retry_after_error=MAX_RETRY_AFTER_ERROR,
    )
    state.jobs.add(
        RETAG_JOB,
        RetagLoop(state, on_new_prototype=state.retrain.now).run_pass,
    )
    state.jobs.add(RETRAIN_JOB, RetrainLoop(state).run_pass)
    state.auto_summaries = AutoSummaryLoop(state)
    state.jobs.add(
        settings.AUTO_SUMMARY_JOB,
        state.auto_summaries.run_pass,
        max_retry_after_error=AUTO_SUMMARY_MAX_RETRY,
    )
    state.topic_suggest = TopicSuggestLoop(state)
    state.jobs.add(
        settings.TOPIC_SUGGEST_JOB,
        state.topic_suggest.run_pass,
        retry_after_error=TOPIC_SUGGEST_RETRY,
        max_retry_after_error=TOPIC_SUGGEST_MAX_RETRY,
    )
    state.jobs.add(TRENDS_JOB, TrendsLoop(state).run_pass)
    state.jobs.add(settings.AUDIO_JOB, AudioLoop(state).run_pass)
    state.jobs.add(settings.PICTURE_JOB, picture_loop.PictureLoop(state).run_pass)
    state.jobs.start()
    state.digest_jobs = DigestJobs()
    state.sign_ins = SignIns(
        state.browser,
        state.db.writer,
        on_end=lambda: state.jobs.wake(BROWSER_FETCH_JOB),
    )
    browser_watch = asyncio.create_task(state.browser.watch(state.db.writer))
    try:
        yield
    finally:
        # Before the WAL checkpoint, so no loop writes to a closing database.
        await state.jobs.stop()
        await state.digest_jobs.close()
        await state.sign_ins.close()
        browser_watch.cancel()
        # It logs its own errors; none stops the shutdown.
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await browser_watch
        await state.browser.aclose()
        await state.fetcher.aclose()
        await state.ai_client.aclose()
        state.db.close()


class _ResponseHeaders:
    """Adds the security headers to every response that sets none of its own,
    and `no-store` to those that set no caching of their own (the API, errors)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # A route may set its own policy: stricter for the source
                # icons, frames allowed for the page with platform players on.
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _SlowRequests:
    """Logs the requests to a route with a server target that took longer, from
    their arrival to the end of the response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = perf_counter()
        # None when the app failed or the client left before a response.
        response_status = None

        async def send_and_note_status(message: Message) -> None:
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_note_status)
        finally:
            self._check(scope, perf_counter() - start, response_status)

    @staticmethod
    def _check(scope: Scope, seconds: float, response_status: int | None) -> None:
        # Routing sets it on the same scope, for the matched route.
        endpoint = getattr(scope.get("route"), "endpoint", None)
        if seconds > SERVER_TARGET_SECONDS and endpoint in SERVER_TARGETS:
            # The path without its query, which only ever carries list options.
            fields = {
                "method": scope["method"],
                "path": scope["path"],
                "status": response_status,
                # Rounded up: a slow request never shows as 100.
                "ms": math.ceil(seconds * 1000),
            }
            log.warning("Slow request", extra={"fields": fields})


class _HashedAssets(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = IMMUTABLE
        return response


def _serve_frontend(app: FastAPI, static_dir: Path, *, allow_http: bool) -> None:
    """Hashed assets, the build's top-level files (index.html, the manifest,
    icons), and index.html for every other path except the API's."""
    app.mount(
        "/assets", _HashedAssets(directory=static_dir / "assets", check_dir=False)
    )
    # Listed once: a request path is only ever looked up, never joined to a folder.
    # Vite copies public/ to the top level; files in its subfolders are not served.
    files = {path.name: path for path in static_dir.iterdir() if path.is_file()}
    index = static_dir / "index.html"
    page = None
    if allow_http:
        page = index.read_text("utf-8").replace("</head>", f"{ALLOW_HTTP}</head>", 1)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def frontend(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        headers = {"Cache-Control": "no-cache"}
        file = files.get(path, index)
        if page is not None and file == index:
            return HTMLResponse(page, headers=headers)
        return FileResponse(file, headers=headers)
