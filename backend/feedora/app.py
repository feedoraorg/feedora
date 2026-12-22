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
from fastapi.responses import FileResponse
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
from feedora.ai.secrets import SecretError, start_secrets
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
from feedora.core.logging import setup_logging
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
    state,
    text_changes,
)
from feedora.items.extraction import EXTRACT_JOB, ExtractLoop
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
# Vite puts a content hash in every file name under assets/.
IMMUTABLE = "public, max-age=31536000, immutable"
# Starlette's defaults already leave out event streams and compressed formats.
GZIP_MINIMUM_BYTES = 1024
# The list, reader and status answer within this at p95 (§14); slower requests
# are logged as WARNING, so they show in the recent problems.
SERVER_TARGET_SECONDS = 0.1
SERVER_TARGETS = frozenset({listing.list_items, reader.get_item, status.status})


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
    signed_in.include_router(login.signed_in_router)
    signed_in.include_router(account.router)
    signed_in.include_router(status.router)
    signed_in.include_router(database.router)
    signed_in.include_router(overview.router)
    signed_in.include_router(reset.router)
    signed_in.include_router(listing.router)
    signed_in.include_router(reader.router)
    signed_in.include_router(picture_loop.router)
    signed_in.include_router(state.router)
    signed_in.include_router(highlights.router)
    signed_in.include_router(stories.router)
    signed_in.include_router(text_changes.router)
    signed_in.include_router(retention.router)
    signed_in.include_router(search.router)
    signed_in.include_router(saved_searches.router)
    signed_in.include_router(addresses.router)
    signed_in.include_router(topic_examples.router)
    # Before topics, so /suggestions is never read as a topic id.
    signed_in.include_router(topic_suggestions.router)
    signed_in.include_router(discovery_routes.router)
    signed_in.include_router(browser_routes.router)
    signed_in.include_router(topics.router)
    signed_in.include_router(trend_routes.router)
    signed_in.include_router(source_stats.router)
    signed_in.include_router(supported_sites.router)
    signed_in.include_router(sources.router)
    signed_in.include_router(categories.router)
    signed_in.include_router(opml.router)
    signed_in.include_router(pages.router)
    signed_in.include_router(hidden.router)
    signed_in.include_router(filters.router)
    signed_in.include_router(settings.router)
    signed_in.include_router(resets.router)
    signed_in.include_router(why.router)
    signed_in.include_router(similar.router)
    signed_in.include_router(providers.router)
    signed_in.include_router(models.router)
    signed_in.include_router(summaries.router)
    signed_in.include_router(translations.router)
    signed_in.include_router(discussion.router)
    signed_in.include_router(chats.router)
    signed_in.include_router(usage.router)
    signed_in.include_router(speech.router)
    signed_in.include_router(outputs.router)
    signed_in.include_router(digests.router)
    signed_in.include_router(audio.router)
    signed_in.include_router(audio_retention.router)
    app.include_router(signed_in)
    # The one WebSocket: it checks the session and the Origin itself.
    app.include_router(browser_view.router)
    # Last, since its fallback answers every path the routes above don't.
    # STATIC_DIR is read here, so tests can point it away from a local build.
    if static_dir is None:
        static_dir = STATIC_DIR
    if static_dir.is_dir():
        _serve_frontend(app, static_dir)
    else:
        log.info(
            "No frontend build, serving the API only",
            extra={"fields": {"path": static_dir}},
        )
    return app


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # The System page's "Running since".
    app.state.started_at = datetime.now(UTC)
    try:
        app.state.db = start_database(app.state.config.data_dir)
    except DatabaseError as e:
        log.critical(
            "Database not usable, Feedora stops", extra={"fields": {"error": e}}
        )
        raise
    fill_source_keys(app.state.db.writer)
    try:
        app.state.secrets = start_secrets(app.state.db.writer, app.state.config)
    except SecretError as e:
        log.critical(
            "Secret key not usable, Feedora stops", extra={"fields": {"error": e}}
        )
        app.state.db.close()
        raise
    prompts.load()
    discovery_routes.interrupt(app.state.db.writer)
    app.state.embeddings = start_embeddings(app.state.db.writer, app.state.config)
    app.state.database_lock = database.start(app.state.config.data_dir)
    app.state.login_limiter = LoginLimiter()
    app.state.requests = reset.Requests()
    await login.prepare()
    app.state.setup_code = setup.issue_setup_code(
        app.state.db, app.state.config.public_url
    )
    # Feeds, pages and icons, for requests and loops alike.
    if app.state.config.test_loopback:
        log.warning(
            "FEEDORA_TEST_LOOPBACK is on: feeds and pages on this machine, Feedora's"
            " own port included, can be fetched. It is for the end-to-end tests"
            " only: never set it on a deployment"
        )
    app.state.fetcher = Fetcher(
        fallback_user_agent=app.state.config.fallback_user_agent,
        allow_loopback=app.state.config.test_loopback,
    )
    # The layouts downloaded when X or Facebook changes its page.
    app.state.site_fixes = SiteFixes(
        app.state, on_due=lambda: app.state.jobs.wake(settings.FETCH_JOB)
    )
    # The signed-in browser, checked in the background: nothing waits on it.
    # Chromium runs in Feedora's time zone.
    app.state.browser = Browser(
        app.state.config.browser_url,
        time_zone=lambda db: settings.app_time_zone(db, app.state.config).key,
    )
    # AI providers, which may be on the home network.
    app.state.ai_client = AiClient()
    # Discussion threads awaiting the reader's go-ahead for a big call.
    app.state.discussions = discussion.Fetched()
    app.state.jobs = Runner()
    # Each user's retrain, due after their label changes.
    app.state.retrain = Due(wake=lambda: app.state.jobs.wake(RETRAIN_JOB))
    fetching = FetchLoop(
        app.state,
        interval=lambda: settings.fetch_interval(app.state.db.writer),
        on_new=lambda: app.state.jobs.wake(EXTRACT_JOB),
        wake_browser=lambda: app.state.jobs.wake(BROWSER_FETCH_JOB),
    )
    fetching.spread_overdue()
    app.state.fetch_job = app.state.jobs.add(settings.FETCH_JOB, fetching.run_pass)
    app.state.jobs.add(BROWSER_FETCH_JOB, fetching.run_browser_pass)
    extracting = ExtractLoop(app.state)

    async def extract_then_embed() -> Pass:
        done = await extracting.run_pass()
        app.state.jobs.wake(EMBED_JOB)
        # New texts may name pictures.
        app.state.jobs.wake(settings.PICTURE_JOB)
        return done

    app.state.jobs.add(EXTRACT_JOB, extract_then_embed)
    app.state.icon_job = app.state.jobs.add(ICON_JOB, IconLoop(app.state).run_pass)
    app.state.jobs.add(
        settings.HOUSEKEEPING_JOB,
        HousekeepingLoop(app.state).run_pass,
        retry_after_error=RETRY_AFTER_ERROR_SECONDS,
    )

    def wake_after_scoring() -> None:
        app.state.jobs.wake(settings.AUTO_SUMMARY_JOB)
        app.state.jobs.wake(settings.TOPIC_SUGGEST_JOB)
        app.state.jobs.wake(TRENDS_JOB)

    app.state.jobs.add(
        EMBED_JOB,
        EmbedLoop(
            app.state,
            on_topics_changed=lambda: app.state.jobs.wake(RETAG_JOB),
            on_scored=wake_after_scoring,
            on_labels_embedded=app.state.retrain.now,
        ).run_pass,
        retry_after_error=RETRY_AFTER_ERROR,
        max_retry_after_error=MAX_RETRY_AFTER_ERROR,
    )
    app.state.jobs.add(
        RETAG_JOB,
        RetagLoop(app.state, on_new_prototype=app.state.retrain.now).run_pass,
    )
    app.state.jobs.add(RETRAIN_JOB, RetrainLoop(app.state).run_pass)
    app.state.auto_summaries = AutoSummaryLoop(app.state)
    app.state.jobs.add(
        settings.AUTO_SUMMARY_JOB,
        app.state.auto_summaries.run_pass,
        max_retry_after_error=AUTO_SUMMARY_MAX_RETRY,
    )
    app.state.topic_suggest = TopicSuggestLoop(app.state)
    app.state.jobs.add(
        settings.TOPIC_SUGGEST_JOB,
        app.state.topic_suggest.run_pass,
        retry_after_error=TOPIC_SUGGEST_RETRY,
        max_retry_after_error=TOPIC_SUGGEST_MAX_RETRY,
    )
    app.state.jobs.add(TRENDS_JOB, TrendsLoop(app.state).run_pass)
    app.state.jobs.add(settings.AUDIO_JOB, AudioLoop(app.state).run_pass)
    app.state.jobs.add(
        settings.PICTURE_JOB, picture_loop.PictureLoop(app.state).run_pass
    )
    app.state.jobs.start()
    app.state.digest_jobs = DigestJobs()
    app.state.sign_ins = SignIns(
        app.state.browser,
        app.state.db.writer,
        on_end=lambda: app.state.jobs.wake(BROWSER_FETCH_JOB),
    )
    browser_watch = asyncio.create_task(app.state.browser.watch(app.state.db.writer))
    try:
        yield
    finally:
        # Before the WAL checkpoint, so no loop writes to a closing database.
        await app.state.jobs.stop()
        await app.state.digest_jobs.close()
        await app.state.sign_ins.close()
        browser_watch.cancel()
        # It logs its own errors; none stops the shutdown.
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await browser_watch
        await app.state.browser.aclose()
        await app.state.fetcher.aclose()
        await app.state.ai_client.aclose()
        app.state.db.close()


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


def _serve_frontend(app: FastAPI, static_dir: Path) -> None:
    """Hashed assets, the build's top-level files (index.html, the manifest,
    icons), and index.html for every other path except the API's."""
    app.mount(
        "/assets", _HashedAssets(directory=static_dir / "assets", check_dir=False)
    )
    # Listed once: a request path is only ever looked up, never joined to a folder.
    # Vite copies public/ to the top level; files in its subfolders are not served.
    files = {path.name: path for path in static_dir.iterdir() if path.is_file()}
    index = static_dir / "index.html"

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def frontend(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        file = files.get(path, index)
        return FileResponse(file, headers={"Cache-Control": "no-cache"})
