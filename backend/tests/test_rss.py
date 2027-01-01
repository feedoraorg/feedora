# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import codecs
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest

from feedora.core.http import Fetched, Fetcher, FetchError
from feedora.items.storage import Entry, primary_subtag, text_language
from feedora.sources import rss
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    NoFeedFound,
    NotAFeed,
    SourceRefused,
    SourceUnreachable,
    UnsupportedUrl,
)
from feedora.sources.rss import RSS, feed_links, parse

FEEDS = Path(__file__).parent / "fixtures" / "feeds"
XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
HTML = {"Content-Type": "text/html; charset=utf-8"}


def feed_file(name: str) -> bytes:
    return (FEEDS / name).read_bytes()


def fetched(body: bytes, url: str, headers=XML) -> Fetched:
    return Fetched(url, 200, httpx2.Headers(headers), body)


def page(head: str, body: str = "") -> bytes:
    return (
        f"<!doctype html><html><head>{head}</head><body>{body}</body></html>".encode()
    )


class Site:
    """Answers each URL from a table, and records the URLs asked for."""

    def __init__(self, answers):
        self.answers = answers
        self.asked: list[str] = []
        self.headers: list[httpx2.Headers] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.asked.append(url)
        self.headers.append(request.headers)
        answer = self.answers.get(url, httpx2.Response(404))
        if isinstance(answer, Exception):
            raise answer
        return answer


def run(site: Site, call):
    async def main():
        fetcher = Fetcher(transport=httpx2.MockTransport(site))
        try:
            return await call(fetcher)
        finally:
            await fetcher.aclose()

    return asyncio.run(main())


def discover(site: Site, url: str):
    return run(site, lambda fetcher: RSS.discover(fetcher, url))


# Parsing


def test_reads_an_rss_feed_into_plain_entries():
    feed = parse(fetched(feed_file("rss.xml"), "https://blog.example.com/feed/"), "u")

    assert feed is not None
    assert feed.title == "Le Journal d'exemple"
    [first, second] = feed.entries
    assert first == Entry(
        guid="post-1",
        url="https://blog.example.com/2026/11/elephants",
        title="Éléphants & girafes",
        author="Ada",
        published_at=datetime(2026, 11, 1, 8, 30, tzinfo=UTC),
        # The full content over the summary, kept as given: iframes included,
        # relative URLs made absolute.
        content='<p>The full text</p><iframe src="https://www.youtube.com/embed/abc">'
        '</iframe><img src="https://blog.example.com/images/elephant.jpg" />',
        comments_url="https://blog.example.com/2026/11/elephants#comments",
        lang="fr",
    )
    # A relative link resolves against the feed's URL; without a guid, the link is
    # one. A comments link that isn't http(s) is dropped. Entries without a web
    # page are skipped.
    assert second == Entry(
        guid="https://blog.example.com/2026/10/relative",
        url="https://blog.example.com/2026/10/relative",
        title="Relative link, no guid",
        content="<p>Only a summary</p>",
        lang="fr",
    )


def test_relative_links_never_take_the_feeds_user_and_password():
    url = "https://reader:s3cret@blog.example.com/feed/"
    feed = parse(fetched(feed_file("rss.xml"), url), url)

    assert feed is not None
    assert feed.entries[1].url == "https://blog.example.com/2026/10/relative"
    assert "s3cret" not in (feed.entries[0].content or "")


def test_reads_an_atom_feed():
    feed = parse(fetched(feed_file("atom.xml"), "https://notes.example.com/a"), "u")

    assert feed is not None
    # HTML titles lose their tags and entities; plain ones are kept as written.
    assert feed.title == "Notes & links"
    [first, second] = feed.entries
    assert first == Entry(
        guid="urn:example:notes:2",
        url="https://notes.example.com/deux",
        title="Deux & trois",
        author="Grace",
        published_at=datetime(2026, 10, 31, 22, 15, tzinfo=UTC),
        content="<p>Le texte</p>",
        # Its content's declared language, not the feed's.
        lang="fr",
    )
    assert second == Entry(
        guid="urn:example:notes:1",
        url="https://notes.example.com/one",
        title="Plain <title>",
        published_at=datetime(2026, 10, 30, 8, 0, tzinfo=UTC),
        content="<p>Summary only</p>",
        lang="en",
    )


def test_tolerates_a_malformed_feed():
    url = "https://broken.example.com/rss"
    feed = parse(fetched(feed_file("malformed.xml"), url), url)

    assert feed is not None
    assert feed.title == "Broken & unescaped"
    assert [(e.url, e.title, e.published_at) for e in feed.entries] == [
        ("https://broken.example.com/first", "First post", None),
        ("https://broken.example.com/second", "Second post", None),
    ]


def test_a_feed_without_a_title_is_named_after_its_host():
    body = b'<rss version="2.0"><channel><item><link>https://x.example.com/a</link>'
    body += b"</item></channel></rss>"
    url = "https://x.example.com/feed"
    feed = parse(fetched(body, url), url)

    assert feed is not None
    assert feed.title == "x.example.com"
    # An untitled entry is named after its text, else its address.
    assert [e.title for e in feed.entries] == ["x.example.com/a"]


def test_a_feed_keeps_only_its_newest_entries(monkeypatch):
    monkeypatch.setattr(rss, "MAX_ENTRIES", 3)
    items = "".join(
        f"<item><link>https://x.example.com/{n}</link>{date}</item>"
        for n, date in [
            (1, "<pubDate>Sat, 31 Oct 2026 10:00:00 GMT</pubDate>"),
            (2, ""),
            (3, "<pubDate>Sun, 01 Nov 2026 10:00:00 GMT</pubDate>"),
            (4, "<pubDate>Thu, 29 Oct 2026 10:00:00 GMT</pubDate>"),
            (5, "<pubDate>Fri, 30 Oct 2026 10:00:00 GMT</pubDate>"),
        ]
    )
    body = f'<rss version="2.0"><channel>{items}</channel></rss>'.encode()
    feed = parse(fetched(body, "https://x.example.com/feed"), "u")

    assert feed is not None
    assert [e.url.rpartition("/")[2] for e in feed.entries] == ["3", "1", "5"]


