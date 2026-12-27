# SPDX-License-Identifier: AGPL-3.0-only

"""The rules that read a page's articles: a `web` source's configuration.

A site without a feed lists its articles on a page. A rule set says where:
`item` selects one element per article, and `link`, `title`, `date`, `author`,
`summary` and `comments` (its discussion, when the list links it apart from
the article), each relative to an item, give its fields; `next` gives the
address of the list's next page. They are XPath 1.0 expressions, run by lxml.

The expressions are not written by Feedora, and libxml2 can't be stopped once
it evaluates, so each is checked before it is compiled and only a small subset
is allowed. What makes XPath slow is a step that walks far (`//`, a sibling
axis) from many nodes at once, or once per node inside brackets. So outside
brackets an expression is cut into stages at those steps, and each stage runs
from one node at a time under a time limit; inside brackets only `.//` at the
start of a path walks far, and none steps to a parent, compares two paths
or looks for one text of the page in another. A rule only selects: it holds
no text of its own outside brackets, and the rules that give an address call
no function there, so an address is always one the page holds. A page over
`MAX_PAGE_ELEMENTS` is not read at all.
XPath 1.0 as run here reads the parsed page and nothing else: no file, no
network, no extension function.
"""

import functools
import html
import json
import re
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import NamedTuple
from urllib.parse import urljoin

# `etree` through `lxml.html`: the type checker can't read the compiled module.
from lxml.html import HtmlElement, etree

from feedora.core.http import link_base
from feedora.items.embeds import MAX_PAGE_ELEMENTS
from feedora.items.storage import Entry, one_line
from feedora.items.urls import url_key
from feedora.sources.kinds import is_web
from feedora.sources.rss import MAX_ENTRIES, MAX_TITLE, untitled

VERSION = 1
MAX_LENGTH = 300
MAX_DEEP_STEPS = 4
# A step up from many nodes, and a function on a node's whole text, each cost
# up to a second on the largest page.
MAX_UP_STEPS = 4
MAX_CALLS = 12
MAX_SECONDS = 5.0
FUNCTIONS = frozenset(
    {
        "contains",
        "starts-with",
        "normalize-space",
        "not",
        "text",
        "position",
        "last",
        "string",
        "concat",
    }
)
_SIBLINGS = frozenset({"following-sibling", "preceding-sibling"})
# The other axes walk the rest of the document, or all the way up or down it.
AXES = frozenset({"self", "child", "parent", "attribute"}) | _SIBLINGS
MAX_AUTHOR = 200
MAX_SUMMARY = 2_000

_TOKEN = re.compile(
    r"""\s*(?:(?P<literal>"[^"]*"|'[^']*')|(?P<number>\d+(?:\.\d*)?|\.\d+)
    |(?P<name>[A-Za-z_][\w.-]*|\*)
    |(?P<op>//|::|\.\.|!=|<=|>=|[/()\[\]@,|.+=<>-]))""",
    re.ASCII | re.VERBOSE,
)
# Operators only after an operand; anywhere else they are an element's name.
_OPERATOR_NAMES = frozenset({"and", "or", "div", "mod", "*"})
_SEARCHES = ("contains", "starts-with")
# Their value becomes an address the reader fetches: it must be the page's.
_ADDRESSES = ("link", "comments", "next")
_SHOWN_NAME = 40
_COMPARISONS = ("=", "!=", "<", "<=", ">", ">=")
_NOT_A_TOKEN = {
    '"': "has an unclosed string",
    "'": "has an unclosed string",
    "$": "uses a variable",
    ":": "uses a namespace prefix",
}


class RuleError(ValueError):
    """A rule set that can't be used. The message says which rule and why, in
    words an AI model can act on."""


class PageTooLarge(ValueError):
    """The page has more elements than a rule may be run on."""


