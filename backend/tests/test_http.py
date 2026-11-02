import asyncio
import gzip
import platform
from importlib.metadata import version

import httpx2
import pytest

from feedora.core import http
from feedora.core.http import (
    BODY_CAPS,
    BodyTooLarge,
    Fetcher,
    FetchError,
    Purpose,
    UnsupportedContentType,
)


def fetch(handler, url="https://feed.example.com/feed", purpose=Purpose.FEED, **kw):
    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        try:
            return await fetcher.fetch(url, purpose, **kw)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


def stream(*chunks: bytes, delay: float = 0.0):
    """A response body that arrives in chunks, like one read from the network."""

    async def body():
        for chunk in chunks:
            await asyncio.sleep(delay)
            yield chunk

    return body()


def test_sends_the_user_agent_and_given_headers():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx2.Response(200, text="<rss/>")

    fetched = fetch(handler, headers={"If-None-Match": '"v1"'})

    assert seen["user-agent"] == f"Feedora/{version('feedora')} ({platform.system()})"
    assert seen["if-none-match"] == '"v1"'
    assert (fetched.status, fetched.body, fetched.pdf) == (200, b"<rss/>", False)


def test_returns_other_statuses_without_their_body():
    def handler(request):
        return httpx2.Response(
            304, headers={"ETag": '"v1"'}, content=stream(b"x" * 100)
        )

    fetched = fetch(handler)

    assert (fetched.status, fetched.headers["ETag"], fetched.body) == (304, '"v1"', b"")


def test_timeouts():
    fetcher = Fetcher()
    timeout = fetcher._client.timeout
    asyncio.run(fetcher.aclose())

    assert (timeout.connect, timeout.read, timeout.write, timeout.pool) == (
        10,
        30,
        30,
        30,
    )


def test_a_slow_body_times_out_as_a_whole(monkeypatch):
    monkeypatch.setattr(http, "TOTAL_TIMEOUT", 0.2)

    # Each chunk is quick, the whole body is not.
    def handler(request):
        return httpx2.Response(200, content=stream(*[b"x"] * 10, delay=0.05))

    with pytest.raises(FetchError, match=r"No complete response in 0.2 s"):
        fetch(handler)


def redirects(count: int):
    def handler(request):
        hop = int(request.url.params.get("hop", 0))
        if hop < count:
            return httpx2.Response(
                301, headers={"Location": f"https://feed.example.com/?hop={hop + 1}"}
            )
        return httpx2.Response(200, text="done")

    return handler


def test_follows_five_redirects():
    fetched = fetch(redirects(5))

    assert (fetched.url, fetched.body) == ("https://feed.example.com/?hop=5", b"done")


def test_never_reads_a_redirect_body():
    read = []

    async def body():
        read.append("redirect body")
        yield b"x" * (BODY_CAPS[Purpose.ICON] + 1)

    def handler(request):
        if request.url.path == "/old":
            return httpx2.Response(301, headers={"Location": "/new"}, content=body())
        return httpx2.Response(200, text="icon")

    fetched = fetch(handler, url="https://feed.example.com/old", purpose=Purpose.ICON)

    assert (fetched.url, fetched.body, read) == (
        "https://feed.example.com/new",
        b"icon",
        [],
    )


def test_keeps_no_cookies():
    cookies = []

    def handler(request):
        cookies.append(request.headers.get("cookie"))
        if request.url.path == "/login":
            return httpx2.Response(
                302, headers={"Location": "/", "Set-Cookie": "t=1; Path=/"}
            )
        return httpx2.Response(200, headers={"Set-Cookie": "u=2; Path=/"})

    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        try:
            await fetcher.fetch("https://feed.example.com/login", Purpose.FEED)
            await fetcher.fetch("https://feed.example.com/", Purpose.FEED)
        finally:
            await fetcher.aclose()

    asyncio.run(run())

    assert cookies == [None, None, None]


def test_refuses_a_sixth_redirect():
    with pytest.raises(FetchError, match="More than 5 redirects"):
        fetch(redirects(6))


@pytest.mark.parametrize("purpose", list(Purpose))
def test_body_up_to_the_cap(purpose):
    body = b"x" * BODY_CAPS[purpose]

    def handler(request):
        return httpx2.Response(
            200, headers={"Content-Type": "text/html"}, content=stream(body)
        )

    assert fetch(handler, purpose=purpose).body == body


