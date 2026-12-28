# SPDX-License-Identifier: AGPL-3.0-only

"""X accounts, read signed out from their profile page.

X serves an account's page to any visitor with its data inline: each result
of the queries its app runs is a JavaScript string literal holding a JSON
document. Read with `json.loads` twice, it gives the account and its timeline
of original posts, which X cuts to 5 for a visitor: the pinned post, then the
newest, never reposts or replies. Nothing of the page runs, and no X account
is involved. It is X's own, undocumented data: the constants below say where
its values are, and a page they don't fit fails the fetch instead of giving an
empty source.

Since December 2026 X serves the page empty, and its scripts get the same
documents afterwards: the browser then opens it, signed in nowhere, and the
documents are read from the answers its scripts got (`browse`).
"""

import html
import json
import re
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import partial
from itertools import islice
from typing import Any
from urllib.parse import urlsplit

from feedora.browser.pages import read_answers
from feedora.browser.webdriver import Browser
from feedora.core.http import (
    REFUSED,
    Fetched,
    Fetcher,
    Purpose,
)
from feedora.core.site_switches import TURNED_OFF
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry, primary_subtag
from feedora.items.urls import url_key
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    NeedsBrowser,
    NoFeedFound,
    NotAFeed,
    PageChanged,
    Polled,
    SourceUnreachable,
    UnsupportedUrl,
    web_address,
)
from feedora.sources.rss import MAX_TITLE, decode, untitled
from feedora.sources.sites import (
    MAX_FOUND,
    fetch_page,
    json_at,
    on_hosts,
    string,
    time_at,
)
from feedora.sources.text import description_html

HOSTS = (
    "x.com",
    "www.x.com",
    "mobile.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
)
SITE = "https://x.com"
SUPPORTED = (
    "Feedora reads X accounts: x.com/name (or twitter.com/name), not a single"
    " post or another X page."
)
# X's own pages, which are no account even though their path looks like one.
_RESERVED = frozenset(
    (
        "about",
        "compose",
        "explore",
        "hashtag",
        "home",
        "i",
        "intent",
        "jobs",
        "login",
        "logout",
        "messages",
        "notifications",
        "privacy",
        "search",
        "settings",
        "share",
        "signup",
        "tos",
    )
)
_HANDLE = re.compile(r"@?([A-Za-z0-9_]{1,15})")
_ID = re.compile(r"[0-9]{1,20}")
_USER_ID = re.compile(r"/i/user/([0-9]{1,20})/?")
# What X's settings, in the page, say when it holds no data.
_EMPTY = '"isSsrDisabled":true'
# The addresses that X's scripts ask for its data.
_QUERY = re.compile(r"https://(?:api\.)?x\.com/(?:i/api/)?graphql/")
# What precedes each query's result, in either of the shapes X serves, then the
# result: a JavaScript string literal.
_RESULT = re.compile(r'kind:(?:0|"Result\.Ok"),value:("(?:[^"\\]|\\.)*")')
# A JavaScript escape that JSON lacks, `\xHH`, as the page writes `<`: an
# escaped backslash is matched first, so `\\x3C` stays as it is.
_JS_ESCAPE = re.compile(r"(\\\\)|\\x([0-9A-Fa-f]{2})")
_TCO = re.compile(r"https://t\.co/[A-Za-z0-9]+")
# X's codes for a post in no language: media, hashtags, mentions only, and the
# like; ISO 639 keeps `qaa`-`qtz` for such local use.
_NO_LANGUAGE = re.compile(r"q[a-t][a-z]|und|zxx")

# Where X puts each value, as the keys that lead to it: the account in a
# query's result,
_ACCOUNT = ("data", "user_result_by_screen_name", "result")
_REST_ID = ("rest_id",)
_SCREEN_NAME = ("core", "screen_name")
_NAME = ("core", "name")
_PROTECTED = ("privacy", "protected")
_TIMELINE = ("profile_user_originals_timeline", "timeline", "instructions")
# a post in an entry of the timeline, in either shape,
_POSTS = (
    ("content", "itemContent", "tweet_results", "result"),
    ("content", "content", "tweet_results", "result"),
)
# and the rest in a post, whose author has an account's handle and name.
_POST_ID = ("rest_id",)
_AUTHOR = ("core", "user_results", "result")
_CREATED = ("details", "created_at_ms")
_TEXT = ("details", "full_text")
_SHOWN_TEXT = ("details", "display_text_range")
_LINKS = ("url_entities",)
_LONG_TEXT = ("note_tweet", "note_tweet_results", "result", "text")
_LONG_TEXT_LINKS = ("note_tweet", "note_tweet_results", "result", "entity_set", "urls")
_LANGUAGE = ("legacy", "lang")
_MEDIA = ("media_entities2",)
_QUOTED = ("quoted_tweet_results", "result")


