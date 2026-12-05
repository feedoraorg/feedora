"""The contract every source kind keeps (architecture §7.7, Shared tests): its
addresses are its own, a source is one source in any of its forms, and the
forms it can't read are refused with the ones it can. A new kind adds its
examples here, and the test of the table fails until it does."""

import httpx2
import pytest

from feedora.sources import facebook, hn, imap, x, youtube
from feedora.sources.kinds import IsThread, SourceError, UnsupportedUrl, with_scheme
from feedora.sources.registry import KINDS, kind_for
from tests.test_rss import Site, run

# Per kind, groups of addresses: each group is one source, whatever its form,
# and two groups are two sources.
SAME_SOURCE: dict[str, list[list[str]]] = {
    "rss": [
        [
            "https://example.com/feed.xml",
            "https://EXAMPLE.com/feed.xml",
            "example.com/feed.xml",
            "feed://example.com/feed.xml",
        ],
        ["https://example.com/other.xml"],
        # Sites with a feed of their own, read by the RSS kind.
        ["https://news.google.com/search?q=space"],
        ["https://github.com/python/cpython"],
    ],
    "hn": [
        ["https://news.ycombinator.com/", "https://news.ycombinator.com/news"],
        ["https://news.ycombinator.com/show"],
        ["https://hn.algolia.com/?query=rust&type=story"],
    ],
    "youtube": [
        [
            "https://www.youtube.com/channel/UCLA_DiR1FfKNvjuUpBHmylQ",
            "https://m.youtube.com/channel/UCLA_DiR1FfKNvjuUpBHmylQ/videos",
            "https://www.youtube.com/feeds/videos.xml?channel_id=UCLA_DiR1FfKNvjuUpBHmylQ",
        ],
        ["https://www.youtube.com/playlist?list=PLabc123"],
        ["https://www.youtube.com/@NASA"],
    ],
    "x": [
        [
            "https://x.com/NASA",
            "https://twitter.com/nasa",
            "https://mobile.x.com/@NASA/media",
            "x.com/NASA",
        ],
        ["https://x.com/i/user/11348282"],
    ],
    "facebook": [
        [
            "https://www.facebook.com/NASA",
            "https://m.facebook.com/nasa/posts",
            "https://fb.com/NASA",
        ],
        ["https://www.facebook.com/54971236771"],
        [
            "https://www.facebook.com/profile.php?id=100044561550831",
            "https://www.facebook.com/people/Some-Name/100044561550831",
        ],
    ],
    "mail": [
        [
            "imaps://me%40example.com:app-pass@imap.example.com/News",
            "imaps://me%40example.com:new-pass@IMAP.example.com:993/News",
        ],
        ["imaps://me%40example.com:app-pass@imap.example.com/Other"],
        [
            "imaps://me%40example.com:app-pass@imap.example.com",
            "imaps://me%40example.com:app-pass@imap.example.com/inbox",
        ],
    ],
}
# Per kind, addresses on its site it can't read: refused at Preview with its
# supported forms, before any fetch.
REFUSED: dict[str, list[str]] = {
    "rss": [],
    # Other HN pages go to the RSS kind's detection: only a search is refused.
    "hn": ["https://hn.algolia.com/?type=comment", "https://hn.algolia.com/?type=x"],
    "youtube": [
        "https://www.youtube.com/watch?v=abc",
        "https://www.youtube.com/results?search_query=space",
    ],
    "x": ["https://x.com/NASA/status/1", "https://x.com/explore"],
    "facebook": [
        "https://www.facebook.com/groups/123",
        "https://www.facebook.com/NASA/posts/123",
        "https://www.facebook.com/watch",
    ],
    "mail": [
        "imaps://me:app-pass@imap.example.com/INBOX;UIDVALIDITY=3",
        "imaps://me:app-pass@imap.example.com/INBOX?x=1",
    ],
}
# Per kind with forms it refuses, the text that lists the forms it reads.
SUPPORTED = {
    "hn": hn.SUPPORTED,
    "youtube": youtube.SUPPORTED,
    "x": x.SUPPORTED,
    "facebook": facebook.SUPPORTED,
    "mail": imap.SUPPORTED,
}
# The kinds whose key is the source's canonical address; the others' is not
# an address.
KEY_IS_ADDRESS = {"rss", "youtube", "x", "facebook"}
# A discussion thread is no source, whatever kind its site has.
THREADS = [
    "https://news.ycombinator.com/item?id=1",
    "https://www.reddit.com/r/rust/comments/abc123/a_post/",
]


