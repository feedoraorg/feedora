# SPDX-License-Identifier: AGPL-3.0-only

"""Outbound HTTP for content: feeds, pages, icons and the model download.

One `Fetcher` holds the shared client and Feedora's fixed limits: timeouts,
redirects, body size per purpose, page content types and concurrency. It
honors `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`. robots.txt is not consulted:
politeness comes from the honest User-Agent, conditional requests, the per-host
limit and server hints.

Feedora names itself to a site that offers a feed or an API. A page read
without one is asked as a browser (`as_browser`), and so is every address on
BROWSER_SITES, after a redirect too. Some sites refuse every client that is no
browser, by its User-Agent alone: a feed's fetch may ask for one more try as a
browser then (`or_browser`). `FEEDORA_FALLBACK_USER_AGENT` changes the
browser's User-Agent or turns this off.

Requests to one host start at least HOST_INTERVAL apart, whatever they are for;
those to a site that publishes a slower pace keep to it (SLOW_SITES).
The loops' own page fetches (`in_bulk`) also leave a host alone once it has
refused several in a row: for 15 minutes, twice as long each time it goes on,
or as long as its `Retry-After` asks. A fetch a person asked for is never held
back this way.

A fetch a person waits on, from a site that may be slow, may ask for one more
try (`retry`): after a timeout, a network failure or a server error (5xx), it
is made again `RETRY_DELAY` later, unless the site asks to wait longer. A feed
poll never asks: its own backoff tries again later.

The SSRF guard refuses private and local addresses, with no allowlist. A host is
resolved once, every address is checked, and the connection goes to a checked
address while TLS and the Host header keep the hostname, so DNS rebinding between
the check and the connection can't happen. Each redirect is a new request and is
checked the same way. Behind a proxy, which resolves the host itself, only the
hostname is checked.
"""

import asyncio
import codecs
import functools
import hashlib
import ipaddress
import os
import platform
import re
import socket
import ssl
import time
from collections import Counter
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import Enum
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import httpcore2
import httpx2
from httpcore2._backends.anyio import AnyIOBackend
from httpx2._utils import get_environment_proxies

from feedora.core.version import VERSION

# The address tells a site's owner what asks for their pages.
USER_AGENT = f"Feedora/{VERSION} ({platform.system()}; https://feedora.org)"
# The current stable Chrome on Windows, the most common browser: only its major
# version changes between releases. Updated with Feedora's own releases.
DEFAULT_FALLBACK_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    " (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
# What a browser sends with its User-Agent: a site may refuse a browser that
# names no language.
BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
# The sites always asked as a browser, subdomains included: they offer no feed.
# With them, the hosts of their short links, pictures and videos.
BROWSER_SITES = (
    "x.com",
    "twitter.com",
    "t.co",
    "twimg.com",
    "facebook.com",
    "fb.com",
    "fbcdn.net",
    "reddit.com",
    "redd.it",
    "redditmedia.com",
    "redditstatic.com",
)
# The answer of a site that refuses Feedora's identity.
REFUSED = frozenset({403})
# The same for a site never read before, where a 429 can't be a rate reached.
REFUSED_AT_FIRST = frozenset({403, 429})
CONNECT_TIMEOUT = 10.0
# From the first byte sent to the last byte of the body, waiting for a slot
# excluded. For a download, the longest wait for each read.
TOTAL_TIMEOUT = 30.0
# The slowest a download may be on average, in bytes per second.
MIN_DOWNLOAD_RATE = 50 * 1024
MAX_REDIRECTS = 5
MAX_CONCURRENT = 8
MAX_PER_HOST = 2
# Between the starts of two requests to one host, in seconds.
HOST_INTERVAL = 1.0
# The sites whose terms ask for one request at a time over all their hosts, and
# for more between two starts, in seconds: https://info.arxiv.org/help/api/tou.html
SLOW_SITES = {"arxiv.org": 3.0}
# The answers by which a host refuses a page it would give a reader: a bot
# check, a rate limit or an overload.
REFUSALS = frozenset({401, 403, 406, 429, 503})
# In-bulk fetches refused in a row before the host is left alone.
REFUSALS_BEFORE_PAUSE = 3
# How long it is left alone the first time, doubled each time it refuses
# again, up to MAX_PAUSE; a success ends the count.
PAUSE = 15 * 60.0
MAX_PAUSE = 12 * 60 * 60.0
MB = 1024 * 1024
# Before the one more try a `retry` fetch makes, in seconds.
RETRY_DELAY = 2.0


class Purpose(Enum):
    """What a fetch is for, which sets its body cap."""

    FEED = "feed"
    PAGE = "page"
    ICON = "icon"
    PICTURE = "picture"


