# SPDX-License-Identifier: AGPL-3.0-only

"""RSS, Atom and JSON feeds, given directly or found from a page URL.

A Google News page leads straight to its feed (`google_news`). Another page
is searched for `<link rel="alternate">` feed links in its head, then the
feeds its site keeps at documented addresses (`known_feeds`) and the usual
paths, such as the site's `/feed`, are tried: not when the page's one link
leads to a feed that fails for now, which a guess would replace by another.
They are tried too when the page refuses Feedora, even as a browser. Parsing
runs on the parsing thread and turns each entry into a plain `Entry`.
"""

import codecs
import html
import io
import json
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from time import struct_time
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.sax import SAXException

import feedparser
from trafilatura.utils import load_html

from feedora.core.http import (
    REFUSED,
    REFUSED_AT_FIRST,
    Fetched,
    Fetcher,
    FetchError,
    Purpose,
    Unreachable,
    link_base,
    mask_url,
)
from feedora.core.threads import on_parsing_thread
from feedora.items.access import challenge_page
from feedora.items.media import Media, duration, media
from feedora.items.pictures import picture_address
from feedora.items.storage import Entry, one_line, primary_subtag, whole_characters
from feedora.items.urls import url_key
from feedora.sources import google_news
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    NoFeedFound,
    NotAFeed,
    Polled,
    SourceBusy,
    SourceDown,
    SourceRefused,
    SourceUnreachable,
    is_web,
    web_address,
)
from feedora.sources.known_feeds import known_feeds

FEED_TYPES = (
    "application/rss+xml",
    "application/atom+xml",
    "application/rdf+xml",
    # Not `application/json`: WordPress declares its REST API so.
    "application/feed+json",
)
# An address that names a feed, such as `/feed/`, `/rss.xml` or `?format=rss`.
_FEED_ADDRESS = re.compile(
    r"\b(?:feeds?|rss2?|atom|rdf)\b|\.(?:xml|json)\b", re.ASCII | re.IGNORECASE
)
JSON_TYPE = "application/feed+json"
# How a JSON Feed's `version` starts (1.0 and 1.1).
JSON_FEED = "https://jsonfeed.org/version/"
# Tried in this order at the site's root when a page links to no feed: the
# usual paths of WordPress and Substack, then of other blog and site
# generators (Tumblr and Ghost, Jekyll, Hugo, Discourse).
GUESSED_PATHS = (
    "/feed",
    "/rss.xml",
    "/atom.xml",
    "/rss",
    "/feed.xml",
    "/index.xml",
    "/latest.rss",
)
# Tried first under a page's own path, where a blog's feed often is
# (`/blog/feed.rss`) when the site's root has none.
GUESSED_UNDER_PAGE = ("feed", "rss", "feed.rss")
# A feed keeps its newest entries past this, so a huge or hostile feed can't
# flood the database. News feeds carry far fewer.
MAX_ENTRIES = 200
# Bounds on what a hostile page or feed can make Feedora store or send: longer
# titles are cut, further feed links on a page ignored.
MAX_TITLE = 300
MAX_FEED_LINKS = 20
# An untitled entry, such as a Mastodon post, takes about this much of its text
# as its title.
UNTITLED_LENGTH = 100