@dataclass(frozen=True)
class Rules:
    """A checked rule set. Make one with `rules_from` or `Rules.from_json`."""

    item: str
    link: str
    title: str | None = None
    date: str | None = None
    author: str | None = None
    summary: str | None = None
    comments: str | None = None
    next: str | None = None

    def to_json(self) -> str:
        rules = {k: v for k, v in asdict(self).items() if v is not None}
        return json.dumps({"version": VERSION, **rules})

    @classmethod
    def from_json(cls, text: str) -> "Rules":
        """Raises RuleError: stored rules are checked again when read."""
        try:
            found = json.loads(text)
        except (ValueError, RecursionError) as error:
            raise RuleError("The rules are not JSON") from error
        if not isinstance(found, dict) or found.get("version") != VERSION:
            raise RuleError("The rules have an unknown version")
        return rules_from(found)


# Evaluated on the page; the others on each item.
_ON_PAGE = ("item", "next")
_NAMES = tuple(field.name for field in fields(Rules))


def rules_from(found: Mapping[str, object]) -> Rules:
    """The rule set in a mapping, such as a model's answer, each expression
    checked. Keys that name no rule are ignored; an empty rule counts as
    none. Raises RuleError."""
    rules: dict[str, str] = {}
    for name in _NAMES:
        value = found.get(name)
        if value is None:
            continue
        if not isinstance(value, str):
            raise RuleError(f"`{name}` is not a string")
        if value.strip():
            rules[name] = check(name, value.strip())
    for name in ("item", "link"):
        if name not in rules:
            raise RuleError(f"`{name}` is missing")
    return Rules(**rules)


def check(name: str, expression: str) -> str:
    """`expression`, when it is within the subset a rule may use. Raises
    RuleError."""
    if not expression:
        raise RuleError(f"`{name}` is empty")
    if len(expression) > MAX_LENGTH:
        raise RuleError(f"`{name}` is over {MAX_LENGTH} characters")
    _plan(name, expression)
    return expression


class _Token(NamedTuple):
    kind: str
    text: str
    start: int
    operand: bool
    """Whether an operand ends here, so that an operator may follow."""


def _tokens(name: str, expression: str) -> list[_Token]:
    """The expression as XPath 1.0 reads it. A string is one token, so no
    text of the page's is taken for syntax."""
    tokens: list[_Token] = []
    position = 0
    while rest := expression[position:].lstrip():
        match = _TOKEN.match(expression, position)
        if match is None:
            why = f"has the character {rest[0]!r}, not allowed outside a string"
            raise RuleError(f"`{name}` {_NOT_A_TOKEN.get(rest[0], why)}")
        kind = match.lastgroup or ""
        text = match[kind]
        if text in _OPERATOR_NAMES and tokens and tokens[-1].operand:
            kind = "op"
        operand = kind != "op" or text in (")", "]", ".", "..")
        tokens.append(_Token(kind, text, match.start(kind), operand))
        position = match.end()
    return tokens


def _starts_path(tokens: list[_Token], index: int) -> bool:
    if index == 0:
        return True
    before = tokens[index - 1]
    return not before.operand and before.text not in ("/", "//", "::", "@")


