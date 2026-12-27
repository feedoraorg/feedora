# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from feedora.sources.facebook import (
    FACEBOOK,
    page_address,
    plugin_url,
    read_plugin,
)
from feedora.sources.kinds import (
    Feed,
    NoFeedFound,
    NotAFeed,
    PageChanged,
    SourceRefused,
    UnsupportedUrl,
)
from feedora.sources.registry import kind_for
from tests.test_rss import BrowsersOnly, Site, run

HTML = {"Content-Type": "text/html; charset=UTF-8"}
STORED = "https://www.facebook.com/54971236771"
# 2026-12-02T21:23:09Z
WHEN = 1796246589
PICTURE = "https://scontent.xx.fbcdn.net/p.png?stp=s240x240&oh=1&oe=2"


def a_post(message: str | None = "Hello", **fields: Any) -> dict[str, Any]:
    """A post as the plugin holds it: always these keys, null when absent."""
    post: dict[str, Any] = {
        "message": message,
        "createdTime": WHEN,
        "attachmentType": "none",
        "photoURL": None,
        "photoWidth": None,
        "photoHeight": None,
        "videoDurationMs": None,
        "linkTitle": None,
        "linkDomain": None,
        "albumPhotoURLs": None,
        "albumPhotoCount": None,
        "attachedStory": None,
        "reactionCount": 3,
        "commentCount": 1,
        "shareCount": 0,
    }
    post.update(fields)
    return post


def plugin(*posts: Any, name: str = "NASA", **props: Any) -> str:
    """NASA's Page Plugin: its own link, then the ServerJS payload whose
    `require` list renders the component with its props."""
    component = {
        "constructor": {"__m": "PagePluginV2.react"},
        "props": {
            "pageID": "100044561550831",
            "pageName": "NASA - National Aeronautics and Space Administration",
            "pageURL": "https://www.facebook.com/54971236771?ref=embed_page",
            "profilePicURL": PICTURE,
            "timelinePosts": list(posts),
            **props,
        },
    }
    payload = {
        "define": [],
        "require": [
            ["TimeSliceImpl", "guard", [], []],
            [
                "react-xhp@f6109695acdce849b2df944e2b0ab44e",
                "constructAndRenderComponentIntoComment_DO_NOT_USE",
                ["PagePluginV2.react", "__elem_1"],
                [component],
            ],
        ],
    }
    script = (
        'requireLazy(["TimeSliceImpl","ServerJS"],function(TimeSlice,ServerJS){'
        f"var s=(new ServerJS());s.handle({json.dumps(payload)});"
        'requireLazy(["Run"],function(Run){Run.onAfterLoad(function(){})});});'
    )
    return (
        '<!DOCTYPE html><html><body><div class="_li"><div>'
        f'<a href="https://www.facebook.com/{name}?ref=embed_page" target="_blank">'
        f'</a></div></div><script nonce="n">{script}</script></body></html>'
    )


EMPTY = (
    '<!DOCTYPE html><html><body><div class="_li"><span></span></div>'
    '<script nonce="n">function envFlush(e){}</script></body></html>'
)


def page(body: str, status: int = 200) -> httpx2.Response:
    return httpx2.Response(status, headers=HTML, content=body.encode())


def discover(site: Site, url: str):
    return run(site, lambda fetcher: FACEBOOK.discover(fetcher, url))


def read(body: str) -> Feed:
    feed = read_plugin(body)
    assert isinstance(feed, Feed), feed
    return feed


# Which addresses


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/NASA",
        "https://facebook.com/NASA/posts",
        "https://m.facebook.com/NASA",
        "https://fb.com/NASA",
        "https://www.facebook.com/groups/HomeAssistant",
    ],
)
def test_facebook_addresses_are_the_facebook_kind(url):
    assert kind_for(url) is FACEBOOK


@pytest.mark.parametrize(
    "url", ["https://notfacebook.com/NASA", "https://e.com/facebook.com/NASA"]
)
def test_other_addresses_are_not(url):
    assert kind_for(url) is not FACEBOOK


