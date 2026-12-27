# SPDX-License-Identifier: AGPL-3.0-only

"""The links and boxes of a feed's own text, kept through extraction.

trafilatura reads a feed's text as it reads a page, and leaves out what would be
a page's menus and boxes: a list of links, a paragraph that is only a short
link, an `<aside>`. In a feed's text those are the author's. So each link is
written as plain text between two marks, which the Markdown turns back into a
link, and an `<aside>`, such as a forum's preview of a link, becomes a quote.

What the reader shows already is left out: a line that is only a link to the
article itself ("Continue reading", "Read full topic") or to its discussion
("Comments"), a share button, and the lines hnrss.org adds under a story.
"""

import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import takewhile
from urllib.parse import unquote, urljoin, urlsplit

from lxml.html import HtmlElement

from feedora.items.embeds import link_target
from feedora.items.urls import url_key

# What a link holds when it can be written as text.
_INLINE = (
    {"abbr", "b", "bdi", "bdo", "cite", "code", "del", "em", "i", "ins", "kbd"}
    | {"mark", "q", "s", "small", "span", "strong", "sub", "sup", "time", "u"}
    | {"var", "wbr"}
)
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
# What a link alone in it is more than a line of: a title, or a table's cell.
_TITLES = (*_HEADINGS, "dt", "td", "th")
# What stands between two links of a line of links only.
_SEPARATORS = re.compile(r"[\s|·•,/\u200b-]*")
# The lines hnrss.org writes under a story: its addresses, with their link, and
# its counts when the feed was read.
_HNRSS_LINK = re.compile(r"(?:Article|Comments) URL: https?://\S+")
_HNRSS_COUNT = re.compile(r"(?:Points|# Comments): \d+")


@dataclass(frozen=True)
class FeedLinks:
    """The links of a text, by the number their marks hold."""

    nonce: str
    targets: list[str]

    def restore(self, markdown: str) -> str:
        """The extracted Markdown with its marks turned into links."""
        return re.sub(
            rf"{self.nonce}(?:o|c(\d+)x)",
            lambda m: f"]({self.targets[int(m[1])]})" if m[1] else "[",
            markdown,
        )


def keep_links(tree: HtmlElement, url: str, discussions: Iterable[str]) -> FeedLinks:
    """Rewrites a feed's parsed text in place, and returns what gives its
    extracted Markdown the links back. `url` is the article's address and
    `discussions` are those of its comments."""
    _drop_hnrss_lines(tree)
    _drop_known_links(tree, url, discussions)
    for aside in list(tree.iter("aside")):
        # A forum's quote of a message holds a quote already.
        quotes = next(aside.iter("blockquote"), None) is not None
        aside.tag = "div" if quotes else "blockquote"
        # Markdown would write a heading, or a header, beside what is before it.
        for title in aside.iter("header", *_HEADINGS):
            title.tag = "p"
    # Marks no text holds, of letters and digits: a part of the words beside.
    links = FeedLinks(f"feedora{secrets.token_hex(6)}", [])
    for link in list(tree.iter("a")):
        target = _target(link, url)
        if target is None or not _is_text(link):
            continue
        # The spaces at a link's ends go outside it, apart from its words.
        lead, text = _parted(link.text or "")
        link.text = f"{lead}{links.nonce}o{text}"
        last = link[-1] if len(link) else None
        text, trail = _trailed((link.text if last is None else last.tail) or "")
        text = f"{text}{links.nonce}c{len(links.targets)}x{trail}"
        if last is None:
            link.text = text
        else:
            last.tail = text
        links.targets.append(target)
        link.tag = "span"
        link.attrib.clear()
    return links


def _parted(text: str) -> tuple[str, str]:
    """A text's first spaces, and the rest."""
    rest = text.lstrip()
    return text[: len(text) - len(rest)], rest


def _trailed(text: str) -> tuple[str, str]:
    """A text without its last spaces, and them."""
    rest = text.rstrip()
    return rest, text[len(rest) :]


def _is_text(link: HtmlElement) -> bool:
    """Whether a link can be written as text: not a picture's, nor in code,
    where its marks would show."""
    return (
        bool(link.text_content().strip())
        and all(child.tag in _INLINE for child in link.iterdescendants())
        and next(link.iterancestors("pre", "code"), None) is None
    )


