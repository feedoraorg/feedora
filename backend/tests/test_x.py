# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from feedora.sources.kinds import (
    Feed,
    NoFeedFound,
    NotAFeed,
    PageChanged,
    SourceRefused,
    UnsupportedUrl,
)
from feedora.sources.layouts import SHIPPED
from feedora.sources.registry import kind_for
from feedora.sources.x import X_KIND, post_text, profile_page, read_page
from tests.test_rss import BrowsersOnly, Site, run

HTML = {"Content-Type": "text/html; charset=UTF-8"}
STORED = "https://x.com/i/user/11348282"
# 2026-12-02T21:23:00Z
WHEN = 1796246580000


def a_post(
    post_id: str = "100", handle: str = "NASA", name: str = "NASA", **fields: Any
) -> dict[str, Any]:
    """A post as X's page holds it."""
    post = {
        "__typename": "Tweet",
        "rest_id": post_id,
        "core": {
            "user_results": {"result": {"core": {"name": name, "screen_name": handle}}}
        },
        "details": {
            "full_text": "Hello",
            "display_text_range": [0, 5],
            "created_at_ms": WHEN,
        },
        "legacy": {"lang": "en"},
    }
    post.update(fields)
    return post


def entry(post: dict[str, Any], item: str = "itemContent") -> dict[str, Any]:
    """A timeline entry holding `post` under `item`: `content` until December
    2026."""
    return {
        "entry_id": f"tweet-{post.get('rest_id')}",
        "content": {
            "__typename": "TimelineTimelineItem",
            item: {
                "__typename": "TimelineTweet",
                "tweet_results": {"rest_id": post.get("rest_id"), "result": post},
            },
        },
    }


def results(*documents: Any, ok: str = "0") -> str:
    """A page holding each document as X writes a query's result: a JavaScript
    string literal of its JSON, among the scripts of the page. X marks it
    `kind:0`, `kind:"Result.Ok"` until December 2026."""
    scripts = "".join(
        f'<script nonce="n">($R=>$R[{n}].next($R[{n + 1}]={{kind:1,requestId:{n},'
        f'key:"k",result:$R[{n + 2}]={{kind:{ok},value:'
        f'{json.dumps(json.dumps(document))}}}}}))($R["tsr"])</script>'
        for n, document in enumerate(documents)
    )
    return f"<!DOCTYPE html><html><head></head><body>{scripts}</body></html>"


def profile(
    *posts: dict[str, Any],
    pinned: dict[str, Any] | None = None,
    item: str = "itemContent",
    ok: str = "0",
    **user: Any,
) -> str:
    """NASA's page: its account in two results, as X sends it, then its
    timeline."""
    instructions: list[Any] = [{"__typename": "TimelineClearCache"}]
    if pinned is not None:
        instructions.append(
            {"__typename": "TimelinePinEntry", "entry": entry(pinned, item)}
        )
    instructions.append(
        {
            "__typename": "TimelineAddEntries",
            "entries": [entry(p, item) for p in posts],
        }
    )
    small = {"rest_id": "11348282", "core": {"screen_name": "NASA"}}
    full = {
        "__typename": "User",
        "rest_id": "11348282",
        "core": {"name": "NASA", "screen_name": "NASA"},
        "avatar": {"image_url": "https://pbs.twimg.com/profile_images/1/a_normal.jpg"},
        "privacy": {"protected": False},
        **user,
    }
    timeline = {
        "rest_id": "11348282",
        "profile_user_originals_timeline": {"timeline": {"instructions": instructions}},
    }
    return results(
        *(
            {"data": {"user_result_by_screen_name": {"result": u}}}
            for u in (small, full, timeline)
        ),
        ok=ok,
    )


def page(body: str, status: int = 200) -> httpx2.Response:
    return httpx2.Response(status, headers=HTML, content=body.encode())


def discover(site: Site, url: str):
    return run(site, lambda fetcher: X_KIND.discover(fetcher, url))


def read(body: str) -> Feed:
    feed = read_page(body)
    assert isinstance(feed, Feed), feed
    return feed


# Which addresses


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/NASA",
        "https://twitter.com/NASA",
        "https://mobile.x.com/NASA/media",
        "https://x.com/NASA/status/1",
        "https://x.com/home",
    ],
)
def test_x_addresses_are_the_x_kind(url):
    assert kind_for(url) is X_KIND


@pytest.mark.parametrize("url", ["https://notx.com/NASA", "https://e.com/x.com/NASA"])
def test_other_addresses_are_not(url):
    assert kind_for(url) is not X_KIND