def _stages(name: str, expression: str) -> list[list[str]]:
    """The expression's alternatives (the sides of each `|` outside brackets),
    each cut into stages: a stage starts where a `//` or a sibling axis follows
    other steps. Raises RuleError for what a rule may not use."""
    tokens = _tokens(name, expression)
    on_page = name in _ON_PAGE
    opened: list[str] = []
    called: list[str] = []
    counts: Counter[str] = Counter()
    paths: list[list[str]] = [[]]
    start, prefix = 0, ""

    def cut(end: int, then: int, then_prefix: str, last: bool = False) -> None:
        nonlocal start, prefix
        stage = prefix + expression[start:end]
        # The item itself is no stage, unless it is the whole path.
        if stage.strip() != "." or (last and not paths[-1]):
            paths[-1].append(stage)
        start, prefix = then, then_prefix

    def up() -> None:
        # From each node inside brackets, it would read its neighbours again.
        if "[" in opened:
            raise RuleError(f"`{name}` steps to a parent inside brackets")
        counts["up"] += 1

    for index, token in enumerate(tokens):
        before = tokens[index - 1].text if index else ""
        after = tokens[index + 1].text if index + 1 < len(tokens) else ""
        starts = _starts_path(tokens, index)
        if token.kind == "literal" and "[" not in opened:
            # A rule selects what the page holds: it writes nothing itself.
            raise RuleError(f"`{name}` has a quoted string outside brackets")
        if token.kind == "name" and after == "(":
            counts["call"] += 1
            if token.text not in FUNCTIONS:
                raise RuleError(
                    f"`{name}` uses the function {token.text[:_SHOWN_NAME]}(),"
                    " not allowed"
                )
            if name in _ADDRESSES and "[" not in opened:
                raise RuleError(
                    f"`{name}` calls {token.text}() outside brackets: it must"
                    " select the <a> element or its href attribute"
                )
        elif token.kind == "name" and after == "::":
            if token.text not in AXES:
                raise RuleError(
                    f"`{name}` uses the axis {token.text[:_SHOWN_NAME]}::, not allowed"
                )
            if token.text == "parent":
                up()
            if token.text in _SIBLINGS:
                if opened or before == "//":
                    raise RuleError(
                        f"`{name}` uses {token.text}:: inside brackets or right "
                        "after `//`: use it as a step outside them"
                    )
                if not starts:
                    cut(tokens[index - 1].start, token.start, "")
        elif token.kind != "op":
            continue
        elif token.text == "..":
            up()
        elif token.text in ("(", "["):
            opened.append(token.text)
            called.append(before if token.text == "(" else "")
        elif token.text in (")", "]") and opened:
            opened.pop()
            # Looking for a text taken from the page in another is quadratic.
            function = called.pop()
            if function in _SEARCHES and (
                tokens[index - 1].kind != "literal" or tokens[index - 2].text != ","
            ):
                raise RuleError(
                    f"`{name}` must give {function}() a string in quotes to look for"
                )
        elif token.text in _COMPARISONS:
            beside = (tokens[index - 1], *tokens[index + 1 : index + 2])
            if not any(
                one.kind in ("literal", "number") or one.text in ("position", "last")
                for one in beside
            ):
                raise RuleError(
                    f"`{name}` compares two paths with `{token.text}`: compare "
                    "with a string, a number, position() or last()"
                )
        elif token.text in ("/", "//"):
            if starts and not on_page:
                raise RuleError(
                    f"`{name}` must be relative to its item: start its paths with `.`"
                )
            if starts and "[" in opened:
                raise RuleError(f"`{name}` has a path from the page's root in brackets")
            if token.text == "/":
                continue
            counts["deep"] += 1
            leads = starts or (before == "." and _starts_path(tokens, index - 1))
            if opened and (not leads or opened.count("[") > 1):
                raise RuleError(
                    f"`{name}` uses `//` inside brackets other than as `.//` at "
                    "the start of a path, or in brackets within brackets"
                )
            if not opened and not starts:
                cut(token.start, token.start, ".")
        elif token.text == "|" and not opened:
            cut(token.start, token.start + 1, "", last=True)
            paths.append([])
    cut(len(expression), 0, "", last=True)
    if counts["deep"] > MAX_DEEP_STEPS:
        raise RuleError(f"`{name}` has more than {MAX_DEEP_STEPS} `//` steps")
    if counts["up"] > MAX_UP_STEPS:
        raise RuleError(f"`{name}` has more than {MAX_UP_STEPS} steps to a parent")
    if counts["call"] > MAX_CALLS:
        raise RuleError(f"`{name}` calls more than {MAX_CALLS} functions")
    return paths