def test_a_feed_within_the_cap_keeps_its_order():
    feed = parse(fetched(feed_file("atom.xml"), "https://notes.example.com/a"), "u")

    assert feed is not None
    assert rss.MAX_ENTRIES == 200
    assert [e.guid for e in feed.entries] == [
        "urn:example:notes:2",
        "urn:example:notes:1",
    ]


@pytest.mark.parametrize(
    "body",
    [page("<title>A page</title>"), b"", b"not xml at all", b'{"items": []}'],
)
def test_a_document_that_is_no_feed_parses_to_none(body):
    assert parse(fetched(body, "https://example.com/"), "u") is None


@pytest.mark.parametrize(
    "body",
    [
        b'<rss version="2.0"><channel><title>Press</title><item><title>Partial',
        b'<rss version="2.0"><channel><title>Press</title>',
        b'{"version": "https://jsonfeed.org/version/1.1", "items": {"id": 1}}',
    ],
)
def test_a_broken_answer_without_an_entry_is_no_empty_feed(body):
    assert parse(fetched(body, "https://example.com/feed"), "u") is None


def test_a_valid_feed_without_entries_is_a_feed():
    rss = b'<rss version="2.0"><channel><title>Press</title></channel></rss>'
    empty = b'{"version": "https://jsonfeed.org/version/1.1", "items": []}'
    for body in (rss, empty):
        feed = parse(fetched(body, "https://example.com/feed"), "u")
        assert feed is not None and feed.entries == ()


def atom_entry(inner: str) -> Entry:
    body = f"""<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en">
    <title>Journal</title><entry xml:lang="ar"><id>1</id><title>A</title>
    <link href="https://example.com/1"/>{inner}</entry></feed>"""
    feed = parse(fetched(body.encode(), "https://example.com/feed"), "u")
    assert feed is not None
    [entry] = feed.entries
    return entry


@pytest.mark.parametrize(
    ("inner", "content"),
    [
        (
            '<content type="text">Use &lt;button&gt; &amp;amp; a &lt;div&gt;\n\n'
            "Then stop.</content>",
            "<p>Use &lt;button&gt; &amp;amp; a &lt;div&gt;</p><p>Then stop.</p>",
        ),
        ("<summary>1 &lt; 2</summary>", "<p>1 &lt; 2</p>"),
        # HTML that a feed doesn't say it sends.
        ("<content>&lt;p&gt;Hello&lt;/p&gt;</content>", "<p>Hello</p>"),
        ('<content type="html">&lt;br&gt;Hi &lt;x&gt;</content>', "<br />Hi <x>"),
        # A content elsewhere leaves the summary.
        (
            '<content src="https://example.com/1.html"/><summary>Useful</summary>',
            "<p>Useful</p>",
        ),
    ],
)
def test_atoms_plain_text_is_kept_as_it_reads(inner, content):
    entry = atom_entry(inner)

    assert entry.content == content
    assert entry.lang == "ar"


def test_entries_that_share_a_guid_are_told_apart_by_their_address():
    items = "".join(
        f"<item><title>{n}</title><guid isPermaLink='false'>{guid}</guid>"
        f"<link>https://example.com/{n}</link></item>"
        for n, guid in [(1, "same"), (2, "same"), (3, "own"), (3, "own")]
    )
    body = f'<rss version="2.0"><channel><title>P</title>{items}</channel></rss>'

    feed = parse(fetched(body.encode(), "https://example.com/feed"), "u")

    assert feed is not None
    assert [entry.guid for entry in feed.entries] == [
        "https://example.com/1",
        "https://example.com/2",
        "own",
        "own",
    ]


def test_a_body_is_never_read_as_a_file_name(tmp_path):
    feed = tmp_path / "feed.xml"
    feed.write_bytes(feed_file("rss.xml"))

    assert parse(fetched(str(feed).encode(), "https://example.com/"), "u") is None


@pytest.mark.parametrize(
    ("tag", "primary"),
    [
        ("fr-FR", "fr"),
        ("en_US", "en"),
        (" DE ", "de"),
        ("fil", "fil"),
        ("x-klingon", None),
        ("english", None),
        ("", None),
        (None, None),
    ],
)
def test_languages_are_reduced_to_their_primary_subtag(tag, primary):
    assert primary_subtag(tag) == primary


@pytest.mark.parametrize(
    ("tag", "language"),
    [
        ("fr-FR", "fr"),
        ("zh", "zh"),
        ("zh-CN", "zh"),
        ("zh-Hans-HK", "zh"),
        ("zh-TW", "zh-Hant"),
        ("zh_HK", "zh-Hant"),
        ("zh-Hant", "zh-Hant"),
        (None, None),
    ],
)
def test_an_article_in_traditional_chinese_keeps_its_script(tag, language):
    assert text_language(tag) == language


def test_parsing_runs_on_the_parsing_thread(monkeypatch):
    threads = []
    real = rss.feedparser.parse

    def recording(*args, **kwargs):
        threads.append(threading.current_thread().name)
        return real(*args, **kwargs)

    monkeypatch.setattr(rss.feedparser, "parse", recording)
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))})

    run(site, lambda fetcher: RSS.fetch(fetcher, url))

    assert len(threads) == 1
    assert threads[0].startswith("parsing")
    assert threads[0] != threading.main_thread().name


# Autodiscovery


def test_a_feed_url_is_the_source():
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))})

    found = discover(site, url)

    assert isinstance(found, Feed)
    assert (found.url, found.title, len(found.entries)) == (
        url,
        "Le Journal d'exemple",
        2,
    )
    assert site.asked == [url]


