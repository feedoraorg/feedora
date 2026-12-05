"""YouTube channels and playlists, read from YouTube's official feed.

A channel's or playlist's address maps to its feed,
`feeds/videos.xml?channel_id=UC…` or `?playlist_id=…`. A handle (`/@name`,
`/c/…`, `/user/…`) is resolved by one fetch of its page. Each video's text is
its description, after an embed of the video that extraction turns into a link
card, so a video's page, built in the browser, is never read.
"""

import html
import re
from collections.abc import Mapping
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

from feedora.core.http import (
    Fetcher,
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
    Polled,
    UnsupportedUrl,
)
from feedora.sources.rss import RSS, decode
from feedora.sources.sites import fetch_page, on_hosts
from feedora.sources.text import description_html

HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com")
FEED = "https://www.youtube.com/feeds/videos.xml"
SUPPORTED = (
    "Feedora reads YouTube channels and playlists: youtube.com/@name, "
    "/channel/UC…, /c/…, /user/… or /playlist?list=…, not a single video."
)
# The answer "Reject all" to YouTube's cookie question, so a visitor from
# Europe gets the channel's page rather than the consent page.
CONSENT = {"Cookie": "SOCS=CAI"}

# ASCII only: `\w` would take any letter.
_ID_CHARACTER = r"[A-Za-z0-9_-]"
_CHANNEL_ID = rf"UC{_ID_CHARACTER}{{22}}"
_PLAYLIST_ID = rf"{_ID_CHARACTER}{{2,64}}"
_VIDEO_ID = rf"{_ID_CHARACTER}{{1,32}}"
_USER = r"[A-Za-z0-9_.-]{1,100}"
# Where a handle's page names its channel: its feed link, wherever it is in
# the page, else the page data.
_IDS_IN_PAGE = (
    re.compile(rf"feeds/videos\.xml\?channel_id=({_CHANNEL_ID})(?!{_ID_CHARACTER})"),
    re.compile(rf'"externalId"\s*:\s*"({_CHANNEL_ID})"'),
)
# The pages of a channel known by a name: its handle, custom or user address,
# with any tab after it (`/videos`).
_NAMED = re.compile(r"/(@[^/]+|c/[^/]+|user/[^/]+)(/[^/]*)?/?")


class YouTube:
    name: Kind = "youtube"
    default_icon = "youtube"
    # youtube.com's icon is the logo, and the feed holds no channel image.
    site_icons = False
    # A video's text is its description: its page is built in the browser.
    posts_own_text = True
    # A video's page holds no text to read.
    text_choice = False
    site = "YouTube"
    enabled = True

    def accepts(self, url: str) -> bool:
        """Any address on YouTube's site: `discover` refuses the ones that are
        no channel or playlist with the supported forms."""
        return on_hosts(url, HOSTS)

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        feed_url = feed_for(url) or await self._channel_feed(fetcher, url)
        feed = await RSS.feed_at(fetcher, feed_url)
        return await on_parsing_thread(_videos, feed)

    async def _channel_feed(self, fetcher: Fetcher, url: str) -> str:
        """The feed of the channel whose page `url` names, by one fetch of it."""
        page = named_page(url)
        if page is None:
            raise UnsupportedUrl(SUPPORTED)
        fetched = await fetch_page(fetcher, page, CONSENT)
        channel = channel_in(decode(fetched))
        # A redirect drops the consent cookie, as it drops any the site didn't
        # set itself, and `/c/Name` often leads to the channel's handle: the
        # page it led to is asked once more, with the cookie.
        moved = named_page(fetched.url)
        if channel is None and moved not in (None, page):
            channel = channel_in(decode(await fetch_page(fetcher, moved, CONSENT)))
        if channel is None:
            raise NoFeedFound(f"No channel found at {page}")
        return f"{FEED}?channel_id={channel}"

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        polled = await RSS.fetch(fetcher, url, headers, as_browser)
        if polled.feed is None:
            return polled
        return replace(polled, feed=await on_parsing_thread(_videos, polled.feed))

    def opml_url(self, url: str) -> str:
        return url

    def source_key(self, url: str) -> str:
        """The feed URL's key, so a channel pasted as its feed or its
        `/channel/` page is one source. A handle is known only once its page
        is read: until then its key is its own address's."""
        try:
            return url_key(feed_for(url) or url)
        except ValueError as error:
            raise UnsupportedUrl(f"{mask_url(url)} is not a web address") from error


YOUTUBE = YouTube()


def feed_for(url: str) -> str | None:
    """The feed a channel's or playlist's address maps to without a fetch."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    query = parse_qs(parts.query)
    channel = re.fullmatch(rf"/channel/({_CHANNEL_ID})(/[^/]*)?", path)
    if channel:
        return f"{FEED}?channel_id={channel[1]}"
    if path not in ("/feeds/videos.xml", "/playlist"):
        return None
    channel_id = _first(query, "channel_id")
    if path != "/playlist" and re.fullmatch(_CHANNEL_ID, channel_id):
        return f"{FEED}?channel_id={channel_id}"
    playlist = _first(query, "list" if path == "/playlist" else "playlist_id")
    if re.fullmatch(_PLAYLIST_ID, playlist):
        return f"{FEED}?playlist_id={playlist}"
    # The older feeds by user name, still served.
    user = _first(query, "user")
    if path != "/playlist" and re.fullmatch(_USER, user):
        return f"{FEED}?user={user}"
    raise UnsupportedUrl(SUPPORTED)


def _first(query: dict[str, list[str]], name: str) -> str:
    return next(iter(query.get(name, [])), "")


def named_page(url: str) -> str | None:
    """The page of a channel known by a name, on `www.`: a redirect from
    another host would drop the consent cookie. None for another page."""
    match = _NAMED.fullmatch(urlsplit(url).path)
    return f"https://www.youtube.com/{match[1]}" if match else None


def channel_in(page: str) -> str | None:
    """The id of the channel a handle's page is for, if it names one."""
    for pattern in _IDS_IN_PAGE:
        if found := pattern.search(page):
            return found[1]
    return None


def _videos(feed: Feed) -> Feed:
    return replace(feed, entries=tuple(_video(entry) for entry in feed.entries))


def _video(entry: Entry) -> Entry:
    """An entry whose text is an embed of its video, which extraction turns
    into a link card, then its description as paragraphs with links."""
    video = video_id(entry)
    embed = (
        f'<iframe src="https://www.youtube.com/embed/{video}"></iframe>'
        if video
        else f'<p><a href="{html.escape(entry.url)}">{html.escape(entry.url)}</a></p>'
    )
    # feedparser hands the plain-text description over HTML-escaped.
    description = html.unescape(entry.content or "")
    return replace(entry, content=embed + description_html(description))


def video_id(entry: Entry) -> str | None:
    """The video's id: the feed's `yt:video:ID`, else its link's."""
    guid = entry.guid.removeprefix("yt:video:") if entry.guid.startswith("yt:") else ""
    if re.fullmatch(_VIDEO_ID, guid):
        return guid
    return linked_video(entry.url)


def linked_video(url: str) -> str | None:
    """The id of the video at `url`, a watch address: its path is `/shorts/ID`
    for a Short, and its `v` is the id for any other video."""
    parts = urlsplit(url)
    shorts = re.fullmatch(r"/shorts/([^/]*)/?", parts.path)
    for candidate in (shorts[1] if shorts else "", _first(parse_qs(parts.query), "v")):
        if re.fullmatch(_VIDEO_ID, candidate):
            return candidate
    return None
