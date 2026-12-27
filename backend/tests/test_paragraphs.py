# SPDX-License-Identifier: AGPL-3.0-only

"""Text without a paragraph of its own in a page's source, and captions."""

import time

import pytest

from feedora.items.markdown import fragment_text, page_text

URL = "https://site.test/post"
TEXT = " ".join(["Some words that make a text long enough to be read."] * 8)
WORDS = f"<p>{TEXT}</p>"


def feed(html: str) -> str:
    """What `html` becomes between two paragraphs of a feed's text."""
    return _between(fragment_text(WORDS + html + WORDS, URL))


def page(html: str) -> str:
    """The same in a page."""
    body = f"<html><body><article>{WORDS}{html}{WORDS}</article></body></html>"
    return _between(page_text(body.encode(), URL).markdown)


def _between(markdown: str | None) -> str:
    assert markdown is not None
    before, found, after = markdown.split(TEXT)
    assert (before, after) == ("", "")
    return found.strip()


LINE = 'We <b>also</b> fixed <a href="https://a.test/">a leak</a> today'
SHOWN = "We **also** fixed [a leak](https://a.test/) today"


@pytest.mark.parametrize("read", [feed, page])
@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (LINE, [SHOWN]),
        (f"<ul><li>One</li></ul>{LINE}", ["- One", SHOWN]),
        (f"<blockquote>One</blockquote>{LINE}<!-- x -->", ["> One", SHOWN]),
        (f"<h2>One</h2>{LINE}<br><br>{LINE}", ["## One", SHOWN, SHOWN]),
        (f"<h2>One</h2>{LINE}<br>{LINE}", ["## One", SHOWN, SHOWN]),
    ],
)
def test_text_beside_blocks_is_a_paragraph(read, html, expected):
    assert [part.strip() for part in read(html).split("\n\n")] == expected


@pytest.mark.parametrize("read", [feed, page])
@pytest.mark.parametrize(
    "caption", [LINE, f"<p>{LINE}</p>", f"<div>{LINE}</div>", f"<span>{LINE}</span>"]
)
def test_a_picture_keeps_its_caption(read, caption):
    html = (
        f'<figure><img src="/a.png" alt="A"><figcaption>{caption}</figcaption></figure>'
    )
    picture, text = read(html).split("\n\n", 1)
    assert picture == "![A](https://site.test/a.png)"
    assert text.strip() == SHOWN


def test_a_feed_s_lines_in_divs_are_all_kept():
    html = f"<div>{LINE}</div><div><br></div><div>Short</div><div><div>Deep</div></div>"
    assert feed(html).split("\n\n") == [SHOWN, "Short", "Deep"]


def test_a_feed_s_line_with_only_a_link_in_a_div_is_kept():
    html = '<div><a href="https://a.test/">A leak</a></div>'
    assert feed(html) == "[A leak](https://a.test/)"


@pytest.mark.parametrize("named", ["post-content", "entry", "quote__text-content"])
def test_a_feed_s_text_keeps_its_order_around_a_block_named_as_an_article(named):
    html = f'<p>First</p><div class="{named}"><p>{LINE}</p></div><p>Last</p>'
    assert feed(html).split("\n\n") == ["First", SHOWN, "Last"]


def test_a_long_text_without_paragraphs_is_read_in_time():
    html = "<hr>" + f"{LINE}<br><br>" * 8_000
    start = time.perf_counter()
    text = fragment_text(html, URL)
    assert time.perf_counter() - start < 20
    assert text is not None
    assert text.count(SHOWN) == 8_000
