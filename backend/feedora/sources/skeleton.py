# SPDX-License-Identifier: AGPL-3.0-only

"""A page's skeleton: what an AI model reads of a page to write the rules that
find its articles (`rules.py`).

An indented outline of the `<body>`: each element's tag, a few attributes and
the start of its text. It leaves out what the model has no use for or must not
see: scripts, styles, forms and their values, `<meta>`, pictures, `data:`
addresses, and the secrets in a link's address. Runs of alike siblings are
folded after the first few, which is what makes a list page small.

Each link has a number: the model names another page by its number, so it can
give no address of its own.
"""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from lxml.html import HtmlElement

from feedora.core.http import MASK, mask_url, same_site
from feedora.items.embeds import MAX_PAGE_ELEMENTS
from feedora.items.storage import one_line
from feedora.sources.kinds import is_web
from feedora.sources.rules import PageTooLarge, base_url

# The last path segment of a login page's address (architecture §11.9).
LOGIN_PATHS = frozenset({"login", "signin", "sign-in", "sign_in", "log-in", "session"})

MIN_LINKS = 5
MAX_TEXT = 80
MAX_VALUE = 40
MAX_HREF = 100
MAX_CLASSES = 6
MAX_TAG = 20
MAX_GROUP = 3
"""The most siblings a repeating group may have to be folded as a run."""
ID_NUMBER = re.compile(r"\d{3}")
"""A number in a class that is an article's own (`post-1234`)."""
MAX_QUERY_VALUE = 16
"""A longer value in a link's query is hidden: a page number or a category
is short, a session or a signature is not."""
ATTRIBUTES = ("rel", "role", "itemprop", "datetime")
DROPPED = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "embed",
        "form",
        "input",
        "textarea",
        "select",
        "button",
        "meta",
        "link",
    }
)
# From the whole outline to less and less of it, until it fits its room: how
# many of a run of alike siblings are kept, the length of a text, and how deep
# the outline goes.
_LADDER = ((3, MAX_TEXT, 255), (2, 60, 255), (1, 40, 255), (1, 20, 14), (1, 0, 9))


class NeedsBrowser(ValueError):
    """The page as fetched holds too few links to list articles: its content is
    built in the browser."""


@dataclass(frozen=True)
class Skeleton:
    text: str
    links: tuple[str, ...]
    """The address of each numbered link: `[1]` is the first."""


def skeleton(
    tree: HtmlElement, url: str, room: int, from_main: bool = False
) -> Skeleton:
    """The skeleton of the page parsed as `tree`, fetched from `url` after its
    redirects, in at most `room` bytes. With `from_main`, for a page a browser
    built, it starts at the page's `<main>` when that holds links enough for a
    list: such a page's header and navigation can fill the room. Runs on the
    parsing thread. Raises PageTooLarge and NeedsBrowser."""
    if sum(1 for _ in tree.iter()) > MAX_PAGE_ELEMENTS:
        raise PageTooLarge(f"The page has more than {MAX_PAGE_ELEMENTS} elements")
    body = next(tree.iter("body"), tree)
    base = base_url(tree, url)
    # Counted on the page, not on its outline, which folds a list's links.
    if not _has_links(body, base):
        raise NeedsBrowser(f"The page as fetched has fewer than {MIN_LINKS} links")
    if from_main:
        main = next(body.iter("main"), None)
        if main is not None and _has_links(main, base):
            body = main
    # Each element's kept children and their shapes, read once for all rungs.
    families: _Families = {}
    outline = _Outline(base, room, families, *_LADDER[0])
    for rung in _LADDER:
        outline = _Outline(base, room, families, *rung)
        try:
            outline.add(body, 0)
        except _Full:
            # The next rung, or the start of the last one.
            continue
        break
    else:
        outline.cut(room)
    return Skeleton("\n".join(outline.lines), tuple(outline.links))


_Families = dict[HtmlElement, tuple[list[HtmlElement], list[tuple[object, ...]]]]


class _Full(Exception):
    """The outline is over its room: nothing more is added to it."""