def test_a_redirected_feed_keeps_the_url_asked_for():
    # The fetch loop, not discovery, decides when a redirect rewrites the URL.
    url = "https://blog.example.com/feed"
    site = Site(
        {
            url: httpx2.Response(302, headers={"Location": "/feed/?v=2"}),
            "https://blog.example.com/feed/?v=2": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, url)

    assert isinstance(found, Feed)
    assert found.url == url


def test_a_page_with_one_feed_link_leads_to_that_feed():
    site = Site(
        {
            "https://blog.example.com/2026/post": httpx2.Response(
                200,
                headers=HTML,
                content=page(
                    '<link rel="alternate" type="application/rss+xml" href="../feed/">'
                ),
            ),
            "https://blog.example.com/feed/": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, "https://blog.example.com/2026/post")

    assert isinstance(found, Feed)
    assert found.url == "https://blog.example.com/feed/"
    assert found.title == "Le Journal d'exemple"


def test_a_page_with_several_feed_links_offers_them_all():
    head = (
        '<link rel="alternate" type="application/rss+xml" title="Posts" href="/feed">'
        '<link rel="stylesheet" type="text/css" href="/style.css">'
        '<link rel="Alternate home" type="application/atom+xml; charset=utf-8"'
        ' title=" All  comments " href="https://blog.example.com/comments.atom"/>'
        '<link rel="alternate" type="application/rss+xml" title="Again" href="/feed">'
        '<link rel="alternate" type="application/feed+json" href="/feed.json">'
        '<link rel="alternate" type="application/rss+xml" href="javascript:alert(1)">'
        '<link rel="alternate" type="application/rss+xml">'
        '<link rel="alternate" hreflang="de" href="/de/">'
    )
    body = '<link rel="alternate" type="application/rss+xml" href="/body-feed">'
    site = Site(
        {
            "https://blog.example.com/": httpx2.Response(
                200, headers=HTML, content=page(head, body)
            )
        }
    )

    found = discover(site, "https://blog.example.com/")

    assert found == [
        FeedLink("https://blog.example.com/feed", "Posts"),
        FeedLink("https://blog.example.com/comments.atom", "All comments"),
    ]
    # Nothing beyond the page is fetched before the user picks one.
    assert site.asked == ["https://blog.example.com/"]


def test_a_page_in_another_charset_is_decoded_by_its_header():
    head = '<link rel="alternate" type="application/rss+xml" title="Été" href="/f">'
    site = Site(
        {
            "https://example.com/": httpx2.Response(
                200,
                headers={"Content-Type": "text/html; charset=ISO-8859-1"},
                content=page(head + head.replace("/f", "/g"))
                .decode()
                .encode("latin-1"),
            )
        }
    )

    found = discover(site, "https://example.com/")

    assert found == [
        FeedLink("https://example.com/f", "Été"),
        FeedLink("https://example.com/g", "Été"),
    ]


def test_a_page_with_a_byte_order_mark_is_decoded_by_it():
    head = '<link rel="alternate" type="application/rss+xml" title="Été" href="/f">'
    body = codecs.BOM_UTF16_LE + page(head).decode().encode("utf-16-le")
    site = Site(
        {
            "https://example.com/": httpx2.Response(
                200, headers={"Content-Type": "text/html"}, content=body
            ),
            "https://example.com/f": httpx2.Response(200, content=page("")),
        }
    )

    # The one link found is fetched, and turns out to be no feed (nor are the
    # guessed addresses tried after it).
    with pytest.raises(NotAFeed):
        discover(site, "https://example.com/")
    assert site.asked[:2] == ["https://example.com/", "https://example.com/f"]


def test_without_feed_links_the_usual_paths_are_tried_in_order():
    atom = feed_file("atom.xml")
    site = Site(
        {
            "https://notes.example.com/about": httpx2.Response(
                200, headers=HTML, content=page("<title>About</title>")
            ),
            # /feed is missing, and /rss.xml is a page.
            "https://notes.example.com/rss.xml": httpx2.Response(
                200, headers=HTML, content=page("")
            ),
            "https://notes.example.com/atom.xml": httpx2.Response(200, content=atom),
        }
    )

    found = discover(site, "https://notes.example.com/about")

    assert isinstance(found, Feed)
    assert found.url == "https://notes.example.com/atom.xml"
    assert site.asked == [
        "https://notes.example.com/about",
        # Under the page's own path first.
        "https://notes.example.com/about/feed",
        "https://notes.example.com/about/rss",
        "https://notes.example.com/about/feed.rss",
        "https://notes.example.com/feed",
        "https://notes.example.com/rss.xml",
        "https://notes.example.com/atom.xml",
    ]


@pytest.mark.parametrize(
    "path",
    ["/rss", "/feed.xml", "/index.xml", "/latest.rss"],
    ids=["tumblr-ghost", "jekyll", "hugo", "discourse"],
)
def test_a_generators_usual_feed_path_is_found(path):
    home = "https://site.example.com/"
    site = Site(
        {
            home: httpx2.Response(200, headers=HTML, content=page("")),
            f"https://site.example.com{path}": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, home)

    assert isinstance(found, Feed)
    assert found.url == f"https://site.example.com{path}"


def test_a_refused_page_leads_to_a_generators_feed():
    """Tumblr refuses Feedora's page fetch but serves its feed at /rss."""
    home = "https://staff.example.com/"
    site = Site(
        {
            home: httpx2.Response(403),
            "https://staff.example.com/rss": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, home)

    assert isinstance(found, Feed)
    assert found.url == "https://staff.example.com/rss"


def test_a_blogs_feed_under_its_own_path_is_found():
    """Stripe's blog: `/blog/feed.rss`, and nothing at the site's root."""
    site = Site(
        {
            "https://pay.example.com/blog?page=2": httpx2.Response(
                200, headers=HTML, content=page("<title>Blog</title>")
            ),
            "https://pay.example.com/blog/feed.rss": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, "https://pay.example.com/blog?page=2")

    assert isinstance(found, Feed)
    assert found.url == "https://pay.example.com/blog/feed.rss"
    assert site.asked[1:] == [
        "https://pay.example.com/blog/feed",
        "https://pay.example.com/blog/rss",
        "https://pay.example.com/blog/feed.rss",
    ]


def test_a_files_folder_is_its_page_path():
    url = "https://notes.example.com/news/index.html"
    site = Site({url: httpx2.Response(200, headers=HTML, content=page(""))})

    with pytest.raises(NoFeedFound):
        discover(site, url)
    assert site.asked[1:4] == [
        "https://notes.example.com/news/feed",
        "https://notes.example.com/news/rss",
        "https://notes.example.com/news/feed.rss",
    ]


def test_no_feed_found_names_the_url_masked():
    site = Site(
        {
            "https://example.com/?token=s3cret": httpx2.Response(
                200, headers=HTML, content=page("")
            ),
            "https://example.com/feed": httpx2.ConnectError("refused"),
        }
    )

    with pytest.raises(NoFeedFound) as raised:
        discover(site, "https://example.com/?token=s3cret")

    assert str(raised.value) == "No feed found at https://example.com/?token=***"
    assert len(site.asked) == 8


def test_a_single_feed_link_that_is_no_feed_is_reported():
    site = Site(
        {
            "https://example.com/": httpx2.Response(
                200,
                headers=HTML,
                content=page(
                    '<link rel="alternate" type="application/rss+xml" href="/f">'
                ),
            ),
            "https://example.com/f": httpx2.Response(200, content=page("")),
        }
    )

    with pytest.raises(NotAFeed):
        discover(site, "https://example.com/")


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx2.Response(404), "https://***@example.com/feed answered 404"),
        (
            httpx2.ConnectError("refused"),
            "Could not fetch https://***@example.com/feed: refused",
        ),
    ],
)
def test_an_unreachable_url_is_reported(answer, message):
    url = "https://user:pass@example.com/feed"
    site = Site({url: answer})

    with pytest.raises(SourceUnreachable) as raised:
        discover(site, url)

    assert str(raised.value) == message
    assert isinstance(raised.value.__cause__, FetchError | None)


# Fetching a stored source


def test_a_fetch_sends_the_given_headers_and_parses_a_2xx_answer():
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))})

    polled = run(site, lambda f: RSS.fetch(f, url, {"If-None-Match": '"v1"'}))

    assert site.headers[0]["if-none-match"] == '"v1"'
    assert polled.fetched.status == 200
    assert polled.feed is not None
    assert len(polled.feed.entries) == 2


