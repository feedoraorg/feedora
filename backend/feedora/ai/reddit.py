# SPDX-License-Identifier: AGPL-3.0-only

"""Reddit as a discussion site (architecture §11.5): a post's comments, read
through the signed-in browser, signed in to Reddit.

Signed out, Reddit refuses its old site and its thread data, and its new site
shows only a big thread's first comments, so a thread is read as its JSON in
the browser, signed in: up to 500 comments, the most Reddit gives on one page.
A post alone, for Saved pages, is public: signed out, it is read from its
thread's page, unless it is over 18.
"""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from urllib.parse import urlsplit

# `etree` through `lxml.html`: the type checker can't read the compiled module.
from lxml.html import HtmlElement, etree, fromstring, tostring

from feedora.ai.threads import POST, Comment, Reach, Site, unreachable
from feedora.browser.pages import read_page
from feedora.browser.webdriver import Availability, BrowserError
from feedora.core.http import Fetched, FetchError
from feedora.core.problems import Problem
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry, one_line
from feedora.sources.kinds import is_web
from feedora.sources.rss import MAX_TITLE
from feedora.sources.skeleton import asks_for_a_password, login_address, says_blocked

HOSTS = frozenset(
    {
        "reddit.com",
        "www.reddit.com",
        "old.reddit.com",
        "new.reddit.com",
        "np.reddit.com",
    }
)
SHORT_HOST = "redd.it"
# A post's comments: `/r/<sub>/comments/<id>…`, `/user/<name>/…`, `/comments/<id>…`.
_THREAD_PATH = re.compile(r"/(?:(?:r|user)/[^/]+/)?comments(?:/([^/]*))?(?:/.*)?")
_POST_ID = re.compile(r"[0-9a-z]{1,13}", re.ASCII)
THREAD = "https://www.reddit.com/comments/{post}/.json?limit=500&raw_json=1"
# The thread's page, which shows its post to anyone signed out.
PAGE = "https://www.reddit.com/comments/{post}/"
# A sign-in or a source's fetch holds the browser for a while; a reader who
# asked waits this long at most.
MAX_WAIT = 30.0
SIGNED_OUT_TEXT = "blocked by network security"
# Reddit's own hosts: a post linking to its media (an image, a video, a
# gallery) is no page to fetch apart from its thread.
_MEDIA_HOSTS = ("reddit.com", "redd.it")
# What a comment no longer has, its author or its text, once deleted.
_GONE = frozenset({"[deleted]", "[removed]"})


def _parts(url: str) -> tuple[str, str] | None:
    """The host and path of a Reddit address, lowercased host, else None."""
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if host not in HOSTS and host != SHORT_HOST:
        return None
    return host, parts.path


def is_thread_address(url: str) -> bool:
    """Whether `url` is where Reddit shows a post's comments, valid or not."""
    if (found := _parts(url)) is None:
        return False
    host, path = found
    if host == SHORT_HOST:
        return path.strip("/") != ""
    return _THREAD_PATH.fullmatch(path) is not None


def thread(url: str) -> str | None:
    """The id of the post whose comments `url` shows, a comment's included."""
    if not is_thread_address(url):
        return None
    host, path = _parts(url) or ("", "")
    if host == SHORT_HOST:
        post = path.strip("/")
    else:
        found = _THREAD_PATH.fullmatch(path)
        post = found[1] if found is not None and found[1] else ""
    post = post.lower()
    return post if _POST_ID.fullmatch(post) else None


async def fetch(reach: Reach, site: Site, post_id: str) -> list[Comment] | None:
    """The post's own text, if any, then its comments in thread order; None
    when Reddit no longer has the post."""
    answer = await _answer(reach, site, post_id)
    return None if answer is None else await on_parsing_thread(comments, answer)


async def post(reach: Reach, site: Site, post_id: str) -> Entry | None:
    """The post as a feed entry: the page it links to, else its own text, with
    its comments as its discussion. Signed out, from its page."""
    try:
        answer = await _answer(reach, site, post_id)
    except Problem as error:
        if error.code != "discussion_needs_sign_in":
            raise
        page = await _browsed(reach, site, PAGE.format(post=post_id), _posts)
        read = await on_parsing_thread(page_entry, page.body, page.url, post_id)
        if read == "signed out":
            raise
        if read is None:
            raise unreachable(site) from error
        return read
    return None if answer is None else post_entry(answer)