def kind_named(name: str):
    return next(kind for kind in KINDS if kind.name == name)


def test_every_kind_has_examples():
    names = {kind.name for kind in KINDS}

    assert set(SAME_SOURCE) == names
    assert set(REFUSED) == names
    assert set(SUPPORTED) == {name for name, urls in REFUSED.items() if urls}
    assert names >= KEY_IS_ADDRESS


@pytest.mark.parametrize(
    ("name", "url"),
    [
        (name, url)
        for name, groups in SAME_SOURCE.items()
        for group in groups
        for url in group
    ],
)
def test_an_address_is_its_kinds_and_no_earlier_kinds(name, url):
    assert kind_for(with_scheme(url)).name == name


@pytest.mark.parametrize("name", list(SAME_SOURCE))
def test_the_forms_of_one_source_share_a_key_and_two_sources_dont(name):
    kind = kind_named(name)
    keys = [
        {kind.source_key(with_scheme(url)) for url in group}
        for group in SAME_SOURCE[name]
    ]

    assert all(len(group) == 1 for group in keys), keys
    assert len(set.union(*keys)) == len(keys)


@pytest.mark.parametrize("name", list(SAME_SOURCE))
def test_a_key_that_is_an_address_is_the_key_of_itself(name):
    """A kind whose key is the canonical address finds that key again from
    it; another kind's key is no address."""
    kind = kind_named(name)
    for group in SAME_SOURCE[name]:
        for url in group:
            key = kind.source_key(with_scheme(url))
            if name in KEY_IS_ADDRESS:
                assert kind.source_key(key) == key
            else:
                assert not key.startswith(("https://", "http://"))


@pytest.mark.parametrize(
    ("name", "url"),
    [(name, url) for name, urls in REFUSED.items() for url in urls],
)
def test_an_address_the_kind_cant_read_is_refused_without_a_fetch(name, url):
    kind = kind_for(url)
    site = Site({})

    with pytest.raises(UnsupportedUrl) as refused:
        run(site, lambda fetcher: kind.discover(fetcher, url))

    assert kind.name == name
    assert site.asked == []
    assert SUPPORTED[name] in str(refused.value)


@pytest.mark.parametrize("url", THREADS)
def test_a_discussion_thread_is_no_source(url):
    with pytest.raises(IsThread):
        kind_for(url)


@pytest.mark.parametrize("name", list(SAME_SOURCE))
def test_a_kind_writes_an_opml_address_it_reads_again(name):
    kind = kind_named(name)
    for group in SAME_SOURCE[name]:
        url = with_scheme(group[0])
        assert kind_for(kind.opml_url(url)).name == name


class EmptyPages(Site):
    """Answers every address with an empty page."""

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url))
        return httpx2.Response(200, headers={"Content-Type": "text/html"}, text="")


# The kinds that read the web; a mail folder's server is no web site
# (tests/test_mail.py has its failures).
ON_THE_WEB = [name for name in SAME_SOURCE if name != "mail"]


@pytest.mark.parametrize("name", ON_THE_WEB)
def test_an_empty_answer_is_a_source_error_not_a_crash(name):
    kind = kind_named(name)
    url = with_scheme(SAME_SOURCE[name][0][0])

    with pytest.raises(SourceError):
        run(EmptyPages({}), lambda fetcher: kind.discover(fetcher, url))
