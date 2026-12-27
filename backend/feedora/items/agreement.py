# SPDX-License-Identifier: AGPL-3.0-only

"""Whether a page's text is the article its feed announced, told from the words
of the feed's own text, and which of the two is kept."""

import re

from feedora.items.markdown import LINK_TARGET, plain_text
from feedora.items.query import fold

# A feed text at least this long, in characters of plain text, and this many
# times as long as the page's stands in for it: the page gave only a part.
MIN_FULLER_FEED_CHARS = 2000
FULLER_FEED_RATIO = 2
# Page text shorter than this, in characters of plain text, is too little when
# the feed carries more. trafilatura's own minimum for a page's main text.
MIN_PAGE_CHARS = 250
# A page text shorter than this, in characters of plain text, that shares less
# than MIN_SHARED of the feed text's words is no article: a bot check, a cookie
# wall or an app that needs JavaScript. Real articles are longer, and a longer
# page that differs from a feed text under MIN_ARTICLE_FEED_CHARS, such as one
# an aggregator's feed only links to, stays.
MAX_STUB_CHARS = 1000
MIN_SHARED = 0.5
# A feed text at least this long, in characters of plain text, is the article:
# a page of any length must share MIN_SHARED of its words, or it is something
# else, such as a block of the site's other headlines.
MIN_ARTICLE_FEED_CHARS = 1000
# A feed text with fewer words than this outside its links can't tell: an
# aggregator's "Comments" link, or its "Article URL: … Points: …" lines. The
# page's own description is compared instead, as for a photo caption's feed.
MIN_FEED_WORDS = 4
# The words compared: 4 letters or more, folded as search folds them.
_WORD = re.compile(r"[^\W\d_]{4,}")
# A Markdown link, its text included: a feed's links point to the article
# rather than describe it. Images stay, as a comic's alt text describes it,
# but for a linked one's.
_LINK = re.compile(rf"(?<![!\\])\[(?:!\[|[^\[\]\\]|\\.)*{LINK_TARGET}")


def _words(text: str) -> set[str]:
    """The words of a Markdown text that are compared, outside its links."""
    return set(_WORD.findall(fold(plain_text(_LINK.sub(" ", text)))))


def tells(text: str | None) -> bool:
    """Whether a text has enough words to compare a page's with."""
    return text is not None and len(_words(text)) >= MIN_FEED_WORDS


def describes(description: str | None, title: str) -> bool:
    """Whether a page's description is about its article, sharing a word with
    its title, rather than a site-wide one such as "News and analysis"."""
    return bool(description) and not _words(description or "").isdisjoint(_words(title))


def agrees(page: str, reference: str) -> bool:
    """Whether a page's text can be the article that its feed text, or its own
    description, describes: long beside a reference too short to be the
    article, or sharing most of its words. Both are Markdown."""
    page_plain = plain_text(page)
    if not tells(reference) or (
        len(page_plain) >= MAX_STUB_CHARS
        and len(plain_text(reference)) < MIN_ARTICLE_FEED_CHARS
    ):
        return True
    reference_words = _words(reference)
    shared = reference_words & set(_WORD.findall(fold(page_plain)))
    return len(shared) >= MIN_SHARED * len(reference_words)


def feed_wins(page: str | None, feed: str) -> bool:
    """Whether the feed text stands in for the page's: the page gave none, too
    little when the feed carries more, a part of what a long feed text carries
    whole, or a text that isn't the article."""
    if page is None:
        return True
    page_chars, feed_chars = len(plain_text(page)), len(plain_text(feed))
    if page_chars < MIN_PAGE_CHARS and feed_chars > page_chars:
        return True
    if (
        feed_chars >= MIN_FULLER_FEED_CHARS
        and feed_chars >= FULLER_FEED_RATIO * page_chars
    ):
        return True
    return not agrees(page, feed)


def shorter(page: str | None, feed: str) -> bool:
    """Whether a paywalled page's text is shorter than the feed's: both are
    parts, and the longer one is shown."""
    return page is None or len(plain_text(page)) < len(plain_text(feed))