class X:
    name: Kind = "x"
    default_icon = "x"
    # X's own icon, not the account's picture.
    site_icons = True
    home: str | None = "https://x.com/"
    # A post's text is its own: its page is built in the browser.
    posts_own_text = True
    # A post's page is built in the browser: no text to read.
    text_choice = False
    site = "X"
    enabled = "X" not in TURNED_OFF

    def accepts(self, url: str) -> bool:
        """Any address on X's site: `discover` refuses the ones that are no
        account with the supported forms."""
        return on_hosts(url, HOSTS)

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        page = profile_page(url)
        fetched = await fetch_page(
            fetcher, page, retry=True, missing=f"No X account at {page}"
        )
        account = await on_parsing_thread(_read, fetched, page)
        if isinstance(account, str):
            raise NoFeedFound(account)
        return replace(account, as_browser=fetched.as_browser)

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        # X sends no validators: every fetch is a full one.
        fetched = await fetcher.fetch(
            url, Purpose.PAGE, headers, as_browser=as_browser, or_browser=REFUSED
        )
        if not fetched.ok:
            return Polled(fetched, None)
        account = await on_parsing_thread(_read, fetched, url)
        if isinstance(account, str):
            raise NotAFeed(account)
        # The page of the account's current handle, never stored: the id
        # follows a rename.
        return Polled(fetched, account)

    def source_key(self, url: str) -> str:
        """The key of the account's id address, for a stored or pasted one,
        else of its profile in lower case: a handle in any case or form is one
        source before any fetch, and the id after it."""
        with web_address(url):
            return url_key(profile_page(url, lower=True))


X_KIND = X()


def profile_page(url: str, lower: bool = False) -> str:
    """The profile page an X address names: its handle's, without any tab,
    or its id's. Raises UnsupportedUrl for a post or another X page."""
    path = urlsplit(url).path
    if by_id := _USER_ID.fullmatch(path):
        return f"{SITE}/i/user/{by_id[1]}"
    segments = [s for s in path.split("/") if s]
    handle = _HANDLE.fullmatch(segments[0]) if segments else None
    if (
        handle is None
        or handle[1].lower() in _RESERVED
        or len(segments) > 2
        or (len(segments) == 2 and segments[1] == "status")
    ):
        raise UnsupportedUrl(SUPPORTED)
    name = handle[1].lower() if lower else handle[1]
    return f"{SITE}/{name}"


def _read(fetched: Fetched, url: str) -> Feed | str:
    """The account's feed, or why the page gives none. Raises NeedsBrowser for
    one X served empty."""
    page = decode(fetched)
    try:
        return read_page(page)
    except PageChanged:
        if _EMPTY not in page:
            raise
    raise NeedsBrowser(X_KIND.site, partial(browse, url))


async def browse(
    url: str, browser: Browser, writer: sqlite3.Connection, max_wait: float | None
) -> Feed:
    """The feed of the account whose page is at `url`, from what the page's
    scripts are answered in the browser. Raises NoFeedFound, PageChanged,
    SourceUnreachable, FetchError or BrowserError."""

    async def enough(answers: list[str]) -> bool:
        try:
            await on_parsing_thread(read_answered, answers)
        except PageChanged:
            return False
        return True

    answers = await read_answers(
        browser, writer, url, _QUERY, enough, max_wait=max_wait
    )
    if not answers:
        raise SourceUnreachable("X didn't answer what its page asked for")
    account = await on_parsing_thread(read_answered, answers)
    if isinstance(account, str):
        raise NoFeedFound(account)
    return account


def read_answered(answers: Iterable[str]) -> Feed | str:
    """As `read_page`, from the answers X's scripts got: the documents the
    page would hold."""
    documents = []
    for answer in answers:
        try:
            documents.append(json.loads(answer))
        except ValueError:
            continue
    try:
        return _read_documents(documents)
    except PageChanged:
        # X's answer for a handle or an id that no account has.
        if documents and not any(map(_names_account, documents)):
            return "No X account at this address"
        raise


def _names_account(document: Any) -> bool:
    data = json_at(document, "data")
    return not isinstance(data, dict) or any(
        not isinstance(value, dict) or "result" in value for value in data.values()
    )


def read_page(page: str) -> Feed | str:
    """The account and posts of a profile page, or why it gives none. Raises
    PageChanged when its data isn't where X puts it."""
    return _read_documents(_results(page))