class Rss:
    name: Kind = "rss"
    default_icon = "rss"
    site_icons = True
    home: str | None = None
    # An entry's text is an excerpt of its page, or the whole of it.
    posts_own_text = False
    # An entry links to its article's page.
    text_choice = True
    site = "Feeds"
    enabled = True

    def accepts(self, url: str) -> bool:
        """Any http(s) URL: the kinds with their own sites are asked first."""
        return is_web(url)

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        if news := google_news.feed_url(url):
            # A Google News page is built in the browser; its feed is known.
            return await self.feed_at(fetcher, news)
        if google_news.is_page(url):
            # Its site's guessed paths would lead to the home page's feed.
            raise NoFeedFound(f"No feed found at {mask_url(url)}")
        # Until a feed is found, the site may have none: it is asked as a
        # browser, unless the address itself names a feed. A feed found is
        # then fetched by name, and as a browser only once it refuses that.
        named = _FEED_ADDRESS.search(url) is not None
        try:
            fetched = await _get(fetcher, url, as_browser=not named)
        except SourceRefused:
            # A refused password isn't sent to the site's other addresses.
            if "@" in urlsplit(url).netloc:
                raise
            # A site may guard its pages, as Cloudflare's challenge does, and
            # still serve its feed to readers.
            if guessed := await self._guessed_feed(fetcher, url, skip=url):
                return guessed
            raise
        found = await on_parsing_thread(_read, fetched, url)
        if isinstance(found, Feed):
            return _answered(found, fetched, fetched.as_browser and named)
        if len(found) > 1:
            return found
        if found:
            [link] = found
            try:
                return await self.feed_at(fetcher, link.url)
            except SourceDown:
                # The page's own feed, for now out of reach: another one of
                # its site, such as the general one, would pass for it.
                raise
            except (SourceUnreachable, NotAFeed):
                # A page may link a wrong feed (arXiv's archive pages link
                # `/rss/`, no feed) where its site keeps the right one.
                if other := await self._json_link(fetcher, fetched, link.url):
                    return other
                if guessed := await self._guessed_feed(fetcher, fetched.url, link.url):
                    return guessed
                raise
        if guessed := await self._guessed_feed(fetcher, fetched.url):
            return guessed
        if await on_parsing_thread(_challenge, fetched):
            raise SourceRefused(f"{mask_url(url)} doesn't allow feed readers")
        raise NoFeedFound(f"No feed found at {mask_url(url)}")

    async def _json_link(
        self, fetcher: Fetcher, page: Fetched, skip: str
    ) -> Feed | None:
        """The page's first JSON Feed link's feed, for a page whose other link,
        `skip`, is no feed; None when it is none either."""
        for link in await on_parsing_thread(feed_links, page, True):
            if link.url != skip:
                return await self._feed_or_none(fetcher, link.url)
        return None

    async def _guessed_feed(
        self, fetcher: Fetcher, url: str, skip: str | None = None
    ) -> Feed | list[FeedLink] | None:
        """The feeds at the known addresses of `url`, else the first feed at its
        guessed ones, `skip` not asked. A 429 ends the guessing: the site asks
        for fewer requests, and the next guesses would be refused too."""
        try:
            return await self._guesses_tried(fetcher, url, skip)
        except SourceBusy:
            return None

    async def _guesses_tried(
        self, fetcher: Fetcher, url: str, skip: str | None
    ) -> Feed | list[FeedLink] | None:
        known = known_feeds(url)
        if known.none_guessed:
            return None
        busy = False
        if known.every:
            found = []
            for address in known.urls:
                try:
                    feed = await self._feed_or_none(fetcher, address)
                except SourceBusy:
                    # The feeds found are kept; no guess follows.
                    busy = True
                    break
                if feed:
                    found.append(feed)
            if len(found) > 1:
                return [FeedLink(feed.url, feed.title) for feed in found]
            if found:
                return found[0]
            if busy:
                return None
        first = () if known.every else known.urls
        for guess in dict.fromkeys([*first, *_guesses(url)]):
            if guess != skip and (
                feed := await self._feed_or_none(fetcher, guess, guess not in first)
            ):
                return feed
        return None

    async def _feed_or_none(
        self, fetcher: Fetcher, url: str, guessed: bool = False
    ) -> Feed | None:
        """The feed at `url`, None for anything else but a 429 (SourceBusy)."""
        try:
            return await self.feed_at(fetcher, url, guessed)
        except SourceBusy:
            raise
        except (SourceUnreachable, NotAFeed):
            return None

    async def feed_at(self, fetcher: Fetcher, url: str, guessed: bool = False) -> Feed:
        """The feed at `url`. Raises NotAFeed for anything else. A `guessed`
        address, which most sites don't have, is asked as a browser."""
        fetched = await _get(fetcher, url, as_browser=guessed)
        feed = await on_parsing_thread(_parse_or_raise, fetched, url)
        return _answered(feed, fetched, fetched.as_browser and not guessed)

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        # A site may start refusing Feedora after the source was added.
        fetched = await fetcher.fetch(
            url, Purpose.FEED, headers, as_browser=as_browser, or_browser=REFUSED
        )
        feed = None
        if fetched.ok:
            feed = await on_parsing_thread(_parse_or_raise, fetched, url)
        return Polled(fetched, feed, moved_to=fetched.moved_to)

    def source_key(self, url: str) -> str:
        """The URL normalized as an article's is: the same feed over http or
        https, with or without `www.` or a trailing slash, is one source. So is
        the same feed with other credentials or tracking parameters."""
        with web_address(url):
            return url_key(url)


