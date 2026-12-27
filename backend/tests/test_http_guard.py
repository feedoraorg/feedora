# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import ssl

import httpcore2
import httpx2
import pytest

from feedora.ai.client import Client
from feedora.core import http
from feedora.core.http import (
    BlockedAddress,
    Fetcher,
    FetchError,
    PinnedTransport,
    Purpose,
    Unreachable,
    blocked_reason,
    mask_url,
)

PUBLIC = "93.184.215.14"
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"


def redirect(location: str) -> bytes:
    head = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0"
    return f"{head}\r\n\r\n".encode()


class Stream(httpcore2.AsyncNetworkStream):
    def __init__(self, network: "Network", reply: bytes) -> None:
        self._network = network
        self._reply = reply

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        reply, self._reply = self._reply, b""
        return reply

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._network.sent += buffer

    async def aclose(self) -> None:
        pass

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self._network.tls.append(server_hostname)
        return self


class Network(httpcore2.AsyncNetworkBackend):
    """Replies per address, and records where connections went."""

    def __init__(self, replies: dict[str, bytes]) -> None:
        self.replies = replies
        self.connects: list[tuple[str, int]] = []
        self.tls: list[str | None] = []
        self.sent = b""

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.connects.append((host, port))
        if host not in self.replies:
            raise httpcore2.ConnectError("Connection refused")
        return Stream(self, self.replies[host])


class Resolver:
    """DNS answers per host; each lookup takes the next answer, then the last."""

    def __init__(self, answers: dict[str, list[list[str]]]) -> None:
        self.answers = answers
        self.lookups: list[str] = []

    async def __call__(self, host: str, port: int) -> list[str]:
        self.lookups.append(host)
        answers = self.answers.get(host)
        if answers is None:
            raise OSError("Name or service not known")
        return answers.pop(0) if len(answers) > 1 else answers[0]


def fetch(url: str, resolver: http.Resolver, network: Network, times: int = 1):
    async def run():
        fetcher = Fetcher(transport=PinnedTransport(resolver, network))
        try:
            return [await fetcher.fetch(url, Purpose.FEED) for _ in range(times)]
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("address", "reason"),
    [
        ("10.1.2.3", "private"),
        ("172.16.0.1", "private"),
        ("192.168.1.10", "private"),
        ("100.64.0.1", "private"),  # shared address space (CGNAT, VPNs)
        ("192.0.2.1", "private"),  # documentation
        ("198.18.0.1", "private"),  # benchmarking
        ("127.0.0.1", "loopback"),
        ("127.255.0.9", "loopback"),
        ("169.254.169.254", "link-local"),  # cloud metadata
        ("224.0.0.1", "multicast"),
        ("239.1.1.1", "multicast"),
        ("0.0.0.0", "unspecified"),
        ("240.0.0.1", "reserved"),
        ("255.255.255.255", "reserved"),
        ("::1", "loopback"),
        ("::", "unspecified"),
        ("fe80::1", "link-local"),
        ("fe80::1%eth0", "link-local"),
        ("fc00::1", "private"),
        ("fd12:3456::1", "private"),
        ("ff02::1", "multicast"),
        ("2001:db8::1", "private"),
        ("2002:a00:1::", "private"),  # 6to4
        ("::ffff:127.0.0.1", "loopback"),
        ("::ffff:10.0.0.1", "private"),
        ("::ffff:a9fe:a9fe", "link-local"),
        ("::127.0.0.1", "reserved"),  # IPv4-compatible
        ("64:ff9b::a00:1", "private"),  # NAT64 of 10.0.0.1
        ("64:ff9b::7f00:1", "loopback"),
        ("fec0::1", "private"),  # deprecated site-local
    ],
)
def test_refused_addresses(address, reason):
    assert blocked_reason(address) == reason


@pytest.mark.parametrize(
    "address",
    [
        "93.184.215.14",
        "8.8.8.8",
        "2606:4700::6810:84e5",
        "::ffff:8.8.8.8",
        "64:ff9b::808:808",
    ],
)
def test_public_addresses(address):
    assert blocked_reason(address) is None


def test_connects_to_the_checked_address_with_the_hostname_kept():
    resolver = Resolver({"feed.example.com": [[PUBLIC]]})
    network = Network({PUBLIC: OK})

    [fetched] = fetch("https://feed.example.com/feed", resolver, network)

    assert fetched.body == b"ok"
    assert network.connects == [(PUBLIC, 443)]
    assert network.tls == ["feed.example.com"]
    assert b"\r\nHost: feed.example.com\r\n" in network.sent