BODY_CAPS = {
    Purpose.FEED: 10 * MB,
    Purpose.PAGE: 5 * MB,
    Purpose.ICON: 100 * 1024,
    Purpose.PICTURE: 5 * MB,
}


class FetchError(Exception):
    """The fetch failed: network, timeout, too many redirects or a limit."""


class BodyTooLarge(FetchError):
    pass


class UnsupportedContentType(FetchError):
    pass


class BlockedAddress(FetchError):
    """The URL leads to a private or local address."""


class Unreachable(FetchError):
    """No answer came: a timeout or a network failure, which may not last."""


class HostPaused(FetchError):
    """Not asked: the host refused several fetches in a row and is left alone
    for now, `delay` more."""

    def __init__(self, host: str, delay: timedelta) -> None:
        super().__init__(f"{host} refused several requests: left alone for now")
        self.delay = delay


@dataclass(frozen=True)
class Fetched:
    url: str
    """The final URL, after redirects."""
    status: int
    headers: httpx2.Headers
    body: bytes
    """Read only for 2xx responses; empty for the others and for a PDF. A page
    over its cap is cut at it."""
    pdf: bool = False
    """A page that is a PDF document: its body is not downloaded."""
    moved_to: str | None = None
    """Where the permanent redirects (301, 308) at the start of the chain led,
    or None when the first answer was no permanent redirect. A temporary one
    (302, 303, 307) ends the part that counts."""
    as_browser: bool = False
    """Whether the answer was given to the browser identity."""
    temporary: bool = False
    """Whether a temporary redirect led to it: it speaks for another address
    than the one asked for."""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def markup(self) -> str | bytes:
        """A page's body for the parser: as text when its byte-order mark or
        its header tells the encoding, else the bytes, whose encoding the
        parser detects. Valid UTF-8 is that, whatever the header: servers send
        a default of their own."""
        if self.body.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return self.body.decode("utf-16", "replace")
        content_type = self.headers.get("Content-Type", "")
        declared = _CHARSET.search(content_type)
        try:
            name = codecs.lookup(declared[1]).name if declared else ""
            if not _PAGE_ENCODING.fullmatch(name):
                return self.body
            if name not in _LIKE_ASCII:
                try:
                    self.body.decode()
                except UnicodeDecodeError:
                    pass
                else:
                    return self.body
            return self.body.decode(_READ_AS.get(name, name))
        except (LookupError, UnicodeDecodeError):
            return self.body


_CHARSET = re.compile(r"charset=\s*[\"']?([\w.:-]+)", re.ASCII | re.IGNORECASE)
# The encodings browsers read besides UTF-8, by their Python names: others,
# such as Punycode, are no page's and may take minutes to decode.
_PAGE_ENCODING = re.compile(
    r"ascii|iso8859-\d+|cp125\d|cp866|cp874|cp932|cp949|koi8-[ru]|mac-\w+"
    r"|tis-620|gbk|gb2312|gb18030|big5|euc_jp|euc_kr|shift_jis|iso2022_jp|utf-16(-[lb]e)?"
)
# Those whose text can also be valid UTF-8, which then says nothing.
_LIKE_ASCII = frozenset({"iso2022_jp", "utf-16", "utf-16-le", "utf-16-be"})
# The larger encoding browsers read some of them as.
_READ_AS = {
    "ascii": "cp1252",
    "iso8859-1": "cp1252",
    "iso8859-9": "cp1254",
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "shift_jis": "cp932",
    "euc_kr": "cp949",
}


