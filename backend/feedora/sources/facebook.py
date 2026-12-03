"""Facebook Pages, read signed out through Facebook's Page Plugin.

The Page Plugin is the embed a site puts on its pages to show a Page's
timeline. Facebook renders it with its data inline: the last scripts pass
ServerJS a JSON object, `s.handle({…})`, whose `require` list holds the props of
the component `PagePluginV2.react`: the Page and its 5 newest posts, its pinned
post left out. Nothing of the page runs, no browser and no Facebook account is
involved. It is Facebook's own, undocumented data, so a plugin whose data
can't be read fails the fetch instead of giving an empty source.

The plugin gives no post's id or link, and an item needs an address of its
own: a post's link is the Page's address with `?feedora_post=<time>`, which
Facebook ignores.
"""

import html
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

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
from feedora.items.storage import Entry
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

HOSTS = frozenset(
    f"{prefix}{domain}"
    for domain in ("facebook.com", "fb.com")
    for prefix in ("", "www.", "m.", "mobile.", "web.", "touch.", "mbasic.")
)
SITE = "https://www.facebook.com"
PLUGIN = f"{SITE}/plugins/page.php"
SUPPORTED = (
    "Feedora reads Facebook Pages and professional profiles: facebook.com/name"
    " or facebook.com/profile.php?id=…, not a post, a group or another"
    " Facebook page."
)
NO_PAGE = (
    "Facebook shows no public Page at this address. Feedora reads Pages and"
    " professional profiles, not groups, personal profiles or Pages restricted"
    " by age or country."
)
CHANGED = "Facebook changed its page"
# Facebook's own pages, which are no Page even though their path looks like one.
_RESERVED = frozenset(
    (
        "ads",
        "bookmarks",
        "business",
        "dialog",
        "events",
        "friends",
        "gaming",
        "groups",
        "hashtag",
        "help",
        "home.php",
        "live",
        "login",
        "marketplace",
        "media",
        "messages",
        "notifications",
        "pages",
        "people",
        "permalink.php",
        "pg",
        "photo",
        "photo.php",
        "p",
        "photos",
        "plugins",
        "policies",
        "privacy",
        "profile.php",
        "reel",
        "reels",
        "search",
        "settings",
        "share",
        "sharer",
        "sharer.php",
        "stories",
        "story.php",
        "videos",
        "watch",
    )
)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.]{0,79}")
# A Page without a name: `/p/<words>-<id>/`.
_P_PAGE = re.compile(r".*-([0-9]{1,20})")
_ID = re.compile(r"[0-9]{1,20}")
_COMPONENT = "PagePluginV2.react"
_LEGACY = "PagePluginTabContainer.react"
# The plugin of an address that gives no Page: a missing one, a group, a
# personal profile or a restricted Page all look the same.
_EMPTY = '<div class="_li"><span></span></div>'
# The plugin's first link: the Page's own address, in its letter case.
_OWN_LINK = re.compile(
    r'<div class="_li"><div><a href="(https://www\.facebook\.com/[A-Za-z0-9][A-Za-z0-9.]*)[?"]'
)
_LEGACY_URL = re.compile(r"https://www\.facebook\.com/([0-9]{1,20})(?:[?/]|$)")


class Facebook:
    name: Kind = "facebook"
    default_icon = "facebook"
    # The Page's picture, which the plugin names.
    site_icons = True
    # A post's text is its own: its link opens the Page.
    posts_own_text = True

    def accepts(self, url: str) -> bool:
        """Any address on Facebook's site: `discover` refuses the ones that
        are no Page with the supported forms."""
        return is_web(url) and (urlsplit(url).hostname or "").lower() in HOSTS

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        address = page_address(url)
        fetched = await _plugin(fetcher, address)
        page = await on_parsing_thread(_read, fetched)
        if isinstance(page, str):
            raise NotAFeed(page) if page.startswith(CHANGED) else NoFeedFound(page)
        return replace(page, as_browser=fetched.as_browser)

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        # The plugin sends no validators: every fetch is a full one.
        fetched = await fetcher.fetch(
            plugin_url(url),
            Purpose.PAGE,
            headers,
            as_browser=as_browser,
            or_browser=REFUSED,
        )
        if not 200 <= fetched.status < 300:
            return Polled(fetched, None)
        page = await on_parsing_thread(_read, fetched)
        if isinstance(page, str):
            raise NotAFeed(page)
        return Polled(fetched, page)

    def opml_url(self, url: str) -> str:
        return url

    def source_key(self, url: str) -> str:
        """The key of the Page's id address, for a stored or pasted one, else
        of its name in lower case: a name in any case or form is one source
        before any fetch, and the stored id after it."""
        try:
            return url_key(page_address(url, lower=True))
        except ValueError as error:
            raise UnsupportedUrl(f"{mask_url(url)} is not a web address") from error


