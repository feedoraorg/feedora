"""X accounts, read signed out from their profile page.

X serves an account's page to any visitor with its data inline: each result
of the queries its app runs is a JavaScript string literal holding a JSON
document, `kind:"Result.Ok",value:"…"`. Read with `json.loads` twice, it gives
the account and its timeline of original posts, which X cuts to 5 for a
visitor: the pinned post, then the newest, never reposts or replies. Nothing
of the page runs, no browser and no X account is involved. It is X's own,
undocumented data, so a page whose data can't be read fails the fetch instead
of giving an empty source.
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
    REFUSED_AT_FIRST,
    Fetched,
    Fetcher,
    FetchError,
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
    SourceRefused,
    SourceUnreachable,
    UnsupportedUrl,
    is_web,
)
from feedora.sources.rss import MAX_TITLE, decode, untitled
from feedora.sources.youtube import description_html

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
# A query's result in the page, as a JavaScript string literal.
_RESULT = re.compile(r'kind:"Result\.Ok",value:("(?:[^"\\]|\\.)*")')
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
    # The account's picture, which the page names.
    site_icons = True
    # A post's text is its own: its page is built in the browser.
    posts_own_text = True

    def accepts(self, url: str) -> bool:
        """Any address on X's site: `discover` refuses the ones that are no
        account with the supported forms."""
        return is_web(url) and (urlsplit(url).hostname or "").lower() in HOSTS

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        page = profile_page(url)
        fetched = await _page(fetcher, page)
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


async def _page(fetcher: Fetcher, page: str) -> Fetched:
    try:
        fetched = await fetcher.fetch(
            page, Purpose.PAGE, or_browser=REFUSED_AT_FIRST, retry=True
        )
    except FetchError as error:
        raise SourceUnreachable(f"Could not fetch {page}: {error}") from error
    if fetched.status in REFUSED:
        raise SourceRefused(f"{page} doesn't allow feed readers")
    if fetched.status == 404:
        raise NoFeedFound(f"No X account at {page}")
    if not 200 <= fetched.status < 300:
        raise SourceUnreachable(f"{page} answered {fetched.status}")
    return fetched


def _read(fetched: Fetched) -> Feed | str:
    """The account's feed, or why the page gives none."""
    return read_page(decode(fetched))


