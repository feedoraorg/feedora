# SPDX-License-Identifier: AGPL-3.0-only

import httpx2
import pytest

from feedora.sources.kinds import NoFeedFound, SourceRefused, SourceUnreachable
from feedora.sources.sites import fetch_page, https, json_at, on_hosts, string
from tests.test_rss import BrowsersOnly, Site, run

PAGE = "https://site.example.com/page"
HOSTS = ("site.example.com", "www.site.example.com")


def fetch(site: Site, **options):
    return run(site, lambda fetcher: fetch_page(fetcher, PAGE, **options))


@pytest.mark.parametrize(
    ("url", "on"),
    [
        ("https://site.example.com/a", True),
        ("http://WWW.Site.Example.com", True),
        ("https://other.example.com/a", False),
        ("ftp://site.example.com/a", False),
        ("site.example.com/a", False),
        ("https://[broken/", False),
    ],
)
def test_an_address_is_on_the_hosts_by_its_host_in_any_case(url, on):
    assert on_hosts(url, HOSTS) is on


def test_a_page_is_fetched_with_the_headers_given():
    site = Site({PAGE: httpx2.Response(200, text="hello")})

    fetched = fetch(site, headers={"Cookie": "a=1"})

    assert fetched.body == b"hello"
    assert site.headers[0]["cookie"] == "a=1"


def test_a_page_that_refuses_feedora_is_asked_as_a_browser():
    site = BrowsersOnly({PAGE: httpx2.Response(200, text="hello")}, refusal=429)

    fetched = fetch(site)

    assert (fetched.status, fetched.as_browser) == (200, True)


def test_a_refusal_says_so_with_the_address_shown():
    site = Site({PAGE: httpx2.Response(403)})

    with pytest.raises(SourceRefused, match=r"^site\.example\.com/x doesn't allow"):
        fetch(site, shown="site.example.com/x")


def test_a_missing_page_is_no_source_when_the_kind_says_so():
    site = Site({})

    with pytest.raises(NoFeedFound, match=r"^Nobody here$"):
        fetch(site, missing="Nobody here")
    with pytest.raises(SourceUnreachable, match=r"answered 404$"):
        fetch(site)


def test_an_error_status_or_a_failed_fetch_is_unreachable():
    with pytest.raises(SourceUnreachable, match=rf"^{PAGE} answered 500$"):
        fetch(Site({PAGE: httpx2.Response(500)}))
    failed = Site({PAGE: httpx2.ConnectError("down")})
    with pytest.raises(SourceUnreachable, match=rf"^Could not fetch {PAGE}"):
        fetch(failed)


def test_json_is_read_without_trusting_its_shape():
    value = {"a": {"b": [1], "c": "x", "d": "https://e.com/i.png"}}

    assert json_at(value, "a", "b") == [1]
    assert json_at(value, "a", "b", "c") is None
    assert json_at(value, "z", "b") is None
    assert json_at("text", "a") is None
    assert string(json_at(value, "a", "c")) == "x"
    assert string(json_at(value, "a", "b")) == ""
    assert https(json_at(value, "a", "d")) == "https://e.com/i.png"
    assert https("http://e.com/i.png") == ""
    assert https(None) == ""