FACEBOOK = Facebook()


def page_address(url: str, lower: bool = False) -> str:
    """The Page a Facebook address names, in its canonical form: its name's
    address without any tab, or its id's. Raises UnsupportedUrl for a post, a
    group or another Facebook page."""
    parts = urlsplit(url)
    segments = [s for s in parts.path.split("/") if s]
    if segments == ["profile.php"]:
        ids = parse_qs(parts.query).get("id", [])
        if len(ids) == 1 and _ID.fullmatch(ids[0]):
            return f"{SITE}/profile.php?id={ids[0]}"
        raise UnsupportedUrl(SUPPORTED)
    if (
        len(segments) == 3
        and segments[0] in ("people", "pages")
        and _ID.fullmatch(segments[2])
    ):
        if segments[0] == "people":
            return f"{SITE}/profile.php?id={segments[2]}"
        return f"{SITE}/{segments[2]}"
    if (
        len(segments) == 2
        and segments[0] == "p"
        and (p := _P_PAGE.fullmatch(segments[1]))
    ):
        return f"{SITE}/profile.php?id={p[1]}"
    if len(segments) == 2 and segments[0] == "pg":
        segments = segments[1:]
    name = segments[0] if segments else ""
    if (
        not _NAME.fullmatch(name)
        or name.lower() in _RESERVED
        or name.lower().endswith(".php")
        or len(segments) > 2
    ):
        raise UnsupportedUrl(SUPPORTED)
    return f"{SITE}/{name.lower() if lower else name}"


def plugin_url(address: str) -> str:
    """The Page Plugin of a Page's address, with its timeline: `height` and
    the other display parameters change nothing, `width` only the size of the
    images, `locale` only the Page's category."""
    query = {"href": address, "tabs": "timeline", "width": "500", "locale": "en_US"}
    return f"{PLUGIN}?{urlencode(query)}"


async def _plugin(fetcher: Fetcher, address: str) -> Fetched:
    try:
        fetched = await fetcher.fetch(
            plugin_url(address), Purpose.PAGE, or_browser=REFUSED_AT_FIRST, retry=True
        )
    except FetchError as error:
        raise SourceUnreachable(f"Could not fetch {address}: {error}") from error
    if fetched.status in REFUSED:
        raise SourceRefused(f"{address} doesn't allow feed readers")
    if not 200 <= fetched.status < 300:
        raise SourceUnreachable(f"{address} answered {fetched.status}")
    return fetched


def _read(fetched: Fetched) -> Feed | str:
    """The Page's feed, or why the plugin gives none."""
    return read_plugin(decode(fetched))


def read_plugin(page: str) -> Feed | str:
    """The Page and posts of a Page Plugin, or why it gives none."""
    props = _props(page, _COMPONENT)
    if props is None:
        if f'"{_LEGACY}"' in page:
            return "This Facebook profile shows no posts to visitors"
        if _EMPTY in page:
            return NO_PAGE
        return f"{CHANGED}: no Page found in it"
    page_id = props.get("pageID")
    name = props.get("pageName")
    posts = props.get("timelinePosts")
    if not isinstance(page_id, str) or not _ID.fullmatch(page_id):
        return f"{CHANGED}: the Page has no id"
    if not isinstance(posts, list):
        return f"{CHANGED}: no posts found in it"
    name = name if isinstance(name, str) and name else "Facebook Page"
    legacy = _LEGACY_URL.match(_text(props.get("pageURL")))
    url = f"{SITE}/{legacy[1]}" if legacy else f"{SITE}/profile.php?id={page_id}"
    own = _OWN_LINK.search(page)
    # A Page without a name links its `profile.php?id=…`: its id address is it.
    site = own[1] if own and not own[1].endswith(".php") else url
    icon = _text(props.get("profilePicURL"))
    entries = tuple(
        entry
        for post in posts
        if isinstance(post, dict)
        and (entry := _entry(post, page_id, name, site)) is not None
    )
    return Feed(
        url=url,
        title=name[:MAX_TITLE],
        entries=entries,
        icon_url=icon if icon.startswith("https://") else None,
        site_url=site,
    )