@pytest.mark.parametrize(
    ("url", "page_url"),
    [
        ("https://x.com/NASA", "https://x.com/NASA"),
        ("https://www.twitter.com/@NASA/", "https://x.com/NASA"),
        ("https://mobile.x.com/NASA/media", "https://x.com/NASA"),
        ("https://x.com/i/user/11348282", STORED),
    ],
)
def test_an_account_address_names_its_profile(url, page_url):
    assert profile_page(url) == page_url


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/NASA/status/1",
        "https://x.com/home",
        "https://x.com/i/flow/login",
        "https://x.com/",
        "https://x.com/a-b",
        "https://x.com/NASA/lists/members",
    ],
)
def test_a_post_or_another_page_is_refused_with_the_supported_forms(url):
    site = Site({})

    with pytest.raises(UnsupportedUrl, match="X accounts"):
        discover(site, url)
    assert site.asked == []


# Discovery


def test_an_account_is_stored_by_its_id_with_its_name_not_its_picture():
    site = Site({"https://x.com/NASA": page(profile(a_post()))})

    feed = discover(site, "https://twitter.com/@NASA/media")

    assert site.asked == ["https://x.com/NASA"]
    assert feed.url == STORED
    assert feed.title == "NASA (@NASA)"
    # Its icon is X's own (§7.4).
    assert feed.icon_url is None
    assert feed.site_url == "https://x.com/NASA"


def test_an_account_that_refuses_feedora_is_read_as_a_browser():
    site = BrowsersOnly({"https://x.com/NASA": page(profile(a_post()))})

    feed = discover(site, "https://x.com/NASA")

    assert (feed.url, feed.as_browser) == (STORED, True)


def test_an_account_that_doesnt_exist_is_no_source():
    site = Site({"https://x.com/nobody": page(results({"data": {}}), 404)})

    with pytest.raises(NoFeedFound, match="No X account"):
        discover(site, "https://x.com/nobody")


def test_a_refusal_says_so():
    site = Site({"https://x.com/NASA": page("", 403)})

    with pytest.raises(SourceRefused):
        discover(site, "https://x.com/NASA")


def test_a_protected_account_is_no_source():
    site = Site({"https://x.com/NASA": page(profile(privacy={"protected": True}))})

    with pytest.raises(NoFeedFound, match="protected"):
        discover(site, "https://x.com/NASA")


def test_a_suspended_account_is_no_source():
    suspended = {"__typename": "UserUnavailable", "unavailable_reason": "Suspended"}
    body = results({"data": {"user_result_by_screen_name": {"result": suspended}}})

    with pytest.raises(NoFeedFound, match="suspended"):
        discover(Site({"https://x.com/NASA": page(body)}), "https://x.com/NASA")


@pytest.mark.parametrize(
    "body",
    [
        "<html><body>Something went wrong</body></html>",
        results({"data": {"user_result_by_screen_name": {"result": {"rest_id": "1"}}}}),
        results(
            {
                "data": {
                    "user_result_by_screen_name": {
                        "result": {"rest_id": "1", "core": {"screen_name": "NASA"}}
                    }
                }
            }
        ),
    ],
)
def test_a_page_whose_data_changed_says_so(body):
    with pytest.raises(PageChanged, match="X changed its page"):
        read_page(body)


def test_the_page_x_served_until_december_2026_is_read():
    page = profile(a_post("2"), pinned=a_post("1"), item="content", ok='"Result.Ok"')

    assert [e.guid.rpartition("/")[2] for e in read(page).entries] == ["1", "2"]


def test_posts_found_nowhere_x_puts_them_say_x_changed_its_page():
    with pytest.raises(PageChanged, match="X changed its page: no posts found in it"):
        read_page(profile(a_post("2"), pinned=a_post("1"), item="tweet"))


def test_posts_without_their_data_say_x_changed_its_page():
    post = a_post("1")
    del post["details"]

    with pytest.raises(PageChanged, match="its posts can't be read"):
        read_page(profile(post))
    # One that is read is enough: X withholds some.
    assert len(read(profile(post, a_post("2"))).entries) == 1


def test_posts_without_a_text_or_an_id_of_their_own_say_x_changed_its_page():
    post = a_post("1")
    del post["details"]["full_text"]
    with pytest.raises(PageChanged, match="its posts have no text"):
        read_page(profile(post))

    later = a_post("1")
    later["details"]["created_at_ms"] += 1
    with pytest.raises(PageChanged, match="no id of their own"):
        read_page(profile(a_post("1"), later))
    # The pinned post may come again among the others.
    assert read(profile(a_post("1"), pinned=a_post("1"))).entries


