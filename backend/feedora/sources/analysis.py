"""The analysis of a page that has no feed (architecture §11.9): the page is
fetched, an AI model reads its skeleton and writes rules, and Feedora runs
them on the page to see what they find.

What it gives is computed here from the page, never taken from the model's
word: the count, the headlines and the samples of each list. The model's
name and pattern line are clipped plain text. Two calls at most.
"""

import asyncio
import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import fields, replace
from datetime import UTC, datetime
from typing import Literal

from lxml.html import HtmlElement
from pydantic import BaseModel
from starlette.datastructures import State
from trafilatura.utils import load_html

from feedora import prompts
from feedora.ai.calls import call
from feedora.ai.client import Target, Usage
from feedora.ai.models import ModelSetting, read_target
from feedora.ai.summaries import Confirm, asks, sized
from feedora.ai.tasks import FEED_DISCOVERY
from feedora.browser.pages import read_page
from feedora.browser.sign_in import LIMIT as SIGN_IN_LIMIT
from feedora.browser.webdriver import Availability, BrowserError
from feedora.core.db import db_time
from feedora.core.http import (
    REFUSED,
    Fetched,
    Fetcher,
    FetchError,
    Purpose,
    UnsupportedContentType,
    mask_url,
    same_site,
)
from feedora.core.problems import Problem
from feedora.core.threads import on_parsing_thread
from feedora.items.access import answer_blocked, challenge_page
from feedora.items.extraction import fetch_page
from feedora.items.storage import Entry
from feedora.sources.discovery import Checked, Feed, checked, sources_of
from feedora.sources.rss import untitled
from feedora.sources.rules import PageTooLarge, Rules
from feedora.sources.skeleton import (
    NeedsBrowser,
    Skeleton,
    asks_for_a_password,
    login_address,
    says_blocked,
    shown_address,
    skeleton,
)
from feedora.sources.web import page_rules

HEADLINES = 5
SAMPLES = 2
Step = Literal["fetching", "waiting", "analyzing"]


class Headline(BaseModel):
    title: str
    url: str
    published_at: datetime | None


class Sample(BaseModel):
    """What an article's page gives when read as the extract loop reads it."""

    title: str
    url: str
    content: Literal["page", "none", "paywall"]
    # The text's length in characters; null without a text.
    length: int | None


class KnownSource(BaseModel):
    id: int
    title: str


class ProposedFeed(BaseModel):
    # Names the list for Add and Dismiss: a hash of the page's address and
    # its rules.
    id: str
    # The model's words, clipped: shown as plain text.
    name: str
    pattern: str
    rules: dict[str, str]
    # The `web` source that reads this list already, if any: found as the
    # proposal is read, never stored.
    source: KnownSource | None = None
    # The `web` sources of the page whose rules found mostly the same
    # articles on it, by id: `source` is the first one still there.
    same_as: list[int] = []
    # What the rules found on the page: its articles, the optional fields
    # that at least one has, whether the list goes on a next page, its first
    # headlines and what two of its articles' pages give.
    count: int
    # How many of its articles took their address as headline: the rules
    # found no title for them.
    untitled: int = 0
    fields: list[Literal["date", "author", "summary", "comments"]]
    has_next: bool
    headlines: list[Headline]
    samples: list[Sample]


class Found(BaseModel):
    """A finished analysis."""

    # The page after its redirects, and whether it was read as a browser.
    url: str
    as_browser: bool
    # Read through the signed-in browser (architecture §7.6): its lists'
    # articles take their text from the list, and have no samples.
    via_browser: bool = False
    feeds: list[ProposedFeed]
    # Other pages of the site that may list articles.
    other: list[str]
    tokens: int
    # USD; null when a call's cost is unknown.
    cost: float | None
    model: str
    prompt_hash: str