def read_page(page: str) -> Feed | str:
    """The account and posts of a profile page, or why it gives none."""
    users = [
        result
        for document in _results(page)
        if isinstance(
            result := _at(document, "data", "user_result_by_screen_name", "result"),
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
    handle = _at(user, "core", "screen_name")
    user_id = user.get("rest_id")
    if not isinstance(handle, str) or not isinstance(user_id, str):
        return "X changed its page: the account has no handle or id"
    if _at(user, "privacy", "protected"):
        return f"@{handle}'s posts are protected"
    instructions = _at(
        user, "profile_user_originals_timeline", "timeline", "instructions"
    )
    if not isinstance(instructions, list):
        return "X changed its page: no posts found in it"
    name = _at(user, "core", "name") or handle
    avatar = _at(user, "avatar", "image_url")
    entries = tuple(
        entry for post in _posts(instructions) if (entry := _entry(post)) is not None
    )
    return Feed(
        url=f"{SITE}/i/user/{user_id}",
        title=f"{name} (@{handle})"[:MAX_TITLE],
        entries=entries,
        icon_url=avatar.replace("_normal.", "_400x400.")
        if isinstance(avatar, str) and avatar.startswith("https://")
        else None,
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


def _at(value: Any, *keys: str) -> Any:
    """The value at `keys` in nested objects, else None."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _merge(into: dict[str, Any], other: Mapping[str, Any]) -> None:
    """The page holds the account several times, each with other fields: the
    first value of each wins."""
    for key, value in other.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        else:
            into.setdefault(key, value)


def _posts(instructions: list[Any]) -> Iterator[dict[str, Any]]:
    """The timeline's posts in its order: the pinned one first."""
    for instruction in instructions:
        kind = _at(instruction, "__typename")
        if kind == "TimelinePinEntry":
            entries = [_at(instruction, "entry")]
        elif kind == "TimelineAddEntries":
            entries = _at(instruction, "entries") or []
        else:
            continue
        for entry in entries:
            result = _at(entry, "content", "content", "tweet_results", "result")
            if (post := _post(result)) is not None:
                yield post


def _post(result: Any) -> dict[str, Any] | None:
    """A post, out of its wrapper; None for one withheld, deleted, or named
    by its id alone."""
    if _at(result, "__typename") == "TweetWithVisibilityResults":
        result = _at(result, "tweet")
    if (
        _at(result, "__typename") != "Tweet"
        or not isinstance(_at(result, "rest_id"), str)
        or not isinstance(
            _at(result, "core", "user_results", "result", "core", "screen_name"), str
        )
        or not isinstance(_at(result, "details", "created_at_ms"), int)
    ):
        return None
    return result


@dataclass(frozen=True)
class _Author:
    name: str
    handle: str


def _author(post: dict[str, Any]) -> _Author:
    core = _at(post, "core", "user_results", "result", "core")
    handle = core["screen_name"]
    name = core.get("name")
    return _Author(name if isinstance(name, str) and name else handle, handle)


def _link(post: dict[str, Any]) -> str:
    return f"{SITE}/{_author(post).handle}/status/{post['rest_id']}"


def _entry(post: dict[str, Any]) -> Entry | None:
    author = _author(post)
    text = post_text(post)
    content = _html(post, text)
    lang = _at(post, "legacy", "lang")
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
    note = _at(post, "note_tweet", "note_tweet_results", "result")
    if isinstance(_at(note, "text"), str):
        text = note["text"]
        links = _at(note, "entity_set", "urls")
    else:
        text = _at(post, "details", "full_text")
        if not isinstance(text, str):
            return ""
        shown = _at(post, "details", "display_text_range")
        if isinstance(shown, list) and len(shown) == 2:
            text = text[shown[0] : shown[1]]
        links = post.get("url_entities")
    for link in links if isinstance(links, list) else []:
        short, target = _at(link, "url"), _at(link, "expanded_url")
        if isinstance(short, str) and isinstance(target, str):
            text = text.replace(short, target)
    text = _TCO.sub("", text)
    return re.sub(r"[ \t]+\n", "\n", text).strip()


def _html(post: dict[str, Any], text: str, quoted: bool = False) -> str:
    """A post's text as paragraphs with links, its photos and videos, then the
    post it quotes; in a quoted post, what that one quotes is only a link."""
    parts = [description_html(text), *_media(post)]
    inner = _at(post, "quoted_tweet_results", "result")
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
    nested = _post(_at(post, "nested_quoted_tweet_results", "result"))
    if nested is not None:
        return _link(nested)
    if isinstance(post_id := _at(inner, "rest_id"), str) and post_id.isdigit():
        return f"{SITE}/i/status/{post_id}"
    link = _at(post, "legacy", "quoted_status_permalink", "expanded")
    return link if isinstance(link, str) and link.startswith("https://") else ""


def _media(post: dict[str, Any]) -> Iterator[str]:
    """Each photo as an image at its full size, each video or GIF as a video
    of its best MP4, its picture as poster."""
    media = post.get("media_entities2")
    for item in media if isinstance(media, list) else []:
        picture = _at(item, "media_url_https")
        if not isinstance(picture, str) or not picture.startswith("https://"):
            continue
        if _at(item, "type") == "photo":
            yield f'<p><img src="{html.escape(picture)}?name=orig" alt=""></p>'
            continue
        variants = _at(item, "video_info", "variants")
        files = [
            v
            for v in (variants if isinstance(variants, list) else [])
            if _at(v, "content_type") == "video/mp4"
            and isinstance(_at(v, "url"), str)
            and v["url"].startswith("https://")
        ]
        if files:
            best = max(files, key=lambda v: _at(v, "bitrate") or 0)
            yield (
                f'<video controls poster="{html.escape(picture)}"'
                f' src="{html.escape(best["url"])}"></video>'
            )