def _answered(feed: Feed, fetched: Fetched, as_browser: bool) -> Feed:
    """The feed with the answer it came in; `as_browser`: whether its site
    refuses Feedora's name."""
    answer = replace(fetched, body=b"", as_browser=as_browser)
    return replace(feed, as_browser=as_browser, answer=answer)


RSS = Rss()


def _guesses(url: str) -> list[str]:
    """Where a page's feed may be: under the page's own path first, for a
    page with one, then at GUESSED_PATHS on its site; each once. A file's
    path (`/blog/index.html`, a feed's `/rss.xml`) counts as its folder."""
    path = urlsplit(url).path.rstrip("/")
    if "." in path.rpartition("/")[2]:
        path = path.rpartition("/")[0]
    under = (
        [f"{urljoin(url, path)}/{name}" for name in GUESSED_UNDER_PAGE] if path else []
    )
    return list(dict.fromkeys([*under, *(urljoin(url, p) for p in GUESSED_PATHS)]))


async def _get(fetcher: Fetcher, url: str, as_browser: bool = False) -> Fetched:
    """A pasted URL's answer, asked as a browser when the site refuses Feedora,
    or at once with `as_browser`. Nothing is read from a site turned off, linked
    or redirected to: raises its problem."""
    # Not at the top: the registry imports this module.
    from feedora.sources.registry import refuse_turned_off

    refuse_turned_off(url)
    try:
        fetched = await fetcher.fetch(
            url, Purpose.FEED, as_browser=as_browser, or_browser=REFUSED_AT_FIRST
        )
    except FetchError as error:
        problem = SourceDown if isinstance(error, Unreachable) else SourceUnreachable
        raise problem(f"Could not fetch {mask_url(url)}: {error}") from error
    refuse_turned_off(fetched.url)
    if fetched.status in REFUSED:
        raise SourceRefused(f"{mask_url(url)} doesn't allow feed readers")
    if fetched.status == 429:
        raise SourceBusy(f"{mask_url(url)} answered 429")
    if not fetched.ok:
        problem = SourceDown if fetched.status >= 500 else SourceUnreachable
        raise problem(f"{mask_url(url)} answered {fetched.status}")
    return fetched


def _challenge(fetched: Fetched) -> bool:
    """Whether the page is a bot check that answered 200."""
    tree = load_html(fetched.body)
    return tree is not None and challenge_page(tree)


def _read(fetched: Fetched, url: str) -> Feed | list[FeedLink]:
    """The feed `fetched` is, else the feed links of the page it is."""
    return parse(fetched, url) or feed_links(fetched)


def _parse_or_raise(fetched: Fetched, url: str) -> Feed:
    feed = parse(fetched, url)
    if feed is None:
        raise NotAFeed(f"{mask_url(url)} is not an RSS or Atom feed")
    return feed


