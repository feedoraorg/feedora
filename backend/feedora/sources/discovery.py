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

from feedora.ai.tasks import Discovery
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


def checked(
    found: Discovery, tree: HtmlElement, url: str, links: Sequence[str]
) -> Checked:
    """The answer's lists that work on the page parsed as `tree`, fetched
    from `url` after its redirects, whose outline numbered `links`. Runs on
    the parsing thread. A list that mostly repeats one kept before it, as a
    "most read" box or a list of all the page's cards does, is dropped."""
    feeds: list[Feed] = []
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
        articles = frozenset(e.guid for e in listing.entries)
        if any(_repeats(articles, before) for before in kept):
            problems.append("it finds mostly the same articles as a list before it")
            continue
        kept.append(articles)
        feeds.append(Feed(entry.name, entry.pattern, read, listing))
    articles = [entry.guid for feed in feeds for entry in feed.listing.entries]
    return Checked(tuple(feeds), tuple(problems), _other(found, url, links, articles))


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
