# SPDX-License-Identifier: AGPL-3.0-only

"""Turning a site off in a release (architecture §7.7)."""

import subprocess
import sys

import pytest

from feedora.sources import registry

URLS = {
    "X": "https://x.com/name",
    "Facebook": "https://www.facebook.com/name",
    "Reddit": "https://www.reddit.com/r/name",
}
OTHER = "https://example.com/news"


def test_nothing_is_turned_off():
    assert [registry.turned_off_at(url) for url in URLS.values()] == [None] * 3


@pytest.mark.parametrize("name", URLS)
def test_naming_a_site_in_the_list_turns_off_that_site_alone(name):
    script = (
        "from feedora.core import site_switches\n"
        f"site_switches.TURNED_OFF = frozenset({{{name!r}}})\n"
        "from feedora.sources.registry import turned_off_at\n"
        f"print([turned_off_at(u) for u in {[*URLS.values(), OTHER]!r}])\n"
    )

    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )

    off = [name if name == site else None for site in URLS]
    assert done.stdout.strip() == str([*off, None])


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/name/new",
        "https://old.reddit.com/r/name/.rss",
        "https://www.reddit.com/r/name/comments/abc/title/",
        "https://redd.it/abc",
    ],
)
def test_every_reddit_address_is_refused_naming_it(reddit_off, url):
    with pytest.raises(registry.SiteTurnedOff, match="turned off Reddit"):
        registry.kind_for(url)


def test_a_page_read_with_rules_is_turned_off_with_a_site_that_has_its_kind(
    monkeypatch,
):
    monkeypatch.setattr(registry.FACEBOOK, "enabled", False)

    assert registry.is_turned_off("web", "https://www.facebook.com/groups/name")
    assert not registry.is_turned_off("web", OTHER)


def test_a_page_read_with_rules_is_turned_off_with_its_site(reddit_off):
    assert registry.is_turned_off("web", URLS["Reddit"])
    assert registry.is_turned_off("rss", "https://old.reddit.com/r/name/.rss")
    assert not registry.is_turned_off("web", OTHER)
    assert not registry.is_turned_off("web", "https://notreddit.com/")
    assert not registry.is_turned_off("pages", "feedora:pages")
