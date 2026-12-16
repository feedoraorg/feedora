"""X accounts, read signed out from their profile page.

X serves an account's page to any visitor with its data inline: each result
of the queries its app runs is a JavaScript string literal holding a JSON
document, `kind:0,value:"…"` (`kind:"Result.Ok"` until December 2026). Read
with `json.loads` twice, it gives the account and its timeline of original
posts, which X cuts to 5 for a visitor: the pinned post, then the newest,
never reposts or replies. Nothing of the page runs, no browser and no X
account is involved. It is X's own, undocumented data, so a page whose data
can't be read fails the fetch instead of giving an empty source.
"""

import html
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from feedora.core.http import (
    REFUSED,
    Fetched,
    Fetcher,
    Purpose,
    mask_url,
)
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry, primary_subtag
from feedora.items.urls import url_key
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    NoFeedFound,
    NotAFeed,
    Polled,
    UnsupportedUrl,
)
from feedora.sources.rss import MAX_TITLE, decode, untitled
from feedora.sources.sites import fetch_page, json_at, on_hosts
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
_USER_ID = re.compile(r"/i/user/([0-9]{1,20})/?")
# A query's result in the page, as a JavaScript string literal: X names a
# result that holds data `Result.Ok`, or 0 since December 2026.
_RESULT = re.compile(r'kind:(?:"Result\.Ok"|0),value:("(?:[^"\\]|\\.)*")')
# A JavaScript escape that JSON lacks, `\xHH`, as the page writes `<`: an
# escaped backslash is matched first, so `\\x3C` stays as it is.
_JS_ESCAPE = re.compile(r"(\\\\)|\\x([0-9A-Fa-f]{2})")
_TCO = re.compile(r"https://t\.co/[A-Za-z0-9]+")
# X's codes for a post in no language: media, hashtags, mentions only, and the
# like; ISO 639 keeps `qaa`-`qtz` for such local use.
_NO_LANGUAGE = re.compile(r"q[a-t][a-z]|und|zxx")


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
    enabled = True

    def accepts(self, url: str) -> bool:
        """Any address on X's site: `discover` refuses the ones that are no
        account with the supported forms."""
        return on_hosts(url, HOSTS)

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        page = profile_page(url)
        fetched = await fetch_page(
            fetcher, page, retry=True, missing=f"No X account at {page}"
        )
        account = await on_parsing_thread(_read, fetched)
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
        if not 200 <= fetched.status < 300:
            return Polled(fetched, None)
        account = await on_parsing_thread(_read, fetched)
        if isinstance(account, str):
            raise NotAFeed(account)
        # The page of the account's current handle, never stored: the id
        # follows a rename.
        return Polled(fetched, account)

    def opml_url(self, url: str) -> str:
        return url

    def source_key(self, url: str) -> str:
        """The key of the account's id address, for a stored or pasted one,
        else of its profile in lower case: a handle in any case or form is one
        source before any fetch, and the id after it."""
        try:
            return url_key(profile_page(url, lower=True))
        except ValueError as error:
            raise UnsupportedUrl(f"{mask_url(url)} is not a web address") from error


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


def _read(fetched: Fetched) -> Feed | str:
    """The account's feed, or why the page gives none."""
    return read_page(decode(fetched))


def read_page(page: str) -> Feed | str:
    """The account and posts of a profile page, or why it gives none."""
    users = [
        result
        for document in _results(page)
        if isinstance(
            result := json_at(document, "data", "user_result_by_screen_name", "result"),
            dict,
        )
    ]
    if not users:
        return "X changed its page: no account found in it"
    if any(user.get("__typename") == "UserUnavailable" for user in users):
        return "This X account is suspended or unavailable"
    user: dict[str, Any] = {}
    for result in users:
        _merge(user, result)
    handle = json_at(user, "core", "screen_name")
    user_id = user.get("rest_id")
    if not isinstance(handle, str) or not isinstance(user_id, str):
        return "X changed its page: the account has no handle or id"
    if json_at(user, "privacy", "protected"):
        return f"@{handle}'s posts are protected"
    instructions = json_at(
        user, "profile_user_originals_timeline", "timeline", "instructions"
    )
    if not isinstance(instructions, list):
        return "X changed its page: no posts found in it"
    name = json_at(user, "core", "name") or handle
    items = list(_items(instructions))
    if items and not any(isinstance(i, dict) for i in items):
        return "X changed its page: no posts found in it"
    entries = tuple(
        entry
        for item in items
        if (post := _post(item)) is not None and (entry := _entry(post)) is not None
    )
    return Feed(
        url=f"{SITE}/i/user/{user_id}",
        title=f"{name} (@{handle})"[:MAX_TITLE],
        entries=entries,
        site_url=f"{SITE}/{handle}",
    )