def _read_documents(documents: Iterable[Any]) -> Feed | str:
    users = [
        result
        for document in documents
        if isinstance(result := json_at(document, *_ACCOUNT), dict)
    ]
    if not users:
        raise PageChanged("X changed its page: no account found in it")
    if any(user.get("__typename") == "UserUnavailable" for user in users):
        return "This X account is suspended or unavailable"
    user: dict[str, Any] = {}
    for result in users:
        _merge(user, result)
    handle = _named(user, _SCREEN_NAME, _HANDLE)
    user_id = _named(user, _REST_ID, _ID)
    if handle is None or user_id is None:
        raise PageChanged("X changed its page: the account has no handle or id")
    if json_at(user, *_PROTECTED):
        return f"@{handle}'s posts are protected"
    instructions = json_at(user, *_TIMELINE)
    if not isinstance(instructions, list):
        raise PageChanged("X changed its page: no posts found in it")
    name = string(json_at(user, *_NAME)) or handle
    items = list(_items(instructions))
    if items and not any(isinstance(i, dict) for i in items):
        raise PageChanged("X changed its page: no posts found in it")
    posts = [post for item in items if (post := _post(item)) is not None]
    # A withheld or deleted post has no data; a post whose data isn't where
    # X puts it is a change.
    if not posts and any(map(_is_post, items)):
        raise PageChanged("X changed its page: its posts can't be read")
    if posts and not any(_has_text(post) for post in posts):
        raise PageChanged("X changed its page: its posts have no text")
    # The pinned post may be there twice; two posts never share an id.
    times: dict[str, Any] = {}
    for post in posts:
        time = json_at(post, *_CREATED)
        if times.setdefault(json_at(post, *_POST_ID), time) != time:
            raise PageChanged("X changed its page: its posts have no id of their own")
    entries = tuple(_entry(post) for post in posts)
    return Feed(
        url=f"{SITE}/i/user/{user_id}",
        title=f"{name} (@{handle})"[:MAX_TITLE],
        entries=entries,
        site_url=f"{SITE}/{handle}",
    )


def _results(page: str) -> Iterator[Any]:
    """Every query result the page holds, as parsed JSON."""
    for match in islice(_RESULT.finditer(page), MAX_FOUND):
        try:
            literal = _JS_ESCAPE.sub(_json_escape, match[1])
            yield json.loads(json.loads(literal))
        except ValueError:
            continue


def _json_escape(match: re.Match[str]) -> str:
    return match[1] or f"\\u00{match[2]}"


def _merge(into: dict[str, Any], other: Mapping[str, Any]) -> None:
    """The page holds the account several times, each with other fields: the
    first value of each wins."""
    for key, value in other.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        else:
            into.setdefault(key, value)


def _items(instructions: list[Any]) -> Iterator[Any]:
    """The result of each of the timeline's entries in its order, the pinned
    one first: None for an entry whose post is nowhere X puts one."""
    for instruction in instructions:
        kind = json_at(instruction, "__typename")
        if kind == "TimelinePinEntry":
            entries = [json_at(instruction, "entry")]
        elif kind == "TimelineAddEntries":
            found = json_at(instruction, "entries")
            entries = found if isinstance(found, list) else []
        else:
            continue
        for entry in entries:
            if json_at(entry, "content", "__typename") == "TimelineTimelineCursor":
                continue
            yield next(
                (
                    post
                    for keys in _POSTS
                    if (post := json_at(entry, *keys)) is not None
                ),
                None,
            )


def _named(value: Any, keys: tuple[str, ...], form: re.Pattern[str]) -> str | None:
    """The handle or id at `keys`: anything else there is none, since the
    addresses and the identity of a source and its posts are made of them."""
    found = json_at(value, *keys)
    return found if isinstance(found, str) and form.fullmatch(found) else None


def _has_text(post: dict[str, Any]) -> bool:
    return any(isinstance(json_at(post, *keys), str) for keys in (_TEXT, _LONG_TEXT))


def _is_post(result: Any) -> bool:
    return json_at(result, "__typename") in ("Tweet", "TweetWithVisibilityResults")


def _post(result: Any) -> dict[str, Any] | None:
    """A post, out of its wrapper; None for one withheld, deleted, or named
    by its id alone."""
    if json_at(result, "__typename") == "TweetWithVisibilityResults":
        result = json_at(result, "tweet")
    if (
        json_at(result, "__typename") != "Tweet"
        or _named(result, _POST_ID, _ID) is None
        or _named(result, (*_AUTHOR, *_SCREEN_NAME), _HANDLE) is None
        or time_at(result, *_CREATED, per_second=1000) is None
    ):
        return None
    return result


@dataclass(frozen=True)
class _Author:
    name: str
    handle: str