def test_dns_rebinding_after_the_check_is_never_followed():
    # The second answer would point at the host itself.
    resolver = Resolver({"feed.example.com": [[PUBLIC], ["127.0.0.1"]]})
    network = Network({PUBLIC: OK, "127.0.0.1": b"secret"})

    fetch("http://feed.example.com/feed", resolver, network)

    assert resolver.lookups == ["feed.example.com"]
    assert network.connects == [(PUBLIC, 80)]


def test_rebinding_between_fetches_is_checked_again():
    resolver = Resolver({"feed.example.com": [[PUBLIC], ["127.0.0.1"]]})
    # Each connection is closed after its response, so the second fetch resolves again.
    network = Network(
        {PUBLIC: OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n")}
    )

    with pytest.raises(BlockedAddress, match=r"loopback address \(127\.0\.0\.1\)"):
        fetch("http://feed.example.com/feed", resolver, network, times=2)

    assert network.connects == [(PUBLIC, 80)]


def test_a_refused_address_names_what_it_resolved_to_only_for_a_name():
    typed = r"^192\.168\.0\.1 is a private address$"
    with pytest.raises(BlockedAddress, match=typed):
        fetch("http://192.168.0.1/", Resolver({}), Network({}))


def test_one_private_address_refuses_the_host():
    resolver = Resolver({"feed.example.com": [[PUBLIC, "10.0.0.5"]]})
    network = Network({PUBLIC: OK})

    with pytest.raises(
        BlockedAddress, match=r"feed\.example\.com is a private address"
    ):
        fetch("https://feed.example.com/feed", resolver, network)

    assert network.connects == []


def test_tries_the_next_checked_address():
    resolver = Resolver({"feed.example.com": [["2606:4700::1", PUBLIC]]})
    network = Network({PUBLIC: OK})

    [fetched] = fetch("https://feed.example.com/feed", resolver, network)

    assert fetched.body == b"ok"
    assert network.connects == [("2606:4700::1", 443), (PUBLIC, 443)]


@pytest.mark.parametrize(
    "location",
    [
        "http://10.0.0.1/admin",
        "http://[::ffff:7f00:1]/",
        "http://intranet.example.com/",
    ],
)
def test_redirect_to_a_private_address_is_refused(location):
    resolver = Resolver(
        {"feed.example.com": [[PUBLIC]], "intranet.example.com": [["192.168.1.1"]]}
    )
    network = Network({PUBLIC: redirect(location), "10.0.0.1": OK, "192.168.1.1": OK})

    with pytest.raises(BlockedAddress):
        fetch("https://feed.example.com/feed", resolver, network)

    assert network.connects == [(PUBLIC, 443)]


def test_redirect_to_a_public_host_is_checked_and_followed():
    other = "151.101.1.69"
    resolver = Resolver({"feed.example.com": [[PUBLIC]], "cdn.example.net": [[other]]})
    network = Network({PUBLIC: redirect("https://cdn.example.net/feed"), other: OK})

    [fetched] = fetch("https://feed.example.com/feed", resolver, network)

    assert fetched.url == "https://cdn.example.net/feed"
    assert resolver.lookups == ["feed.example.com", "cdn.example.net"]
    assert network.tls == ["feed.example.com", "cdn.example.net"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://[::1]:8080/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/",
        "http://LOCALHOST./",
        "http://app.localhost/",
        "http://2130706433/",
        "http://0x7f.1/",
        "http://127.1/",
        "http://[fe80::1%25eth0]/",
    ],
)
def test_local_hosts_are_refused_before_any_lookup(url):
    resolver = Resolver({})
    network = Network({})

    with pytest.raises(BlockedAddress):
        fetch(url, resolver, network)

    assert (resolver.lookups, network.connects) == ([], [])


def test_unknown_host_is_a_fetch_error():
    with pytest.raises(FetchError, match=r"Could not resolve nowhere\.example\.com"):
        fetch("https://nowhere.example.com/", Resolver({}), Network({}))


@pytest.mark.parametrize(
    "url", [f"http://{'b' * 64}.example.com/", "http://a..example.com/"]
)
def test_unencodable_host_is_a_fetch_error(url):
    with pytest.raises(FetchError, match="Could not resolve"):
        fetch(url, http._resolve, Network({}))