class Fetcher:
    """`fallback_user_agent` is the browser identity, None to never use one."""

    def __init__(
        self,
        transport: httpx2.AsyncBaseTransport | None = None,
        fallback_user_agent: str | None = DEFAULT_FALLBACK_USER_AGENT,
        allow_loopback: bool = False,
    ) -> None:
        """`allow_loopback`: only for the end-to-end tests (FEEDORA_TEST_LOOPBACK)."""
        self._fallback_user_agent = fallback_user_agent
        # With a transport given (tests), proxies are not used.
        mounts = None
        if transport is None:
            transport = PinnedTransport(allow_loopback=allow_loopback)
            # Hosts in NO_PROXY map to None: the client then uses `transport`.
            mounts = {
                pattern: None
                if proxy is None
                else _HostnameChecked(
                    httpx2.AsyncHTTPTransport(proxy=proxy, verify=tls_context())
                )
                for pattern, proxy in get_environment_proxies().items()
            }
        self._client = httpx2.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx2.Timeout(TOTAL_TIMEOUT, connect=CONNECT_TIMEOUT),
            # Followed by `_following`, which never reads a redirect's body.
            follow_redirects=False,
            # Sites can't track the reader across fetches.
            cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])),
            trust_env=True,
            transport=transport,
            mounts=mounts,
        )
        self._limiter = _Limiter()
        self._refusals: dict[str, _Refusals] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(
        self,
        url: str,
        purpose: Purpose,
        headers: Mapping[str, str] | None = None,
        *,
        as_browser: bool = False,
        or_browser: frozenset[int] = frozenset(),
        in_bulk: bool = False,
        retry: bool = False,
    ) -> Fetched:
        """GETs `url`. Any status is returned; only a failure to get one raises.

        `retry` makes it once more, `RETRY_DELAY` later, after a timeout, a
        network failure or a 5xx answer whose `Retry-After` asks no longer wait;
        the second outcome is the one given.
        It is for a fetch a person waits on, never `in_bulk`, whose refusals
        it would count twice.

        `in_bulk` is for a fetch a loop makes among many to the same host: it
        raises HostPaused without a request while the host is left alone, and
        its answer counts toward that.

        `as_browser` sends the browser identity. `or_browser` names the statuses
        after which the fetch is tried once more as a browser: that answer is
        returned when it is a success, marked `as_browser`, else the first one.
        Without a browser identity, both are ignored."""
        if retry and in_bulk:
            raise ValueError("A fetch in bulk is never retried")
        args = (url, purpose, headers, as_browser, or_browser, in_bulk)
        if not retry:
            return await self._fetch_counted(*args)
        try:
            fetched = await self._fetch_counted(*args)
        except Unreachable:
            pass
        else:
            asked = retry_after(fetched.headers, datetime.now(UTC))
            if fetched.status < 500 or (
                asked is not None and asked.total_seconds() > RETRY_DELAY
            ):
                return fetched
        await asyncio.sleep(RETRY_DELAY)
        return await self._fetch_counted(*args)

    async def download(self, url: str, path: Path, cap: int) -> str:
        """Streams the body of `url` into a new file at `path`, and returns its
        SHA-256 in hex. A file already there is replaced.

        It is for a large file, such as a model: each read may take
        TOTAL_TIMEOUT, and the whole download as long as MIN_DOWNLOAD_RATE
        allows for `cap` bytes, so a server that trickles can't hold it for
        good. The file is synced to disk before it is closed. A status other
        than 2xx, or a body over `cap` bytes, raises FetchError; a full disk,
        OSError. After a failure the file may be partial: the caller removes it.
        Redirects are followed, with the SSRF guard on every hop."""
        try:
            parsed = httpx2.URL(url)
        except httpx2.InvalidURL as error:
            raise FetchError(f"Invalid URL: {error}") from error
        if parsed.scheme not in ("http", "https"):
            raise FetchError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
        deadline = TOTAL_TIMEOUT + cap / MIN_DOWNLOAD_RATE
        async with self._limiter.slot(parsed.host):
            try:
                async with (
                    asyncio.timeout(deadline),
                    self._following(url, None) as (response, *_),
                ):
                    return await _save(response, path, cap)
            except TimeoutError as error:
                raise Unreachable(f"Not downloaded in {deadline:.0f} s") from error
            except httpx2.TransportError as error:
                raise Unreachable(str(error) or type(error).__name__) from error
            except httpx2.HTTPError as error:
                raise FetchError(str(error) or type(error).__name__) from error

    async def _fetch_counted(
        self,
        url: str,
        purpose: Purpose,
        headers: Mapping[str, str] | None,
        as_browser: bool,
        or_browser: frozenset[int],
        in_bulk: bool,
    ) -> Fetched:
        """`fetch` without its retry."""
        if not in_bulk:
            return await self._fetch_as(url, purpose, headers, as_browser, or_browser)
        try:
            host = httpx2.URL(url).host
        except httpx2.InvalidURL as error:
            raise FetchError(f"Invalid URL: {error}") from error
        self._refuse_paused(host)
        fetched = await self._fetch_as(url, purpose, headers, as_browser, or_browser)
        self._note(host, fetched)
        return fetched

    async def post_json(
        self,
        url: str,
        payload: object,
        headers: Mapping[str, str] | None = None,
        *,
        in_bulk: bool = False,
    ) -> Fetched:
        """POSTs `payload` as JSON to `url`, an API's address. Any status is
        returned, a redirect's too, as it is not followed; the body is read
        as a feed's (`Purpose.FEED`: any type, its cap). `in_bulk` as for
        `fetch`, but only an error status counts: an API may refuse within a
        success, which the caller then tells (`refused`)."""
        host = _host_of(url)
        if in_bulk:
            self._refuse_paused(host)
        async with self._limiter.slot(host), _mapped_errors():
            request = self._client.build_request(
                "POST", url, headers=headers, json=payload
            )
            response = await self._client.send(request, stream=True)
            try:
                fetched = await _read(response, Purpose.FEED)
            finally:
                await response.aclose()
        if in_bulk and fetched.status >= 400:
            self._note(host, fetched)
        return fetched

    def refused(self, url: str) -> None:
        """Counts a refusal that the answer's status doesn't tell, such as a
        bot check served as a success, toward leaving `url`'s host alone, as
        an in-bulk refusal is counted."""
        self._count_refusal(_host_of(url), None)

    def _refuse_paused(self, host: str) -> None:
        """Raises HostPaused while the host is left alone."""
        state = self._refusals.get(host)
        if state is not None and (left := state.until - self._limiter.now()) > 0:
            raise HostPaused(host, timedelta(seconds=left))

    def _note(self, host: str, fetched: Fetched) -> None:
        """Counts an in-bulk answer: the host is left alone after
        REFUSALS_BEFORE_PAUSE refusals in a row, and a success forgets them."""
        if 200 <= fetched.status < 400:
            self._refusals.pop(host, None)
            return
        if fetched.status not in REFUSALS:
            if host in self._refusals:
                self._refusals[host].count = 0
            return
        self._count_refusal(host, retry_after(fetched.headers, datetime.now(UTC)))

    def _count_refusal(self, host: str, asked: timedelta | None) -> None:
        state = self._refusals.setdefault(host, _Refusals())
        state.count += 1
        if state.count < REFUSALS_BEFORE_PAUSE:
            return
        if asked is not None:
            delay = asked.total_seconds()
        else:
            delay = PAUSE * 2**state.pauses
        state.count = 0
        state.pauses += 1
        state.until = self._limiter.now() + min(max(delay, PAUSE), MAX_PAUSE)

    async def _fetch_as(
        self,
        url: str,
        purpose: Purpose,
        headers: Mapping[str, str] | None,
        as_browser: bool,
        or_browser: frozenset[int],
    ) -> Fetched:
        browser = self._browser_headers(headers)
        if browser is None:
            return await self._fetch_once(url, purpose, headers)
        if as_browser or _of_browser_site(url):
            fetched = await self._fetch_once(url, purpose, browser)
            return replace(fetched, as_browser=True)
        fetched = await self._fetch_once(url, purpose, headers)
        if fetched.status not in or_browser:
            return fetched
        try:
            again = await self._fetch_once(url, purpose, browser)
        except FetchError:
            return fetched
        if again.ok or again.status == 304:
            return replace(again, as_browser=True)
        return fetched

    def _browser_headers(
        self, headers: Mapping[str, str] | None
    ) -> dict[str, str] | None:
        if self._fallback_user_agent is None:
            return None
        return {
            **(headers or {}),
            **BROWSER_HEADERS,
            "User-Agent": self._fallback_user_agent,
        }

    async def _fetch_once(
        self, url: str, purpose: Purpose, headers: Mapping[str, str] | None
    ) -> Fetched:
        async with self._limiter.slot(_host_of(url)), _mapped_errors():
            return await self._fetch(url, purpose, headers)

    async def _fetch(
        self, url: str, purpose: Purpose, headers: Mapping[str, str] | None
    ) -> Fetched:
        async with self._following(url, headers) as (response, moved_to, temporary):
            fetched = await _read(response, purpose)
            return replace(fetched, moved_to=moved_to, temporary=temporary)

    @asynccontextmanager
    async def _following(
        self, url: str, headers: Mapping[str, str] | None
    ) -> AsyncGenerator[tuple[httpx2.Response, str | None, bool]]:
        """The answer at the end of `url`'s redirects, its body not read yet,
        where the permanent redirects at the start of the chain led, and
        whether a temporary one followed. A permanent one is followed without
        the validators: they are the old address's, and the new one may give
        the same ones to another content, which a 304 would then hide."""
        request = self._client.build_request("GET", url, headers=headers)
        moved_to, permanent = None, True
        # The cookies set along this fetch's redirects, sent back within it: a
        # site that sets one and redirects loops without it. None outlives the
        # fetch, so no site can follow the reader from one to the next.
        cookies = httpx2.Cookies()
        for _ in range(MAX_REDIRECTS + 1):
            response = await self._client.send(request, stream=True)
            try:
                if response.next_request is None:
                    yield response, moved_to, not permanent
                    return
                cookies.extract_cookies(response)
                request = response.next_request
                if _of_browser_site(str(request.url)):
                    request.headers.update(self._browser_headers(None) or {})
                cookies.set_cookie_header(request)
                permanent = permanent and response.status_code in (301, 308)
                if permanent:
                    moved_to = str(request.url)
                    if "Authorization" in request.headers:
                        # The same host, over https for one: it still asks for
                        # the address's user and password.
                        moved_to = _with_login_of(url, moved_to)
                    for validator in ("If-None-Match", "If-Modified-Since"):
                        request.headers.pop(validator, None)
            finally:
                await response.aclose()
        raise FetchError(f"More than {MAX_REDIRECTS} redirects")