def _compiled(name: str, expression: str) -> etree.XPath:
    try:
        return etree.XPath(expression, regexp=False, smart_strings=False)
    except (etree.XPathError, ValueError) as error:  # a character XML can't hold
        raise RuleError(f"`{name}` is not valid XPath 1.0: {error}") from error


@functools.lru_cache(maxsize=256)
def _plan(name: str, expression: str) -> tuple[tuple[etree.XPath, ...], ...]:
    """A checked expression, ready to run: see `_stages`. Raises RuleError."""
    paths = _stages(name, expression)
    _compiled(name, expression)  # names what is wrong in the rule as written
    return tuple(tuple(_compiled(name, stage) for stage in stages) for stages in paths)


def _select(
    name: str, expression: str, node: HtmlElement, deadline: float
) -> list[object]:
    """What a rule gives from `node`, each thing once: its alternatives in
    their order, and within one, what each node of the stage before gave, in
    the page's order. Raises RuleError."""
    selected: dict[object, None] = {}
    for stages in _plan(name, expression):
        found: dict[object, None] = {node: None}
        for stage in stages:
            contexts, found = found, {}
            for context in contexts:
                if not isinstance(context, HtmlElement):
                    continue
                if time.monotonic() > deadline:
                    raise RuleError(f"`{name}` takes too long on this page")
                try:
                    result = stage(context)
                except etree.XPathError as error:
                    raise RuleError(f"`{name}` can't be run: {error}") from error
                found.update(
                    dict.fromkeys(result if isinstance(result, list) else [result])
                )
        selected.update(found)
    return list(selected)


@dataclass(frozen=True)
class Listing:
    """What a rule set found on a page."""

    entries: tuple[Entry, ...]
    """The page's articles in its order, each address once."""
    items: int
    """The elements `item` selected, with or without a usable link."""
    next_url: str | None = None
    """The address of the list's next page, if the page links to one."""


def read(
    tree: HtmlElement, rules: Rules, url: str, seconds: float = MAX_SECONDS
) -> Listing:
    """The articles of the page parsed as `tree`, fetched from `url` after its
    redirects. Runs on the parsing thread. Raises PageTooLarge, and RuleError
    when `item` selects something other than elements, when a rule fails as
    it runs, or when the rules take over `seconds` together."""
    if sum(1 for _ in tree.iter()) > MAX_PAGE_ELEMENTS:
        raise PageTooLarge(f"The page has more than {MAX_PAGE_ELEMENTS} elements")
    deadline = time.monotonic() + seconds
    base = base_url(tree, url)
    items = _select("item", rules.item, tree, deadline)
    entries: dict[str, Entry] = {}
    for item in items:
        if not isinstance(item, HtmlElement):
            raise RuleError("`item` must select elements, not text or attributes")
        entry = _entry(item, rules, base, deadline)
        if entry is not None:
            entries.setdefault(entry.guid, entry)
            if len(entries) == MAX_ENTRIES:
                break
    next_url = None
    if rules.next:
        found = _select("next", rules.next, tree, deadline)
        next_url = _address(_first(found, "href", or_text=False), base)
    return Listing(tuple(entries.values()), len(items), next_url)


def select_items(tree: HtmlElement, rules: Rules, seconds: float) -> list[HtmlElement]:
    """The elements `item` selects on the page parsed as `tree`, within
    `seconds`. Raises RuleError."""
    deadline = time.monotonic() + seconds
    return [
        item
        for item in _select("item", rules.item, tree, deadline)
        if isinstance(item, HtmlElement)
    ]


def base_url(tree: HtmlElement, url: str) -> str:
    """What the page's relative links are resolved against, without the user
    and password of the address it was fetched from."""
    url = link_base(url)
    for href in tree.xpath("//base/@href"):
        try:
            base = urljoin(url, href.strip())
        except ValueError:
            continue
        if is_web(base):
            return base
        break
    return url


