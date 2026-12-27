# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.items.urls import url_key


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://example.com/a", "https://example.com/a"),
        # Host: lowercase, without www. or a final dot.
        ("https://WWW.Example.COM/a", "https://example.com/a"),
        ("https://www.example.com./a", "https://example.com/a"),
        ("https://www2.example.com/a", "https://www2.example.com/a"),
        ("https://blog.example.com/a", "https://blog.example.com/a"),
        # http is https, default ports go.
        ("http://example.com/a", "https://example.com/a"),
        ("http://example.com:80/a", "https://example.com/a"),
        ("https://example.com:443/a", "https://example.com/a"),
        ("https://example.com:8443/a", "https://example.com:8443/a"),
        # No fragment, no trailing slash, no user info; the path keeps its case.
        ("https://example.com/a#comments", "https://example.com/a"),
        ("https://example.com/a/", "https://example.com/a"),
        ("https://example.com/", "https://example.com"),
        ("https://example.com", "https://example.com"),
        ("https://user:pw@example.com/a", "https://example.com/a"),
        ("https://example.com/Post/A", "https://example.com/Post/A"),
        # Tracking parameters go, the others stay in order.
        ("https://example.com/a?utm_source=rss&utm_medium=x", "https://example.com/a"),
        ("https://example.com/a?UTM_Campaign=x&id=3", "https://example.com/a?id=3"),
        ("https://example.com/a?b=2&fbclid=x&a=1", "https://example.com/a?b=2&a=1"),
        ("https://example.com/a?gclid=1&ref=hn&mc_cid=2", "https://example.com/a"),
        ("https://example.com/a?referrer=x", "https://example.com/a?referrer=x"),
        ("https://example.com/a?", "https://example.com/a"),
        ("https://example.com/?p=12", "https://example.com?p=12"),
        # IRI to URI: UTF-8 percent-encoding, IDNA host; encoded forms are kept.
        ("https://example.com/café", "https://example.com/caf%C3%A9"),
        ("https://example.com/caf%C3%A9", "https://example.com/caf%C3%A9"),
        ("https://example.com/a b", "https://example.com/a%20b"),
        ("https://example.com/s?q=été", "https://example.com/s?q=%C3%A9t%C3%A9"),
        ("https://Bücher.example/a", "https://xn--bcher-kva.example/a"),
        ("  https://example.com/a\n", "https://example.com/a"),
        # One spelling per escape: unreserved characters decoded, hex uppercased.
        ("https://example.com/caf%c3%a9", "https://example.com/caf%C3%A9"),
        ("https://example.com/%7Euser/%41", "https://example.com/~user/A"),
        ("https://example.com/a%2fb?q=a%2fb", "https://example.com/a%2Fb?q=a%2Fb"),
        ("https://example.com/a?utm_source=x;id=3", "https://example.com/a?id=3"),
        # IPv6 hosts keep their brackets.
        ("http://[2001:DB8::1]:8080/a", "https://[2001:db8::1]:8080/a"),
    ],
)
def test_url_key(url, key):
    assert url_key(url) == key


@pytest.mark.parametrize(
    "url", ["", "/a/b", "example.com/a", "mailto:a@example.com", "ftp://example.com/a"]
)
def test_url_key_refuses_anything_but_absolute_http_urls(url):
    with pytest.raises(ValueError):
        url_key(url)