def _props(page: str, component: str) -> dict[str, Any] | None:
    """The props of `component` in the plugin, else None."""
    for payload in _payloads(page):
        for entry in _at_list(payload.get("require")):
            if (
                isinstance(entry, list)
                and len(entry) > 3
                and isinstance(entry[2], list)
                and entry[2][:1] == [component]
                and isinstance(entry[3], list)
                and entry[3]
                and isinstance(entry[3][0], dict)
            ):
                props = entry[3][0].get("props")
                return props if isinstance(props, dict) else None
    return None


def _payloads(page: str) -> Iterator[dict[str, Any]]:
    """Each object the page passes ServerJS."""
    decoder = json.JSONDecoder()
    start = 0
    while (found := page.find("s.handle(", start)) >= 0:
        start = found + len("s.handle(")
        try:
            payload, start = decoder.raw_decode(page, start)
        except ValueError:
            continue
        if isinstance(payload, dict):
            yield payload


def _at_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _image(value: Any) -> str:
    """An https image address, else an empty one."""
    return value if isinstance(value, str) and value.startswith("https://") else ""


def _entry(post: dict[str, Any], page_id: str, name: str, site: str) -> Entry | None:
    created = post.get("createdTime")
    if not isinstance(created, int) or isinstance(created, bool):
        return None
    try:
        published = datetime.fromtimestamp(created, UTC)
    except (OverflowError, OSError, ValueError):
        return None
    text = _text(post.get("message")).strip()
    shared = post.get("attachedStory")
    shared = shared if isinstance(shared, dict) else None
    link = f"{site}{'&' if '?' in site else '?'}feedora_post={created}"
    content = _html(post, text, shared, link)
    if not content:
        return None
    title = (
        text
        or (_text(shared.get("message")).strip() if shared else "")
        or _text(post.get("linkTitle")).strip()
    )
    return Entry(
        guid=f"facebook:{page_id}:{created}",
        url=link,
        title=untitled(html.escape(title), "") if title else f"Post by {name}",
        author=name,
        published_at=published,
        content=content,
    )


def _html(
    post: dict[str, Any], text: str, shared: dict[str, Any] | None, link: str
) -> str:
    """A post's text as paragraphs with links, then what it attaches: its
    photos, a video's picture, a link card, the post it shares."""
    parts = [description_html(text)] if text else []
    kind = post.get("attachmentType")
    photo = _image(post.get("photoURL"))
    if kind == "album":
        photos = [p for p in map(_image, _at_list(post.get("albumPhotoURLs"))) if p]
        parts.extend(_img(p) for p in photos or [photo] if p)
        count = post.get("albumPhotoCount")
        if isinstance(count, int) and count > len(photos):
            parts.append(f'<p><a href="{html.escape(link)}">{count} photos</a></p>')
    elif kind in ("photo", "link_share", "video") and photo:
        parts.append(_img(photo))
    if kind == "video":
        parts.append(
            f'<p><a href="{html.escape(link)}">'
            f"{_duration(post.get('videoDurationMs'))}</a></p>"
        )
    title, domain = _text(post.get("linkTitle")), _text(post.get("linkDomain"))
    if kind == "link_share" and (title or domain):
        lines = [f"<strong>{html.escape(title)}</strong>"] if title else []
        lines += [html.escape(domain)] if domain else []
        parts.append(f"<p>{'<br>'.join(lines)}</p>")
    if shared is not None:
        inner = [description_html(m)] if (m := _text(shared.get("message"))) else []
        if picture := _image(shared.get("photoURL")):
            inner.append(_img(picture))
        if inner:
            author = html.escape(_text(shared.get("actorName")) or "Shared post")
            parts.append(f"<blockquote><p>{author}</p>{''.join(inner)}</blockquote>")
    return "".join(parts)


def _img(url: str) -> str:
    return f'<p><img src="{html.escape(url)}" alt=""></p>'


def _duration(milliseconds: Any) -> str:
    if not isinstance(milliseconds, int) or milliseconds <= 0:
        return "Video"
    minutes, seconds = divmod(round(milliseconds / 1000), 60)
    return f"Video, {minutes}:{seconds:02d}"
