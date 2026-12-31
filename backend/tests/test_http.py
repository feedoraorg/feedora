# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import gzip
import hashlib
import platform
from datetime import UTC, datetime, timedelta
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
    link_base,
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

    assert (
        seen["user-agent"]
        == f"Feedora/{version('feedora')} ({platform.system()}; https://feedora.org)"
    )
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


def test_keeps_cookies_within_one_fetch_only():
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

    # The redirect's cookie goes with the request it leads to, and no further.
    assert cookies == [None, "t=1", None]


def test_a_site_that_sets_a_cookie_and_redirects_does_not_loop():
    def handler(request):
        if "seen=1" in request.headers.get("cookie", ""):
            return httpx2.Response(200, text="<p>The article</p>")
        return httpx2.Response(
            302, headers={"Location": str(request.url), "Set-Cookie": "seen=1"}
        )

    assert fetch(handler).body == b"<p>The article</p>"


def test_a_cookie_is_not_sent_to_another_site():
    cookies = {}

    def handler(request):
        cookies[request.url.host] = request.headers.get("cookie")
        if request.url.host == "feed.example.com":
            return httpx2.Response(
                302,
                headers={"Location": "https://other.example.org/", "Set-Cookie": "t=1"},
            )
        return httpx2.Response(200)

    fetch(handler)

    assert cookies == {"feed.example.com": None, "other.example.org": None}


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


@pytest.mark.parametrize("purpose", [Purpose.FEED, Purpose.ICON])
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


def test_a_page_over_the_cap_is_read_up_to_it():
    cap = BODY_CAPS[Purpose.PAGE]
    read = []

    async def body():
        yield b"<p>The article</p>"
        for _ in range(cap // 65536 + 1):
            yield b"x" * 65536
        read.append("past the cap")
        yield b"x"

    def handler(request):
        # Declared or not, the page is cut at the cap, not refused.
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/html", "Content-Length": str(cap * 2)},
            content=body(),
        )

    fetched = fetch(handler, purpose=Purpose.PAGE)

    assert len(fetched.body) == cap
    assert fetched.body.startswith(b"<p>The article</p>")
    assert read == []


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


# The browser identity


def browsers_only(seen: list[str], refusal: int = 403):
    """A site that refuses every client but a browser, by its User-Agent."""

    def handler(request):
        seen.append(request.headers["user-agent"])
        if request.headers["user-agent"].startswith("Mozilla/"):
            return httpx2.Response(200, text="<rss/>")
        return httpx2.Response(refusal, text="Forbidden")

    return handler


def test_a_fetch_as_a_browser_sends_its_identity_and_the_given_headers():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx2.Response(200, text="<rss/>")

    fetched = fetch(handler, headers={"If-None-Match": '"v1"'}, as_browser=True)

    assert seen["user-agent"] == http.DEFAULT_FALLBACK_USER_AGENT
    assert seen["accept"] == http.BROWSER_HEADERS["Accept"]
    assert seen["accept-language"] == "en-US,en;q=0.9"
    assert seen["if-none-match"] == '"v1"'
    assert (fetched.status, fetched.as_browser) == (200, True)


@pytest.mark.parametrize(
    ("url", "agent"),
    [
        ("https://x.com/name", "Mozilla"),
        ("https://www.facebook.com/plugins/page.php", "Mozilla"),
        ("https://old.reddit.com/r/name", "Mozilla"),
        ("https://REDDIT.com./r/name", "Mozilla"),
        ("https://pbs.twimg.com/a.jpg", "Mozilla"),
        ("https://netflix.com/", "Feedora"),
        ("https://reddit.com.example.org/", "Feedora"),
    ],
)
def test_a_site_that_offers_no_feed_never_sees_feedoras_name(url, agent):
    seen = []

    fetched = fetch(browsers_only(seen), url)

    assert [a.split("/")[0] for a in seen] == [agent]
    assert fetched.as_browser is (agent == "Mozilla")


