# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.sources.known_feeds import NO_FEEDS, NONE, Known, known_feeds

REPO = Known(
    (
        "https://github.com/astral-sh/uv/releases.atom",
        "https://github.com/astral-sh/uv/tags.atom",
        "https://github.com/astral-sh/uv/commits.atom",
    ),
    every=True,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/astral-sh/uv",
        "https://www.github.com/astral-sh/uv/",
        "http://GitHub.com/astral-sh/uv/tree/main/docs?plain=1",
        "https://github.com/astral-sh/uv/issues",
        "https://github.com/astral-sh/uv.git",
    ],
)
def test_a_github_repositorys_pages_offer_its_releases_tags_and_commits(url):
    assert known_feeds(url) == REPO


@pytest.mark.parametrize(
    "url", ["https://github.com/torvalds", "https://github.com/torvalds/"]
)
def test_a_github_user_leads_to_their_public_activity(url):
    assert known_feeds(url) == Known(("https://github.com/torvalds.atom",))


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/",
        "https://github.com/owner/.git",
        "https://gist.github.com/torvalds",
        "https://github.example.com/astral-sh/uv",
        "https://github.com/a%20b/c",
        "not a url",
        "https://[::1/x",
    ],
)
def test_other_addresses_have_no_known_feed(url):
    assert known_feeds(url) == NONE


@pytest.mark.parametrize(
    ("url", "feed"),
    [
        ("https://arxiv.org/list/cs.AI/recent", "https://rss.arxiv.org/rss/cs.AI"),
        ("https://arxiv.org/list/hep-th/new", "https://rss.arxiv.org/rss/hep-th"),
        (
            "https://www.arxiv.org/archive/astro-ph",
            "https://rss.arxiv.org/rss/astro-ph",
        ),
        ("http://export.arxiv.org/list/math.CO", "https://rss.arxiv.org/rss/math.CO"),
        (
            "https://stackoverflow.com/questions/tagged/python?tab=newest",
            "https://stackoverflow.com/feeds/tag/python",
        ),
        (
            "https://unix.stackexchange.com/questions/tagged/bash/",
            "https://unix.stackexchange.com/feeds/tag/bash",
        ),
        (
            "https://medium.com/tag/programming",
            "https://medium.com/feed/tag/programming",
        ),
        (
            "https://medium.com/tag/programming/recommended",
            "https://medium.com/feed/tag/programming",
        ),
        (
            "https://store.steampowered.com/news/app/570",
            "https://store.steampowered.com/feeds/news/app/570/",
        ),
        (
            "https://store.steampowered.com/app/570/Dota_2/",
            "https://store.steampowered.com/feeds/news/app/570/",
        ),
    ],
)
def test_a_documented_feed_address(url, feed):
    assert known_feeds(url) == Known((feed,))


def test_a_lemmy_community_or_discourse_category_tries_both_feeds():
    assert known_feeds("https://lemmy.world/c/technology") == Known(
        (
            "https://lemmy.world/feeds/c/technology.xml",
            "https://lemmy.world/c/technology.rss",
        )
    )


def test_a_discourse_category_with_its_id_has_its_own_feed():
    assert known_feeds("https://discuss.python.org/c/packaging/14/") == Known(
        ("https://discuss.python.org/c/packaging/14.rss",)
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://arxiv.org/abs/2611.28185",
        "https://arxiv.org/list/c%2Fs/recent",
        "https://example.com/list/cs.AI/recent",
        "https://medium.com/@karpathy",
        "https://example.com/tag/programming",
        "https://stackoverflow.com/questions/12345/a-question",
        "https://store.steampowered.com/app/dota",
        "https://example.com/app/570",
        "https://example.com/c/",
        "https://example.com/r/python",
    ],
)
def test_addresses_outside_the_rules_have_no_known_feed(url):
    assert known_feeds(url) == NONE


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/python/",
        "https://old.reddit.com/r/selfhosted/new/",
        "https://reddit.com/user/spez",
        "https://www.reddit.com/",
    ],
)
def test_reddit_keeps_no_feed_to_guess(url):
    """Its feeds ended on 13 November 2026."""
    assert known_feeds(url) == NO_FEEDS