@pytest.mark.parametrize("status", [304, 410, 429, 500])
def test_a_fetch_returns_other_statuses_unparsed(status):
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(status)})

    polled = run(site, lambda f: RSS.fetch(f, url))

    assert (polled.fetched.status, polled.feed) == (status, None)


def test_a_fetch_of_something_else_than_a_feed_fails():
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(200, headers=HTML, content=page(""))})

    with pytest.raises(NotAFeed):
        run(site, lambda f: RSS.fetch(f, url))


def test_a_fetch_without_an_answer_raises_the_fetch_error():
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.ConnectError("refused")})

    with pytest.raises(FetchError):
        run(site, lambda f: RSS.fetch(f, url))


# The kind


@pytest.mark.parametrize(
    ("url", "accepted"),
    [
        ("https://blog.example.com/", True),
        ("http://blog.example.com/feed.xml", True),
        ("blog.example.com/feed", False),
        ("ftp://blog.example.com/feed", False),
        ("https:///feed", False),
    ],
)
def test_accepts_any_http_url(url, accepted):
    assert RSS.accepts(url) is accepted


def test_its_name():
    assert RSS.name == "rss"


def atom(head: str) -> Fetched:
    body = (
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        f"<title>T</title>{head}</feed>"
    ).encode()
    return fetched(body, "https://notes.example.com/atom.xml")


@pytest.mark.parametrize(
    ("head", "icon"),
    [
        (
            "<logo>https://e.example/logo.png</logo><icon>https://e.example/i.png</icon>",
            "https://e.example/i.png",
        ),
        ("<logo>https://e.example/logo.png</logo>", "https://e.example/logo.png"),
        ("<icon>/icon.png</icon>", "https://notes.example.com/icon.png"),
        # The page's CSP would block it.
        ("<icon>http://e.example/i.png</icon>", None),
        ("<icon>javascript:alert(1)</icon>", None),
        ("", None),
    ],
)
def test_a_feed_declares_its_https_icon(head, icon):
    feed = parse(atom(head), "u")

    assert feed is not None
    assert feed.icon_url == icon


def test_an_rss_feed_declares_its_image():
    body = (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
        b"<image><url>https://e.example/i.png</url></image></channel></rss>"
    )
    feed = parse(fetched(body, "https://e.example/feed"), "u")

    assert feed is not None
    assert feed.icon_url == "https://e.example/i.png"


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://example.com/feed/", "http://www.example.com/feed", True),
        ("https://example.com/feed?utm_source=x", "https://example.com/feed", True),
        ("https://example.com/feed?token=a", "https://example.com/feed?token=b", False),
        ("https://example.com/feed", "https://example.com/rss", False),
    ],
)
def test_one_feed_at_equivalent_urls_is_one_source(first, second, same):
    assert (RSS.source_key(first) == RSS.source_key(second)) is same


def test_a_source_key_needs_a_web_address():
    with pytest.raises(UnsupportedUrl):
        RSS.source_key("ftp://example.com/feed")


def test_titles_are_cut_to_a_bound():
    long = "word " * 1000
    body = (
        f'<?xml version="1.0"?><rss version="2.0"><channel><title>{long}</title>'
        f"<item><title>{long}</title><link>https://e.example/1</link></item>"
        "</channel></rss>"
    ).encode()
    feed = parse(fetched(body, "https://e.example/feed"), "u")

    assert feed is not None
    assert len(feed.title) == rss.MAX_TITLE
    assert len(feed.entries[0].title) == rss.MAX_TITLE


def test_titles_lose_their_control_characters():
    body = (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>Blog&#x85;</title>'
        b"<item><title>One&#x9;&#x7f;two&#x7f;</title><link>https://e.example/1</link>"
        b"</item></channel></rss>"
    )
    feed = parse(fetched(body, "https://e.example/feed"), "u")

    assert feed is not None
    assert (feed.title, feed.entries[0].title) == ("Blog", "One two")


def test_a_page_offers_a_bounded_number_of_feed_links():
    head = "".join(
        f'<link rel="alternate" type="application/rss+xml" href="/f{n}"'
        f' title="{"t" * 1000}">'
        for n in range(100)
    )
    links = feed_links(fetched(page(head), "https://e.example/", HTML))

    assert len(links) == rss.MAX_FEED_LINKS
    assert all(len(link.title or "") == rss.MAX_TITLE for link in links)


# Sites that refuse feed readers


class BrowsersOnly(Site):
    """A site that answers its table to browsers only, and `refusal` to others."""

    def __init__(self, answers, refusal: int = 403):
        super().__init__(answers)
        self.refusal = refusal

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.headers["user-agent"].startswith("Mozilla/"):
            return super().__call__(request)
        self.asked.append(str(request.url))
        self.headers.append(request.headers)
        return httpx2.Response(self.refusal)


