# SPDX-License-Identifier: AGPL-3.0-only

"""What is kept of a model's answer about a page (architecture §11.9): each
list of articles it proposes is checked and run on the page as fetched, so a
review shows what Feedora found, never what the model said it would find.

The model writes rules and names links by their number; it gives no address
and nothing it writes is run as code.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass

from lxml.html import HtmlElement

from feedora.ai.tasks.discovery import Discovery
from feedora.core.http import same_site
from feedora.items.urls import url_key
from feedora.sources import rules
from feedora.sources.rss import untitled
from feedora.sources.rules import Listing, PageTooLarge, RuleError, Rules

MIN_ARTICLES = 3
"""The fewest articles, each with a title and an address of its own, that
make a list worth proposing."""

SECONDS = 0.5
"""What one list's rules may take on the page being analyzed."""

MAX_SHARED = 0.8
"""The share of a list's articles, the smaller of two, that another list
kept before it may hold: past it, the list repeats that one."""

TOTAL_SECONDS = 2.0
"""What all the lists of an answer may take together."""


@dataclass(frozen=True)
class Feed:
    """A list of articles that the rules do find on the page."""

    name: str
    pattern: str
    rules: Rules
    listing: Listing


@dataclass(frozen=True)
class Checked:
    feeds: tuple[Feed, ...]
    problems: tuple[str, ...]
    """What failed for each list of the answer that isn't kept, in its
    order: one for each list when none is kept, which is when the repair call
    sends them."""
    other: tuple[str, ...]
    """The addresses of the other pages that may list articles."""
    short: tuple[Feed, ...] = ()
    """The lists that work but leave out elements like theirs, kept for when
    the repair call finds nothing better."""


def checked(
    found: Discovery, tree: HtmlElement, url: str, links: Sequence[str]
) -> Checked:
    """The answer's lists that work on the page parsed as `tree`, fetched
    from `url` after its redirects, whose outline numbered `links`. Runs on
    the parsing thread. A list that mostly repeats one kept before it, as a
    "most read" box or a list of all the page's cards does, is dropped."""
    feeds: list[Feed] = []
    short: list[Feed] = []
    working: list[Feed] = []
    problems: list[str] = []
    kept: list[frozenset[str]] = []
    deadline = time.monotonic() + TOTAL_SECONDS
    for entry in found.feeds:
        if entry is None:
            problems.append("it is not an object with rules")
            continue
        left = deadline - time.monotonic()
        if left <= 0:
            problems.append("the lists before it took too long on this page")
            continue
        try:
            read = rules.rules_from(entry.rules)
            listing = rules.read(tree, read, url, min(SECONDS, left))
        except (RuleError, PageTooLarge) as error:
            problems.append(str(error))
            continue
        titled = [e for e in listing.entries if e.title != untitled(None, e.url)]
        if len(titled) < MIN_ARTICLES:
            problems.append(
                f"`item` matched {listing.items} elements, and {len(titled)} of"
                f" them gave an article with a link and a title: at least"
                f" {MIN_ARTICLES} are needed"
            )
            continue
        if read.comments and (
            read.title is None or 2 * len(titled) < len(listing.entries)
        ):
            problems.append(
                "`title` must give the headline: with `comments`, the link's text"
                " isn't it"
            )
            continue
        articles = frozenset(e.guid for e in listing.entries)
        if any(_repeats(articles, before) for before in kept):
            problems.append("it finds mostly the same articles as a list before it")
            continue
        kept.append(articles)
        feed = Feed(entry.name, entry.pattern, read, listing)
        # Past the answer's time, a list is kept unjudged.
        alike = _alike(tree, read, min(SECONDS, deadline - time.monotonic()))
        if alike:
            # A list loaded in parts: its first items, then batches deeper.
            short.append(feed)
            working.append(feed)
            problems.append(
                f"`item` selects {listing.items} elements, but the page holds"
                f" {alike} with the same tag and classes, some elsewhere: if"
                " they are items of the same list, as a list loaded in parts"
                " has, make `item` select them all"
            )
            continue
        feeds.append(feed)
        working.append(feed)
    if feeds:
        # Beside a list that works whole, one that doesn't is kept as it is:
        # no repair call is made.
        feeds = working
    articles = [entry.guid for feed in working for entry in feed.listing.entries]
    return Checked(
        tuple(feeds),
        tuple(problems),
        _other(found, url, links, articles),
        tuple(short),
    )