@pytest.mark.parametrize("purpose", list(Purpose))
def test_streamed_body_over_the_cap_is_aborted(purpose):
    read = []

    def chunks():
        # Without Content-Length: the cap is found while reading.
        for _ in range(BODY_CAPS[purpose] // 1024 + 1):
            read.append(1)
            yield b"x" * 1024
        yield b"x"
        read.append("past the cap")

    async def body():
        for chunk in chunks():
            yield chunk

    def handler(request):
        return httpx2.Response(
            200, headers={"Content-Type": "text/html"}, content=body()
        )

    with pytest.raises(BodyTooLarge, match=f"Body over {BODY_CAPS[purpose]} bytes"):
        fetch(handler, purpose=purpose)
    assert "past the cap" not in read


def test_declared_length_over_the_cap_is_refused_before_reading():
    async def body():
        raise AssertionError("body read")
        yield b""

    def handler(request):
        return httpx2.Response(
            200,
            headers={"Content-Length": str(BODY_CAPS[Purpose.ICON] + 1)},
            content=body(),
        )

    with pytest.raises(BodyTooLarge, match=r"\(declared 102401\)"):
        fetch(handler, purpose=Purpose.ICON)


def test_cap_counts_decompressed_bytes():
    compressed = gzip.compress(b"x" * (BODY_CAPS[Purpose.ICON] + 1))

    def handler(request):
        return httpx2.Response(
            200, headers={"Content-Encoding": "gzip"}, content=compressed
        )

    assert len(compressed) < BODY_CAPS[Purpose.ICON]
    with pytest.raises(BodyTooLarge):
        fetch(handler, purpose=Purpose.ICON)


@pytest.mark.parametrize(
    "content_type",
    [
        "text/html; charset=utf-8",
        "TEXT/PLAIN",
        "application/xml",
        "application/xhtml+xml",
        "application/json",
        "application/ld+json",
    ],
)
def test_page_content_types_accepted(content_type):
    def handler(request):
        return httpx2.Response(200, headers={"Content-Type": content_type}, text="ok")

    assert fetch(handler, purpose=Purpose.PAGE).body == b"ok"


@pytest.mark.parametrize(
    ("content_type", "reported"),
    [
        ("image/png", "image/png"),
        ("application/octet-stream", "application/octet-stream"),
        ("", "none"),
    ],
)
def test_page_content_types_refused(content_type, reported):
    def handler(request):
        return httpx2.Response(200, headers={"Content-Type": content_type}, text="ok")

    with pytest.raises(
        UnsupportedContentType, match=f"Unsupported content type: {reported}"
    ):
        fetch(handler, purpose=Purpose.PAGE)


def test_pdf_page_is_reported_without_its_body():
    def handler(request):
        return httpx2.Response(
            200,
            headers={"Content-Type": "application/pdf"},
            content=stream(b"x" * (BODY_CAPS[Purpose.PAGE] + 1)),
        )

    fetched = fetch(handler, purpose=Purpose.PAGE)

    assert (fetched.pdf, fetched.body) == (True, b"")


def test_feeds_and_icons_take_any_content_type():
    def handler(request):
        return httpx2.Response(
            200, headers={"Content-Type": "application/octet-stream"}, text="ok"
        )

    assert fetch(handler, purpose=Purpose.FEED).body == b"ok"
    assert fetch(handler, purpose=Purpose.ICON).body == b"ok"


def test_network_errors_become_fetch_errors():
    def handler(request):
        raise httpx2.ConnectError("Connection refused")

    with pytest.raises(FetchError, match="Connection refused"):
        fetch(handler)


def test_only_http_and_https():
    with pytest.raises(FetchError, match="Unsupported URL scheme: file"):
        fetch(lambda request: httpx2.Response(200), url="file:///etc/passwd")


def test_invalid_url_is_a_fetch_error():
    with pytest.raises(FetchError, match="Invalid URL"):
        fetch(lambda request: httpx2.Response(200), url="https://exa mple.com:x/")


def test_concurrency_overall_and_per_host():
    active: dict[str, int] = {}
    peaks = {"overall": 0}

    async def handler(request):
        host = request.url.host
        active[host] = active.get(host, 0) + 1
        peaks[host] = max(peaks.get(host, 0), active[host])
        peaks["overall"] = max(peaks["overall"], sum(active.values()))
        await asyncio.sleep(0.02)
        active[host] -= 1
        return httpx2.Response(200, text="ok")

    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        urls = [f"https://busy.example.com/{n}" for n in range(6)]
        urls += [f"https://site{n}.example.com/" for n in range(12)]
        try:
            await asyncio.gather(*(fetcher.fetch(url, Purpose.FEED) for url in urls))
        finally:
            await fetcher.aclose()
        return fetcher._limiter._hosts

    hosts_left = asyncio.run(run())

    assert peaks["busy.example.com"] == 2
    assert peaks["overall"] == 8
    assert hosts_left == {}


def test_a_fetch_cancelled_while_queued_frees_its_host():
    release = asyncio.Event()

    async def handler(request):
        await release.wait()
        return httpx2.Response(200)

    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        url = "https://busy.example.com/"
        running = [
            asyncio.create_task(fetcher.fetch(url, Purpose.FEED)) for _ in range(2)
        ]
        queued = asyncio.create_task(fetcher.fetch(url, Purpose.FEED))
        await asyncio.sleep(0.01)
        queued.cancel()
        release.set()
        await asyncio.gather(*running)
        await fetcher.aclose()
        return queued.cancelled(), fetcher._limiter._hosts

    assert asyncio.run(run()) == (True, {})


def test_honors_proxy_environment(monkeypatch):
    # The lowercase forms win when both are set.
    for name in ("https_proxy", "http_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    monkeypatch.setenv("NO_PROXY", "direct.example.com")
    fetcher = Fetcher()
    client = fetcher._client

    def proxied(url: str) -> bool:
        return client._transport_for_url(httpx2.URL(url)) is not client._transport

    try:
        assert proxied("https://feed.example.com/")
        assert not proxied("https://direct.example.com/")
    finally:
        asyncio.run(fetcher.aclose())


def chain(*statuses: int):
    """Redirects with the given statuses, from /0 on, then the feed."""

    def handler(request):
        hop = int(request.url.path.strip("/"))
        if hop < len(statuses):
            location = f"https://feed.example.com/{hop + 1}"
            return httpx2.Response(statuses[hop], headers={"Location": location})
        return httpx2.Response(200, text="feed")

    return handler


@pytest.mark.parametrize(
    ("statuses", "moved_to"),
    [
        ((), None),
        ((301,), "https://feed.example.com/1"),
        ((308, 301), "https://feed.example.com/2"),
        ((301, 307, 301), "https://feed.example.com/1"),
        ((302, 301), None),
        ((303,), None),
    ],
)
def test_tells_where_the_permanent_redirects_led(statuses, moved_to):
    fetched = fetch(chain(*statuses), url="https://feed.example.com/0")

    assert fetched.moved_to == moved_to
    assert fetched.url == f"https://feed.example.com/{len(statuses)}"