@pytest.mark.parametrize("refusal", [403, 429])
def test_a_feed_that_refuses_feedora_is_found_as_a_browser(refusal):
    url = "https://picky.example.com/rss.xml"
    answers = {url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))}
    site = BrowsersOnly(answers, refusal)

    found = discover(site, url)

    assert isinstance(found, Feed)
    assert (found.title, found.as_browser) == ("Le Journal d'exemple", True)
    # Feedora's own identity first, then once as a browser.
    agents = [headers["user-agent"].split("/")[0] for headers in site.headers]
    assert agents == ["Feedora", "Mozilla"]


def test_a_feed_that_answers_feedora_is_not_read_as_a_browser():
    url = "https://blog.example.com/feed/"
    site = Site({url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))})

    found = discover(site, url)

    assert isinstance(found, Feed) and found.as_browser is False
    assert len(site.asked) == 1


def test_a_page_that_refuses_feedora_leads_to_its_feed_as_a_browser():
    feed_url = "https://picky.example.com/feed.xml"
    head = f'<link rel="alternate" type="application/rss+xml" href="{feed_url}">'
    site = BrowsersOnly(
        {
            "https://picky.example.com/": httpx2.Response(
                200, headers=HTML, content=page(head)
            ),
            feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
        }
    )

    found = discover(site, "https://picky.example.com/")

    assert isinstance(found, Feed)
    assert (found.url, found.as_browser) == (feed_url, True)


def test_a_site_that_refuses_browsers_too_allows_no_feed_reader():
    url = "https://closed.example.com/rss.xml"
    site = Site({url: httpx2.Response(403)})

    with pytest.raises(SourceRefused, match="doesn't allow feed readers"):
        discover(site, url)
    # The refused URL itself is not guessed again.
    assert site.asked == [
        url,
        url,
        "https://closed.example.com/feed",
        "https://closed.example.com/atom.xml",
        "https://closed.example.com/rss",
        "https://closed.example.com/feed.xml",
        "https://closed.example.com/index.xml",
        "https://closed.example.com/latest.rss",
    ]


def test_a_guarded_page_leads_to_the_feed_its_site_serves():
    home = "https://guarded.example.com/"
    feed_url = "https://guarded.example.com/feed"
    site = Site(
        {
            home: httpx2.Response(403, headers=HTML, content=page("Just a moment")),
            feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
        }
    )

    feed = discover(site, home)

    assert isinstance(feed, Feed)
    assert (feed.url, feed.as_browser) == (feed_url, False)
    assert site.asked == [home, feed_url]


def test_a_site_without_a_feed_never_sees_feedoras_name():
    home = "https://news.example.com/latest"
    site = Site({home: httpx2.Response(200, headers=HTML, content=page(""))})

    with pytest.raises(NoFeedFound):
        discover(site, home)

    assert len(site.asked) > 1
    assert all(h["user-agent"].startswith("Mozilla/") for h in site.headers)


def test_a_page_leads_to_its_feed_which_is_asked_by_name():
    home, feed_url = "https://blog.example.com/", "https://blog.example.com/posts"
    head = f'<link rel="alternate" type="application/rss+xml" href="{feed_url}">'
    answers = {
        home: httpx2.Response(200, headers=HTML, content=page(head)),
        feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
    }
    site = Site(answers)

    feed = discover(site, home)

    assert isinstance(feed, Feed) and feed.as_browser is False
    agents = [h["user-agent"].split("/")[0] for h in site.headers]
    assert agents == ["Mozilla", "Feedora"]


def test_a_guarded_page_whose_site_serves_no_feed_allows_no_feed_reader():
    home = "https://guarded.example.com/"
    site = Site({home: httpx2.Response(403)})

    with pytest.raises(SourceRefused, match="doesn't allow feed readers"):
        discover(site, home)


CHALLENGE = (
    '<html><head><script src="/_fs-ch-1T1wmsGaOgGaSxcX/script.js"></script>'
    "</head><body><noscript>Enable JavaScript</noscript></body></html>"
)


def test_a_bot_check_that_answers_200_allows_no_feed_reader():
    """Fastly's challenge answers 200 with a page that only loads its script:
    "no feed found" would tell the reader not to look further."""
    home = "https://guarded.example.com/pixels/"
    site = Site({home: httpx2.Response(200, headers=HTML, content=CHALLENGE)})

    with pytest.raises(SourceRefused, match="doesn't allow feed readers"):
        discover(site, home)


def test_a_bot_check_that_answers_200_still_leads_to_a_guessed_feed():
    home = "https://guarded.example.com/"
    feed_url = "https://guarded.example.com/rss.xml"
    site = Site(
        {
            home: httpx2.Response(200, headers=HTML, content=CHALLENGE),
            feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
        }
    )

    assert isinstance(discover(site, home), Feed)


def test_a_page_with_links_and_a_challenge_script_has_just_no_feed():
    """Cloudflare adds its script to ordinary pages too."""
    links = "".join(f"<a href='/a/{n}'>A {n}</a>" for n in range(6))
    content = CHALLENGE.replace("<noscript>", links + "<noscript>")
    home = "https://plain.example.com/"
    site = Site({home: httpx2.Response(200, headers=HTML, content=content)})

    with pytest.raises(NoFeedFound):
        discover(site, home)


def test_a_source_read_as_a_browser_is_fetched_as_one_at_once():
    url = "https://picky.example.com/rss.xml"
    answers = {url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))}
    site = BrowsersOnly(answers)

    polled = run(site, lambda fetcher: RSS.fetch(fetcher, url, None, True))

    assert polled.feed is not None and polled.fetched.as_browser
    assert [h["user-agent"].split("/")[0] for h in site.headers] == ["Mozilla"]


def test_a_source_that_starts_refusing_feedora_is_fetched_as_a_browser():
    url = "https://picky.example.com/rss.xml"
    answers = {url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))}
    site = BrowsersOnly(answers)

    polled = run(site, lambda fetcher: RSS.fetch(fetcher, url))

    assert polled.feed is not None and polled.fetched.as_browser
    assert len(site.asked) == 2


def test_a_rate_limited_source_is_not_fetched_as_a_browser():
    url = "https://picky.example.com/rss.xml"
    site = BrowsersOnly({url: httpx2.Response(200, headers=XML)}, refusal=429)

    polled = run(site, lambda fetcher: RSS.fetch(fetcher, url))

    assert (polled.fetched.status, polled.feed) == (429, None)
    assert len(site.asked) == 1