async def analyze(
    state: State,
    url: str,
    confirmed: bool,
    on_step: Callable[[Step], None],
    via_browser: bool = False,
) -> Found | Confirm:
    """Analyzes the page at `url`, through the signed-in browser when
    `via_browser`: what it found, or the prompt's size when it is long and
    not `confirmed`, before any call. Raises Problem."""
    db = state.db.writer
    target, setting = read_target(db, state.secrets, FEED_DISCOVERY.model)
    on_step("fetching")
    if via_browser:
        fetched = await _browser_page(state, url, on_step)
    else:
        fetched = await _page(state.fetcher, url)
    address = shown_address(fetched.url)
    extra = setting.extra_instructions
    room = FEED_DISCOVERY.room(
        address=address,
        extra_instructions=extra,
        max_input_tokens=setting.max_input_tokens,
    )
    tree, outline = await on_parsing_thread(_outline, fetched, room, via_browser)
    prompt = FEED_DISCOVERY.prompt(
        address=address, outline=outline.text, extra_instructions=extra
    )
    size = sized(setting, math.ceil(prompt.tokens * _ratio(db, target)))
    if not confirmed and asks(size):
        return size
    on_step("analyzing")
    used: list[Usage] = []

    async def answered(messages: Sequence[Mapping[str, str]]) -> tuple[str, Checked]:
        output = await _answer(state, target, messages, used)
        found = FEED_DISCOVERY.parse(output)
        return output, await on_parsing_thread(
            checked, found, tree, fetched.url, outline.links
        )

    output, found = await answered([{"role": "user", "content": prompt.text}])
    _learn(db, target, prompt.tokens, used[0])
    if found.problems and not found.feeds:
        # Once: its answer is the last, unless it finds nothing where the
        # first found part of a list.
        again = FEED_DISCOVERY.repair(prompt, output, found.problems)
        first = found
        _, found = await answered(again)
        # Nothing whole: the repair's partial lists, or else the first's.
        short = next((c for c in (found, first) if c.short), None)
        if not found.feeds and short is not None:
            found = replace(short, feeds=short.short, problems=())
    same_as = await on_parsing_thread(
        sources_of, found.feeds, page_rules(db, fetched.url), tree, fetched.url
    )
    feeds = [
        (await _proposed(state.fetcher, feed, fetched, via_browser)).model_copy(
            update={"same_as": list(same)}
        )
        for feed, same in zip(found.feeds, same_as, strict=True)
    ]
    costs = [usage.cost for usage in used]
    return Found(
        url=fetched.url,
        as_browser=fetched.as_browser,
        via_browser=via_browser,
        feeds=feeds,
        other=list(found.other),
        tokens=sum(usage.tokens_in + usage.tokens_out for usage in used),
        cost=None if None in costs else sum(c for c in costs if c is not None),
        model=_model(used, setting),
        prompt_hash=prompts.prompt_hash(FEED_DISCOVERY.template, extra),
    )


def shown(found: Found) -> Found:
    """The analysis as the API answers it: its addresses without what an
    address may hold of a password or a key, which the stored one keeps to
    fetch the page again."""
    feeds = [
        feed.model_copy(
            update={
                "headlines": [
                    h.model_copy(update={"url": mask_url(h.url)})
                    for h in feed.headlines
                ],
                "samples": [
                    s.model_copy(update={"url": mask_url(s.url)}) for s in feed.samples
                ],
            }
        )
        for feed in found.feeds
    ]
    return found.model_copy(
        update={
            "url": mask_url(found.url),
            "feeds": feeds,
            "other": [mask_url(url) for url in found.other],
        }
    )


def feed_id(url: str, rules: Rules) -> str:
    """Names a proposed list by what it is, never by its place, which
    changes as lists leave: a stale Add can't reach another list."""
    named = json.dumps([url, _written(rules)], sort_keys=True)
    return hashlib.sha256(named.encode()).hexdigest()[:16]


def _model(used: Sequence[Usage], setting: ModelSetting) -> str:
    return used[-1].model or setting.model or ""