def parse(fetched: Fetched, url: str) -> Feed | None:
    """The feed in a response's body, or None when the body is no feed.

    feedparser tolerates malformed feeds. Its HTML sanitizer is off: the feed
    content is stored as given, and the extractor later reads it, iframes
    included, as untrusted HTML. feedparser reads no JSON Feed, read here.
    """
    if fetched.body.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{"):
        return _json_feed(fetched, url)
    base = link_base(fetched.url)
    parsed = feedparser.parse(
        # A stream: bytes or a string would be tried as a file name, and a
        # string as a URL to fetch.
        io.BytesIO(_CHARACTER_CODES.sub(_character, _shortened(fetched.body))),
        response_headers={
            # The charset, and the base for relative links, which never
            # take the feed's user and password.
            "content-type": fetched.headers.get("Content-Type", ""),
            "content-location": base,
        },
        sanitize_html=False,
    )
    # No version: HTML or another document that holds no feed.
    if not parsed.get("version"):
        return None
    channel = parsed.feed
    base = link_base(fetched.url)
    feed_lang = primary_subtag(channel.get("language"))
    atom = parsed["version"].startswith("atom")
    entries = [e for raw in parsed.entries if (e := _entry(raw, base, feed_lang, atom))]
    if not entries and isinstance(parsed.get("bozo_exception"), SAXException):
        # XML cut short or broken before any whole entry: no empty feed.
        return None
    return Feed(
        url=url,
        title=_text(channel, "title") or urlsplit(url).hostname or url,
        entries=_newest(entries),
        icon_url=_icon_url(channel),
        site_url=_site_url(channel),
    )


# A number that XML and Unicode can't hold, or half of an emoji written as two
# numbers (`&#55357;&#56832;`): feedparser fails on the whole feed at the first.
_CHARACTER_CODES = re.compile(rb"(?:&#(?:[0-9]+|[xX][0-9a-fA-F]+);)+")


def _character(codes: re.Match[bytes]) -> bytes:
    """A run of character codes without the ones feedparser can't take: two
    halves of a character joined, the others replaced by U+FFFD."""
    numbers = [
        int(code[1:], 16) if code[:1] in b"xX" else int(code)
        for code in codes[0][2:-1].split(b";&#")
    ]
    if all(n <= 0x10FFFF and not 0xD800 <= n <= 0xDFFF for n in numbers):
        return codes[0]
    text = "".join(chr(n) if n <= 0x10FFFF else "\ufffd" for n in numbers)
    return "".join(f"&#{ord(c)};" for c in whole_characters(text)).encode()


def _shortened(text: bytes) -> bytes:
    """Text whose character codes, escaped ones too, are none so long that
    Python refuses to read their number (past 4,300 digits)."""
    return re.sub(rb"#[0-9]{4000,}", b"#65533", text)


def _told_apart(entries: list[Entry]) -> list[Entry]:
    """The entries, those that share a guid across several addresses, such as
    an episode number started again or a constant, with their address as guid:
    the guid would make them one article."""
    addresses: dict[str, set[str]] = {}
    for entry in entries:
        addresses.setdefault(entry.guid, set()).add(entry.url)
    shared = {
        guid
        for guid, urls in addresses.items()
        if len(urls) > 1 and len({url_key(url) for url in urls}) > 1
    }
    return [replace(e, guid=e.url) if e.guid in shared else e for e in entries]


def _newest(entries: list[Entry]) -> tuple[Entry, ...]:
    """At most MAX_ENTRIES of a feed's entries: in the feed's order when all
    are kept, else the newest, undated ones after them in the feed's order."""
    entries = _told_apart(entries)
    if len(entries) > MAX_ENTRIES:
        entries = sorted(
            entries, key=lambda e: e.published_at or _UNDATED, reverse=True
        )
    return tuple(entries[:MAX_ENTRIES])


def _json_feed(fetched: Fetched, url: str) -> Feed | None:
    """The JSON Feed (1.0 or 1.1) in a response's body, or None for any other
    JSON or text."""
    try:
        # JSON is UTF-8 whatever the header says; `loads` reads its BOM.
        document = json.loads(_shortened(fetched.body))
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict):
        return None
    version = document.get("version")
    if not isinstance(version, str) or not version.startswith(JSON_FEED):
        return None
    items = document.get("items")
    if not isinstance(items, list):
        # Required, even empty: a broken answer, not an empty feed.
        return None
    base = link_base(fetched.url)
    lang = primary_subtag(_string(document, "language"))
    entries = [
        e
        for raw in items
        if isinstance(raw, dict) and (e := _json_entry(raw, base, lang))
    ]
    site = _resolved(base, _string(document, "home_page_url"))
    icons = (_string(document, "icon"), _string(document, "favicon"))
    return Feed(
        url=url,
        title=one_line(_string(document, "title") or "")[:MAX_TITLE]
        or urlsplit(url).hostname
        or url,
        entries=_newest(entries),
        icon_url=next((i for i in icons if _is_https(i)), None),
        site_url=site if is_web(site) else None,
    )


