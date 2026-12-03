import httpx2
import pytest

from feedora.items.extraction import fragment_text
from feedora.items.storage import Entry
from feedora.sources.kinds import (
    Feed,
    NoFeedFound,
    NotAFeed,
    SourceUnreachable,
    UnsupportedUrl,
)
from feedora.sources.registry import kind_for
from feedora.sources.text import description_html
from feedora.sources.youtube import (
    YOUTUBE,
    _video,
    channel_in,
    feed_for,
    video_id,
)
from tests.test_rss import XML, Site, feed_file, run

CHANNEL = "UCaaaaaaaaaaaaaaaaaaaaaa"
FEED = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}"
HTML = {"Content-Type": "text/html; charset=utf-8"}


def a_feed() -> httpx2.Response:
    return httpx2.Response(200, headers=XML, content=feed_file("youtube.xml"))


def handle_page(head: str = "", body: str = "") -> httpx2.Response:
    page = f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"
    return httpx2.Response(200, headers=HTML, content=page.encode())


def discover(site: Site, url: str):
    return run(site, lambda fetcher: YOUTUBE.discover(fetcher, url))


# Which kind


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com/@siliconcarnepod",
        "https://www.youtube.com/channel/UCaaaaaaaaaaaaaaaaaaaaaa",
        "https://m.youtube.com/@name/videos",
        "https://www.youtube.com/watch?v=abc",
        FEED,
    ],
)
def test_youtube_addresses_are_the_youtube_kind(url):
    assert kind_for(url) is YOUTUBE


@pytest.mark.parametrize(
    "url", ["https://notyoutube.com/@a", "https://youtu.be/abc", "https://e.com/"]
)
def test_other_addresses_are_not(url):
    assert kind_for(url) is not YOUTUBE


# Addresses that need no fetch


@pytest.mark.parametrize(
    ("url", "feed"),
    [
        (f"https://www.youtube.com/channel/{CHANNEL}", FEED),
        (f"https://youtube.com/channel/{CHANNEL}/videos/", FEED),
        (FEED, FEED),
        (f"http://youtube.com/feeds/videos.xml?channel_id={CHANNEL}", FEED),
        (
            "https://www.youtube.com/playlist?list=PLx-1_y",
            "https://www.youtube.com/feeds/videos.xml?playlist_id=PLx-1_y",
        ),
        (
            "https://www.youtube.com/feeds/videos.xml?playlist_id=PLx",
            "https://www.youtube.com/feeds/videos.xml?playlist_id=PLx",
        ),
        (
            "https://www.youtube.com/feeds/videos.xml?user=old.name",
            "https://www.youtube.com/feeds/videos.xml?user=old.name",
        ),
        ("https://www.youtube.com/@name", None),
    ],
)
def test_a_channel_or_playlist_address_maps_to_its_feed(url, feed):
    assert feed_for(url) == feed


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/playlist?list=",
        "https://www.youtube.com/playlist?list=a%22b",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCshort",
        "https://www.youtube.com/feeds/videos.xml",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC" + "é" * 22,
        "https://www.youtube.com/playlist?list=%C3%A9%C3%A9",
    ],
)
def test_a_broken_playlist_or_feed_address_is_unsupported(url):
    with pytest.raises(UnsupportedUrl):
        feed_for(url)


def test_a_channel_address_is_read_without_fetching_its_page():
    site = Site({FEED: a_feed()})

    feed = discover(site, f"https://youtube.com/channel/{CHANNEL}")

    assert site.asked == [FEED]
    assert feed.url == FEED
    assert feed.title == "Example Channel"
    [video] = feed.entries
    assert video.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert video.title == "Episode 1 & more"


@pytest.mark.parametrize(
    "url", ["https://www.youtube.com/watch?v=abc", "https://www.youtube.com/results"]
)
def test_a_video_or_another_page_is_refused_with_the_supported_forms(url):
    site = Site({})

    with pytest.raises(UnsupportedUrl, match="channels and playlists"):
        discover(site, url)
    assert site.asked == []


def test_a_feed_that_is_gone_is_unreachable():
    with pytest.raises(SourceUnreachable):
        discover(Site({}), FEED)


def test_an_answer_that_is_no_feed_is_reported():
    site = Site({FEED: handle_page()})

    with pytest.raises(NotAFeed):
        discover(site, FEED)


# A handle


def test_a_handle_is_resolved_by_its_page_with_the_consent_answer():
    site = Site(
        {
            "https://www.youtube.com/@siliconcarnepod": handle_page(
                body='<link rel="alternate" type="application/rss+xml" title="RSS"'
                f' href="https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}">'
            ),
            FEED: a_feed(),
        }
    )

    feed = discover(site, "https://youtube.com/@siliconcarnepod/featured")

    assert site.asked == ["https://www.youtube.com/@siliconcarnepod", FEED]
    assert site.headers[0]["Cookie"] == "SOCS=CAI"
    assert feed.url == FEED


@pytest.mark.parametrize("path", ["c/Name", "user/name"])
def test_custom_and_user_addresses_are_resolved_too(path):
    site = Site(
        {
            f"https://www.youtube.com/{path}": handle_page(
                body=f'<script>var d = {{"externalId": "{CHANNEL}"}};</script>'
            ),
            FEED: a_feed(),
        }
    )

    assert discover(site, f"https://m.youtube.com/{path}").url == FEED


