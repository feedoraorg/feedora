"""The extraction pre-pass: what trafilatura would lose, rewritten before it runs.

An embed of a known video host becomes a link card, a link whose text is
`▶ Video · <host>` to the video's own page; the reader recognizes it by that
text. An embed is an iframe of the host's player, or a click-to-load
placeholder: an element with a `data-*` attribute holding the player's address,
for the iframe a click would add. The whole placeholder goes, with its
thumbnail, button and consent note, unless it holds the article's own text. Any
other iframe becomes a plain link. Nothing is ever framed, so nothing
loads from the host until the link is followed. trafilatura drops a link that
stands alone in a block as boilerplate, so a placeholder word holds the link's
place through extraction, and the link replaces it in the Markdown.

An image's declared `width` and `height` are kept as `#feedora-size=WxH` on its
URL, which the reader turns back into attributes to reserve the image's space.
"""

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit

from lxml.html import HtmlElement

# Pages with more elements are neither extracted nor searched for articles:
# trafilatura and XPath have no time limit off the main thread, and such a
# tree can hold the parsing thread for seconds. Real pages stay far below it.
MAX_PAGE_ELEMENTS = 50_000

# The text that marks a link card; the reader names the host from the URL.
VIDEO = "▶ Video · {}"
# Where lazy-loading pages keep an iframe's real address.
_IFRAME_SOURCES = ("src", "data-src", "data-lazy-src")
# Elements an embed can sit in as part of a running text; elsewhere, its
# placeholder gets a paragraph of its own, which trafilatura keeps.
_INLINE_PARENTS = {"p", "span", "em", "strong", "i", "b", "li", "td", "th"}
# Elements of the article's own text, which no placeholder holds.
_TEXT_BLOCKS = ("p", "h1", "h2", "h3", "h4", "h5", "h6")
# Elements whose content can't hold a link.
_NO_LINK_INSIDE = {"a", "code"}
# A host name as DNS has it, the only kind a card names.
_HOSTNAME = re.compile(
    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*"
)
# The sizes the reader accepts.
_SIZE = re.compile(r"[1-9]\d{0,4}")

_Watch = Callable[[str, str, dict[str, list[str]]], str | None]


def _youtube(_host: str, path: str, query: dict[str, list[str]]) -> str | None:
    match = re.fullmatch(r"/embed/([\w-]+)", path)
    if not match:
        return None
    if match[1] == "live_stream":
        return None  # a channel's live stream: no video page of its own
    if match[1] == "videoseries":
        playlist = query.get("list", [""])[0]
        if not re.fullmatch(r"[\w-]+", playlist):
            return None
        return f"https://www.youtube.com/playlist?list={playlist}"
    start = query.get("start", [""])[0]
    time = f"&t={start}s" if re.fullmatch(r"[0-9]+", start) else ""
    return f"https://www.youtube.com/watch?v={match[1]}{time}"


def _vimeo(_host: str, path: str, query: dict[str, list[str]]) -> str | None:
    match = re.fullmatch(r"/video/(\d+)", path)
    if not match:
        return None
    # An unlisted video's page needs the hash its player carries.
    unlisted = query.get("h", [""])[0]
    hash_path = f"/{unlisted}" if re.fullmatch(r"[0-9a-f]+", unlisted) else ""
    return f"https://vimeo.com/{match[1]}{hash_path}"


def _dailymotion(_host: str, path: str, query: dict[str, list[str]]) -> str | None:
    match = re.fullmatch(r"/embed/video/(\w+)", path)
    # The newer player names the video in its query.
    video = match[1] if match else query.get("video", [""])[0]
    if not re.fullmatch(r"\w+", video):
        return None
    return f"https://www.dailymotion.com/video/{video}"


def _peertube(host: str, path: str) -> str | None:
    # Any instance: PeerTube is recognized by its embed path, and every version
    # still serves the watch page under this path. `host` may carry a port.
    match = re.fullmatch(r"/videos/embed/([\w-]+)", path)
    return f"https://{host}/videos/watch/{match[1]}" if match else None


_HOSTS: dict[str, _Watch] = {
    "youtube.com": _youtube,
    "m.youtube.com": _youtube,
    "youtube-nocookie.com": _youtube,
    "player.vimeo.com": _vimeo,
    "dailymotion.com": _dailymotion,
    "geo.dailymotion.com": _dailymotion,
}


def _bare(host: str) -> str:
    return host.removeprefix("www.")


def _video_page(url: str) -> str | None:
    """The page of the video an embed URL plays, when its host is known."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not _HOSTNAME.fullmatch(host):
        return None
    watch = _HOSTS.get(_bare(host))
    if watch is None:
        port = parts.port
        return _peertube(f"{host}:{port}" if port else host, parts.path.rstrip("/"))
    return watch(host, parts.path.rstrip("/"), parse_qs(parts.query))


def _address(value: str, base_url: str) -> str | None:
    """An attribute's value as a web address, when it is one."""
    value = value.strip()
    if not value:
        return None
    try:
        url = urljoin(base_url, value)
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises on a port that is no number
    except ValueError:
        return None  # such as an unclosed `[` in the host
    # An address urljoin() only filled in from the article's own, such as
    # `https://` or `#`, shows nothing.
    if (
        parts.scheme in ("http", "https")
        and parts.hostname
        and urldefrag(url).url != urldefrag(base_url).url
    ):
        return url
    return None