def _json_entry(raw: Mapping[str, Any], base: str, lang: str | None) -> Entry | None:
    link = _string(raw, "url") or _string(raw, "external_url")
    file = _json_media(raw, base)
    url = _resolved(base, link) if link else ""
    # An item without a web page is not an article, unless it carries a media
    # file, which is then its address.
    if not is_web(url):
        if file is None:
            return None
        url = file.url
    content = _string(raw, "content_html") or _paragraphs(
        _string(raw, "content_text") or _string(raw, "summary")
    )
    # 1.1 lists `authors`; 1.0 has one `author`.
    authors = raw.get("authors")
    author = authors[0] if isinstance(authors, list) and authors else raw.get("author")
    name = _string(author, "name") if isinstance(author, dict) else ""
    entry = Entry(
        guid=_id(raw.get("id")) or url,
        url=url,
        title=one_line(_string(raw, "title"))[:MAX_TITLE] or untitled(content, url),
        author=one_line(name) or None,
        published_at=_rfc3339(_string(raw, "date_published"))
        or _rfc3339(_string(raw, "date_modified")),
        content=content or None,
        lang=primary_subtag(_string(raw, "language")) or lang,
        media=file,
        picture=picture_address(_string(raw, "image"), base)
        or picture_address(_string(raw, "banner_image"), base),
    )
    # A JSON item names no publisher: a Google News one only loses its text.
    return (
        google_news.headline(entry, {}) if google_news.is_article_link(url) else entry
    )


def _resolved(base: str, link: str) -> str:
    """`link` resolved against the feed's address, empty when it is no URL,
    such as a broken IPv6 address."""
    try:
        return urljoin(base, link)
    except ValueError:
        return ""


def _file(base: str, link: object) -> str:
    """A file's address, empty when none is given."""
    link = link.strip() if isinstance(link, str) else ""
    return _resolved(base, link) if link else ""


def _is_https(url: str) -> bool:
    return is_web(url) and url.lower().startswith("https:")


def _string(value: Mapping[str, Any], name: str) -> str:
    """A member that is a string, else an empty one: a feed may hold anything."""
    member = value.get(name)
    return whole_characters(member).strip() if isinstance(member, str) else ""


def _id(value: object) -> str:
    """An item's id: a string, or a number as some feeds write it."""
    if isinstance(value, str):
        return whole_characters(value).strip()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return ""


def _paragraphs(text: str) -> str:
    """Plain text as HTML, a paragraph at each blank line."""
    blocks = (b.strip() for b in re.split(r"\n\s*\n", text))
    return "".join(f"<p>{html.escape(b)}</p>" for b in blocks if b)


def _rfc3339(value: str) -> datetime | None:
    """A JSON Feed date; a time without a zone is UTC. None for one that UTC
    can't hold, at either end of the calendar."""
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is None:
            return moment.replace(tzinfo=UTC)
        return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _icon_url(channel: Mapping[str, Any]) -> str | None:
    """Atom's square `<icon>` first, then its `<logo>` or RSS's `<image>`. Only
    https ones: the page's CSP shows no other."""
    image = channel.get("image") or {}
    for value in (channel.get("icon"), channel.get("logo"), image.get("href")):
        if isinstance(value, str) and _is_https(value.strip()):
            return value.strip()
    return None


def _site_url(channel: Mapping[str, Any]) -> str | None:
    """The site the feed is for: RSS's `<link>`, Atom's alternate link."""
    link = channel.get("link")
    return link.strip() if isinstance(link, str) and is_web(link.strip()) else None


_UNDATED = datetime.min.replace(tzinfo=UTC)


# A closing tag: text that has one is HTML, whatever type it declares.
_CLOSING_TAG = re.compile(r"</[a-z][a-z0-9]*\s*>", re.IGNORECASE)


