# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.sources.kinds import with_scheme


@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("example.com/feed", "https://example.com/feed"),
        ("https://example.com/feed", "https://example.com/feed"),
        ("feed://example.com/rss.xml", "https://example.com/rss.xml"),
        ("Feed://example.com/rss.xml?x=1", "https://example.com/rss.xml?x=1"),
        ("feed:https://example.com/rss.xml", "https://example.com/rss.xml"),
        ("feed:HTTP://example.com/rss.xml", "HTTP://example.com/rss.xml"),
        # Not a web address after `feed:`: given as is, and refused later.
        ("feed:mailto:ada@example.com", "feed:mailto:ada@example.com"),
        ("feed:", "feed:"),
        ("not an address", "not an address"),
    ],
)
def test_a_pasted_address_as_a_web_address(text, url):
    assert with_scheme(text) == url
