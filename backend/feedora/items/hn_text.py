# SPDX-License-Identifier: AGPL-3.0-only

"""Whose words the text of a Hacker News article is: the post's, the linked
page's, or both (architecture §7.4, Text changes).

A post with its own text that links to a page keeps it: the page, once asked
for, follows it in the same stored text, after a paragraph that is one link to
the article's own address. The reader turns that link into a label, and
everything else that reads the text has both with nothing of its own.
"""

from collections.abc import Sequence
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from feedora.ai.hn_threads import thread
from feedora.items.embeds import link_target
from feedora.items.texts import ContentFrom, without_title

# The kinds that bring an article from Hacker News alone: a saved page has no
# feed text but its post's.
_ONLY_HN = {"hn", "pages"}


class HackerNews(BaseModel):
    """What the reader says of an article that is on Hacker News."""

    # Who posted it; null when another source brought the article first.
    author: str | None
    # When it was posted, which the reader shows: a story of the front page is
    # listed at its arrival. Null when another source, or a save, brought the
    # article first.
    posted_at: str | None
    # Whose words the text is; null without one, or when a feed's text may be
    # another source's.
    text: Literal["post", "page", "both"] | None
    # The state of the page it links to, when that page isn't shown: not asked
    # for, or read without a text.
    link: Literal["not_loaded", "unreadable"] | None


def page_link(url: str) -> str:
    """The paragraph before the page's text, in the text of a post that has
    both: a link to the page, named after its site."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return f"[Article · {host}]({link_target(url)})"


def post_and_page(post: str, page: str, title: str, url: str) -> str:
    """The post's text, then the linked page's."""
    return f"{post}\n\n{page_link(url)}\n\n{without_title(page, title)}"


def hacker_news(
    url: str,
    author: str | None,
    published_at: str | None,
    text: str | None,
    content_from: ContentFrom | None,
    kinds: Sequence[str],
    asks_page: bool,
    page_failed: bool,
) -> HackerNews:
    """What to say of an article with a thread on Hacker News. `kinds` are its
    sources', in the order they brought it; `asks_page` is whether its page is
    asked for by itself; `page_failed`, whether it was asked for in vain before
    the post's text was kept."""
    is_post = thread(url) is not None
    only_hn = is_post or set(kinds) <= _ONLY_HN
    from_hn = only_hn or kinds[0] == "hn"
    shows: Literal["post", "page", "both"] | None = None
    link: Literal["not_loaded", "unreadable"] | None = None
    if text is None:
        if content_from == "none" and not is_post:
            link = "unreadable" if asks_page else "not_loaded"
    elif is_post:
        shows = "post"
    elif content_from == "page":
        shows = "both" if page_link(url) in text.split("\n") else "page"
    elif only_hn:
        shows, link = "post", "unreadable" if page_failed else "not_loaded"
    return HackerNews(
        author=author if from_hn else None,
        posted_at=published_at if kinds[0] == "hn" else None,
        text=shows,
        link=link,
    )