def _content(raw: Mapping[str, Any], atom: bool) -> tuple[str | None, str | None]:
    """An entry's content as HTML, and the language an Atom one declares. The
    full content when the feed has it, else the summary; HTML first."""
    summary = raw.get("summary_detail") or {}
    # A content that only names a file (`src`) is empty.
    contents = [c for c in raw.get("content") or [] if c.get("value")] or [summary]
    content = next((c for c in contents if "html" in c.get("type", "")), contents[0])
    value: str | None = content.get("value") or None
    if not atom:
        return value, None
    if (
        value
        and content.get("type") == "text/plain"
        and not _CLOSING_TAG.search(value)
        # A `media:description`, such as a YouTube video's, comes escaped.
        and not (content is summary and raw.get("media_thumbnail"))
    ):
        value = _paragraphs(value)
    return value, primary_subtag(content.get("language"))


def _entry(
    raw: Mapping[str, Any], base: str, lang: str | None, atom: bool
) -> Entry | None:
    """`base` resolves the addresses of files, which feedparser gives as they
    are written in RSS and Media RSS."""
    url: str = raw.get("link") or ""
    base = (raw.get("title_detail") or {}).get("base") or base
    file = _media(raw, base)
    # A link made from the guid, which RSS takes for a permalink unless told
    # otherwise, is no page of an episode: podcast guids are mostly ids,
    # which feedparser resolves into made-up addresses. The file stands in.
    if file and raw.get("guidislink"):
        url = ""
    # An entry without a web page is not an article, unless it carries a
    # media file, as podcast feeds may: the file is then its address.
    if not is_web(url):
        if file is None:
            return None
        url = file.url
    value, declared = _content(raw, atom)
    comments: str = raw.get("comments") or ""
    # Asked with `in` first: a missing `updated_parsed` is otherwise mapped to
    # `published_parsed`, with a deprecation warning.
    updated = raw.get("updated_parsed") if "updated_parsed" in raw else None
    entry = Entry(
        guid=raw.get("id") or url,
        url=url,
        title=_text(raw, "title") or untitled(value, url),
        author=raw.get("author") or None,
        published_at=_time(raw.get("published_parsed")) or _time(updated),
        content=value,
        comments_url=comments if is_web(comments) else None,
        lang=declared or lang,
        media=file,
        picture=_picture(raw, base),
    )
    return (
        google_news.headline(entry, raw) if google_news.is_article_link(url) else entry
    )


def _media(raw: Mapping[str, Any], base: str) -> Media | None:
    """The entry's media file: its first audio or video enclosure, else its
    first such `media:content`, with the length `itunes:duration` gives."""
    seconds = duration(raw.get("itunes_duration"))
    for enclosure in raw.get("enclosures") or []:
        if isinstance(enclosure, Mapping) and (
            found := media(
                _file(base, enclosure.get("href")), enclosure.get("type"), seconds
            )
        ):
            return found
    for content in raw.get("media_content") or []:
        if not isinstance(content, Mapping):
            continue
        declared = content.get("type") or (
            # `medium` says audio or video without a type: the extension tells.
            None if content.get("medium") in ("audio", "video") else "none/none"
        )
        if found := media(_file(base, content.get("url")), declared, seconds):
            return found
    return None


def _picture(raw: Mapping[str, Any], base: str) -> str | None:
    """The entry's picture: its first `media:thumbnail`, else its first
    `media:content` or enclosure that is an image."""
    for thumbnail in raw.get("media_thumbnail") or []:
        if isinstance(thumbnail, Mapping) and (
            found := picture_address(thumbnail.get("url"), base)
        ):
            return found
    for content in raw.get("media_content") or []:
        if not isinstance(content, Mapping):
            continue
        image = content.get("medium") == "image" or str(
            content.get("type") or ""
        ).startswith("image/")
        if image and (found := picture_address(content.get("url"), base)):
            return found
    for enclosure in raw.get("enclosures") or []:
        if not isinstance(enclosure, Mapping):
            continue
        image = str(enclosure.get("type") or "").startswith("image/")
        if image and (found := picture_address(enclosure.get("href"), base)):
            return found
    return None