def _target(link: HtmlElement, url: str) -> str | None:
    """Where a link leads, as a Markdown link's target."""
    href = (link.get("href") or "").strip()
    try:
        target = urljoin(url, href)
        if not href or urlsplit(target).scheme not in ("http", "https", "mailto"):
            return None
    except ValueError:  # such as a broken IPv6 address
        return None
    return link_target(target)


def _key(url: str) -> str | None:
    try:
        return url_key(url)
    except ValueError:
        return None


def _drop_known_links(tree: HtmlElement, url: str, discussions: Iterable[str]) -> None:
    """Drops the lines that hold only links the reader shows already."""
    own = _key(url)
    if own is None:
        return
    known = {own, *map(_key, discussions)}
    # Each line is read once, whatever its number of links.
    seen: set[HtmlElement] = set()
    for link in list(tree.iter("a")):
        if link in seen or not _is_known(link, url, own, known):
            continue
        line = _line(link)
        links = [a for part in line for a in part.iter("a")]
        seen.update(links)
        if (
            next(link.iterancestors(*_TITLES), None) is None
            and _SEPARATORS.fullmatch(_beside_links(line))
            and all(next(part.iter("img"), None) is None for part in line)
            and all(_is_known(a, url, own, known) for a in links)
        ):
            _drop(line)


def _is_known(link: HtmlElement, url: str, own: str, known: set[str | None]) -> bool:
    """Whether a link leads to the article or its discussion, or shares the
    article: its address holds the article's in its query, or is the article's
    with a `share` parameter, as WordPress writes it."""
    try:
        target = urljoin(url, (link.get("href") or "").strip())
        parts = urlsplit(target)
    except ValueError:
        return False
    if parts.scheme in ("http", "https"):
        key = _key(target)
        if key is None:
            return False
        if key in known or key.startswith((f"{own}?share=", f"{own}&share=")):
            return True
    # The whole address, not the start of another's.
    address = re.escape(own.removeprefix("https://"))
    return re.search(rf"{address}(?!/?[\w-])", unquote(parts.query)) is not None


def _line(link: HtmlElement) -> list[HtmlElement]:
    """The inline elements of the line a link is on, up to a block or a line
    break on each side."""
    part = link
    while (parent := part.getparent()) is not None and parent.tag in _INLINE:
        part = parent
    before = list(takewhile(_is_inline, part.itersiblings(preceding=True)))
    after = takewhile(_is_inline, part.itersiblings())
    return [*reversed(before), part, *after]


def _is_inline(element: HtmlElement) -> bool:
    return element.tag in _INLINE or element.tag in ("a", "img")


def _beside_links(line: list[HtmlElement]) -> str:
    """The text of a line outside its links."""
    before = line[0].getprevious()
    first = line[0].getparent().text if before is None else before.tail
    texts = [first or ""]
    for part in line:
        if part.tag != "a":
            texts += part.xpath(".//text()[not(ancestor::a)]")
        texts.append(part.tail or "")
    return "".join(texts)


def _drop(line: list[HtmlElement]) -> None:
    """Removes a line, and what held nothing else."""
    holder = line[0].getparent()
    for part in line:
        part.tail = None
        holder.remove(part)
    while (
        (parent := holder.getparent()) is not None
        and parent.tag != "html"
        and not len(holder)
        and not (holder.text or "").strip()
    ):
        holder.drop_tree()  # keeps the text that follows it
        holder = parent


def _drop_hnrss_lines(tree: HtmlElement) -> None:
    """Drops the lines hnrss.org adds: known by its "Comments URL:", so that a
    text of its own that says "Points: 3" stays."""
    for line in list(tree.iter("p")):
        if not _text(line).startswith("Comments URL: https://news.ycombinator.com/"):
            continue
        lines = [line]
        before = line.getprevious()
        if before is not None and _HNRSS_LINK.fullmatch(_text(before)):
            lines.insert(0, before)
            before = before.getprevious()
        if before is not None and before.tag == "hr":
            lines.insert(0, before)
        after = line.getnext()
        while after is not None and _HNRSS_COUNT.fullmatch(_text(after)):
            lines.append(after)
            after = after.getnext()
        for each in lines:
            each.drop_tree()


def _text(element: HtmlElement) -> str:
    return " ".join(element.text_content().split())