async def _page(fetcher: Fetcher, url: str) -> Fetched:
    """The page, as a saved page is fetched. Raises Problem."""
    try:
        fetched = await fetcher.fetch(url, Purpose.PAGE, or_browser=REFUSED, retry=True)
    except UnsupportedContentType as error:
        raise _not_a_page() from error
    except FetchError as error:
        raise _unreachable(f"The page couldn't be fetched: {error}") from error
    if answer_blocked(fetched.status, fetched.headers) == "challenge":
        raise _refused()
    if fetched.status == 401 and "www-authenticate" in fetched.headers:
        raise _needs_sign_in()
    if fetched.status in (401, 403):
        # A bot wall (DataDome) answers 401 too, without asking how to sign
        # in, as HTTP has a 401 do.
        raise _refused()
    if not 200 <= fetched.status < 300:
        raise _unreachable(f"The page answered with HTTP {fetched.status}.")
    if fetched.pdf:
        raise _not_a_page()
    return fetched


async def _browser_page(
    state: State, url: str, on_step: Callable[[Step], None]
) -> Fetched:
    """The page as the signed-in browser shows it, once its links stop
    growing in number: a list's rest can come by script after its first
    items. The step is `waiting` while a sign-in or another read holds the
    browser. Raises Problem."""
    if state.browser.availability is not Availability.READY:
        raise Problem(
            503, "browser_unreachable", "The signed-in browser isn't reachable."
        )
    try:
        # A sign-in holds the browser 15 minutes at most.
        return await read_page(
            state.browser,
            state.db.writer,
            url,
            _links,
            max_wait=SIGN_IN_LIMIT.total_seconds(),
            on_wait=lambda waits: on_step("waiting" if waits else "fetching"),
        )
    except FetchError as error:
        raise _unreachable(f"The page couldn't be read: {error}") from error
    except BrowserError as error:
        if error.code == "busy":
            raise Problem(
                409, "browser_busy", "A sign-in is open in the browser."
            ) from error
        if error.code == "too large":
            raise Problem(422, "page_too_large", str(error)) from error
        raise Problem(
            503, "browser_unreachable", "The signed-in browser didn't answer."
        ) from error


async def _links(page: bytes) -> int:
    return await on_parsing_thread(_count_links, page)


def _count_links(page: bytes) -> int:
    """How many links the page as shown so far holds."""
    tree = load_html(page)
    return 0 if tree is None else sum(1 for a in tree.iter("a") if a.get("href"))


def _unreachable(detail: str) -> Problem:
    return Problem(502, "source_unreachable", detail)


def _refused() -> Problem:
    return Problem(502, "source_refused", "This site doesn't allow feed readers.")


def _not_a_page() -> Problem:
    return Problem(422, "not_a_page", "This address isn't a web page.")


def _needs_sign_in(via_browser: bool = False) -> Problem:
    if via_browser:
        return Problem(
            422,
            "needs_sign_in",
            "This page asks to sign in, in the signed-in browser too.",
        )
    return Problem(
        422,
        "needs_sign_in",
        "This page asks to sign in. Feedora reads public pages only.",
    )


def _outline(
    fetched: Fetched, room: int, via_browser: bool = False
) -> tuple[HtmlElement, Skeleton]:
    """The parsed page and its skeleton, on the parsing thread."""
    tree = load_html(fetched.body)
    if tree is None:
        raise _not_a_page()
    # A redirect to a login page, whose footer may pass the link check.
    if login_address(fetched.url) and asks_for_a_password(tree):
        raise _needs_sign_in(via_browser)
    try:
        return tree, skeleton(tree, fetched.url, room, from_main=via_browser)
    except PageTooLarge as error:
        raise Problem(422, "page_too_large", str(error)) from error
    except NeedsBrowser as error:
        # A page with too few links that asks for a password is a login page.
        # Beside a list, a password field is a login box, and the page public.
        if asks_for_a_password(tree):
            raise _needs_sign_in(via_browser) from error
        # Only the browser can tell: a fetch that says so may still pass there.
        if challenge_page(tree) or (via_browser and says_blocked(tree)):
            raise _refused() from error
        if via_browser:
            raise Problem(
                422,
                "page_needs_browser",
                "The page holds no list of links, even in the signed-in browser.",
            ) from error
        raise Problem(
            422,
            "page_needs_browser",
            "The page as fetched holds no list of links: it is built in the"
            " browser, which Feedora can't do.",
        ) from error