def _iframe_url(iframe: HtmlElement, base_url: str) -> str | None:
    for attribute in _IFRAME_SOURCES:
        url = _address(iframe.get(attribute) or "", base_url)
        if url:
            return url
    return None


def _card(page: str) -> str:
    text = VIDEO.format(_bare(urlsplit(page).hostname or ""))
    return f"[{text}]({_target(page)})"


def _target(url: str) -> str:
    """A URL as a Markdown link target, whatever characters it holds."""
    return re.sub(r"[\s()<>\\`]", lambda match: f"%{ord(match[0]):02X}", url)


def _text(text: str) -> str:
    """Text shown as itself in Markdown: its marks of links, code, emphasis
    and HTML escaped."""
    return re.sub(r"([\\\[\]`*_~<>&])", r"\\\1", text)


def _link(iframe: HtmlElement, base_url: str) -> str | None:
    """The Markdown link an iframe becomes, or None when it shows nothing."""
    url = _iframe_url(iframe, base_url)
    if url is None:
        return None
    page = _video_page(url)
    if page:
        return _card(page)
    text = " ".join((iframe.get("title") or "").split()) or url
    return f"[{_text(text)}]({_target(url)})"


@dataclass(frozen=True)
class Embeds:
    """The links that stand in for a tree's iframes, by the placeholder that
    holds each one's place through extraction."""

    links: dict[str, str]

    def restore(self, markdown: str) -> str:
        """The extracted Markdown with its placeholders turned into links."""
        for placeholder, link in self.links.items():
            markdown = markdown.replace(placeholder, link)
        return markdown


def _placeholder_card(element: HtmlElement, base_url: str) -> str | None:
    """The card a click-to-load placeholder becomes, or None when the element
    is none: one of its `data-*` attributes holds a video player's address, and
    it holds no text of the article."""
    if element.tag == "iframe" or next(element.iter(*_TEXT_BLOCKS), None) is not None:
        return None
    for attribute, value in element.attrib.items():
        if not attribute.startswith("data-"):
            continue
        url = _address(value, base_url)
        page = _video_page(url) if url else None
        if page:
            return _card(page)
    return None


def _replace(element: HtmlElement, placeholder: str) -> None:
    """Puts a placeholder in the element's place: a word of text, which
    trafilatura keeps where it would drop a lone link as boilerplate. In a link
    or code, which can't hold a link, it goes right after them."""
    outer = None
    for ancestor in element.iterancestors():
        if ancestor.tag in _NO_LINK_INSIDE:
            outer = ancestor
    parent = element.getparent()
    if outer is not None:
        holder = element.makeelement("span", {})
        holder.text = f" {placeholder}"
        holder.tail, outer.tail = outer.tail, None
        outer.addnext(holder)
        element.drop_tree()  # keeps the text that follows it
        return
    holder = element.makeelement("span" if parent.tag in _INLINE_PARENTS else "p", {})
    holder.text = placeholder
    holder.tail = element.tail
    parent.replace(element, holder)


def _sized(url: str, width: str, height: str) -> str:
    return f"{urldefrag(url).url}#feedora-size={width}x{height}"


def _keep_size(image: HtmlElement) -> None:
    width = (image.get("width") or "").strip()
    height = (image.get("height") or "").strip()
    if not (_SIZE.fullmatch(width) and _SIZE.fullmatch(height)):
        return
    # trafilatura reads `data-src` before `src`, and then any `data-src…`.
    for attribute, value in image.attrib.items():
        value = value.strip()
        if (attribute == "src" or attribute.startswith("data-src")) and (
            value and not value.startswith("data:")
        ):
            image.set(attribute, _sized(value, width, height))


def prepare(tree: HtmlElement, base_url: str) -> Embeds:
    """Rewrites a parsed page or feed fragment in place for extraction, and
    returns the links its extracted text gets back; `base_url` resolves relative
    embed addresses."""
    # A placeholder no article holds: a fresh nonce for each tree.
    nonce = secrets.token_hex(6)
    links: dict[str, str] = {}

    def replace(element: HtmlElement, link: str) -> None:
        placeholder = f"feedora{nonce}embed{len(links)}x"
        links[placeholder] = link
        _replace(element, placeholder)

    # Placeholders first, outermost first: the iframe one may hold goes with it.
    for element in list(tree.iter("*")):
        if element.getparent() is None or element.getroottree().getroot() is not tree:
            continue  # the page itself, or inside a placeholder already replaced
        card = _placeholder_card(element, base_url)
        if card:
            replace(element, card)
    for iframe in list(tree.iter("iframe")):
        if iframe.getparent() is None:
            continue
        link = _link(iframe, base_url)
        if link is None:
            iframe.drop_tree()  # keeps the text that follows it
            continue
        replace(iframe, link)
    for image in tree.iter("img"):
        _keep_size(image)
    return Embeds(links)
