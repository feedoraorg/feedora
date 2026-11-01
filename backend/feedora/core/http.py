"""Outbound HTTP for content: feeds, pages and icons.

One `Fetcher` holds the shared client and Feedora's fixed limits: timeouts,
redirects, body size per purpose, page content types and concurrency. It
honors `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`. robots.txt is not consulted:
politeness comes from the honest User-Agent, conditional requests, the per-host
limit and server hints.
"""

import asyncio
import platform
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from enum import Enum
from http.cookiejar import CookieJar, DefaultCookiePolicy
from importlib.metadata import version

import httpx2

# The project URL joins the comment once Feedora has a public one.
USER_AGENT = f"Feedora/{version('feedora')} ({platform.system()})"
CONNECT_TIMEOUT = 10.0
# From the first byte sent to the last byte of the body, waiting for a slot excluded.
TOTAL_TIMEOUT = 30.0
MAX_REDIRECTS = 5
MAX_CONCURRENT = 8
MAX_PER_HOST = 2
MB = 1024 * 1024


class Purpose(Enum):
    """What a fetch is for, which sets its body cap."""

    FEED = "feed"
    PAGE = "page"
    ICON = "icon"


BODY_CAPS = {Purpose.FEED: 10 * MB, Purpose.PAGE: 5 * MB, Purpose.ICON: 100 * 1024}


class FetchError(Exception):
    """The fetch failed: network, timeout, too many redirects or a limit."""


class BodyTooLarge(FetchError):
    pass


class UnsupportedContentType(FetchError):
    pass


@dataclass(frozen=True)
class Fetched:
    url: str
    """The final URL, after redirects."""
    status: int
    headers: httpx2.Headers
    body: bytes
    """Read only for 2xx responses; empty for the others and for a PDF."""
    pdf: bool = False
    """A page that is a PDF document: its body is not downloaded."""


class Fetcher:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        # With a transport given (tests), httpx2 ignores the proxy variables.
        self._client = httpx2.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx2.Timeout(TOTAL_TIMEOUT, connect=CONNECT_TIMEOUT),
            # Followed by `_fetch`, which never reads a redirect's body.
            follow_redirects=False,
            # Sites can't track the reader across fetches.
            cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])),
            trust_env=True,
            transport=transport,
        )
        self._limiter = _Limiter()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(
        self, url: str, purpose: Purpose, headers: Mapping[str, str] | None = None
    ) -> Fetched:
        """GETs `url`. Any status is returned; only a failure to get one raises."""
        try:
            parsed = httpx2.URL(url)
        except httpx2.InvalidURL as error:
            raise FetchError(f"Invalid URL: {error}") from error
        # The network transport refuses other schemes too, on redirects as well.
        if parsed.scheme not in ("http", "https"):
            raise FetchError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
        async with self._limiter.slot(parsed.host):
            try:
                async with asyncio.timeout(TOTAL_TIMEOUT):
                    return await self._fetch(url, purpose, headers)
            except TimeoutError as error:
                raise FetchError(
                    f"No complete response in {TOTAL_TIMEOUT:g} s"
                ) from error
            except httpx2.HTTPError as error:
                raise FetchError(str(error) or type(error).__name__) from error

    async def _fetch(
        self, url: str, purpose: Purpose, headers: Mapping[str, str] | None
    ) -> Fetched:
        request = self._client.build_request("GET", url, headers=headers)
        for _ in range(MAX_REDIRECTS + 1):
            response = await self._client.send(request, stream=True)
            try:
                if response.next_request is None:
                    return await _read(response, purpose)
                request = response.next_request
            finally:
                await response.aclose()
        raise FetchError(f"More than {MAX_REDIRECTS} redirects")


async def _read(response: httpx2.Response, purpose: Purpose) -> Fetched:
    fetched = Fetched(
        url=str(response.url),
        status=response.status_code,
        headers=response.headers,
        body=b"",
    )
    if not response.is_success:
        return fetched
    if purpose is Purpose.PAGE:
        media_type = _media_type(response.headers)
        if media_type == "application/pdf":
            return replace(fetched, pdf=True)
        if not _is_page_type(media_type):
            raise UnsupportedContentType(
                f"Unsupported content type: {media_type or 'none'}"
            )
    cap = BODY_CAPS[purpose]
    declared = response.headers.get("Content-Length", "")
    if declared.isascii() and declared.isdigit() and int(declared) > cap:
        raise BodyTooLarge(f"Body over {cap} bytes (declared {declared})")
    # Counted after decompression, so a small compressed bomb is caught too.
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > cap:
            raise BodyTooLarge(f"Body over {cap} bytes")
        chunks.append(chunk)
    return replace(fetched, body=b"".join(chunks))


def _media_type(headers: httpx2.Headers) -> str:
    return headers.get("Content-Type", "").partition(";")[0].strip().lower()


def _is_page_type(media_type: str) -> bool:
    return (
        media_type.startswith("text/")
        or media_type in ("application/xml", "application/json")
        or media_type.endswith(("+xml", "+json"))
    )


class _Limiter:
    """At most MAX_CONCURRENT fetches overall and MAX_PER_HOST per host. A fetch
    counts against the host it starts at, wherever its redirects lead."""

    def __init__(self) -> None:
        self._overall = asyncio.Semaphore(MAX_CONCURRENT)
        self._hosts: dict[str, tuple[asyncio.Semaphore, int]] = {}

    @asynccontextmanager
    async def slot(self, host: str) -> AsyncGenerator[None]:
        semaphore, users = self._hosts.get(host, (None, 0))
        semaphore = semaphore or asyncio.Semaphore(MAX_PER_HOST)
        self._hosts[host] = (semaphore, users + 1)
        try:
            # The host first, so a fetch queued behind its host holds no overall slot.
            async with semaphore, self._overall:
                yield
        finally:
            semaphore, users = self._hosts[host]
            if users == 1:
                del self._hosts[host]
            else:
                self._hosts[host] = (semaphore, users - 1)
