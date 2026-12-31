# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from feedora.core.http import Fetched, Fetcher
from feedora.items.storage import Entry
from feedora.sources import hn
from feedora.sources.hn import HN, parse, query
from feedora.sources.kinds import NotAFeed, SourceUnreachable, UnsupportedUrl

SEARCH = (Path(__file__).parent / "fixtures" / "hn" / "search.json").read_bytes()
JSON = {"Content-Type": "application/json; charset=utf-8"}
NOW = 1_793_620_000


def asked(url: str) -> tuple[str, dict[str, str]]:
    """The endpoint and parameters of the Algolia search a URL maps to."""
    parts = urlsplit(query(url).url(NOW))
    params = {name: values[0] for name, values in parse_qs(parts.query).items()}
    return parts.path.rpartition("/")[2], params


# Mapping


@pytest.mark.parametrize(
    ("url", "endpoint", "params", "title"),
    [
        (
            "https://news.ycombinator.com/",
            "search",
            {"tags": "front_page"},
            "Hacker News",
        ),
        ("https://news.ycombinator.com", "search", {"tags": "front_page"}, None),
        (
            "https://news.ycombinator.com/show/",
            "search_by_date",
            {"tags": "show_hn"},
            None,
        ),
        (
            "http://NEWS.ycombinator.com/news?p=2",
            "search",
            {"tags": "front_page"},
            None,
        ),
        (
            "https://news.ycombinator.com/newest",
            "search_by_date",
            {"tags": "story"},
            "Hacker News: newest",
        ),
        (
            "https://news.ycombinator.com/show",
            "search_by_date",
            {"tags": "show_hn"},
            "Show HN",
        ),
        (
            "https://news.ycombinator.com/ask",
            "search_by_date",
            {"tags": "ask_hn"},
            "Ask HN",
        ),
        (
            "https://news.ycombinator.com/best",
            "search",
            {"tags": "story", "numericFilters": f"created_at_i>{NOW - 48 * 3600}"},
            "Hacker News: best",
        ),
        (
            "https://hn.algolia.com/?dateRange=all&page=2&prefix=false"
            "&query=self-hosted%20%20rss&sort=byPopularity&type=story",
            "search",
            {"tags": "story", "query": "self-hosted rss"},
            "HN search: self-hosted rss",
        ),
        (
            "https://hn.algolia.com/?query=rust&sort=byDate&type=show_hn"
            "&dateRange=pastWeek",
            "search_by_date",
            {
                "tags": "show_hn",
                "query": "rust",
                "numericFilters": f"created_at_i>{NOW - 7 * 86400}",
            },
            "HN search: rust",
        ),
        (
            "https://hn.algolia.com/?type=all&dateRange=custom"
            "&dateStart=1790000000&dateEnd=1790500000",
            "search",
            {
                "tags": "story",
                "numericFilters": "created_at_i>=1790000000,created_at_i<=1790500000",
            },
            "HN search",
        ),
        ("https://hn.algolia.com/", "search", {"tags": "story"}, "HN search"),
        # Control characters are no search terms.
        (
            "https://hn.algolia.com/?query=%00%20x%1b",
            "search",
            {"tags": "story", "query": "x"},
            "HN search: x",
        ),
    ],
)
def test_maps_a_pasted_url_to_one_algolia_query(url, endpoint, params, title):
    assert asked(url) == (endpoint, {**params, "hitsPerPage": "50"})
    if title:
        assert query(url).title == title


@pytest.mark.parametrize(
    "url",
    [
        "https://news.ycombinator.com/item?id=41000001",
        "https://news.ycombinator.com/rss",
        "https://news.ycombinator.com/front?day=2026-11-01",
        "https://hn.algolia.com/api/v1/search?tags=story",
        "https://hn.algolia.com/?type=comment&query=rust",
        "https://hn.algolia.com/?dateRange=lastCentury",
        "https://hn.algolia.com/?type=everything",
        "https://hn.algolia.com/?dateRange=custom&dateStart=abc&dateEnd=1790500000",
        "https://hn.algolia.com/?dateRange=custom&dateStart=-1&dateEnd=1790500000",
        "https://hn.algolia.com/?dateRange=custom&dateStart=1790000000",
        f"https://hn.algolia.com/?dateRange=custom&dateStart={'9' * 5000}&dateEnd=1",
        "javascript://hn.algolia.com/?%0aalert(1)",
        "ftp://news.ycombinator.com/",
        "http://[::1/",
    ],
)
def test_an_unsupported_hn_url_is_refused_with_the_supported_forms(url):
    with pytest.raises(UnsupportedUrl, match="/newest, /show, /ask, /best"):
        query(url)