# JSON Feed

JSON = {"Content-Type": "application/feed+json"}
JSON_VERSION = "https://jsonfeed.org/version/1.1"


def test_reads_a_json_feed_into_plain_entries():
    url = "https://json.example.com/feed.json"
    feed = parse(fetched(feed_file("feed.json"), url, JSON), url)

    assert feed is not None
    assert (feed.title, feed.icon_url, feed.site_url) == (
        "Le Carnet JSON",
        "https://json.example.com/icon-512.png",
        "https://json.example.com/",
    )
    # Items without an http(s) page, and members that are no item, are skipped.
    assert feed.entries == (
        Entry(
            guid="post-1",
            url="https://json.example.com/2026/11/elephants",
            title="Éléphants & girafes",
            author="Ada",
            published_at=datetime(2026, 11, 1, 7, 30, tzinfo=UTC),
            content="<p>The full text</p>",
            lang="en",
        ),
        # A number as id; a relative link; plain text as escaped paragraphs and
        # its start as the title; 1.0's author; a time without a zone is UTC.
        Entry(
            guid="42",
            url="https://json.example.com/2026/10/relative",
            title="First paragraph <b>not bold</b>. Second one.",
            author="Linus",
            published_at=datetime(2026, 10, 2, 10, 0, tzinfo=UTC),
            content="<p>First paragraph &lt;b&gt;not bold&lt;/b&gt;.</p>"
            "<p>Second one.</p>",
            lang="fr",
        ),
        Entry(
            guid="external",
            url="https://elsewhere.example.org/story",
            title="Elsewhere",
            content="<p>Only a summary</p>",
            lang="fr",
        ),
    )


def test_a_json_feed_is_read_whatever_its_content_type():
    url = "https://daring.example.com/feeds/json"
    body = b'\xef\xbb\xbf \n{"version": "https://jsonfeed.org/version/1", "items": []}'

    feed = parse(fetched(body, url, {"Content-Type": "text/plain"}), url)

    assert feed is not None
    assert (feed.title, feed.entries, feed.icon_url) == ("daring.example.com", (), None)


def test_one_bad_value_in_a_json_feed_spoils_nothing_else():
    url = "https://json.example.com/feed.json"
    document = {
        "version": JSON_VERSION,
        "title": "Half \ud83d",
        "home_page_url": "https://[site]/",
        "icon": "https://[cdn]/icon.png",
        "favicon": "https://json.example.com/icon.png",
        "items": [
            {"id": "1", "url": "/1", "title": "Before our era", "date_published": date}
            for date in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-05:00")
        ],
    }

    feed = parse(fetched(json.dumps(document).encode(), url, JSON), url)

    assert feed is not None
    assert feed.title == "Half \ufffd"
    assert (feed.site_url, feed.icon_url) == (None, "https://json.example.com/icon.png")
    assert [entry.published_at for entry in feed.entries] == [None, None]


@pytest.mark.parametrize(
    ("codes", "shown"),
    [
        # An emoji written as the two halves UTF-16 makes of it.
        ("&#55357;&#56832;", "\U0001f600"),
        ("&#xD83D;&#xDE00;", "\U0001f600"),
        ("&#x1F600;&#233;", "\U0001f600é"),
        ("&#55357;", "\ufffd"),
        ("&#99999999999;", "\ufffd"),
        # Python reads no number past 4,300 digits.
        (f"&#{'9' * 5000};", "\ufffd"),
        (f"&amp;#{'9' * 5000};", "\ufffd"),
    ],
)
def test_a_character_code_feedparser_can_not_take_spoils_no_feed(codes, shown):
    url = "https://blog.example.com/feed"
    body = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        f"<item><title>Hello {codes}</title><link>https://blog.example.com/1</link>"
        "</item></channel></rss>"
    )

    feed = parse(fetched(body.encode(), url), url)

    assert feed is not None
    assert [entry.title for entry in feed.entries] == [f"Hello {shown}"]


@pytest.mark.parametrize(
    "body",
    [
        b'{"version": "1.1", "items": []}',
        b'{"title": "No version"}',
        b'{"version": "https://jsonfeed.org/version/1.1", "items": [',
        b"[1, 2]",
        b"{" * 100_000,
        b'{"version": "https://jsonfeed.org/version/1.1", "items": {"a": 1}}',
    ],
)
def test_other_json_is_no_feed(body):
    parsed = parse(fetched(body, "u", {"Content-Type": "application/json"}), "u")

    assert parsed is None or parsed.entries == ()


def test_a_json_feed_keeps_only_its_newest_entries(monkeypatch):
    monkeypatch.setattr(rss, "MAX_ENTRIES", 2)
    items = [
        {
            "id": str(day),
            "url": f"https://j.example.com/{day}",
            "date_published": f"2026-11-0{day}T00:00:00Z",
        }
        for day in (1, 3, 2)
    ]
    body = json.dumps({"version": JSON_VERSION, "items": items}).encode()

    feed = parse(fetched(body, "u", JSON), "u")

    assert feed is not None
    assert [e.guid for e in feed.entries] == ["3", "2"]


def test_a_page_with_an_endless_character_code_still_links_its_feed():
    head = (
        f'<meta name="description" content="&#{"9" * 5000};">'
        '<link rel="alternate" type="application/rss+xml" href="/feed">'
    )
    links = feed_links(fetched(page(head), "https://blog.example.com/", HTML))

    assert [link.url for link in links] == ["https://blog.example.com/feed"]


def test_a_page_links_its_json_feed_but_not_other_json():
    head = (
        '<link rel="alternate" type="application/json" href="/wp-json/wp/v2/posts/1">'
        '<link rel="alternate" type="application/feed+json" href="/feed.json">'
    )
    links = feed_links(fetched(page(head), "https://json.example.com/", HTML))

    assert links == [FeedLink("https://json.example.com/feed.json", None)]


def test_a_pages_json_feed_link_gives_way_to_its_rss_one():
    """Mostly the same feed again: one link leads to its feed, no picker."""
    head = (
        '<link rel="alternate" type="application/feed+json" href="/feed.json">'
        '<link rel="alternate" type="application/atom+xml" href="/atom.xml">'
    )
    links = feed_links(fetched(page(head), "https://json.example.com/", HTML))

    assert links == [FeedLink("https://json.example.com/atom.xml", None)]