def retry_after(headers: Mapping[str, str], now: datetime) -> timedelta | None:
    """How long a refusal's `Retry-After` asks to wait, in seconds or as a
    date; None when it asks nothing that can be read."""
    asked = headers.get("Retry-After", "").strip()
    if re.fullmatch(r"[0-9]+", asked):
        # Past any wait Feedora keeps, however many digits it has.
        return timedelta(seconds=min(int(asked[:7]), 10**6))
    try:
        at = parsedate_to_datetime(asked)
    except (TypeError, ValueError):
        return None
    if at.tzinfo is None:  # "-0000": UTC, as HTTP dates are
        at = at.replace(tzinfo=UTC)
    return max(at - now, timedelta())


def _of_browser_site(url: str) -> bool:
    host = _host_of(url).rstrip(".")
    return any(host == site or host.endswith("." + site) for site in BROWSER_SITES)


def _slow_site(host: str) -> str | None:
    """The one of SLOW_SITES that `host` is on."""
    host = host.lower().rstrip(".")
    return next((s for s in SLOW_SITES if host == s or host.endswith("." + s)), None)


def _host_of(url: str) -> str:
    """The host of an http(s) `url`; FetchError for any other. The network
    transport refuses other schemes too, on redirects as well."""
    try:
        parsed = httpx2.URL(url)
    except httpx2.InvalidURL as error:
        raise FetchError(f"Invalid URL: {error}") from error
    if parsed.scheme not in ("http", "https"):
        raise FetchError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
    return parsed.host