@pytest.mark.parametrize(
    ("url", "address"),
    [
        ("https://www.facebook.com/NASA", "https://www.facebook.com/NASA"),
        ("https://m.facebook.com/NASA/posts/", "https://www.facebook.com/NASA"),
        ("https://fb.com/lemonde.fr", "https://www.facebook.com/lemonde.fr"),
        ("https://www.facebook.com/pg/NASA", "https://www.facebook.com/NASA"),
        (STORED, STORED),
        (
            "https://www.facebook.com/profile.php?id=100044561550831&sk=about",
            "https://www.facebook.com/profile.php?id=100044561550831",
        ),
        (
            "https://www.facebook.com/people/Some-Name/100044561550831/",
            "https://www.facebook.com/profile.php?id=100044561550831",
        ),
        ("https://www.facebook.com/pages/NASA/54971236771", STORED),
        (
            "https://www.facebook.com/p/Ville-de-Foo-100064123456789/",
            "https://www.facebook.com/profile.php?id=100064123456789",
        ),
    ],
)
def test_a_page_address_names_the_page(url, address):
    assert page_address(url) == address


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/NASA/posts/1706139110881458",
        "https://www.facebook.com/groups/HomeAssistant",
        "https://www.facebook.com/events/1",
        "https://www.facebook.com/watch?v=1",
        "https://www.facebook.com/permalink.php?story_fbid=1&id=2",
        "https://www.facebook.com/profile.php",
        "https://www.facebook.com/",
        "https://www.facebook.com/a_b",
        "https://www.facebook.com/a-b",
        "https://www.facebook.com/../",
        "https://www.facebook.com/p/NoId",
        "https://www.facebook.com/ads/library/?id=1",
    ],
)
def test_a_post_or_another_page_is_refused_with_the_supported_forms(url):
    site = Site({})

    with pytest.raises(UnsupportedUrl, match="Facebook Pages"):
        discover(site, url)
    assert site.asked == []


def test_the_plugin_asks_for_the_timeline():
    assert plugin_url("https://www.facebook.com/NASA") == (
        "https://www.facebook.com/plugins/page.php?href=https%3A%2F%2Fwww.facebook.com"
        "%2FNASA&tabs=timeline&width=500&locale=en_US"
    )


# Discovery


def test_a_page_is_stored_by_its_id_with_its_name_not_its_picture():
    site = Site({plugin_url("https://www.facebook.com/NASA"): page(plugin(a_post()))})

    feed = discover(site, "https://m.facebook.com/NASA/posts")

    assert site.asked == [plugin_url("https://www.facebook.com/NASA")]
    assert feed.url == STORED
    assert feed.title == "NASA - National Aeronautics and Space Administration"
    # Its icon is Facebook's own (§7.4).
    assert feed.icon_url is None
    assert feed.site_url == "https://www.facebook.com/NASA"


def test_a_page_without_its_legacy_address_is_stored_by_its_profile_id():
    feed = read(plugin(a_post(), pageURL=None))

    assert feed.url == "https://www.facebook.com/profile.php?id=100044561550831"


def test_a_page_that_refuses_feedora_is_read_as_a_browser():
    url = plugin_url("https://www.facebook.com/NASA")
    site = BrowsersOnly({url: page(plugin(a_post()))})

    feed = discover(site, "https://www.facebook.com/NASA")

    assert (feed.url, feed.as_browser) == (STORED, True)


@pytest.mark.parametrize("time", [False, True, 1700, 10**17, 10**400, "1796246589"])
def test_a_post_without_a_plausible_time_is_not_read(time):
    with pytest.raises(PageChanged, match="its posts can't be read"):
        read_plugin(plugin(a_post(createdTime=time)))


def test_posts_without_the_place_of_their_text_say_facebook_changed_its_page():
    post = a_post()
    del post["message"]

    with pytest.raises(PageChanged, match="its posts have no text"):
        read_plugin(plugin(post))


def test_a_refusal_says_so():
    site = Site({plugin_url("https://www.facebook.com/NASA"): page("", 403)})

    with pytest.raises(SourceRefused):
        discover(site, "https://www.facebook.com/NASA")


def test_an_address_facebook_shows_no_page_for_is_no_source():
    site = Site({plugin_url("https://www.facebook.com/heineken"): page(EMPTY)})

    with pytest.raises(NoFeedFound, match="no public Page"):
        discover(site, "https://www.facebook.com/heineken")