class _Outline:
    def __init__(
        self,
        base: str,
        room: int,
        families: "_Families",
        keep: int,
        text: int,
        depth: int,
    ) -> None:
        self._families = families
        self._base = base
        self._host = urlsplit(base).hostname
        self._room = room
        self._keep = keep
        self._text = text
        self._depth = depth
        self.lines: list[str] = []
        self.links: list[str] = []
        # How many links the outline holds after each line.
        self._links_at: list[int] = []
        self.size = 0

    def _line(self, depth: int, text: str) -> None:
        line = " " * depth + text
        self.lines.append(line)
        self._links_at.append(len(self.links))
        self.size += len(line.encode()) + 1
        if self.size > self._room:
            # A hostile page is not walked to its end at every rung.
            raise _Full

    def add(self, element: HtmlElement, depth: int) -> None:
        self._line(depth, self._described(element))
        family = self._families.get(element)
        if family is None:
            children = [child for child in element if _kept(child)]
            family = children, [_shape(child) for child in children]
            self._families[element] = family
        children, shapes = family
        if children and depth >= self._depth:
            self._line(depth + 1, "…")
            return
        start = 0
        while start < len(children):
            size, count = _run(shapes, start)
            for child in children[start : start + size * min(count, self._keep)]:
                self.add(child, depth + 1)
            if count > self._keep:
                more = count - self._keep
                self._line(
                    depth + 1,
                    f"(+ {more} more like the one above)"
                    if size == 1
                    else f"(+ {more} more groups like the {size} siblings above)",
                )
            start += size * count

    def _described(self, element: HtmlElement) -> str:
        parts = [_tag(element)]
        # An id with a space in it could pass for the rest of a line.
        name = element.get("id") or ""
        if name and not _SPACE.search(name) and (name := _value(name)):
            parts.append(f"#{name}")
        parts += [f".{name}" for name in _classes(element)]
        for attribute in ATTRIBUTES:
            if value := _value(element.get(attribute)):
                parts.append(f' {attribute}="{value}"')
        if element.tag == "a" and (link := self._link(element.get("href"))):
            parts.append(link)
        if text := _own_text(element, self._text):
            parts.append(f' "{text}"')
        return "".join(parts)

    def _link(self, href: str | None) -> str | None:
        """A link's number and its address as the model sees it: masked, and
        without the site's own host."""
        url = _address(self._base, href)
        if url is None:
            return None
        self.links.append(url)
        parts = urlsplit(url)
        shown = _path(parts.path, parts.query)
        if parts.hostname != self._host:
            # Without the user and password an address may carry.
            shown = f"//{parts.hostname}{shown}"
        return f' [{len(self.links)}] href="{_value(shown, MAX_HREF)}"'

    def cut(self, room: int) -> None:
        """Keeps the lines that fit in `room`, and their links."""
        size = kept = 0
        for line in self.lines:
            size += len(line.encode()) + 1
            if size > room:
                break
            kept += 1
        del self.links[self._links_at[kept - 1] if kept else 0 :]
        del self.lines[kept:]
        self.size = sum(len(line.encode()) + 1 for line in self.lines)


def shown_address(url: str) -> str:
    """The page's own address as the model sees it: without the user and
    password, its query values hidden as a link's are."""
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return f"{parts.scheme}://{host}{_path(parts.path, parts.query)}"


def _path(path: str, query: str) -> str:
    """A path and its query, each long or secret-looking value hidden."""
    if not query:
        return path or "/"
    return f"{path or '/'}?" + "&".join(_piece(p) for p in _PIECES.split(query))


def asks_for_a_password(tree: HtmlElement) -> bool:
    return any(
        (field.get("type") or "").strip().lower() == "password"
        for field in tree.iterfind(".//body//input")
    )


# What sites say on the page they answer a browser they block with, folded to
# lower case and plain apostrophes. Looked for only on a page that fails the
# link check, so an article quoting it is never taken for one.
BLOCK_TEXTS = ("you've been blocked by network security", "prove your humanity")


def says_blocked(tree: HtmlElement) -> bool:
    """Whether the page says its site blocked the browser that loaded it."""
    body = next(tree.iter("body"), tree)
    text = " ".join(body.text_content().split()).lower().replace("\u2019", "'")
    return any(phrase in text for phrase in BLOCK_TEXTS)


def login_address(url: str) -> bool:
    """Whether the address is a login page's, by its path's last segment."""
    last = urlsplit(url).path.rstrip("/").rpartition("/")[2].lower()
    return last in LOGIN_PATHS


def links_to_sign_in(tree: HtmlElement, url: str) -> bool:
    """Whether the page links to a login page of its own site (its
    subdomains too), as a public page shows a signed-out visitor: Reddit
    has no password field, only its "Log In". Scripts and templates aside;
    a link to another site's login, as a post may hold, isn't one, nor a
    long path that ends as a login's does."""
    base = base_url(tree, url)
    stack = [next(tree.iter("body"), tree)]
    while stack:
        element = stack.pop()
        if element.tag == "a":
            address = _address(base, element.get("href"))
            if address and _sign_in(address) and same_site(address, url):
                return True
        stack += [
            child
            for child in element
            if isinstance(child.tag, str) and child.tag not in _UNSHOWN
        ]
    return False