def _results(page: str) -> Iterator[Any]:
    """Every query result the page holds, as parsed JSON."""
    for match in _RESULT.finditer(page):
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
    one first: None for an entry whose post is not where X puts it, under
    `itemContent` or, until December 2026, `content`."""
    for instruction in instructions:
        kind = json_at(instruction, "__typename")
        if kind == "TimelinePinEntry":
            entries = [json_at(instruction, "entry")]
        elif kind == "TimelineAddEntries":
            entries = json_at(instruction, "entries") or []
        else:
            continue
        for entry in entries:
            content = json_at(entry, "content")
            if json_at(content, "__typename") == "TimelineTimelineCursor":
                continue
            item = json_at(content, "itemContent") or json_at(content, "content")
            yield json_at(item, "tweet_results", "result")


def _post(result: Any) -> dict[str, Any] | None:
    """A post, out of its wrapper; None for one withheld, deleted, or named
    by its id alone."""
    if json_at(result, "__typename") == "TweetWithVisibilityResults":
        result = json_at(result, "tweet")
    if (
        json_at(result, "__typename") != "Tweet"
        or not isinstance(json_at(result, "rest_id"), str)
        or not isinstance(
            json_at(result, "core", "user_results", "result", "core", "screen_name"),
            str,
        )
        or not isinstance(json_at(result, "details", "created_at_ms"), int)
    ):
        return None
    return result


@dataclass(frozen=True)
class _Author:
    name: str
    handle: str


def _author(post: dict[str, Any]) -> _Author:
    core = json_at(post, "core", "user_results", "result", "core")
    handle = core["screen_name"]
    name = core.get("name")
    return _Author(name if isinstance(name, str) and name else handle, handle)


def _link(post: dict[str, Any]) -> str:
    return f"{SITE}/{_author(post).handle}/status/{post['rest_id']}"


def _entry(post: dict[str, Any]) -> Entry | None:
    author = _author(post)
    text = post_text(post)
    content = _html(post, text)
    lang = json_at(post, "legacy", "lang")
    lang = None if not isinstance(lang, str) or _NO_LANGUAGE.fullmatch(lang) else lang
    return Entry(
        guid=f"{SITE}/i/status/{post['rest_id']}",
        url=_link(post),
        title=untitled(html.escape(text), "") if text else f"Post by @{author.handle}",
        author=author.name,
        published_at=datetime.fromtimestamp(
            post["details"]["created_at_ms"] / 1000, UTC
        ),
        content=content,
        lang=primary_subtag(lang),
    )


def post_text(post: dict[str, Any]) -> str:
    """A post's whole text: a long post's own, else the shown part of the
    short one, its t.co links replaced by where they lead and any other t.co
    link, a photo's or a quoted post's, removed."""
    note = json_at(post, "note_tweet", "note_tweet_results", "result")
    if isinstance(json_at(note, "text"), str):
        text = note["text"]
        links = json_at(note, "entity_set", "urls")
    else:
        text = json_at(post, "details", "full_text")
        if not isinstance(text, str):
            return ""
        shown = json_at(post, "details", "display_text_range")
        if isinstance(shown, list) and len(shown) == 2:
            text = text[shown[0] : shown[1]]
        links = post.get("url_entities")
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
    inner = json_at(post, "quoted_tweet_results", "result")
    if not quoted and (quote := _post(inner)) is not None:
        author = _author(quote)
        link = html.escape(_link(quote))
        byline = html.escape(f"{author.name} (@{author.handle})")
        parts.append(
            f'<blockquote><p><a href="{link}">{byline}</a></p>'
            f"{_html(quote, post_text(quote), quoted=True)}</blockquote>"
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
    if isinstance(post_id := json_at(inner, "rest_id"), str) and post_id.isdigit():
        return f"{SITE}/i/status/{post_id}"
    link = json_at(post, "legacy", "quoted_status_permalink", "expanded")
    return link if isinstance(link, str) and link.startswith("https://") else ""


def _media(post: dict[str, Any]) -> Iterator[str]:
    """Each photo as an image at its full size, each video or GIF as a video
    of its best MP4, its picture as poster."""
    media = post.get("media_entities2")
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
            best = max(files, key=lambda v: json_at(v, "bitrate") or 0)
            yield (
                f'<video controls poster="{html.escape(picture)}"'
                f' src="{html.escape(best["url"])}"></video>'
            )