def _entry(item: HtmlElement, rules: Rules, base: str, deadline: float) -> Entry | None:
    found = _select("link", rules.link, item, deadline)
    raw = _first(found, "href", or_text=False)
    url = _address(raw, base)
    comments = raw_comments = None
    if rules.comments:
        found = _select("comments", rules.comments, item, deadline)
        raw_comments = _first(found, "href", or_text=False)
        comments = _address(raw_comments, base)
    if url is None and comments is not None:
        # A post that shares no page, such as a subreddit's text post, is its
        # comments page, its discussion there too.
        url, raw = comments, raw_comments
    if url is None:
        return None
    try:
        guid = url_key(url)
    except ValueError:
        return None

    def value(name: str, attribute: str | None = None) -> str:
        rule = getattr(rules, name)
        if rule is None:
            return ""
        return one_line(_first(_select(name, rule, item, deadline), attribute) or "")

    title = value("title") or _link_text(item, raw)
    summary = value("summary")
    if comments is not None and (
        _key(comments) is None or (_key(comments) == guid and "#" in comments)
    ):
        # A link to a part of the article's page, such as a blog's `#comments`,
        # is no discussion apart from it; a post whose own link is its
        # comments page is its discussion, whichever rule gave it.
        comments = None
    return Entry(
        guid=guid,
        url=url,
        title=title[:MAX_TITLE] or untitled(None, url),
        author=value("author")[:MAX_AUTHOR] or None,
        published_at=_date(value("date", "datetime")),
        content=html.escape(summary[:MAX_SUMMARY]) if summary else None,
        comments_url=comments,
    )


def _key(url: str) -> str | None:
    try:
        return url_key(url)
    except ValueError:
        return None


def _first(
    found: list[object], attribute: str | None = None, or_text: bool = True
) -> str | None:
    """The first value a rule gave, as text: a string, an attribute's value,
    or an element's own `attribute`, else its text if `or_text`."""
    first = found[0] if found else None
    if isinstance(first, HtmlElement):
        if attribute and first.get(attribute):
            return first.get(attribute)
        return first.text_content() if or_text else None
    return first if isinstance(first, str) else None


def _address(raw: str | None, base: str) -> str | None:
    """The http(s) address a link's value names, else None."""
    if not raw or not raw.strip():
        return None
    try:
        url = urljoin(base, raw.strip())
    except ValueError:  # such as a broken IPv6 address
        return None
    return url if is_web(url) else None


def _link_text(item: HtmlElement, raw: str | None) -> str:
    """The text of the item's link with that address, for an item whose rules
    give no title: the first that has any, as a card often links its picture
    first."""
    links = [item] if item.tag == "a" else []
    for link in [*links, *item.iter("a")]:
        if link.get("href") == raw and (text := one_line(link.text_content())):
            return text
    return ""


_LEADING_DATE = re.compile(r"[\s(\[]*(\d{4}-\d{2}-\d{2})(?![\d:T])")


def _leading_date(text: str) -> datetime | None:
    """The `YYYY-MM-DD` day a text starts with, after a bracket, if any."""
    match = _LEADING_DATE.match(text)
    if match is None:
        return None
    try:
        return datetime.fromisoformat(match[1])
    except ValueError:
        return None


def _date(text: str) -> datetime | None:
    """A date written as ISO 8601 (a `datetime` attribute) or RFC 2822, in
    UTC; one without a zone is taken as UTC. A text that starts with a
    `YYYY-MM-DD` date, as a "date - title" heading does, gives that day.
    Dates in words are not read."""
    if not text:
        return None
    try:
        found = datetime.fromisoformat(text)
    except ValueError:
        try:
            found = parsedate_to_datetime(text)
        except ValueError:
            found = _leading_date(text)
            if found is None:
                return None
    if found.tzinfo is None:
        return found.replace(tzinfo=UTC)
    try:
        return found.astimezone(UTC)
    except (OverflowError, ValueError):
        return None