def _alike(tree: HtmlElement, read: Rules, seconds: float) -> int | None:
    """How many elements share the tag and classes of the first one `item`
    selects, within the closest element that holds all it selects, when that
    is at least twice as many and `MIN_ARTICLES` more: the rule reaches only
    part of the list, the rest deeper in it. Look-alikes elsewhere, such as a
    "more" box below, aren't counted. An element of a common tag without a
    class says too little of what it is."""
    if seconds <= 0:
        return None
    try:
        items = rules.select_items(tree, read, seconds)
    except RuleError:
        return None
    if not items or not isinstance(items[0].tag, str):
        return None
    tag, classes = items[0].tag, _classes(items[0])
    if not classes and "-" not in tag:
        return None
    holder = _holder(items)
    if holder is None:
        return None
    alike = sum(1 for element in holder.iter(tag) if _classes(element) == classes)
    if alike >= 2 * len(items) and alike - len(items) >= MIN_ARTICLES:
        return alike
    return None


def _holder(items: Sequence[HtmlElement]) -> HtmlElement | None:
    """The closest element that holds every one of `items`."""
    shared: set[HtmlElement] | None = None
    for item in items:
        above = set(item.iterancestors())
        shared = above if shared is None else shared & above
    return next((a for a in items[0].iterancestors() if a in (shared or set())), None)


def _classes(element: HtmlElement) -> frozenset[str]:
    return frozenset((element.get("class") or "").split())


def sources_of(
    feeds: Sequence[Feed],
    stored: Sequence[tuple[int, Rules]],
    tree: HtmlElement,
    url: str,
) -> tuple[tuple[int, ...], ...]:
    """For each list kept, the sources of `stored` (their ids and rules,
    sources of the same page) whose own rules find mostly the same articles
    on the page parsed as `tree`, fetched from `url`: a model writes the same
    rule differently from one run to the next, so the rules' text can't tell.
    Runs on the parsing thread. A source whose rules fail here finds none."""
    found: list[tuple[int, frozenset[str]]] = []
    deadline = time.monotonic() + TOTAL_SECONDS
    for source_id, read in stored:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            listing = rules.read(tree, read, url, min(SECONDS, left))
        except (RuleError, PageTooLarge):
            continue
        found.append((source_id, frozenset(e.guid for e in listing.entries)))
    return tuple(
        tuple(
            source_id
            for source_id, articles in found
            if articles and _repeats(_articles(feed), articles)
        )
        for feed in feeds
    )


def _articles(feed: Feed) -> frozenset[str]:
    return frozenset(entry.guid for entry in feed.listing.entries)


def _repeats(articles: frozenset[str], before: frozenset[str]) -> bool:
    """Whether over `MAX_SHARED` of the smaller of two lists is in the other."""
    shared = len(articles & before)
    return shared > MAX_SHARED * min(len(articles), len(before))


def _other(
    found: Discovery, url: str, links: Sequence[str], articles: Sequence[str]
) -> tuple[str, ...]:
    """The addresses the answer's numbers stand for: pages of the page's site,
    each once, never the page itself nor an article of a list kept (each
    entry's guid is its `url_key`). A number that names no link is left out."""
    pages = dict.fromkeys([url_key(url), *articles], "")
    for number in found.other:
        if not 1 <= number <= len(links) or not same_site(links[number - 1], url):
            continue
        try:
            pages.setdefault(url_key(links[number - 1]), links[number - 1])
        except ValueError:
            continue
    return tuple(address for address in pages.values() if address)