@pytest.mark.parametrize(
    ("url", "accepted"),
    [
        ("https://news.ycombinator.com/", True),
        ("https://news.ycombinator.com/news/", True),
        # Refused, rather than read as HN's general feed.
        ("https://news.ycombinator.com/jobs", True),
        ("https://news.ycombinator.com/user?id=pg", True),
        # HN's own feeds and threads are the RSS kind's.
        ("https://news.ycombinator.com/showrss", False),
        ("https://news.ycombinator.com/rss", False),
        ("https://news.ycombinator.com/item?id=1", False),
        ("https://news.ycombinator.com/from?site=github.com", True),
        ("https://hn.algolia.com/api/v1/search", True),
        ("https://HN.Algolia.com/?query=rust", True),
        ("https://ycombinator.com/", False),
        ("https://news.ycombinator.com.example.com/", False),
        ("https://blog.example.com/feed", False),
        ("http://[::1/", False),
        ("javascript://hn.algolia.com/?%0aalert(1)", False),
        ("ftp://news.ycombinator.com/", False),
    ],
)
def test_accepts_the_urls_of_hn_and_its_search(url, accepted):
    assert HN.accepts(url) is accepted


def test_pasted_api_parameters_never_reach_the_query():
    url = "https://hn.algolia.com/?query=x&tags=comment&numericFilters=points%3E1"
    url += "&hitsPerPage=1000&restrictSearchableAttributes=url"

    assert asked(url) == (
        "search",
        {"tags": "story", "query": "x", "hitsPerPage": "50"},
    )


def test_the_best_window_moves_with_each_fetch():
    best = query("https://news.ycombinator.com/best")

    assert best.url(NOW) != best.url(NOW + 1800)
    assert f"created_at_i%3E{NOW + 1800 - 48 * 3600}" in best.url(NOW + 1800)


# Parsing


NEWEST = hn.PAGES["/newest"]


def fetched(body: bytes, status: int = 200) -> Fetched:
    return Fetched(f"{hn.API}/search", status, httpx2.Headers(JSON), body)


def test_reads_stories_from_an_algolia_answer():
    url = "https://news.ycombinator.com/"
    feed = parse(fetched(SEARCH), url, query(url))

    assert (feed.url, feed.title) == (url, "Hacker News")
    # The comment is no article. Points and comment counts are not read.
    [story, ask, show] = feed.entries
    assert story == Entry(
        guid="41000001",
        url="https://engine.example.com/post",
        title="An example engine",
        author="ada",
        published_at=datetime(2026, 11, 2, 9, 30, tzinfo=UTC),
        comments_url="https://news.ycombinator.com/item?id=41000001",
    )
    # A post without a link is its own HN page, with its text as content.
    assert ask == Entry(
        guid="41000002",
        url="https://news.ycombinator.com/item?id=41000002",
        title="Ask HN: What do you read?",
        author="grace",
        published_at=datetime(2026, 11, 2, 8, 0, tzinfo=UTC),
        content="What do you read every morning?<p>I&#x27;m curious.",
        comments_url="https://news.ycombinator.com/item?id=41000002",
    )
    assert (show.url, show.content) == (
        "https://news.ycombinator.com/item?id=41000003",
        None,
    )


def only_entry(hit: dict) -> Entry:
    [entry] = parse(fetched(json.dumps({"hits": [hit]}).encode()), "u", NEWEST).entries
    return entry


def test_a_link_that_is_no_web_page_falls_back_to_the_discussion():
    hit = {"objectID": "7", "title": "A link", "url": "javascript:alert(1)"}

    assert only_entry(hit).url == "https://news.ycombinator.com/item?id=7"


@pytest.mark.parametrize("value", ["soon", True, 1.5, None, 10**20])
def test_an_odd_creation_time_is_left_out(value):
    hit = {"objectID": "7", "title": "T", "created_at_i": value}

    assert only_entry(hit).published_at is None


@pytest.mark.parametrize("value", [None, 7, {"name": "ada"}, ["ada"]])
def test_text_fields_that_are_no_strings_are_left_out(value):
    hit = {"objectID": "7", "title": "T", "author": value, "story_text": value}
    entry = only_entry(hit)

    assert (entry.author, entry.content) == (None, None)


@pytest.mark.parametrize(
    "hit",
    [
        {"title": "No id"},
        {"objectID": "abc", "title": "Odd id"},
        {"objectID": "\u00b2", "title": "A superscript digit"},
        {"objectID": 7, "title": "A number"},
        {"objectID": "7"},
        {"objectID": "7", "title": ["T"]},
    ],
)
def test_hits_without_a_numeric_id_or_title_are_skipped(hit):
    good = {"objectID": "8", "title": "A story"}
    body = json.dumps({"hits": [hit, 3, good]}).encode()

    assert [e.guid for e in parse(fetched(body), "u", NEWEST).entries] == ["8"]