def test_a_json_feed_url_is_the_source():
    url = "https://json.example.com/feed.json"
    site = Site(
        {url: httpx2.Response(200, headers=JSON, content=feed_file("feed.json"))}
    )

    found = discover(site, url)

    assert isinstance(found, Feed)
    assert (found.url, len(found.entries)) == (url, 3)


# Known feed addresses


GITHUB_REPO = "https://github.com/astral-sh/uv"
ATOM = {"Content-Type": "application/atom+xml; charset=utf-8"}


def test_a_github_repository_offers_its_releases_tags_and_commits():
    """Its page links no feed."""
    site = Site(
        {
            GITHUB_REPO: httpx2.Response(200, headers=HTML, content=page("")),
            **{
                f"{GITHUB_REPO}/{name}.atom": httpx2.Response(
                    200, headers=ATOM, content=feed_file("atom.xml")
                )
                for name in ("releases", "tags", "commits")
            },
        }
    )

    found = discover(site, GITHUB_REPO)

    assert found == [
        FeedLink(f"{GITHUB_REPO}/releases.atom", "Notes & links"),
        FeedLink(f"{GITHUB_REPO}/tags.atom", "Notes & links"),
        FeedLink(f"{GITHUB_REPO}/commits.atom", "Notes & links"),
    ]
    assert site.asked[1:] == [
        f"{GITHUB_REPO}/releases.atom",
        f"{GITHUB_REPO}/tags.atom",
        f"{GITHUB_REPO}/commits.atom",
    ]


def test_a_github_repository_with_one_feed_that_parses_is_that_feed():
    site = Site(
        {
            f"{GITHUB_REPO}/tree/main": httpx2.Response(
                200, headers=HTML, content=page("")
            ),
            f"{GITHUB_REPO}/commits.atom": httpx2.Response(
                200, headers=ATOM, content=feed_file("atom.xml")
            ),
        }
    )

    found = discover(site, f"{GITHUB_REPO}/tree/main")

    assert isinstance(found, Feed)
    assert found.url == f"{GITHUB_REPO}/commits.atom"


def test_a_github_repository_without_feeds_falls_back_to_the_usual_guesses():
    site = Site({GITHUB_REPO: httpx2.Response(200, headers=HTML, content=page(""))})

    with pytest.raises(NoFeedFound):
        discover(site, GITHUB_REPO)
    assert site.asked[4:] == [
        f"{GITHUB_REPO}/feed",
        f"{GITHUB_REPO}/rss",
        f"{GITHUB_REPO}/feed.rss",
        "https://github.com/feed",
        "https://github.com/rss.xml",
        "https://github.com/atom.xml",
        "https://github.com/rss",
        "https://github.com/feed.xml",
        "https://github.com/index.xml",
        "https://github.com/latest.rss",
    ]


def test_a_pages_own_feed_links_win_over_known_addresses():
    releases = f"{GITHUB_REPO}/releases"
    head = f'<link rel="alternate" type="application/atom+xml" href="{releases}.atom">'
    site = Site(
        {
            releases: httpx2.Response(200, headers=HTML, content=page(head)),
            f"{releases}.atom": httpx2.Response(
                200, headers=ATOM, content=feed_file("atom.xml")
            ),
        }
    )

    found = discover(site, releases)

    assert isinstance(found, Feed)
    assert site.asked == [releases, f"{releases}.atom"]


def test_a_github_user_leads_to_their_activity_feed():
    user = "https://github.com/torvalds"
    site = Site(
        {
            user: httpx2.Response(200, headers=HTML, content=page("")),
            f"{user}.atom": httpx2.Response(
                200, headers=ATOM, content=feed_file("atom.xml")
            ),
        }
    )

    found = discover(site, user)

    assert isinstance(found, Feed)
    assert found.url == f"{user}.atom"
    assert site.asked == [user, f"{user}.atom"]


def test_a_refused_page_still_leads_to_its_known_feeds():
    user = "https://github.com/torvalds"
    site = Site(
        {
            user: httpx2.Response(403),
            f"{user}.atom": httpx2.Response(
                200, headers=ATOM, content=feed_file("atom.xml")
            ),
        }
    )

    found = discover(site, user)

    assert isinstance(found, Feed)
    assert found.url == f"{user}.atom"


def test_a_refused_reddit_page_asks_no_guessed_feed():
    """Reddit keeps no feeds, and answers guesses with 429s."""
    listing = "https://www.reddit.com/r/python/top/?t=week"
    site = Site({listing: httpx2.Response(403)})

    with pytest.raises(SourceRefused):
        discover(site, listing)

    assert set(site.asked) == {listing}


def test_a_refused_password_is_not_sent_to_other_addresses():
    url = "https://reader:secret@private.example.com/members/feed.xml"
    site = Site({url: httpx2.Response(403)})

    with pytest.raises(SourceRefused):
        discover(site, url)

    # Once by name and once as a browser.
    assert site.asked == [url, url]


def test_a_429_ends_the_guessing():
    """A site that asks for fewer requests would refuse the next guesses too."""
    page_url = "https://busy.example.com/news"
    site = Site(
        {
            page_url: httpx2.Response(403),
            f"{page_url}/feed": httpx2.Response(429),
        }
    )

    with pytest.raises(SourceRefused):
        discover(site, page_url)

    assert set(site.asked) == {page_url, f"{page_url}/feed"}


def test_a_429_keeps_the_known_feeds_already_found():
    repo = "https://github.com/astral-sh/uv"
    site = Site(
        {
            repo: httpx2.Response(200, headers=HTML, content=page("")),
            f"{repo}/releases.atom": httpx2.Response(
                200, headers=ATOM, content=feed_file("atom.xml")
            ),
            f"{repo}/tags.atom": httpx2.Response(429),
        }
    )

    found = discover(site, repo)

    assert isinstance(found, Feed)
    assert found.url == f"{repo}/releases.atom"
    assert f"{repo}/commits.atom" not in site.asked