@pytest.mark.parametrize("handle", ["NASA/status/2?", "NASA#", "", 5])
def test_a_handle_of_another_form_is_none(handle):
    account = {"rest_id": "1", "core": {"screen_name": handle}}

    with pytest.raises(PageChanged, match="no handle or id"):
        read_page(
            results({"data": {"user_result_by_screen_name": {"result": account}}})
        )
    with pytest.raises(PageChanged, match="its posts can't be read"):
        read_page(profile(a_post("1", handle=handle)))


def test_an_account_without_posts_is_an_empty_source():
    cursor = {
        "entry_id": "cursor-top",
        "content": {"__typename": "TimelineTimelineCursor"},
    }
    page = results(
        {
            "data": {
                "user_result_by_screen_name": {
                    "result": {
                        "__typename": "User",
                        "rest_id": "11348282",
                        "core": {"name": "NASA", "screen_name": "NASA"},
                        "profile_user_originals_timeline": {
                            "timeline": {
                                "instructions": [
                                    {
                                        "__typename": "TimelineAddEntries",
                                        "entries": [cursor],
                                    }
                                ]
                            }
                        },
                    }
                }
            }
        }
    )

    assert read(page).entries == ()


# Fetching


def test_a_fetch_reads_the_stored_address_as_discover_reads_the_profile():
    site = Site({STORED: page(profile(a_post()))})

    polled = run(site, lambda fetcher: X_KIND.fetch(fetcher, STORED))

    assert polled.feed is not None and polled.feed.url == STORED
    assert [e.url for e in polled.feed.entries] == ["https://x.com/NASA/status/100"]


def test_a_fetch_passes_other_answers_on():
    polled = run(Site({}), lambda fetcher: X_KIND.fetch(fetcher, STORED))

    assert polled.feed is None and polled.fetched.status == 404


def test_an_account_that_became_protected_fails_its_fetch():
    site = Site({STORED: page(profile(privacy={"protected": True}))})

    with pytest.raises(NotAFeed, match="protected"):
        run(site, lambda fetcher: X_KIND.fetch(fetcher, STORED))


# Posts


def test_a_post_is_an_entry_of_its_own_text():
    [post] = read(profile(a_post("2", legacy={"lang": "fr"}))).entries

    assert post.guid == "https://x.com/i/status/2"
    assert post.url == "https://x.com/NASA/status/2"
    assert post.title == "Hello"
    assert post.author == "NASA"
    assert post.published_at == datetime(2026, 12, 2, 21, 23, tzinfo=UTC)
    assert post.lang == "fr"
    assert post.content == "<p>Hello</p>"


def test_the_pinned_post_comes_first_and_unreadable_ones_are_skipped():
    tombstone = {"__typename": "TweetTombstone"}
    wrapped = {"__typename": "TweetWithVisibilityResults", "tweet": a_post("3")}
    feed = read(profile(a_post("2"), tombstone, wrapped, pinned=a_post("1")))

    assert [e.guid.rpartition("/")[2] for e in feed.entries] == ["1", "2", "3"]


@pytest.mark.parametrize("lang", ["qme", "zxx", "und", None])
def test_a_post_in_no_language_has_none(lang):
    [post] = read(profile(a_post(legacy={"lang": lang}))).entries

    assert post.lang is None


def test_links_are_expanded_and_other_tco_links_dropped():
    text = "Look 🚀 https://t.co/aaa\nmore https://t.co/bbb https://t.co/ccc"
    post = a_post(
        details={
            "full_text": text,
            "display_text_range": [0, text.index(" https://t.co/ccc")],
            "created_at_ms": WHEN,
        },
        url_entities=[{"url": "https://t.co/aaa", "expanded_url": "https://e.com/a"}],
    )

    assert post_text(SHIPPED.x[0], post) == "Look 🚀 https://e.com/a\nmore"


def test_javascript_escapes_in_the_page_are_read():
    # X writes `<` as `\x3C` in its scripts, which JSON lacks; a backslash
    # written in a post stays one.
    text = "1 < 2 \\x41"
    details = {"full_text": text, "display_text_range": [0, len(text)]}
    body = profile(a_post(details={**details, "created_at_ms": WHEN}))
    assert "1 < 2" in body
    [post] = read(body.replace("1 < 2", "1 \\x3C 2")).entries

    assert post.title == "1 < 2 \\x41"