def test_a_profile_without_a_timeline_is_no_source():
    legacy = (
        '<script>s.handle({"require":[["ReactRenderer_DEPRECATED",'
        '"constructAndRenderComponent_LEGACY",["PagePluginTabContainer.react",'
        '"__elem_1"],[{"__m":"__elem_1"},{"pageID":"5"}]]]});</script>'
    )

    assert read_plugin(legacy) == "This Facebook profile shows no posts to visitors"


@pytest.mark.parametrize(
    "body",
    [
        "<html><body>Something went wrong</body></html>",
        plugin(timelinePosts=None),
        plugin(a_post(), pageID=None),
        plugin(a_post()).replace("PagePluginV2.react", "PagePluginV3.react"),
    ],
)
def test_a_plugin_whose_data_changed_says_so(body):
    with pytest.raises(PageChanged, match="Facebook changed its page"):
        read_plugin(body)


def test_a_changed_plugin_at_preview_is_no_feed():
    url = plugin_url("https://www.facebook.com/NASA")
    site = Site({url: page(plugin(timelinePosts=None))})

    with pytest.raises(NotAFeed, match="Facebook changed"):
        discover(site, "https://www.facebook.com/NASA")


# Fetching


def test_a_fetch_reads_the_stored_address_through_the_plugin():
    site = Site({plugin_url(STORED): page(plugin(a_post()))})

    polled = run(site, lambda fetcher: FACEBOOK.fetch(fetcher, STORED))

    assert polled.feed is not None and polled.feed.url == STORED
    assert [e.guid for e in polled.feed.entries] == [f"facebook:100044561550831:{WHEN}"]


def test_a_fetch_passes_other_answers_on():
    polled = run(Site({}), lambda fetcher: FACEBOOK.fetch(fetcher, STORED))

    assert polled.feed is None and polled.fetched.status == 404


def test_a_page_that_became_unavailable_fails_its_fetch():
    site = Site({plugin_url(STORED): page(EMPTY)})

    with pytest.raises(NotAFeed, match="no public Page"):
        run(site, lambda fetcher: FACEBOOK.fetch(fetcher, STORED))


# Posts


def test_a_post_is_an_entry_of_its_own_text_linked_to_the_page():
    [post] = read(plugin(a_post("Hello <&>\n\nSee https://go.nasa.gov/x"))).entries

    assert post.guid == f"facebook:100044561550831:{WHEN}"
    assert post.url == f"https://www.facebook.com/NASA?feedora_post={WHEN}"
    assert post.title == "Hello <&> See https://go.nasa.gov/x"
    assert post.author == "NASA - National Aeronautics and Space Administration"
    assert post.published_at == datetime(2026, 12, 2, 21, 23, 9, tzinfo=UTC)
    assert post.content == (
        "<p>Hello &lt;&amp;&gt;</p>"
        '<p>See <a href="https://go.nasa.gov/x">https://go.nasa.gov/x</a></p>'
    )


def test_posts_keep_the_plugins_order_and_unreadable_ones_are_skipped():
    feed = read(
        plugin(
            a_post("New", createdTime=WHEN),
            a_post("No time", createdTime=None),
            a_post(None),
            "not a post",
            a_post("Old", createdTime=WHEN - 60),
        )
    )

    assert [e.title for e in feed.entries] == ["New", "Old"]


def test_a_page_known_by_its_id_links_its_posts_with_the_id():
    body = plugin(a_post()).replace(
        '<div class="_li"><div><a href="https://www.facebook.com/NASA?', "<div>"
    )

    [post] = read(body).entries

    assert post.url == f"{STORED}?feedora_post={WHEN}"


def test_a_page_without_a_name_links_its_posts_with_its_id():
    body = plugin(a_post()).replace(
        'https://www.facebook.com/NASA?ref=embed_page"',
        'https://www.facebook.com/profile.php?id=100044561550831&amp;ref=embed_page"',
    )

    feed = read(body)

    assert feed.site_url == STORED
    assert feed.entries[0].url == f"{STORED}?feedora_post={WHEN}"


def test_a_post_with_an_impossible_time_is_skipped():
    feed = read(plugin(a_post("Far", createdTime=10**20), a_post("Now")))

    assert [e.title for e in feed.entries] == ["Now"]