def test_one_connect_timeout_covers_lookup_and_every_address(monkeypatch):
    monkeypatch.setattr(http, "CONNECT_TIMEOUT", 0.2)
    resolver = Resolver(
        {"feed.example.com": [["2606:4700::1", "2606:4700::2", PUBLIC]]}
    )

    class Slow(Network):
        async def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):
            self.connects.append((host, port))
            await asyncio.sleep(0.15)
            raise httpcore2.ConnectError("Network unreachable")

    network = Slow({})
    with pytest.raises(FetchError):
        fetch("https://feed.example.com/", resolver, network)

    # 0.2 s allow two slow attempts, not three.
    assert len(network.connects) == 2


def test_redirect_to_another_scheme_is_refused():
    resolver = Resolver({"feed.example.com": [[PUBLIC]]})
    network = Network({PUBLIC: redirect("file:///etc/passwd")})

    with pytest.raises(FetchError):
        fetch("https://feed.example.com/feed", resolver, network)

    assert network.connects == [(PUBLIC, 443)]


@pytest.fixture
def proxy_env(monkeypatch):
    for name in ("https_proxy", "http_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    # A proxy on the local network is the admin's choice, so it is allowed.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "direct.example.com")


def fetch_with_env(url: str):
    async def run():
        fetcher = Fetcher()
        try:
            return await fetcher.fetch(url, Purpose.FEED)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


@pytest.mark.parametrize(
    "url",
    [
        "https://10.0.0.1/",
        "https://[fe80::1]/",
        "https://localhost/",
        "https://2130706433/",
    ],
)
def test_behind_a_proxy_the_hostname_is_checked(proxy_env, url):
    with pytest.raises(BlockedAddress):
        fetch_with_env(url)


def test_behind_a_proxy_names_are_left_to_the_proxy():
    seen = []

    def proxy(request):
        seen.append(request.url.host)
        return httpx2.Response(200, text="ok")

    async def run():
        transport = http._HostnameChecked(httpx2.MockTransport(proxy))
        fetcher = Fetcher(transport=transport)
        try:
            return await fetcher.fetch("https://feed.example.com/", Purpose.FEED)
        finally:
            await fetcher.aclose()

    # No lookup and no address check: the proxy resolves the name.
    assert asyncio.run(run()).body == b"ok"
    assert seen == ["feed.example.com"]


def test_the_proxy_itself_may_be_local(proxy_env):
    fetcher = Fetcher()
    client = fetcher._client
    try:
        transport = client._transport_for_url(httpx2.URL("https://feed.example.com/"))
        assert isinstance(transport, http._HostnameChecked)
    finally:
        asyncio.run(fetcher.aclose())


def test_hosts_not_proxied_get_the_full_guard(proxy_env):
    fetcher = Fetcher()
    client = fetcher._client
    try:
        for url in ("https://direct.example.com/", "http://feed.example.com/"):
            transport = client._transport_for_url(httpx2.URL(url))
            assert isinstance(transport, PinnedTransport)
    finally:
        asyncio.run(fetcher.aclose())


@pytest.mark.parametrize(
    ("url", "masked"),
    [
        ("https://feed.example.com/rss", "https://feed.example.com/rss"),
        ("https://user:pa55@feed.example.com/rss", "https://***@feed.example.com/rss"),
        ("https://user@feed.example.com/rss", "https://***@feed.example.com/rss"),
        ("https://a:b@c@feed.example.com/x?y=1", "https://***@feed.example.com/x?y=1"),
        (
            "https://feed.example.com/rss?token=abc&page=2",
            "https://feed.example.com/rss?token=***&page=2",
        ),
        (
            "https://f.example.com/?Access_Token=a&api_key=b&APIKEY=c&auth=d&client_secret=e"
            "&password=f&sig=g&X-Amz-Signature=h",
            "https://f.example.com/?Access_Token=***&api_key=***&APIKEY=***&auth=***"
            "&client_secret=***&password=***&sig=***&X-Amz-Signature=***",
        ),
        ("https://f.example.com/?to%6Ben=a%20b", "https://f.example.com/?to%6Ben=***"),
        (
            "https://f.example.com/?token=&q=caf%C3%A9",
            "https://f.example.com/?token=&q=caf%C3%A9",
        ),
        (
            "https://f.example.com/p@th?key=1#key=2",
            "https://f.example.com/p@th?key=***#key=2",
        ),
        ("https://f.example.com/?key", "https://f.example.com/?key"),
        ("https://u:p#s?s@f.example.com/x", "https://***@f.example.com/x"),
        ("//u:p@f.example.com/x", "//***@f.example.com/x"),
        (
            "https://f.example.com/?accessToken=a&sigv=b",
            "https://f.example.com/?accessToken=***&sigv=***",
        ),
        (
            "https://f.example.com/?author=jane&keyword=ai&monkey=1&design=x",
            "https://f.example.com/?author=jane&keyword=ai&monkey=1&design=x",
        ),
        # A query with no path.
        ("https://f.example.com?token=abc", "https://f.example.com?token=***"),
        ("https://u:p@f.example.com?key=a", "https://***@f.example.com?key=***"),
        (
            "https://f.example.com?token=abc&next=/feed",
            "https://f.example.com?token=***&next=/feed",
        ),
        ("https://f.example.com#key=2", "https://f.example.com#key=2"),
        ("f.example.com/rss?token=abc", "f.example.com/rss?token=***"),
        ("https://u:p#s?s@f.example.com?key=a", "https://***@f.example.com?key=***"),
    ],
)
def test_mask_url(url, masked):
    assert mask_url(url) == masked


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://192.168.0.1:8080/admin",
        "http://localhost/",
        "http://[::1]/",
        "http://2130706433/",
        "file:///etc/passwd",
        "chrome://settings",
        "about:blank",
        # Read as 127.0.0.1 by a browser, as evil.example.com by Feedora.
        "http://127.0.0.1\\@evil.example.com/",
        "http://user:secret@good.example.com/",
        # Decoded by a browser to localhost and the metadata address.
        "http://%6c%6focalhost/",
        "http://169.254.169.%32%35%34/",
    ],
)
def test_an_address_for_the_browser_must_be_public(url, monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(http, "_resolve", resolve)
    with pytest.raises(BlockedAddress):
        asyncio.run(http.check_public_url(url))


def test_an_address_for_the_browser_is_resolved_and_checked(monkeypatch):
    async def resolve(host, port):
        return {"good.example.com": ["93.184.216.34"], "bad.example.com": ["10.0.0.7"]}[
            host
        ]

    monkeypatch.setattr(http, "_resolve", resolve)
    checked = asyncio.run(http.check_public_url("https://Good.example.com/r/a b"))
    # The string to open is the one checked.
    assert checked == "https://good.example.com/r/a%20b"
    with pytest.raises(BlockedAddress, match=r"10\.0\.0\.7"):
        asyncio.run(http.check_public_url("https://bad.example.com/"))


def test_behind_a_proxy_an_address_for_the_browser_is_still_resolved(
    proxy_env, monkeypatch
):
    # The browser connects itself: Feedora's proxy doesn't resolve for it.
    async def resolve(host, port):
        return ["10.0.0.7"]

    monkeypatch.setattr(http, "_resolve", resolve)
    with pytest.raises(BlockedAddress, match=r"10\.0\.0\.7"):
        asyncio.run(http.check_public_url("https://bad.example.com/"))


def test_an_unencodable_host_for_the_browser_is_unreachable():
    with pytest.raises(Unreachable):
        asyncio.run(http.check_public_url(f"https://{'b' * 64}.example.com/"))


def test_every_client_checks_certificates_with_one_shared_context(proxy_env):
    fetcher, ai = Fetcher(), Client()
    try:
        direct = fetcher._client._transport_for_url(
            httpx2.URL("https://direct.example.com/")
        )
        proxied = fetcher._client._transport_for_url(
            httpx2.URL("https://feed.example.com/")
        )
        provider = ai._client._transport_for_url(httpx2.URL("https://api.example.com/"))
        assert isinstance(direct, PinnedTransport)
        assert isinstance(proxied, http._HostnameChecked)
        assert isinstance(proxied._transport, httpx2.AsyncHTTPTransport)
        assert isinstance(provider, httpx2.AsyncHTTPTransport)
        ai_direct = ai._client._transport
        assert isinstance(ai_direct, httpx2.AsyncHTTPTransport)
        for transport in (direct, proxied._transport, provider, ai_direct):
            assert isinstance(transport._pool, httpcore2.AsyncConnectionPool)
            assert transport._pool._ssl_context is http.tls_context()
        assert http.tls_context().verify_mode == ssl.CERT_REQUIRED
        assert http.tls_context().check_hostname
    finally:
        asyncio.run(fetcher.aclose())
        asyncio.run(ai.aclose())


# FEEDORA_TEST_LOOPBACK, for the end-to-end tests' server only (architecture §7.3).


def fetch_allowing_loopback(url, resolver, network):
    async def run():
        transport = PinnedTransport(resolver, network, allow_loopback=True)
        fetcher = Fetcher(transport=transport)
        try:
            return await fetcher.fetch(url, Purpose.FEED)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8090/feed", "http://127.0.0.2/feed", "http://[::1]/feed"]
)
def test_the_test_switch_lets_loopback_addresses_through(url):
    host = httpx2.URL(url).host
    network = Network({host: OK})
    # The real lookup returns an IP literal as it is.
    fetched = fetch_allowing_loopback(url, Resolver({host: [[host]]}), network)
    assert fetched.body == b"ok"
    assert [address for address, _ in network.connects] == [host]