@asynccontextmanager
async def _mapped_errors() -> AsyncGenerator[None]:
    """One request, given TOTAL_TIMEOUT whole, its failures as FetchError."""
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT):
            yield
    except TimeoutError as error:
        raise Unreachable(f"No complete response in {TOTAL_TIMEOUT:g} s") from error
    except httpx2.TransportError as error:
        raise Unreachable(str(error) or type(error).__name__) from error
    except httpx2.HTTPError as error:
        raise FetchError(str(error) or type(error).__name__) from error


async def _read(response: httpx2.Response, purpose: Purpose) -> Fetched:
    fetched = Fetched(
        url=str(response.url),
        status=response.status_code,
        headers=response.headers,
        body=b"",
    )
    if not response.is_success:
        return fetched
    if response.status_code == 206 and not _is_whole(response.headers):
        raise FetchError("The site sent only a part of what was asked")
    if purpose is Purpose.PAGE:
        media_type = _media_type(response.headers)
        if media_type == "application/pdf":
            return replace(fetched, pdf=True)
        if not _is_page_type(media_type):
            raise UnsupportedContentType(
                f"Unsupported content type: {media_type or 'none'}"
            )
    cap = BODY_CAPS[purpose]
    # A page over its cap is read up to it: its article comes long before, and
    # what follows is scripts and data. A feed or an icon cut short is broken.
    cut = purpose is Purpose.PAGE
    declared = response.headers.get("Content-Length", "")
    if declared.isascii() and declared.isdigit() and int(declared) > cap and not cut:
        raise BodyTooLarge(f"Body over {cap} bytes (declared {declared})")
    # Counted after decompression, so a small compressed bomb is caught too.
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > cap:
            if not cut:
                raise BodyTooLarge(f"Body over {cap} bytes")
            chunks.append(chunk[: len(chunk) - (size - cap)])
            break
        chunks.append(chunk)
    return replace(fetched, body=b"".join(chunks))


def _is_whole(headers: httpx2.Headers) -> bool:
    """Whether a 206, which Feedora never asks for, holds the whole body all
    the same."""
    sent = re.fullmatch(
        r"bytes 0-([0-9]{1,18})/([0-9]{1,18})", headers.get("Content-Range", "").strip()
    )
    return sent is not None and int(sent[1]) + 1 == int(sent[2])


async def _save(response: httpx2.Response, path: Path, cap: int) -> str:
    if not response.is_success:
        raise FetchError(f"HTTP {response.status_code}")
    declared = response.headers.get("Content-Length", "")
    if declared.isascii() and declared.isdigit() and int(declared) > cap:
        raise BodyTooLarge(f"Body over {cap} bytes (declared {declared})")
    digest, size = hashlib.sha256(), 0
    with path.open("wb") as file:
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > cap:
                raise BodyTooLarge(f"Body over {cap} bytes")
            digest.update(chunk)
            file.write(chunk)
        # Renamed whole by the caller: after a power cut it must not be short.
        file.flush()
        os.fsync(file.fileno())
    return digest.hexdigest()