async def _answer(reach: Reach, site: Site, post_id: str) -> list[Any] | None:
    """The thread's JSON, the post's listing and its comments', as the
    browser shows it; None when Reddit has no such post."""
    page = await _browsed(
        reach, site, THREAD.format(post=post_id), _shown, served_whole=True
    )
    read = await on_parsing_thread(_read, page.body, page.url)
    if read == "signed out":
        raise Problem(
            409,
            "discussion_needs_sign_in",
            f"Sign in to {site.name} in the signed-in browser to summarize its"
            " discussions.",
        )
    if read is None or read == "blocked":
        raise unreachable(site)
    if isinstance(read, dict):
        # Reddit's own "not found"; another error (a private subreddit's) is
        # no answer.
        if read.get("error") == 404:
            return None
        raise unreachable(site)
    if len(read) != 2 or not _post_data(read):
        return None
    return read


async def _browsed(
    reach: Reach,
    site: Site,
    url: str,
    counts: Callable[[bytes], Awaitable[int]],
    served_whole: bool = False,
) -> Fetched:
    """The page at `url` as the browser shows it. Raises Problem."""
    if reach.browser.availability is not Availability.READY:
        raise Problem(
            503,
            "site_needs_browser",
            f"{site.name} discussions are read through the signed-in browser,"
            " which isn't reachable.",
        )
    try:
        return await read_page(
            reach.browser,
            reach.writer,
            url,
            counts,
            max_wait=MAX_WAIT,
            served_whole=served_whole,
        )
    except BrowserError as error:
        if error.code == "busy":
            raise Problem(
                409, "browser_busy", "The signed-in browser is busy: try again."
            ) from error
        raise Problem(
            503, "browser_unreachable", "The signed-in browser didn't answer."
        ) from error
    except FetchError as error:
        raise unreachable(site) from error


async def _shown(body: bytes) -> int:
    """1 once the page shows the thread's JSON, or a page that says why not:
    Reddit serves either whole, never built by script."""
    return int(await on_parsing_thread(_read, body, "") is not None)


def _read(
    body: bytes, url: str
) -> list[Any] | dict[str, Any] | Literal["signed out", "blocked"] | None:
    """The JSON Chromium shows in the page's `<pre>`, else "signed out" for
    Reddit's block or login page, else None."""
    tree = _tree(body)
    if tree is None:
        return None
    pre = next(tree.iter("pre"), None)
    if pre is not None:
        try:
            found = json.loads(pre.text_content())
        except (ValueError, RecursionError):
            found = None
        if isinstance(found, list | dict):
            return found
    # Signed out, Reddit refuses the JSON as it refuses a feed reader; a
    # bot check ("Prove your humanity") is no sign-out.
    text = " ".join(next(tree.iter("body"), tree).text_content().split()).lower()
    if SIGNED_OUT_TEXT in text or login_address(url) or asks_for_a_password(tree):
        return "signed out"
    if says_blocked(tree):
        return "blocked"
    return None


def _children(listing: object) -> list[Any]:
    """The things of a listing, `{"kind": "Listing", "data": {"children"}}`."""
    if not isinstance(listing, dict):
        return []
    data = listing.get("data")
    children = data.get("children") if isinstance(data, dict) else None
    return children if isinstance(children, list) else []


def _data(thing: object, kind: str) -> dict[str, Any] | None:
    if not isinstance(thing, dict) or thing.get("kind") != kind:
        return None
    data = thing.get("data")
    return data if isinstance(data, dict) else None


def _post_data(answer: list[Any]) -> dict[str, Any] | None:
    things = _children(answer[0])
    return _data(things[0], "t3") if things else None


def _text(data: dict[str, Any], name: str) -> str:
    value = data.get(name)
    return value if isinstance(value, str) else ""


def _time(data: dict[str, Any]) -> int:
    created = data.get("created_utc")
    is_number = isinstance(created, int | float) and not isinstance(created, bool)
    # An infinite or NaN time, which Python's json reads, counts as none.
    return int(created) if is_number and 0 <= created < 2**40 else 0


def _comment(
    data: dict[str, Any], text: str, depth: int, parent: int | None, time: int
) -> Comment | None:
    author = _text(data, "author")
    words = " ".join(text.split())
    if not author or author in _GONE or not words or words in _GONE:
        return None
    return Comment(depth, author, words, time, parent)


def on_reddit(url: str) -> bool:
    """Whether `url` is on one of Reddit's own hosts."""
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in _MEDIA_HOSTS)