def _json_media(raw: Mapping[str, Any], base: str) -> Media | None:
    """A JSON item's first audio or video attachment, its address resolved
    against the feed's."""
    attachments = raw.get("attachments")
    for attachment in attachments if isinstance(attachments, list) else []:
        if not isinstance(attachment, Mapping):
            continue
        if not (link := _string(attachment, "url")):
            continue
        if found := media(
            _resolved(base, link),
            attachment.get("mime_type"),
            duration(attachment.get("duration_in_seconds")),
        ):
            return found
    return None


def _text(element: Mapping[str, Any], name: str) -> str:
    """A title as plain text: an HTML one loses its tags and entities."""
    value = element.get(name) or ""
    detail = element.get(f"{name}_detail") or {}
    if "html" in detail.get("type", ""):
        value = html.unescape(re.sub(r"<[^>]*>", "", value))
    return one_line(value)[:MAX_TITLE]


def untitled(content: str | None, url: str) -> str:
    """The title of an entry that has none, such as a Mastodon or Bluesky post:
    the start of its text, cut at a word, else its address."""
    text = one_line(html.unescape(re.sub(r"<[^>]*>", " ", content or "")))
    if not text:
        parts = urlsplit(url)
        return f"{parts.netloc}{parts.path}".rstrip("/")[:MAX_TITLE]
    if len(text) <= UNTITLED_LENGTH:
        return text
    cut = text.rfind(" ", 0, UNTITLED_LENGTH)
    return text[: cut if cut > 0 else UNTITLED_LENGTH].rstrip(" ,;:") + "…"


def _time(value: struct_time | None) -> datetime | None:
    """feedparser's times are UTC."""
    if value is None:
        return None
    try:
        return datetime(*value[:6], tzinfo=UTC)
    except ValueError:
        return None


def feed_links(fetched: Fetched, only_json: bool = False) -> list[FeedLink]:
    """The RSS and Atom links in a page's head, in order and without repeats;
    its JSON Feed links only when it has none, as they are mostly the same
    feed again, or with `only_json`. Resolved against its `<base href>`."""
    finder = _LinkFinder()
    finder.feed(decode(fetched))
    finder.close()
    xml = [found for found in finder.found if found[2] != JSON_TYPE]
    chosen = xml or finder.found
    if only_json:
        chosen = [found for found in finder.found if found[2] == JSON_TYPE]
    # With the page's user and password, which its own feed asks for too.
    base = _resolved(fetched.url, finder.base)
    if not is_web(base):
        base = fetched.url
    links: dict[str, FeedLink] = {}
    for href, title, _ in chosen:
        url = _resolved(base, href.strip())
        if is_web(url) and url not in links:
            links[url] = FeedLink(url, one_line(title)[:MAX_TITLE] or None)
    return list(links.values())[:MAX_FEED_LINKS]


_BOMS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


def decode(fetched: Fetched) -> str:
    """A page's text: its byte-order mark wins, then its header's charset."""
    body = _shortened(fetched.body)
    for bom, encoding in _BOMS:
        if body.startswith(bom):
            return body[len(bom) :].decode(encoding, "replace")
    content_type = fetched.headers.get("Content-Type", "")
    charset = re.search(r"charset=[\"']?([\w.:-]+)", content_type, re.IGNORECASE)
    try:
        return body.decode(charset[1] if charset else "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class _LinkFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        # Each link's address, title and type.
        self.found: list[tuple[str, str, str]] = []
        # The page's first `<base href>`.
        self.base = ""
        self._in_body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._in_body = True
        if tag not in ("link", "base") or self._in_body:
            return
        values = {name: value or "" for name, value in attrs}
        if tag == "base":
            self.base = self.base or values.get("href", "").strip()
            return
        rel = values.get("rel", "").lower().split()
        kind = values.get("type", "").partition(";")[0].strip().lower()
        if "alternate" in rel and kind in FEED_TYPES and values.get("href"):
            self.found.append((values["href"], values.get("title", ""), kind))