def test_the_test_switch_lets_a_name_resolving_to_loopback_through():
    network = Network({"127.0.0.1": OK})
    resolver = Resolver({"feeds.test": [["127.0.0.1"]]})
    assert (
        fetch_allowing_loopback("http://feeds.test/", resolver, network).body == b"ok"
    )


@pytest.mark.parametrize(
    ("url", "answers"),
    [
        ("http://localhost/feed", {}),
        ("http://app.localhost/feed", {}),
        ("http://10.0.0.1/feed", {}),
        ("http://169.254.169.254/latest/meta-data/", {}),
        ("http://[fe80::1]/feed", {}),
        ("http://0.0.0.0/feed", {}),
        # One private address among loopback ones refuses the host.
        ("http://mixed.test/feed", {"mixed.test": [["127.0.0.1", "192.168.1.1"]]}),
    ],
)
def test_the_test_switch_still_refuses_everything_else_private(url, answers):
    network = Network({})
    with pytest.raises(BlockedAddress):
        fetch_allowing_loopback(url, Resolver(answers), network)
    assert network.connects == []


def test_without_the_switch_loopback_is_refused():
    network = Network({"127.0.0.1": OK})
    with pytest.raises(BlockedAddress, match="loopback"):
        fetch("http://127.0.0.1:8090/feed", Resolver({}), network)
    assert network.connects == []