def test_a_photo_follows_the_text():
    photo = "https://scontent.xx.fbcdn.net/a.jpg?x=1&oe=2"
    [post] = read(plugin(a_post(attachmentType="photo", photoURL=photo))).entries

    assert post.content == (
        '<p>Hello</p><p><img src="https://scontent.xx.fbcdn.net/a.jpg?x=1&amp;oe=2"'
        ' alt=""></p>'
    )


def test_an_album_shows_its_first_photos_and_how_many_it_has():
    urls = [f"https://scontent.xx.fbcdn.net/{n}.jpg" for n in range(4)]
    album = a_post(
        attachmentType="album",
        photoURL=urls[0],
        albumPhotoURLs=urls,
        albumPhotoCount=9,
    )

    [post] = read(plugin(album)).entries

    assert post.content is not None
    assert post.content.count("<img ") == 4
    assert post.content.endswith(
        f'<p><a href="https://www.facebook.com/NASA?feedora_post={WHEN}">9 photos</a>'
        "</p>"
    )


def test_a_video_of_an_impossible_length_is_read():
    [post] = read(
        plugin(a_post(attachmentType="video", videoDurationMs=10**400))
    ).entries
    assert "<p>Hello</p>" in (post.content or "")


def test_a_video_is_its_picture_and_its_length_linked_to_the_page():
    video = a_post(
        attachmentType="video",
        photoURL="https://scontent.xx.fbcdn.net/v.jpg",
        videoDurationMs=182677,
    )

    [post] = read(plugin(video)).entries

    assert post.content == (
        '<p>Hello</p><p><img src="https://scontent.xx.fbcdn.net/v.jpg" alt=""></p>'
        f'<p><a href="https://www.facebook.com/NASA?feedora_post={WHEN}">'
        "Video, 3:03</a></p>"
    )


def test_a_link_card_is_its_image_title_and_site():
    card = a_post(
        None,
        attachmentType="link_share",
        photoURL="https://external.xx.fbcdn.net/emg1/c.jpg",
        linkTitle="Mussels <in> danger",
        linkDomain="lemonde.fr",
    )

    [post] = read(plugin(card)).entries

    assert post.title == "Mussels <in> danger"
    assert post.content == (
        '<p><img src="https://external.xx.fbcdn.net/emg1/c.jpg" alt=""></p>'
        "<p><strong>Mussels &lt;in&gt; danger</strong><br>lemonde.fr</p>"
    )


def test_a_shared_post_follows_and_names_its_author():
    shared = {
        "actorName": "NASA Science",
        "createdTime": WHEN - 600,
        "message": "A calendar",
        "photoURL": "https://scontent.xx.fbcdn.net/s.jpg",
    }

    [post] = read(plugin(a_post(None, attachedStory=shared))).entries

    assert post.title == "A calendar"
    assert post.content == (
        "<blockquote><p>NASA Science</p><p>A calendar</p>"
        '<p><img src="https://scontent.xx.fbcdn.net/s.jpg" alt=""></p></blockquote>'
    )


def test_a_post_with_only_a_photo_is_named_after_its_page():
    photo = a_post(None, attachmentType="photo", photoURL="https://s.fbcdn.net/a.jpg")

    [post] = read(plugin(photo)).entries

    assert post.title == "Post by NASA - National Aeronautics and Space Administration"


def test_images_that_are_not_https_are_left_out():
    [post] = read(
        plugin(a_post(attachmentType="photo", photoURL="javascript:alert(1)"))
    ).entries

    assert post.content == "<p>Hello</p>"


# Identity


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://www.facebook.com/NASA", "https://m.facebook.com/nasa/posts", True),
        (STORED, "https://facebook.com/54971236771/", True),
        (
            "https://www.facebook.com/profile.php?id=4",
            "https://www.facebook.com/people/Mark/4",
            True,
        ),
        ("https://www.facebook.com/NASA", STORED, False),
        ("https://www.facebook.com/NASA", "https://www.facebook.com/ESA", False),
    ],
)
def test_one_page_at_equivalent_addresses_is_one_source(first, second, same):
    assert (FACEBOOK.source_key(first) == FACEBOOK.source_key(second)) is same
