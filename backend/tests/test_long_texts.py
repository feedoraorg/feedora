# SPDX-License-Identifier: AGPL-3.0-only

"""Texts made to be slow to read, such as a code sample of brackets only: each
is read once, not once from each of its characters, which would keep the whole
app waiting."""

import time

import pytest

from feedora.ai.tasks.spoken import closings
from feedora.ai.translations import _addresses, runs
from feedora.items import markdown
from feedora.items.agreement import tells
from feedora.items.markdown import fragment_text, plain_text, without_targets
from feedora.items.pictures import text_picture
from feedora.sources.icons import image_type

SIZE = 200_000
SECONDS = 3.0
"""Each takes about 0.1 s, and took minutes at least."""


@pytest.mark.parametrize(
    ("read", "part"),
    [
        (text_picture, "!["),
        (plain_text, "]("),
        (plain_text, "](<"),
        (without_targets, "]("),
        (without_targets, "](</"),
        (without_targets, "](a:"),
        (tells, "["),
        (tells, "[!["),
        (tells, "[a]("),
        (_addresses, "a"),
        (_addresses, "[a]: "),
        (runs, "!["),
        (runs, "[a]("),
        (closings, ":"),
    ],
)
def test_a_text_of_one_mark_repeated_is_read_quickly(read, part):
    text = part * (SIZE // len(part))
    started = time.process_time()
    read(text)
    assert time.process_time() - started < SECONDS


def test_an_icon_of_comments_only_is_read_quickly():
    """Each more comment doubled the time."""
    comments = b"<!-- a -->" * 30
    started = time.process_time()
    assert image_type(comments + b"<html>") is None
    assert time.process_time() - started < SECONDS
    assert image_type(comments + b"<svg>") == "image/svg+xml"


def test_a_feed_text_with_a_huge_tree_is_not_read(monkeypatch):
    monkeypatch.setattr(markdown, "MAX_PAGE_ELEMENTS", 50)
    address = "https://a.test/"
    assert fragment_text("<b>a</b> " * 40, address) is not None
    assert fragment_text("<b>a</b> " * 60, address) is None
    assert fragment_text('<img src="a.png">' * 60, address) is None


def test_the_alt_text_of_a_linked_picture_is_a_link_s_text():
    linked = "[![Four words that tell](https://a.test/x.png)](https://a.test/)"
    assert not tells(linked)
    assert tells("![Four words that tell nothing](https://a.test/x.png)")


def test_links_and_pictures_beside_brackets_are_still_found():
    assert plain_text("[a](b) ](c [d](<e(f)>)") == "[a]  ](c [d] "
    assert text_picture("![ ![x](https://a.test/x.png)") == "https://a.test/x.png"