# The bounds of a model's learned ratio: a provider's odd usage figure never
# makes a prompt look free, nor many times its size.
RATIOS = (0.1, 2.0)


def _ratio(db: sqlite3.Connection, target: Target) -> float:
    """The model's billed input tokens over the estimate on its last
    analysis: 1 until one was reported."""
    row = db.execute(
        "SELECT ratio FROM discovery_ratios WHERE provider_id = ? AND model = ?",
        (target.provider_id, target.model),
    ).fetchone()
    return 1.0 if row is None else row[0]


def _learn(
    db: sqlite3.Connection, target: Target, estimated: int, usage: Usage
) -> None:
    """Stores the model's ratio, from a call whose input tokens the
    provider reported."""
    if not usage.reported or usage.tokens_in <= 0 or estimated <= 0:
        return
    low, high = RATIOS
    ratio = min(max(usage.tokens_in / estimated, low), high)
    db.execute(
        "INSERT INTO discovery_ratios (provider_id, model, ratio, updated_at)"
        " VALUES (?, ?, ?, ?) ON CONFLICT (provider_id, model) DO UPDATE SET"
        " ratio = excluded.ratio, updated_at = excluded.updated_at",
        (target.provider_id, target.model, ratio, db_time(datetime.now(UTC))),
    )


async def _answer(
    state: State,
    target: Target,
    messages: Sequence[Mapping[str, str]],
    used: list[Usage],
) -> str:
    usage = Usage()
    used.append(usage)
    parts = []
    async with aclosing(
        call(
            state.ai_client,
            state.db.writer,
            FEED_DISCOVERY,
            target,
            messages,
            usage=usage,
        )
    ) as deltas:
        async for delta in deltas:
            parts.append(delta)
    return "".join(parts)


async def _proposed(
    fetcher: Fetcher, feed: Feed, page: Fetched, via_browser: bool
) -> ProposedFeed:
    entries = feed.listing.entries
    # Through the browser, the articles' pages are never fetched: their text
    # is the list's.
    samples: list[Sample] = []
    if not via_browser:
        samples = await asyncio.gather(
            *(_sample(fetcher, entry, page) for entry in entries[:SAMPLES])
        )
    return ProposedFeed(
        id=feed_id(page.url, feed.rules),
        name=feed.name,
        pattern=feed.pattern,
        rules=_written(feed.rules),
        count=len(entries),
        untitled=sum(1 for e in entries if e.title == untitled(None, e.url)),
        fields=[
            name
            for name, has in (
                ("date", lambda e: e.published_at is not None),
                ("author", lambda e: e.author is not None),
                ("summary", lambda e: e.content is not None),
                ("comments", lambda e: e.comments_url is not None),
            )
            if any(has(entry) for entry in entries)
        ],
        has_next=feed.listing.next_url is not None,
        headlines=[
            Headline(title=e.title, url=e.url, published_at=e.published_at)
            for e in entries[:HEADLINES]
        ],
        samples=list(samples),
    )


def _written(found: Rules) -> dict[str, str]:
    values = ((field.name, getattr(found, field.name)) for field in fields(found))
    return {name: value for name, value in values if value is not None}


async def _sample(fetcher: Fetcher, entry: Entry, listing: Fetched) -> Sample:
    # As the extract loop would: as a browser only on the listing's own site.
    as_browser = listing.as_browser and same_site(entry.url, listing.url)
    page = await fetch_page(fetcher, 0, entry.url, as_browser)
    content: Literal["page", "none", "paywall"] = "none"
    length = None
    if page is not None and page.markdown:
        content, length = "page", len(page.markdown)
    if page is not None and page.blocked == "paywall":
        content = "paywall"
    return Sample(title=entry.title, url=entry.url, content=content, length=length)