def test_a_redirect_to_a_private_address_is_refused_with_the_switch():
    network = Network({"127.0.0.1": redirect("http://192.168.1.1/feed")})
    resolver = Resolver({"127.0.0.1": [["127.0.0.1"]]})
    with pytest.raises(BlockedAddress):
        fetch_allowing_loopback("http://127.0.0.1/feed", resolver, network)
    assert [address for address, _ in network.connects] == ["127.0.0.1"]


@pytest.mark.parametrize("on", [False, True])
def test_the_app_fetches_loopback_only_with_the_switch_and_says_so(
    tmp_path, migrated_database, caplog, on
):
    import shutil

    from feedora.app import create_app
    from feedora.core.config import load_config
    from feedora.core.db import FILE_NAME

    shutil.copyfile(migrated_database, tmp_path / FILE_NAME)
    env = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}
    env["FEEDORA_DATA_DIR"] = str(tmp_path)
    if on:
        env["FEEDORA_TEST_LOOPBACK"] = "1"
    app = create_app(load_config(env))

    async def run():
        async with app.router.lifespan_context(app):
            transport = app.state.fetcher._client._transport
            return transport._pool._network_backend._allow_loopback

    assert asyncio.run(run()) is on
    warned = [r for r in caplog.records if "FEEDORA_TEST_LOOPBACK" in r.getMessage()]
    assert len(warned) == (1 if on else 0)


def test_a_host_another_protocol_connects_to_gets_the_same_guard(monkeypatch):
    async def resolve(host, port):
        return {"mail.example.com": [PUBLIC], "lan.example.com": ["10.0.0.5"]}[host]

    monkeypatch.setattr(http, "_resolve", resolve)

    assert asyncio.run(http.public_addresses("mail.example.com", 993)) == [PUBLIC]
    with pytest.raises(BlockedAddress, match="private address"):
        asyncio.run(http.public_addresses("lan.example.com", 993))
    with pytest.raises(BlockedAddress):
        asyncio.run(http.public_addresses("localhost", 993))