def test_a_redirect_to_such_a_site_is_followed_as_a_browser():
    seen = {}

    def handler(request):
        seen[request.url.host] = request.headers["user-agent"].split("/")[0]
        if request.url.host == "x.com":
            return httpx2.Response(200, text="post")
        return httpx2.Response(302, headers={"Location": "https://x.com/name"})

    fetch(handler, "https://news.example.com/a", Purpose.PAGE)

    assert seen == {"news.example.com": "Feedora", "x.com": "Mozilla"}


def test_a_refused_fetch_is_tried_once_more_as_a_browser():
    seen = []

    fetched = fetch(browsers_only(seen), or_browser=http.REFUSED)

    # Feedora's own identity first.
    assert [agent.split("/")[0] for agent in seen] == ["Feedora", "Mozilla"]
    assert (fetched.status, fetched.body, fetched.as_browser) == (200, b"<rss/>", True)


def test_a_fetch_that_is_not_refused_is_made_once_as_feedora():
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        return httpx2.Response(500)

    fetched = fetch(handler, or_browser=http.REFUSED)

    assert len(seen) == 1
    assert (fetched.status, fetched.as_browser) == (500, False)


def test_a_refusal_is_not_tried_again_unless_asked():
    seen = []

    fetched = fetch(browsers_only(seen))

    assert len(seen) == 1
    assert (fetched.status, fetched.as_browser) == (403, False)


def test_a_rate_limit_is_tried_as_a_browser_only_at_first_contact():
    seen = []
    assert fetch(browsers_only(seen, 429), or_browser=http.REFUSED).status == 429
    assert len(seen) == 1

    fetched = fetch(browsers_only(seen, 429), or_browser=http.REFUSED_AT_FIRST)
    assert (fetched.status, fetched.as_browser) == (200, True)


@pytest.mark.parametrize(
    "second", [httpx2.Response(403), httpx2.Response(500), httpx2.ConnectError("no")]
)
def test_a_site_that_refuses_the_browser_too_keeps_its_first_answer(second):
    answers = [httpx2.Response(403, headers={"X-Try": "first"}), second]

    def handler(request):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    fetched = fetch(handler, or_browser=http.REFUSED)

    assert answers == []
    assert (fetched.status, fetched.as_browser) == (403, False)
    assert fetched.headers["X-Try"] == "first"


def test_without_a_browser_identity_every_fetch_is_feedoras():
    seen = []

    async def run():
        fetcher = Fetcher(
            transport=httpx2.MockTransport(browsers_only(seen)),
            fallback_user_agent=None,
        )
        try:
            url = "https://feed.example.com/feed"
            refused = await fetcher.fetch(url, Purpose.FEED, or_browser=http.REFUSED)
            asked = await fetcher.fetch(url, Purpose.FEED, as_browser=True)
            return refused, asked
        finally:
            await fetcher.aclose()

    refused, asked = asyncio.run(run())

    assert [agent.split("/")[0] for agent in seen] == ["Feedora", "Feedora"]
    assert (refused.status, refused.as_browser) == (403, False)
    assert (asked.status, asked.as_browser) == (403, False)


def test_a_custom_browser_identity_is_sent():
    seen = []

    async def run():
        fetcher = Fetcher(
            transport=httpx2.MockTransport(browsers_only(seen)),
            fallback_user_agent="Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0",
        )
        try:
            return await fetcher.fetch(
                "https://feed.example.com/feed", Purpose.FEED, as_browser=True
            )
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()).status == 200
    assert seen == ["Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0"]


@pytest.mark.parametrize(
    ("url", "other", "same"),
    [
        ("https://www.example.com/a", "https://example.com/feed", True),
        ("http://example.com/a", "https://EXAMPLE.com/feed", True),
        ("https://www.example.com/a", "https://feeds.example.com/rss", True),
        ("https://feeds.example.com/rss", "https://example.com/a", True),
        # Two subdomains may be two publishers, as on a shared host.
        ("https://news.example.com/a", "https://feeds.example.com/rss", False),
        ("https://example.org/a", "https://example.com/feed", False),
        ("https://notexample.com/a", "https://example.com/feed", False),
        ("https://example.com.evil.net/a", "https://example.com/feed", False),
        ("not a url", "https://example.com/feed", False),
    ],
)
def test_same_site(url, other, same):
    assert http.same_site(url, other) is same


# Politeness: one host at a time, and a host that keeps refusing