def comments(answer: list[Any]) -> list[Comment]:
    """The post, when it has its own text, then its comments in thread order,
    each answer after the comment it answers. A deleted or removed comment is
    left out and its answers kept; "load more" stubs are skipped. Walked
    without recursion, however deep the thread."""
    found: list[Comment] = []
    post = _post_data(answer)
    if post is None:
        return found
    created = _time(post)
    own = _comment(post, _text(post, "selftext"), POST, None, created)
    if own is not None:
        found.append(own)
    # (thing, depth, the listed comment it answers, the time it inherits)
    stack: list[tuple[object, int, int | None, int]] = [
        (child, 0, None, created) for child in reversed(_children(answer[1]))
    ]
    while stack:
        thing, depth, parent, time = stack.pop()
        data = _data(thing, "t1")
        if data is None:
            continue
        time = _time(data) or time
        if (
            comment := _comment(data, _text(data, "body"), depth, parent, time)
        ) is not None:
            found.append(comment)
            parent = len(found) - 1
        stack.extend(
            (child, depth + 1, parent, time)
            for child in reversed(_children(data.get("replies")))
        )
    return found


def post_entry(answer: list[Any]) -> Entry | None:
    """The post as the feed entry Saved pages store: a link post is the page
    it links to, a text post its own text, at its comments' address."""
    post = _post_data(answer)
    if post is None:
        return None
    post_id = _text(post, "id").lower()
    title = one_line(_text(post, "title"))
    permalink = _text(post, "permalink")
    if not _POST_ID.fullmatch(post_id) or not title or not permalink.startswith("/"):
        return None
    discussion = f"https://www.reddit.com{permalink}"
    link = _text(post, "url_overridden_by_dest") or _text(post, "url")
    is_link = post.get("is_self") is False and is_web(link) and not on_reddit(link)
    text = _text(post, "selftext_html")
    author = _text(post, "author")
    return Entry(
        guid=post_id,
        url=link if is_link else discussion,
        title=title[:MAX_TITLE],
        author=author if author and author not in _GONE else None,
        content=None if is_link or not text.strip() else text,
        comments_url=discussion,
    )


async def _posts(body: bytes) -> int:
    """How many posts the page as shown so far holds, 1 for a page that says
    why it holds none (Reddit's block page), which won't change."""
    return await on_parsing_thread(_count_posts, body)


def _count_posts(body: bytes) -> int:
    tree = _tree(body)
    if tree is None:
        return 0
    posts = sum(1 for _ in tree.iter("shreddit-post"))
    return posts or int(_read(body, "") in ("signed out", "blocked"))


def page_entry(
    body: bytes, url: str, post_id: str
) -> Entry | Literal["signed out"] | None:
    """The post `post_id` as its thread's page shows it signed out, as the feed
    entry `post_entry` gives; "signed out" for a post over 18, which Reddit
    blurs, or a login or block page; None for any other page."""
    tree = _tree(body)
    if tree is None:
        return None
    post = next(
        (p for p in tree.iter("shreddit-post") if p.get("id") == f"t3_{post_id}"),
        None,
    )
    if post is None:
        return "signed out" if _read(body, url) == "signed out" else None
    if post.get("nsfw") is not None or any(
        a.tag == "shreddit-blurred-container" for a in post.iterancestors()
    ):
        return "signed out"
    title = one_line(post.get("post-title") or "")
    permalink = post.get("permalink") or ""
    if not title or not permalink.startswith("/"):
        return None
    discussion = f"https://www.reddit.com{permalink}"
    link = post.get("content-href") or ""
    is_link = is_web(link) and not on_reddit(link)
    body_html = next(
        (
            (element.text or "")
            + "".join(tostring(child, encoding="unicode") for child in element)
            for element in post.iter()
            if element.get("property") == "schema:articleBody"
        ),
        "",
    )
    author = post.get("author") or ""
    return Entry(
        guid=post_id,
        url=link if is_link else discussion,
        title=title[:MAX_TITLE],
        author=author if author and author not in _GONE else None,
        content=None if is_link or not body_html.strip() else body_html,
        comments_url=discussion,
    )


def _tree(body: bytes) -> HtmlElement | None:
    try:
        tree = fromstring(body)
    except (ValueError, etree.ParserError):  # an empty page
        return None
    return tree if isinstance(tree, HtmlElement) else None