def test_a_page_reached_by_a_redirect_is_asked_again_with_the_cookie():
    # The redirect drops the cookie, so the handle's page first answers with
    # the consent page.
    handle = "https://www.youtube.com/@name"
    asked_with: list[str | None] = []

    class Redirecting(Site):
        def __call__(self, request: httpx2.Request) -> httpx2.Response:
            url = str(request.url)
            if url == "https://www.youtube.com/c/Name":
                return httpx2.Response(301, headers={"Location": handle})
            if url == handle:
                cookie = request.headers.get("Cookie")
                asked_with.append(cookie)
                if cookie != "SOCS=CAI":
                    return handle_page(body="Before you go")
                return handle_page(body=f'"externalId":"{CHANNEL}"')
            return super().__call__(request)

    site = Redirecting({FEED: a_feed()})

    assert discover(site, "https://www.youtube.com/c/Name").url == FEED
    assert asked_with == [None, "SOCS=CAI"]


def test_a_page_that_names_no_channel_is_asked_once():
    site = Site({"https://www.youtube.com/@name": handle_page(body="Before you go")})

    with pytest.raises(NoFeedFound):
        discover(site, "https://www.youtube.com/@name")
    assert site.asked == ["https://www.youtube.com/@name"]


def test_the_feed_link_wins_over_the_page_data():
    other = "UCbbbbbbbbbbbbbbbbbbbbbb"
    page = (
        f'"externalId":"{other}" <link href="/feeds/videos.xml?channel_id={CHANNEL}">'
    )
    assert channel_in(page) == CHANNEL
    assert channel_in(f'"externalId":"{other}"') == other
    assert channel_in(f"channel_id={CHANNEL}x") is None


def test_a_page_without_a_channel_such_as_the_consent_page_finds_no_feed():
    site = Site({"https://www.youtube.com/@name": handle_page(body="Before you go")})

    with pytest.raises(NoFeedFound):
        discover(site, "https://www.youtube.com/@name")


def test_a_handle_that_doesnt_exist_is_unreachable():
    with pytest.raises(SourceUnreachable, match="404"):
        discover(Site({}), "https://www.youtube.com/@nobody")


# A video's text


def test_a_videos_text_is_a_card_then_its_description():
    feed = discover(Site({FEED: a_feed()}), FEED)
    [video] = feed.entries

    text = fragment_text(video.content or "", video.url)

    assert text is not None
    lines = text.splitlines()
    assert lines[0] == (
        "[▶ Video · youtube.com](https://www.youtube.com/watch?v=dQw4w9WgXcQ)"
    )
    assert "First line." in text
    assert "[https://example.com/a?b=1&c=2](https://example.com/a?b=1&c=2)." in text


def test_a_videos_description_is_escaped_once():
    # The feed's description reaches the entry HTML-escaped, as `&amp;`.
    feed = discover(Site({FEED: a_feed()}), FEED)
    [video] = feed.entries

    assert 'href="https://example.com/a?b=1&amp;c=2"' in (video.content or "")


def test_a_description_keeps_its_paragraphs_breaks_and_links():
    html = description_html(
        "One <b>\r\nTwo (https://e.com/x).\n\n\nThree http://e.com/?a=1&b=2"
    )

    assert html == (
        '<p>One &lt;b&gt;<br>Two (<a href="https://e.com/x">https://e.com/x</a>).</p>'
        '<p>Three <a href="http://e.com/?a=1&amp;b=2">http://e.com/?a=1&amp;b=2</a></p>'
    )


@pytest.mark.parametrize(
    ("guid", "url", "video"),
    [
        ("yt:video:abc_-1", "https://www.youtube.com/shorts/xyz", "abc_-1"),
        ("other", "https://www.youtube.com/shorts/xyz", "xyz"),
        ("other", "https://www.youtube.com/watch?v=v1", "v1"),
        ("other", "https://www.youtube.com/watch?v=a%22b", None),
        ("yt:video:" + "é", "https://www.youtube.com/", None),
    ],
)
def test_a_videos_id_comes_from_its_guid_then_its_link(guid, url, video):
    entry = Entry(guid=guid, url=url, title="T")

    assert video_id(entry) == video
    text = fragment_text(_video(entry).content or "", url)
    card = "▶ Video · youtube.com" in (text or "")
    assert card is (video is not None)


def test_a_bracket_the_address_opened_stays_in_its_link():
    assert description_html("See https://e.com/Foo_(bar) and (https://e.com/x).") == (
        '<p>See <a href="https://e.com/Foo_(bar)">https://e.com/Foo_(bar)</a> and'
        ' (<a href="https://e.com/x">https://e.com/x</a>).</p>'
    )


def test_a_video_without_a_description_still_has_its_card():
    assert description_html("  \n ") == ""
    site = Site(
        {
            FEED: httpx2.Response(
                200,
                headers=XML,
                content=feed_file("youtube.xml").replace(
                    b"<media:description>First line.", b"<media:description>"
                ),
            )
        }
    )
    [video] = discover(site, FEED).entries
    assert video.content and video.content.startswith("<iframe")


def test_a_fetch_reads_videos_as_discover_does():
    site = Site({FEED: a_feed()})

    polled = run(site, lambda fetcher: YOUTUBE.fetch(fetcher, FEED))

    assert isinstance(polled.feed, Feed)
    [video] = polled.feed.entries
    assert video.content and "youtube.com/embed/dQw4w9WgXcQ" in video.content


def test_a_fetch_passes_other_answers_on():
    site = Site({FEED: httpx2.Response(304)})

    polled = run(site, lambda fetcher: YOUTUBE.fetch(fetcher, FEED))

    assert polled.feed is None and polled.fetched.status == 304


# Identity


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        (f"https://youtube.com/channel/{CHANNEL}", FEED, True),
        (f"http://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}", FEED, True),
        ("https://www.youtube.com/@name", FEED, False),
    ],
)
def test_one_channel_at_equivalent_addresses_is_one_source(first, second, same):
    assert (YOUTUBE.source_key(first) == YOUTUBE.source_key(second)) is same


def test_opml_writes_the_feed_url():
    assert YOUTUBE.opml_url(FEED) == FEED