def test_stories_none_of_which_can_be_read_are_no_empty_list():
    body = json.dumps({"hits": [{"id": "7", "headline": "Renamed"}]}).encode()

    with pytest.raises(NotAFeed, match="can't be read"):
        parse(fetched(body), "u", NEWEST)
    assert parse(fetched(b'{"hits": []}'), "u", NEWEST).entries == ()


@pytest.mark.parametrize("body", [b"<html>", b"", b"[]", b'{"message": "x"}', b"\xff"])
def test_an_answer_without_hits_is_not_a_feed(body):
    with pytest.raises(NotAFeed):
        parse(fetched(body), "u", NEWEST)


# Fetching


class Algolia:
    """Answers every request with one response, and records the URLs asked."""

    def __init__(self, response: httpx2.Response | Exception):
        self.response = response
        self.asked: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def run(site: Algolia, call):
    async def main():
        fetcher = Fetcher(transport=httpx2.MockTransport(site))
        try:
            return await call(fetcher)
        finally:
            await fetcher.aclose()

    return asyncio.run(main())


def test_discover_reads_the_source_with_one_query():
    site = Algolia(httpx2.Response(200, headers=JSON, content=SEARCH))
    url = "https://news.ycombinator.com/show"

    feed = run(site, lambda fetcher: HN.discover(fetcher, url))

    assert (feed.url, feed.title, len(feed.entries)) == (url, "Show HN", 3)
    [request] = site.asked
    assert request.startswith(f"{hn.API}/search_by_date?tags=show_hn&hitsPerPage=50")


def test_discover_refuses_an_unsupported_url_without_fetching():
    site = Algolia(httpx2.Response(200, headers=JSON, content=SEARCH))

    with pytest.raises(UnsupportedUrl):
        run(site, lambda f: HN.discover(f, "https://news.ycombinator.com/jobs"))
    assert site.asked == []


@pytest.mark.parametrize(
    "response", [httpx2.Response(503), httpx2.ConnectError("refused")]
)
def test_discover_reports_an_unreachable_search(response):
    with pytest.raises(SourceUnreachable):
        run(
            Algolia(response),
            lambda f: HN.discover(f, "https://news.ycombinator.com/"),
        )


def test_fetch_parses_a_2xx_answer_and_returns_others_as_they_are():
    url = "https://news.ycombinator.com/ask"
    site = Algolia(httpx2.Response(200, headers=JSON, content=SEARCH))
    ok = run(site, lambda f: HN.fetch(f, url))
    limited = run(
        Algolia(httpx2.Response(429, headers={"Retry-After": "60"})),
        lambda f: HN.fetch(f, url),
    )

    [request] = site.asked
    assert request.startswith(f"{hn.API}/search_by_date?tags=ask_hn&")
    assert ok.feed is not None
    assert (ok.feed.title, len(ok.feed.entries)) == ("Ask HN", 3)
    assert (limited.fetched.status, limited.feed) == (429, None)


def test_its_name_and_icon():
    assert HN.name == "hn"
    assert HN.default_icon == "hn"


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://news.ycombinator.com/", "https://news.ycombinator.com/news", True),
        (
            "https://news.ycombinator.com/show/",
            "https://news.ycombinator.com/show",
            True,
        ),
        (
            "https://hn.algolia.com/?query=rust&page=0",
            "https://hn.algolia.com/?page=3&query=%20rust",
            True,
        ),
        ("https://news.ycombinator.com/", "https://news.ycombinator.com/best", False),
        (
            "https://hn.algolia.com/?query=rust",
            "https://hn.algolia.com/?query=go",
            False,
        ),
    ],
)
def test_urls_of_one_search_are_one_source(first, second, same):
    assert (HN.source_key(first) == HN.source_key(second)) is same


def test_only_the_ranked_pages_list_their_stories_at_their_arrival():
    ranked = [
        path
        for path in hn.PAGES
        if parse(
            fetched(SEARCH), "u", query(f"https://news.ycombinator.com{path}")
        ).by_arrival
    ]
    assert ranked == ["/", "/news", "/best"]


def test_a_front_page_added_before_keeps_its_key():
    # Stored with each source: a new field must not change it.
    assert HN.source_key("https://news.ycombinator.com/") == (
        "hn Query(title='', by_date=False, tags='front_page', query='',"
        " max_age=None, start=None, end=None)"
    )


def test_a_source_key_needs_a_supported_url():
    with pytest.raises(UnsupportedUrl):
        HN.source_key("https://news.ycombinator.com/item?id=1")