def _author(post: dict[str, Any]) -> _Author:
    author = json_at(post, *_AUTHOR)
    handle = json_at(author, *_SCREEN_NAME)
    name = json_at(author, *_NAME)
    return _Author(name if isinstance(name, str) and name else handle, handle)


def _link(post: dict[str, Any]) -> str:
    post_id = json_at(post, *_POST_ID)
    return f"{SITE}/{_author(post).handle}/status/{post_id}"


def _entry(post: dict[str, Any]) -> Entry:
    author = _author(post)
    text = post_text(post)
    content = _html(post, text)
    lang = json_at(post, *_LANGUAGE)
    lang = None if not isinstance(lang, str) or _NO_LANGUAGE.fullmatch(lang) else lang
    return Entry(
        guid=f"{SITE}/i/status/{json_at(post, *_POST_ID)}",
        url=_link(post),
        title=untitled(html.escape(text), "") if text else f"Post by @{author.handle}",
        author=author.name,
        published_at=time_at(post, *_CREATED, per_second=1000),
        content=content,
        lang=primary_subtag(lang),
    )


def post_text(post: dict[str, Any]) -> str:
    """A post's whole text: a long post's own, else the shown part of the
    short one, its t.co links replaced by where they lead and any other t.co
    link, a photo's or a quoted post's, removed."""
    text = json_at(post, *_LONG_TEXT)
    if isinstance(text, str):
        links = json_at(post, *_LONG_TEXT_LINKS)
    else:
        text = json_at(post, *_TEXT)
        if not isinstance(text, str):
            return ""
        shown = json_at(post, *_SHOWN_TEXT)
        if (
            isinstance(shown, list)
            and len(shown) == 2
            and all(isinstance(end, int) for end in shown)
        ):
            text = text[shown[0] : shown[1]]
        links = json_at(post, *_LINKS)
    for link in links if isinstance(links, list) else []:
        short, target = json_at(link, "url"), json_at(link, "expanded_url")
        if isinstance(short, str) and isinstance(target, str):
            text = text.replace(short, target)
    text = _TCO.sub("", text)
    return re.sub(r"[ \t]+\n", "\n", text).strip()


def _html(post: dict[str, Any], text: str, quoted: bool = False) -> str:
    """A post's text as paragraphs with links, its photos and videos, then the
    post it quotes; in a quoted post, what that one quotes is only a link."""
    parts = [description_html(text), *_media(post)]
    inner = json_at(post, *_QUOTED)
    if not quoted and (quote := _post(inner)) is not None:
        author = _author(quote)
        link = html.escape(_link(quote))
        byline = html.escape(f"{author.name} (@{author.handle})")
        parts.append(
            f'<blockquote><p><a href="{link}">{byline}</a></p>'
            f"{_html(quote, post_text(quote), quoted=True)}"
            "</blockquote>"
        )
    elif link := html.escape(_quoted_link(post, inner)):
        parts.append(f'<p><a href="{link}">{link}</a></p>')
    return "".join(parts)


def _quoted_link(post: dict[str, Any], inner: Any) -> str:
    """The address of the post `post` quotes when the page holds it in part or
    not at all: a quote's own quote is there only as its id, its whole post
    beside it."""
    nested = _post(json_at(post, "nested_quoted_tweet_results", "result"))
    if nested is not None:
        return _link(nested)
    if post_id := _named(inner, _POST_ID, _ID):
        return f"{SITE}/i/status/{post_id}"
    link = json_at(post, "legacy", "quoted_status_permalink", "expanded")
    return link if isinstance(link, str) and link.startswith("https://") else ""


def _bitrate(variant: dict[str, Any]) -> int:
    rate = variant.get("bitrate")
    return rate if isinstance(rate, int) else 0


def _media(post: dict[str, Any]) -> Iterator[str]:
    """Each photo as an image at its full size, each video or GIF as a video
    of its best MP4, its picture as poster."""
    media = json_at(post, *_MEDIA)
    for item in media if isinstance(media, list) else []:
        picture = json_at(item, "media_url_https")
        if not isinstance(picture, str) or not picture.startswith("https://"):
            continue
        if json_at(item, "type") == "photo":
            yield f'<p><img src="{html.escape(picture)}?name=orig" alt=""></p>'
            continue
        variants = json_at(item, "video_info", "variants")
        files = [
            v
            for v in (variants if isinstance(variants, list) else [])
            if json_at(v, "content_type") == "video/mp4"
            and isinstance(json_at(v, "url"), str)
            and v["url"].startswith("https://")
        ]
        if files:
            best = max(files, key=_bitrate)
            yield (
                f'<video controls poster="{html.escape(picture)}"'
                f' src="{html.escape(best["url"])}"></video>'
            )