def test_a_wrong_feed_link_falls_back_to_the_known_address():
    """arXiv's archive pages link `/rss/`, which is no feed."""
    archive = "https://arxiv.org/archive/astro-ph"
    feed_url = "https://rss.arxiv.org/rss/astro-ph"
    head = '<link rel="alternate" type="application/rss+xml" href="/rss/">'
    site = Site(
        {
            archive: httpx2.Response(200, headers=HTML, content=page(head)),
            "https://arxiv.org/rss/": httpx2.Response(
                200, headers=HTML, content=page("")
            ),
            feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
        }
    )

    found = discover(site, archive)

    assert isinstance(found, Feed)
    assert found.url == feed_url
    assert site.asked == [archive, "https://arxiv.org/rss/", feed_url]


SECTION = "https://news.example.com/world/"


def section(answer: httpx2.Response | Exception, head: str = "", **more) -> Site:
    """A section's page that links one feed, `/world/daily`, on a site whose
    general feed answers."""
    link = '<link rel="alternate" type="application/rss+xml" href="daily">'
    found = httpx2.Response(200, headers=XML, content=feed_file("rss.xml"))
    return Site(
        {
            SECTION: httpx2.Response(200, headers=HTML, content=page(head + link)),
            f"{SECTION}daily": answer,
            "https://news.example.com/feed": found,
            **more,
        }
    )


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(429, headers={"Retry-After": "3600"}),
        httpx2.Response(503),
        httpx2.ReadTimeout("slow"),
    ],
)
def test_a_feed_link_that_fails_for_now_is_not_replaced_by_another_feed(answer):
    site = section(answer)

    with pytest.raises(SourceUnreachable):
        discover(site, SECTION)

    assert set(site.asked) == {SECTION, f"{SECTION}daily"}


def test_a_feed_link_that_is_missing_leads_to_the_pages_json_feed():
    head = '<link rel="alternate" type="application/feed+json" href="daily.json">'
    json_feed = httpx2.Response(200, headers=JSON, content=feed_file("feed.json"))
    site = section(httpx2.Response(404), head, **{f"{SECTION}daily.json": json_feed})

    found = discover(site, SECTION)

    assert isinstance(found, Feed)
    assert found.url == f"{SECTION}daily.json"


@pytest.mark.parametrize(
    ("base", "feed_url"),
    [
        ("/international/", "https://news.example.com/international/daily"),
        ("https://cdn.example.org/a/", "https://cdn.example.org/a/daily"),
        ("javascript:void(0)", f"{SECTION}daily"),
        ("http://[broken", f"{SECTION}daily"),
    ],
)
def test_a_pages_feed_links_are_resolved_against_its_base(base, feed_url):
    head = (
        f'<base href="{base}">'
        '<link rel="alternate" type="application/rss+xml" href="daily">'
    )

    links = feed_links(fetched(page(head), SECTION, HTML))

    assert [link.url for link in links] == [feed_url]


def test_an_arxiv_list_leads_to_its_categorys_feed():
    page_url = "https://arxiv.org/list/cs.AI/recent"
    feed_url = "https://rss.arxiv.org/rss/cs.AI"
    site = Site(
        {
            page_url: httpx2.Response(200, headers=HTML, content=page("")),
            feed_url: httpx2.Response(200, headers=XML, content=feed_file("rss.xml")),
        }
    )

    found = discover(site, page_url)

    assert isinstance(found, Feed)
    assert found.url == feed_url
    assert site.asked == [page_url, feed_url]


def test_a_known_address_that_fails_falls_to_the_next_one():
    """A Discourse category isn't a Lemmy community."""
    category = "https://forum.example.com/c/news"
    site = Site(
        {
            category: httpx2.Response(200, headers=HTML, content=page("")),
            "https://forum.example.com/feeds/c/news.xml": httpx2.Response(404),
            f"{category}.rss": httpx2.Response(
                200, headers=XML, content=feed_file("rss.xml")
            ),
        }
    )

    found = discover(site, category)

    assert isinstance(found, Feed)
    assert found.url == f"{category}.rss"


# Google News


def test_google_news_entries_are_headlines_by_their_publisher():
    url = "https://news.google.com/rss/search?q=%22raspberry+pi%22&hl=en-US"
    feed = parse(fetched(feed_file("google-news.xml"), url), url)

    assert feed is not None
    assert [(e.title, e.author, e.content) for e in feed.entries] == [
        ("Raspberry Pi 6 announced", "Example Times", None),
        ("Pi - Pico - and more", "Daily Example", None),
        ("A headline with no publisher", None, None),
    ]
    assert feed.entries[0].url == (
        "https://news.google.com/rss/articles/CBMiXkFVX3lxTE1hYmNk?oc=5"
    )


def test_a_google_news_page_leads_straight_to_its_feed():
    page_url = "https://news.google.com/search?q=raspberry+pi&hl=en-US&gl=US"
    feed_url = "https://news.google.com/rss/search?q=raspberry+pi&hl=en-US&gl=US"
    site = Site(
        {
            feed_url: httpx2.Response(
                200, headers=XML, content=feed_file("google-news.xml")
            )
        }
    )

    found = discover(site, page_url)

    assert isinstance(found, Feed)
    assert found.url == feed_url
    assert site.asked == [feed_url]


def test_a_google_news_page_whose_feed_fails_is_reported():
    site = Site({})

    with pytest.raises(SourceUnreachable):
        discover(site, "https://news.google.com/topics/CAAq?hl=en-US")

    assert site.asked == ["https://news.google.com/rss/topics/CAAq?hl=en-US"]


def test_a_google_news_page_without_a_feed_is_no_source():
    site = Site({})

    with pytest.raises(NoFeedFound):
        discover(site, "https://news.google.com/stories/CAAq?hl=en-US")

    assert site.asked == []


def test_a_json_feeds_google_news_item_keeps_no_text():
    url = "https://example.com/feed.json"
    body = json.dumps(
        {
            "version": "https://jsonfeed.org/version/1.1",
            "title": "News",
            "items": [
                {
                    "id": "1",
                    "url": "https://news.google.com/rss/articles/CBMi?oc=5",
                    "title": "A headline",
                    "content_text": "A headline  Example Times",
                }
            ],
        }
    ).encode()

    feed = parse(fetched(body, url, {"Content-Type": "application/feed+json"}), url)

    assert feed is not None
    [entry] = feed.entries
    assert (entry.title, entry.content) == ("A headline", None)