def test_a_long_post_is_read_whole():
    post = a_post(
        note_tweet={
            "note_tweet_results": {
                "result": {
                    "text": "The whole text https://t.co/n",
                    "entity_set": {
                        "urls": [
                            {"url": "https://t.co/n", "expanded_url": "https://e.com/n"}
                        ]
                    },
                }
            }
        }
    )

    assert post_text(SHIPPED.x[0], post) == "The whole text https://e.com/n"


def test_a_post_without_text_is_named_after_its_author():
    post = a_post(
        details={
            "full_text": "https://t.co/m",
            "display_text_range": [0, 0],
            "created_at_ms": WHEN,
        }
    )

    [entry] = read(profile(post)).entries

    assert entry.title == "Post by @NASA"


def test_photos_and_videos_follow_the_text():
    photo = {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/p.jpg"}
    video = {
        "type": "video",
        "media_url_https": "https://pbs.twimg.com/v.jpg",
        "video_info": {
            "variants": [
                {
                    "content_type": "application/x-mpegURL",
                    "url": "https://video.twimg.com/v.m3u8",
                },
                {
                    "content_type": "video/mp4",
                    "bitrate": 256000,
                    "url": "https://video.twimg.com/low.mp4",
                },
                {
                    "content_type": "video/mp4",
                    "bitrate": 2176000,
                    "url": "https://video.twimg.com/high.mp4",
                },
            ]
        },
    }

    [post] = read(profile(a_post(media_entities2=[photo, video]))).entries

    assert post.content == (
        "<p>Hello</p>"
        '<p><img src="https://pbs.twimg.com/media/p.jpg?name=orig" alt=""></p>'
        '<video controls poster="https://pbs.twimg.com/v.jpg"'
        ' src="https://video.twimg.com/high.mp4"></video>'
    )


def test_a_value_of_another_type_costs_no_post():
    video = {
        "type": "video",
        "media_url_https": "https://pbs.twimg.com/v.jpg",
        "video_info": {
            "variants": [
                {
                    "content_type": "video/mp4",
                    "bitrate": rate,
                    "url": f"https://video.twimg.com/{n}.mp4",
                }
                for n, rate in enumerate([256000, {}, "9", None])
            ]
        },
    }
    page = profile(a_post(media_entities2=[video]))
    broken = json.dumps(json.dumps({"__typename": "TimelineAddEntries", "entries": 1}))
    instruction = json.dumps(json.dumps({"__typename": "TimelineClearCache"}))
    page = page.replace(instruction[1:-1], broken[1:-1])
    assert broken[1:-1] in page

    [post] = read(page).entries

    assert "https://video.twimg.com/0.mp4" in (post.content or "")


def test_a_quoted_post_follows_and_its_own_quote_is_a_link():
    inner = a_post("7", "c", "C")
    quoted = a_post(
        "8",
        "b",
        "B <&>",
        quoted_tweet_results={"result": {"rest_id": "7"}},
        nested_quoted_tweet_results={"result": inner},
    )

    [post] = read(profile(a_post("9", quoted_tweet_results={"result": quoted}))).entries

    assert post.content == (
        "<p>Hello</p><blockquote>"
        '<p><a href="https://x.com/b/status/8">B &lt;&amp;&gt; (@b)</a></p><p>Hello</p>'
        '<p><a href="https://x.com/c/status/7">https://x.com/c/status/7</a></p>'
        "</blockquote>"
    )


def test_a_quoted_post_the_page_doesnt_hold_is_a_link():
    post = a_post(
        quoted_tweet_results={"rest_id": "5"},
        legacy={
            "lang": "en",
            "quoted_status_permalink": {"expanded": "https://twitter.com/b/status/5"},
        },
    )

    [entry] = read(profile(post)).entries

    assert entry.content == (
        '<p>Hello</p><p><a href="https://twitter.com/b/status/5">'
        "https://twitter.com/b/status/5</a></p>"
    )


# Identity


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://x.com/NASA", "https://twitter.com/@nasa/media", True),
        (STORED, "https://x.com/i/user/11348282/", True),
        ("https://x.com/NASA", STORED, False),
        ("https://x.com/NASA", "https://x.com/ESA", False),
    ],
)
def test_one_account_at_equivalent_addresses_is_one_source(first, second, same):
    assert (X_KIND.source_key(first) == X_KIND.source_key(second)) is same
