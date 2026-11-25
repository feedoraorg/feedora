import pytest

from feedora.sources.known_feeds import NONE, Known, known_feeds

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