def _media_type(headers: httpx2.Headers) -> str:
    return headers.get("Content-Type", "").partition(";")[0].strip().lower()


def _is_page_type(media_type: str) -> bool:
    return (
        media_type.startswith("text/")
        or media_type in ("application/xml", "application/json")
        or media_type.endswith(("+xml", "+json"))
    )


Resolver = Callable[[str, int], Awaitable[list[str]]]

# DNS64 maps IPv4 addresses into this prefix on IPv6-only networks. A network's
# own NAT64 prefix can't be recognized.
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def blocked_reason(address: str) -> str | None:
    """Why an IP address is refused, or None when it is public."""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.is_multicast:
        return "multicast"
    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link-local"
    if ip.is_unspecified:
        return "unspecified"
    if ip.is_reserved:
        return "reserved"
    # Deprecated, but Python counts it as global.
    if not ip.is_global or (isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local):
        # Private networks, shared address space, documentation and the like.
        return "private"
    return None


async def check_public_url(url: str) -> str:
    """The SSRF guard for an address something other than this module opens,
    such as the signed-in browser: an http(s) URL, without a user name, a
    backslash or a percent-escaped host (which browsers read differently),
    whose host resolves to public addresses only. It always resolves: what
    opens it may not use Feedora's outbound proxy. Returns the URL as
    checked, to open that string rather than the one given. Raises
    BlockedAddress, or Unreachable when it can't be resolved."""
    if "\\" in url:
        raise BlockedAddress("Not a web address")
    try:
        parts = httpx2.URL(url)
    except httpx2.InvalidURL as error:
        raise BlockedAddress("Not a web address") from error
    host = parts.host
    if parts.scheme not in ("http", "https") or not host or parts.userinfo:
        raise BlockedAddress("Not a web address")
    # A browser decodes a percent-escaped host (`%6c%6focalhost`) before it
    # reads it: only plain names and IP literals are opened.
    raw = parts.raw_host.decode("ascii", "replace")
    if not _PLAIN_HOST.fullmatch(raw) and not _is_ip(host):
        raise BlockedAddress("Not a web address")
    await public_addresses(host, parts.port or (443 if parts.scheme == "https" else 80))
    return str(parts)


async def public_addresses(host: str, port: int) -> list[str]:
    """The SSRF guard for a host something other than the fetcher connects to,
    such as a mail server: its addresses, resolved once, each one public.
    Connect to one of them, not to the name, which could resolve elsewhere
    the next time. Raises BlockedAddress, or Unreachable when it can't be
    resolved."""
    _check_hostname(host)
    try:
        addresses = await _resolve(host, port)
    except (OSError, UnicodeError) as error:
        raise Unreachable(f"{host} couldn't be resolved") from error
    for address in addresses:
        _check_address(host, address)
    return addresses


_PLAIN_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*\.?", re.I)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _check_address(host: str, address: str) -> None:
    if reason := blocked_reason(address):
        # The address a name resolved to; an address typed as one is named once.
        resolved = "" if address == host else f" ({address})"
        raise BlockedAddress(f"{host} is a {reason} address{resolved}")