# What a page never shows as it is.
_UNSHOWN = frozenset({"script", "style", "noscript", "template"})
# A sign-in's path is short (`/login`, `/account/login`, X's `/i/flow/login`);
# a longer one is a page about it, such as a post titled "Login".
SIGN_IN_DEPTH = 3


def _sign_in(address: str) -> bool:
    segments = [part for part in urlsplit(address).path.split("/") if part]
    return len(segments) <= SIGN_IN_DEPTH and login_address(address)


def has_links(tree: HtmlElement, url: str) -> bool:
    """Whether the page parsed as `tree`, from `url`, passes the link check:
    `MIN_LINKS` links to web addresses outside its scripts, forms and the
    like. A page that fails it is built in the browser, or no list."""
    return _has_links(next(tree.iter("body"), tree), base_url(tree, url))


def _has_links(body: HtmlElement, base: str) -> bool:
    """Whether the outlined part of a page holds `MIN_LINKS` links to web
    addresses."""
    count = 0
    stack = [body]
    while stack:
        element = stack.pop()
        if element.tag == "a" and _address(base, element.get("href")):
            count += 1
            if count == MIN_LINKS:
                return True
        stack += [child for child in element if _kept(child)]
    return False


def _address(base: str, href: str | None) -> str | None:
    """The web address a link leads to, if it leads to one."""
    try:
        url = urljoin(base, (href or "").strip())
    except ValueError:  # such as a broken IPv6 address
        return None
    # A link to a place on the page itself leads nowhere else.
    if not href or href.lstrip().startswith("#"):
        return None
    return url if is_web(url) else None


def _kept(element: HtmlElement) -> bool:
    # A comment's tag is no string.
    return isinstance(element.tag, str) and element.tag not in DROPPED


_SPACE = re.compile(r"\s")
_PIECES = re.compile("[&;]")
_NOT_IN_A_TAG = re.compile("[^a-z0-9:_-]")


def _tag(element: HtmlElement) -> str:
    """The element's tag, of the characters a tag is made of: the parser
    keeps quotes, brackets and line separators in one."""
    return _NOT_IN_A_TAG.sub("", str(element.tag).lower())[:MAX_TAG] or "x"


def _piece(piece: str) -> str:
    """A `name=value` of a link's query as the model sees it."""
    name, equals, value = piece.partition("=")
    if len(value) > MAX_QUERY_VALUE:
        return f"{name}{equals}{MASK}"
    return mask_url(f"//x/?{piece}").partition("?")[2]


def _classes(element: HtmlElement) -> list[str]:
    names = (element.get("class") or "").split(None, MAX_CLASSES)[:MAX_CLASSES]
    return [_value(name) for name in names]


def _run(shapes: list[tuple[object, ...]], start: int) -> tuple[int, int]:
    """The run of siblings from `start` on: the size of the group of 1 to
    `MAX_GROUP` siblings that repeats there, such as a table's row and its
    details row, and how many times it does in a row. The smallest group that
    covers the most siblings wins."""
    best = (1, 1)
    for size in range(1, MAX_GROUP + 1):
        group = shapes[start : start + size]
        if len(group) < size:
            break
        count = 1
        while shapes[start + size * count : start + size * (count + 1)] == group:
            count += 1
        if size * count > best[0] * best[1] and (size == 1 or count > 1):
            best = (size, count)
    return best


def _shape(element: HtmlElement) -> tuple[object, ...]:
    """What makes siblings alike: their tag, classes and their children's
    tags, and `rel`, so that the one link to the next page isn't folded
    away. A class with a number of 3 digits or more (`post-1234`) is left
    out: it is an article's own. Smaller numbers are layout (`col-md-8`,
    `mt-4`): they tell a page's columns apart."""
    children = tuple((child.tag, child.get("rel")) for child in element if _kept(child))
    classes = frozenset(
        name
        for name in (element.get("class") or "").split()
        if not ID_NUMBER.search(name)
    )
    return element.tag, element.get("rel"), classes, children


def _value(value: str | None, length: int = MAX_VALUE) -> str:
    """An attribute's value on one line, cut, and unable to close its quotes."""
    # No "<": the prompt would swap one that opens a tag for a longer
    # character, after the outline was measured.
    shown = one_line(value or "").replace('"', "'").replace("<", "\u2039")
    return _cut(shown, length)


def _own_text(element: HtmlElement, length: int) -> str:
    """The start of the text an element holds itself, between its children."""
    if length == 0:
        return ""
    texts = [element.text, *(child.tail for child in element)]
    return _value(" ".join(text for text in texts if text), length)


def _cut(text: str, length: int) -> str:
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"
