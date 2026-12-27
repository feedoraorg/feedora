# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.items.storage import Entry
from feedora.sources.google_news import feed_url, headline, is_article_link, is_page


@pytest.mark.parametrize(
    ("url", "feed"),
    [
        (
            "https://news.google.com/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pWVXlnQVAB?hl=en-US&gl=US&ceid=US%3Aen",
            "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pWVXlnQVAB?hl=en-US&gl=US&ceid=US%3Aen",
        ),
        (
            "https://news.google.com/topics/CAAq/sections/CAQi?hl=fr",
            "https://news.google.com/rss/topics/CAAq/sections/CAQi?hl=fr",
        ),
        (
            "https://news.google.com/search?q=raspberry%20pi&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=raspberry%20pi&hl=en-US&gl=US&ceid=US:en",
        ),
        ("https://news.google.com/", "https://news.google.com/rss"),
        ("http://News.Google.com/home?hl=fr", "https://news.google.com/rss?hl=fr"),
        (
            "https://news.google.com/topics/CAAq/",
            "https://news.google.com/rss/topics/CAAq",
        ),
    ],
)
def test_a_google_news_page_leads_to_its_feed(url, feed):
    assert feed_url(url) == feed


@pytest.mark.parametrize(
    "url",
    [
        "https://news.google.com/rss?hl=en-US",
        "https://news.google.com/rss/search?q=pi",
        "https://news.google.com/search?hl=en-US",
        "https://news.google.com/search?q=&hl=en-US",
        "https://news.google.com/search?aq=pi&faq=1",
        "https://news.google.com/stories/CAAq?hl=en-US",
        "https://news.google.com/foryou",
        "https://news.google.com/rss/articles/CBMi?oc=5",
        "https://google.com/topics/CAAq",
        "https://news.google.com.example.com/topics/CAAq",
        "ftp://news.google.com/topics/CAAq",
        "https://[::1/x",
    ],
)
def test_other_addresses_have_no_google_news_feed(url):
    assert feed_url(url) is None


@pytest.mark.parametrize(
    ("url", "article"),
    [
        ("https://news.google.com/rss/articles/CBMiXkFVX3lxTE1h?oc=5", True),
        ("https://news.google.com/articles/CBMiXkFVX3lxTE1h?hl=en-US", True),
        ("https://news.google.com/read/CBMiXkFVX3lxTE1h", True),
        ("https://NEWS.Google.com:443/rss/articles/CBMiXkFVX3lxTE1h/", True),
        ("https://news.google.com/topics/CAAq", False),
        ("https://news.google.com/rss/articles/", False),
        ("https://www.example.com/rss/articles/CBMi", False),
        ("not a url", False),
    ],
)
def test_a_google_news_article_link_is_known(url, article):
    assert is_article_link(url) is article


ENTRY = Entry(
    guid="CBMi",
    url="https://news.google.com/rss/articles/CBMi?oc=5",
    title="Raspberry Pi 6 announced - Example Times",
    content='<a href="https://news.google.com/rss/articles/CBMi">Raspberry Pi 6</a>',
)


def test_a_headline_names_its_publisher_as_its_author_not_in_its_title():
    entry = headline(ENTRY, {"source": {"title": "Example Times"}})

    assert (entry.title, entry.author, entry.content) == (
        "Raspberry Pi 6 announced",
        "Example Times",
        None,
    )


@pytest.mark.parametrize(
    "raw", [{}, {"source": {"title": "Other Paper"}}, {"source": "Example Times"}]
)
def test_a_title_keeps_an_ending_that_is_not_its_publisher(raw):
    entry = headline(ENTRY, raw)

    assert entry.title == ENTRY.title
    assert entry.content is None


def test_a_title_that_is_only_its_publisher_is_kept():
    entry = headline(
        Entry(guid="g", url=ENTRY.url, title=" - Example Times"),
        {"source": {"title": "Example Times"}},
    )

    assert entry.title == " - Example Times"


@pytest.mark.parametrize(
    ("url", "page"),
    [
        ("https://news.google.com/stories/CAAq?hl=en-US", True),
        ("https://news.google.com/", True),
        ("https://news.google.com/rss", False),
        ("https://news.google.com/rss/search?q=pi", False),
        ("https://news.google.com/rssfeeds", True),
        ("https://www.example.com/stories/CAAq", False),
    ],
)
def test_a_google_news_page_is_told_from_its_feeds(url, page):
    assert is_page(url) is page