def _check_hostname(host: str) -> None:
    """The check that needs no DNS: IP literals, localhost and numeric IP forms."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        name = host.rstrip(".").lower()
        if name == "localhost" or name.endswith(".localhost"):
            raise BlockedAddress(f"{host} is a loopback address") from None
        # No top-level domain is numeric, so this is an IP in another form
        # (2130706433, 0x7f.1), which resolvers would accept.
        last = name.rpartition(".")[2]
        if last.isdigit() or last.startswith("0x"):
            raise BlockedAddress(f"{host} is a numeric address") from None
    else:
        _check_address(host, host)


async def _resolve(host: str, port: int) -> list[str]:
    # AI_ADDRCONFIG: no IPv6 addresses on a host without IPv6, and the reverse.
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, flags=socket.AI_ADDRCONFIG
    )
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


class _PinnedBackend(httpcore2.AsyncNetworkBackend):
    """Resolves once, checks every address, then connects to a checked one."""

    def __init__(
        self,
        resolve: Resolver,
        network: httpcore2.AsyncNetworkBackend,
        allow_loopback: bool = False,
    ):
        self._resolve = resolve
        self._network = network
        self._allow_loopback = allow_loopback

    def _loopback_allowed(self, address: str) -> bool:
        """A loopback address (127.0.0.0/8, ::1), for the end-to-end tests only:
        never `localhost` by name, nor any other private or local range."""
        if not self._allow_loopback:
            return False
        try:
            return ipaddress.ip_address(address).is_loopback
        except ValueError:
            return False

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore2.SOCKET_OPTION] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        if not self._loopback_allowed(host):
            _check_hostname(host)
        # One connect timeout covers the lookup and every attempt.
        try:
            async with asyncio.timeout(timeout):
                return await self._connect(host, port, local_address, socket_options)
        except TimeoutError:
            raise httpcore2.ConnectTimeout(f"Connecting to {host} timed out") from None

    async def _connect(
        self,
        host: str,
        port: int,
        local_address: str | None,
        socket_options: Iterable[httpcore2.SOCKET_OPTION] | None,
    ) -> httpcore2.AsyncNetworkStream:
        try:
            addresses = await self._resolve(host, port)
        # UnicodeError: a name the IDNA codec refuses (empty or too long label).
        except (OSError, UnicodeError) as error:
            raise httpcore2.ConnectError(f"Could not resolve {host}: {error}") from None
        if not addresses:
            raise httpcore2.ConnectError(f"Could not resolve {host}")
        # One bad address refuses the host, whichever one would be used.
        for address in addresses:
            if not self._loopback_allowed(address):
                _check_address(host, address)
        failure = None
        for address in addresses:
            try:
                return await self._network.connect_tcp(
                    address,
                    port,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except httpcore2.ConnectError as error:
                failure = error
        assert failure is not None
        raise failure

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore2.SOCKET_OPTION] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        raise httpcore2.ConnectError("Unix sockets are not fetched")

    async def sleep(self, seconds: float) -> None:
        await self._network.sleep(seconds)


@functools.cache
def tls_context() -> ssl.SSLContext:
    """The trusted certificates and TLS settings, loaded once for every client:
    each load reads the whole CA bundle (a few milliseconds and its memory).
    httpcore sets its ALPN protocols on every connection: harmless while no
    client asks for HTTP/2, but one that does would change them for all."""
    return httpx2.create_ssl_context()


class PinnedTransport(httpx2.AsyncHTTPTransport):
    """The direct transport, with connections made through `_PinnedBackend`."""

    def __init__(
        self,
        resolve: Resolver = _resolve,
        network: httpcore2.AsyncNetworkBackend | None = None,
        allow_loopback: bool = False,
    ) -> None:
        super().__init__(verify=tls_context())
        # The parent's default pool settings, with the guarded network backend.
        # (`httpcore2.AnyIOBackend` is the same class, but typed as a fallback stub.)
        limits = httpx2.Limits(max_connections=100, max_keepalive_connections=20)
        self._pool = httpcore2.AsyncConnectionPool(
            ssl_context=tls_context(),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=_PinnedBackend(
                resolve, network or AnyIOBackend(), allow_loopback
            ),
        )


class _HostnameChecked(httpx2.AsyncBaseTransport):
    """A proxy transport: the proxy resolves the host, so only its name is checked."""

    def __init__(self, transport: httpx2.AsyncBaseTransport) -> None:
        self._transport = transport

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        _check_hostname(request.url.host)
        return await self._transport.handle_async_request(request)

    async def aclose(self) -> None:
        await self._transport.aclose()


def same_site(url: str, other: str) -> bool:
    """Whether two URLs are on one site: the same host, `www.` aside, or one a
    subdomain of the other, as `feeds.example.com` is of `example.com`. Two
    subdomains of one domain are not: no list tells a domain from a shared
    suffix such as `co.uk`."""
    try:
        hosts = [
            (httpx2.URL(u).host or "").lower().removeprefix("www.")
            for u in (url, other)
        ]
    except httpx2.InvalidURL:
        return False
    [a, b] = hosts
    if not a or not b:
        return False
    return a == b or a.endswith(f".{b}") or b.endswith(f".{a}")


MASK = "***"


def _is_secret(name: str) -> bool:
    """Whether a query parameter name looks like it holds a secret: one of its
    words (split on punctuation, case kept for camelCase) is or ends like one."""
    words = re.findall(
        r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", unquote(name.replace("+", " "))
    )
    for word in (w.lower() for w in words):
        if word in ("key", "auth", "sig") or word.startswith("sig"):
            return True
        if word.endswith(("token", "secret", "password", "apikey")):
            return True
    return False


def link_base(url: str) -> str:
    """`url` without its user and password, to resolve the links of what it
    answered: a relative link would take them otherwise, and an article's
    address would carry the source's password. Split as `urljoin` splits."""
    try:
        parts = urlsplit(url)
    except ValueError:  # such as a broken IPv6 address
        return url
    if "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