class FakeTime:
    """A clock that only the limiter's own waits move."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.waits: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


def polite(handler, monkeypatch, interval: float = 1.0):
    """A fetcher on a fake clock, with the wait between requests to one host."""
    monkeypatch.setattr(http, "HOST_INTERVAL", interval)
    fetcher = Fetcher(transport=httpx2.MockTransport(handler))
    clock = FakeTime()
    fetcher._limiter.now = clock
    fetcher._limiter.sleep = clock.sleep
    return fetcher, clock


def ok(request):
    return httpx2.Response(200, text="<rss/>")


def test_requests_to_one_host_start_a_second_apart(monkeypatch):
    async def run():
        fetcher, clock = polite(ok, monkeypatch)
        try:
            urls = [f"https://feed.example.com/{n}" for n in range(4)]
            await asyncio.gather(*(fetcher.fetch(url, Purpose.PAGE) for url in urls))
            return clock
        finally:
            await fetcher.aclose()

    clock = asyncio.run(run())

    # The first at once, each other a second after the one before.
    assert clock.waits == [1.0, 1.0, 1.0]
    assert clock.now == 1003.0


def test_arxiv_is_asked_one_request_at_a_time_three_seconds_apart(monkeypatch):
    open_now, most = 0, 0

    async def slow(request):
        nonlocal open_now, most
        open_now += 1
        most = max(most, open_now)
        await asyncio.sleep(0.01)
        open_now -= 1
        return httpx2.Response(200, text="<rss/>")

    async def run():
        fetcher, clock = polite(slow, monkeypatch)
        try:
            urls = [f"https://{host}arxiv.org/x" for host in ("rss.", "", "export.")]
            await asyncio.gather(*(fetcher.fetch(url, Purpose.PAGE) for url in urls))
            return clock
        finally:
            await fetcher.aclose()

    # Its limit is over all its hosts.
    assert asyncio.run(run()).waits == [3.0, 3.0]
    assert most == 1


def test_other_hosts_do_not_wait_for_each_other(monkeypatch):
    async def run():
        fetcher, clock = polite(ok, monkeypatch)
        try:
            urls = [f"https://site{n}.example.com/feed" for n in range(4)]
            await asyncio.gather(*(fetcher.fetch(url, Purpose.FEED) for url in urls))
            return clock
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()).waits == []


def test_a_host_asked_long_ago_is_asked_at_once(monkeypatch):
    async def run():
        fetcher, clock = polite(ok, monkeypatch)
        try:
            await fetcher.fetch("https://feed.example.com/1", Purpose.FEED)
            clock.now += 5
            await fetcher.fetch("https://feed.example.com/2", Purpose.FEED)
            return clock
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()).waits == []


def refusing(status=403, headers=None):
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx2.Response(status, headers=headers)

    return asked, handler


async def bulk(fetcher, n: int):
    """The outcome of `n` in-bulk page fetches to one host, one after the other."""
    outcomes = []
    for k in range(n):
        try:
            fetched = await fetcher.fetch(
                f"https://news.example.com/{k}", Purpose.PAGE, in_bulk=True
            )
            outcomes.append(fetched.status)
        except http.HostPaused:
            outcomes.append("paused")
    return outcomes


def test_a_host_that_refuses_three_in_a_row_is_left_alone(monkeypatch):
    asked, handler = refusing()

    async def run():
        fetcher, clock = polite(handler, monkeypatch, interval=0)
        try:
            first = await bulk(fetcher, 5)
            # A fetch a person asked for is still made.
            person = await fetcher.fetch("https://news.example.com/x", Purpose.PAGE)
            clock.now += http.PAUSE + 1
            return first, person.status, await bulk(fetcher, 4)
        finally:
            await fetcher.aclose()

    first, person, later = asyncio.run(run())

    assert first == [403, 403, 403, "paused", "paused"]
    assert person == 403
    # Asked again after 15 minutes, then left alone for twice as long.
    assert later == [403, 403, 403, "paused"]
    assert len(asked) == 3 + 1 + 3


def test_the_pause_doubles_while_the_host_goes_on_refusing(monkeypatch):
    _asked, handler = refusing(429)

    async def run():
        fetcher, clock = polite(handler, monkeypatch, interval=0)
        try:
            await bulk(fetcher, 3)
            clock.now += http.PAUSE + 1
            await bulk(fetcher, 3)
            clock.now += http.PAUSE + 1
            still = await bulk(fetcher, 1)
            clock.now += http.PAUSE
            return still, await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == (["paused"], [429])


def test_a_pause_lasts_as_long_as_retry_after_asks(monkeypatch):
    _asked, handler = refusing(429, {"Retry-After": "3600"})

    async def run():
        fetcher, clock = polite(handler, monkeypatch, interval=0)
        try:
            await bulk(fetcher, 3)
            clock.now += 3599
            before = await bulk(fetcher, 1)
            clock.now += 2
            return before, await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == (["paused"], [429])


@pytest.mark.parametrize(
    ("asked", "seconds"),
    [
        ("120", 120),
        ("Mon, 02 Nov 2026 10:02:00 GMT", 120),
        ("Mon, 02 Nov 2026 09:00:00 GMT", 0),
        ("9" * 5000, 10**6),
        ("soon", None),
        ("", None),
    ],
)
def test_retry_after_is_read_in_seconds_or_as_a_date(asked, seconds):
    now = datetime(2026, 11, 2, 10, tzinfo=UTC)

    wait = http.retry_after(httpx2.Headers({"Retry-After": asked}), now)

    assert wait == (None if seconds is None else timedelta(seconds=seconds))


def test_a_success_or_another_answer_ends_the_count_of_refusals(monkeypatch):
    answers = [403, 403, 200, 403, 403, 404, 403, 403, 403]

    def handler(request):
        return httpx2.Response(answers.pop(0), text="x")

    async def run():
        fetcher, _ = polite(handler, monkeypatch, interval=0)
        try:
            return await bulk(fetcher, 10)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == [403, 403, 200, 403, 403, 404, 403, 403, 403, "paused"]


def test_a_missing_page_leaves_no_record_of_its_host(monkeypatch):
    _asked, handler = refusing(404)

    async def run():
        fetcher, _ = polite(handler, monkeypatch, interval=0)
        try:
            await bulk(fetcher, 1)
            return fetcher._refusals
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == {}


def test_fetches_not_in_bulk_never_pause_a_host(monkeypatch):
    _asked, handler = refusing()

    async def run():
        fetcher, _ = polite(handler, monkeypatch, interval=0)
        try:
            for n in range(5):
                await fetcher.fetch(f"https://news.example.com/{n}", Purpose.PAGE)
            return await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == [403]


def test_no_answer_is_unreachable():
    def handler(request):
        raise httpx2.ConnectError("refused")

    with pytest.raises(http.Unreachable):
        fetch(handler)


@pytest.mark.parametrize(
    "first",
    [httpx2.Response(500), httpx2.Response(503), httpx2.ConnectError("refused")],
)
def test_a_retry_fetch_is_made_once_more_after_a_server_error(monkeypatch, first):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    answers = [first, httpx2.Response(200, text="<rss/>")]

    def handler(request):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    fetched = fetch(handler, retry=True)

    assert (fetched.status, fetched.body, answers) == (200, b"<rss/>", [])


def test_a_retry_fetch_that_times_out_twice_fails(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    monkeypatch.setattr(http, "TOTAL_TIMEOUT", 0.05)
    tries = []

    async def handler(request):
        tries.append(request)
        await asyncio.sleep(1)

    with pytest.raises(http.Unreachable):
        fetch(handler, retry=True)
    assert len(tries) == 2


@pytest.mark.parametrize("retry", [False, True])
def test_only_a_retry_fetch_tries_again_and_never_after_a_client_error(
    monkeypatch, retry
):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    statuses = []

    def handler(request):
        statuses.append(404 if retry else 502)
        return httpx2.Response(statuses[-1])

    fetched = fetch(handler, retry=retry)

    # A 404 is no failure to retry; without `retry`, a 502 is returned at once.
    assert (fetched.status, len(statuses)) == (statuses[0], 1)


@pytest.mark.parametrize(("asked", "tries"), [("60", 1), ("1", 2)])
def test_a_retry_fetch_never_comes_before_the_time_its_site_asks(
    monkeypatch, asked, tries
):
    monkeypatch.setattr(http, "RETRY_DELAY", 1.0)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(503, headers={"Retry-After": asked})

    assert fetch(handler, retry=True).status == 503
    assert len(seen) == tries


async def _no_sleep(seconds: float) -> None:
    pass


def test_a_fetch_in_bulk_is_never_retried():
    with pytest.raises(ValueError):
        fetch(lambda request: httpx2.Response(200), retry=True, in_bulk=True)


def download(handler, path, cap=100, url="https://models.example.com/model.onnx"):
    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        try:
            return await fetcher.download(url, path, cap)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


def test_a_download_streams_the_body_into_a_file_and_returns_its_hash(tmp_path):
    def handler(request):
        return httpx2.Response(200, content=stream(b"ab" * 30, b"cd" * 20))

    path = tmp_path / "model.onnx"
    digest = download(handler, path)

    assert path.read_bytes() == b"ab" * 30 + b"cd" * 20
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_download_refuses_a_declared_size_over_its_cap(tmp_path):
    def handler(request):
        return httpx2.Response(200, headers={"Content-Length": "101"}, content=b"")

    with pytest.raises(BodyTooLarge, match="declared 101"):
        download(handler, tmp_path / "model.onnx")


def test_a_download_refuses_other_schemes(tmp_path):
    with pytest.raises(FetchError, match="scheme: file"):
        download(lambda r: httpx2.Response(200), tmp_path / "m", url="file:///etc/x")


def test_a_download_of_another_status_raises_and_writes_nothing(tmp_path):
    path = tmp_path / "model.onnx"
    with pytest.raises(FetchError, match="HTTP 503"):
        download(lambda r: httpx2.Response(503, content=b"busy"), path)
    assert not path.exists()


def test_a_download_stops_at_its_cap_without_a_declared_size(tmp_path):
    def handler(request):
        return httpx2.Response(200, content=stream(b"x" * 60, b"x" * 60))

    with pytest.raises(BodyTooLarge, match="over 100 bytes"):
        download(handler, tmp_path / "model.onnx")


def test_a_download_that_trickles_is_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "TOTAL_TIMEOUT", 0.05)
    monkeypatch.setattr(http, "MIN_DOWNLOAD_RATE", 10_000)

    def handler(request):
        return httpx2.Response(200, content=stream(*[b"x"] * 50, delay=0.01))

    with pytest.raises(http.Unreachable, match="Not downloaded"):
        download(handler, tmp_path / "model.onnx")


@pytest.mark.parametrize(
    ("url", "base"),
    [
        ("https://u:p@example.com/a/?q=1#f", "https://example.com/a/?q=1#f"),
        ("https://u@example.com:8443/a", "https://example.com:8443/a"),
        ("https://example.com/a?next=x@y", "https://example.com/a?next=x@y"),
        ("https://example.com/", "https://example.com/"),
    ],
)
def test_a_link_base_has_no_user_or_password(url, base):
    assert link_base(url) == base


# JSON posts


def post(handler, payload, **kw):
    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        try:
            return await fetcher.post_json("https://api.example.com/v1", payload, **kw)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


def test_a_json_post_sends_its_payload_and_headers_and_reads_any_answer():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(200, json={"ok": True})

    fetched = post(handler, {"videoId": "a"}, headers={"Cookie": "SOCS=CAI"})

    [request] = seen
    assert request.method == "POST"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["Cookie"] == "SOCS=CAI"
    assert request.headers["User-Agent"] == http.USER_AGENT
    assert request.content == b'{"videoId":"a"}'
    assert (fetched.status, fetched.body) == (200, b'{"ok":true}')


def test_a_json_post_never_follows_a_redirect():
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx2.Response(302, headers={"Location": "https://other.example.com/"})

    assert post(handler, {}).status == 302
    assert asked == ["https://api.example.com/v1"]


def test_a_json_post_body_over_the_feed_cap_is_refused(monkeypatch):
    monkeypatch.setitem(BODY_CAPS, Purpose.FEED, 10)

    with pytest.raises(BodyTooLarge):
        post(lambda request: httpx2.Response(200, content=b"x" * 11), {})


def test_a_json_post_without_an_answer_is_unreachable():
    def handler(request):
        raise httpx2.ConnectError("refused")

    with pytest.raises(http.Unreachable):
        post(handler, {})


def test_json_posts_in_bulk_count_refusals_and_pause_the_host(monkeypatch):
    asked, handler = refusing(429)

    async def run():
        fetcher, _ = polite(handler, monkeypatch, interval=0)
        outcomes = []
        try:
            for _ in range(4):
                try:
                    fetched = await fetcher.post_json(
                        "https://news.example.com/api", {}, in_bulk=True
                    )
                    outcomes.append(fetched.status)
                except http.HostPaused:
                    outcomes.append("paused")
            return outcomes, await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == ([429, 429, 429, "paused"], ["paused"])
    assert len(asked) == 3


def test_a_refusal_the_status_does_not_tell_counts_too(monkeypatch):
    async def run():
        fetcher, clock = polite(ok, monkeypatch, interval=0)
        try:
            for _ in range(3):
                fetcher.refused("https://news.example.com/api")
            paused = await bulk(fetcher, 1)
            clock.now += http.PAUSE + 1
            return paused, await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == (["paused"], [200])


def test_a_json_success_does_not_end_the_count_of_refusals(monkeypatch):
    async def run():
        fetcher, _ = polite(ok, monkeypatch, interval=0)
        try:
            for _ in range(3):
                await fetcher.post_json(
                    "https://news.example.com/api", {}, in_bulk=True
                )
                fetcher.refused("https://news.example.com/api")
            return await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == ["paused"]


def test_a_json_redirect_in_bulk_does_not_end_the_count_of_refusals(monkeypatch):
    def moved(request):
        return httpx2.Response(302, headers={"Location": "https://a.example.com/"})

    async def run():
        fetcher, _ = polite(moved, monkeypatch, interval=0)
        try:
            for _ in range(3):
                await fetcher.post_json(
                    "https://news.example.com/api", {}, in_bulk=True
                )
                fetcher.refused("https://news.example.com/api")
            return await bulk(fetcher, 1)
        finally:
            await fetcher.aclose()

    assert asyncio.run(run()) == ["paused"]


def test_a_json_post_that_times_out_is_unreachable(monkeypatch):
    monkeypatch.setattr(http, "TOTAL_TIMEOUT", 0.05)

    async def slow(request):
        await asyncio.sleep(1)
        return httpx2.Response(200)

    with pytest.raises(http.Unreachable, match="No complete response"):
        post(slow, {})


# A page's encoding


@pytest.mark.parametrize(
    ("body", "charset", "text"),
    [
        ("Déjà 50 €".encode("cp1252"), "windows-1252", "Déjà 50 €"),
        # Browsers read Latin-1 as its larger Windows form.
        ("Déjà 50 €".encode("cp1252"), "ISO-8859-1", "Déjà 50 €"),
        ("Żółć".encode("iso8859-2"), '"iso-8859-2"', "Żółć"),
        ("日本語".encode("iso2022_jp"), "iso-2022-jp", "日本語"),
        ("日本語".encode("cp932"), "Shift_JIS", "日本語"),
        ("été".encode("utf-16"), "iso-8859-1", "été"),
        # A server's default over a page in UTF-8, an encoding the body doesn't
        # fit, and names that are no page's encoding: the parser tells.
        ("Déjà 50 €".encode(), "iso-8859-1", None),
        (b"caf\x81", "windows-1252", None),
        ("Déjà".encode("cp1252"), "utf-8", None),
        ("Déjà".encode("cp1252"), "punycode", None),
        ("Déjà".encode("cp1252"), "x-unknown", None),
    ],
)
def test_a_page_is_decoded_as_its_mark_or_header_says(body, charset, text):
    headers = httpx2.Headers({"Content-Type": f"text/html; charset={charset}"})

    markup = http.Fetched("https://a.example.com/", 200, headers, body).markup()

    assert (body if text is None else text) == (
        markup.lstrip("\ufeff") if isinstance(markup, str) else markup
    )