def _with_login_of(url: str, to: str) -> str:
    """`to` with the user and password of `url`, unless it has its own."""
    login, at, _ = urlsplit(url).netloc.rpartition("@")
    parts = urlsplit(to)
    if not at or "@" in parts.netloc:
        return to
    return urlunsplit(parts._replace(netloc=f"{login}@{parts.netloc}"))


def mask_url(url: str) -> str:
    """`url` fit for logs and display: userinfo and the values of secret-looking
    query parameters hidden. The rest of the URL is kept as written."""
    scheme, sep, after = url.partition("//")
    if sep:
        # The authority runs to the first "/": a "#" or "?" in a password stays
        # in. The host, after the last "@", ends at a "?" or "#" too, as in a
        # query with no path.
        authority, slash, after = after.partition("/")
        _, at, host = authority.rpartition("@")
        if end := re.search(r"[?#]", host):
            after = f"{host[end.start() :]}{slash}{after}"
            host, slash = host[: end.start()], ""
        authority = f"{MASK}@{host}" if at else host
        scheme = f"{scheme}{sep}{authority}{slash}"
    else:
        # No authority, as in a URL written without its scheme.
        scheme, after = "", scheme
    rest, hash_, fragment = after.partition("#")
    path, question, query = rest.partition("?")
    if query:
        parts = []
        for part in query.split("&"):
            name, equals, value = part.partition("=")
            if value and _is_secret(name):
                value = MASK
            parts.append(f"{name}{equals}{value}")
        query = "&".join(parts)
    return f"{scheme}{path}{question}{query}{hash_}{fragment}"


def log_url(url: str) -> str:
    """`url` fit for a log line, which people paste in public reports: as
    `mask_url`, with every query value hidden, since no name tells them all
    (`?code=`, `?ticket=`), and no fragment."""
    address, question, query = mask_url(url).partition("#")[0].partition("?")
    parts = []
    for part in query.split("&") if query else ():
        name, equals, value = part.partition("=")
        parts.append(f"{name}{equals}{value and MASK}" if equals else MASK)
    return f"{address}{question}{'&'.join(parts)}"


@dataclass
class _Refusals:
    """A host's in-bulk refusals: those in a row, how many times it was left
    alone since it last answered, and until when it is, on the limiter's clock."""

    count: int = 0
    pauses: int = 0
    until: float = 0.0


def spread[T](waiting: list[tuple[T, str]], limit: int) -> list[tuple[T, str]]:
    """At most `limit` of the waiting things to fetch, each with its URL, in
    their order, with no more of one host than are asked at once: the others of
    that host would only wait behind them, and hold the pass with them."""
    taken: Counter[str] = Counter()
    chosen = []
    for thing, url in waiting:
        host = (urlsplit(url).hostname or "").lower()
        if taken[host] < MAX_PER_HOST:
            taken[host] += 1
            chosen.append((thing, url))
    return chosen[:limit]


class _Limiter:
    """At most MAX_CONCURRENT fetches overall and MAX_PER_HOST per host, whose
    starts are HOST_INTERVAL apart; the hosts of one of SLOW_SITES count as one,
    asked once at a time at its pace. A fetch counts against the host it starts
    at, wherever its redirects lead."""

    def __init__(self) -> None:
        self._overall = asyncio.Semaphore(MAX_CONCURRENT)
        self._hosts: dict[str, tuple[asyncio.Semaphore, int]] = {}
        # When each host may next be asked; hosts not asked lately have none.
        self._next: dict[str, float] = {}
        # The clock and the wait, which tests replace.
        self.now: Callable[[], float] = time.monotonic
        self.sleep: Callable[[float], Awaitable[object]] = asyncio.sleep

    async def _turn(self, host: str) -> None:
        """Waits for the host's turn, and books the next one."""
        if HOST_INTERVAL <= 0:
            return
        now = self.now()
        if len(self._next) > 1024:
            self._next = {h: at for h, at in self._next.items() if at > now}
        at = max(now, self._next.get(host, now))
        self._next[host] = at + SLOW_SITES.get(host, HOST_INTERVAL)
        if at > now:
            await self.sleep(at - now)

    @asynccontextmanager
    async def slot(self, host: str) -> AsyncGenerator[None]:
        host = _slow_site(host) or host
        semaphore, users = self._hosts.get(host, (None, 0))
        semaphore = semaphore or asyncio.Semaphore(
            1 if host in SLOW_SITES else MAX_PER_HOST
        )
        self._hosts[host] = (semaphore, users + 1)
        try:
            # The host first, so a fetch queued behind its host, or waiting for
            # its turn, holds no overall slot.
            async with semaphore:
                await self._turn(host)
                async with self._overall:
                    yield
        finally:
            semaphore, users = self._hosts[host]
            if users == 1:
                del self._hosts[host]
            else:
                self._hosts[host] = (semaphore, users - 1)
