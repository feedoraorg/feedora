# SPDX-License-Identifier: AGPL-3.0-only

"""Whether a page is blocked, told from its structure and its answer alone, never
from phrases on it: a subscriber article by its schema.org markup, a bot check by
Cloudflare's `cf-mitigated` header or a challenge script on a page without
links nor an article, a region block by a 451. A 401 or 402 is a
refusal like any other: bot blocks answer them, paywalls don't.
"""

import json
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from lxml.html import HtmlElement

Blocked = Literal["paywall", "challenge", "region"]

# The scripts of bot checks that answer 200 with a page of their own: Fastly's,
# Cloudflare's and DataDome's. Cloudflare adds its script to ordinary pages too,
# so a page is a bot check only with fewer links than any list has.
CHALLENGE_SCRIPTS = ("/_fs-ch-", "/cdn-cgi/challenge-platform/", "captcha-delivery.com")
CHALLENGE_LINKS = 5
# Fastly's check names its script in an inline one, which no ordinary page does.
# Cloudflare's inline script is on ordinary pages, so it tells nothing.
INLINE_CHALLENGE = "/_fs-ch-"

# How deep JSON-LD objects are looked for: a script's object or list of them,
# and the `@graph` of its object. Deeper nesting is no article's.
MAX_DEPTH = 3


def answer_blocked(status: int, headers: Mapping[str, str]) -> Blocked | None:
    """What an answer says of the page, whatever its body."""
    if headers.get("cf-mitigated", "").strip().lower() == "challenge":
        return "challenge"
    if status == 451:
        return "region"
    return None


def challenge_page(tree: HtmlElement) -> bool:
    """Whether the page is a bot check of its own: it loads a challenge script
    and holds fewer than `CHALLENGE_LINKS` links."""
    loads = any(
        marker in (script.get("src") or "")
        for script in tree.iter("script")
        for marker in CHALLENGE_SCRIPTS
    )
    return (loads or loads_inline_challenge(tree)) and _few_links(tree)


def loads_inline_challenge(tree: HtmlElement) -> bool:
    """Whether an inline script loads a check's script: the page is the check,
    however long its own words are."""
    return any(
        INLINE_CHALLENGE in (script.text or "") for script in tree.iter("script")
    )


def _few_links(tree: HtmlElement) -> bool:
    links = sum(1 for link in tree.iter("a") if link.get("href"))
    return links < CHALLENGE_LINKS


def declared_article(tree: HtmlElement) -> bool:
    """Whether the page says it is an article, which no bot check does: an
    `<article>`, or `og:type`."""
    return tree.find(".//article") is not None or any(
        (meta.get("property") or meta.get("name") or "").strip().lower() == "og:type"
        and "article" in (meta.get("content") or "").lower()
        for meta in tree.iter("meta")
    )


def declared_paywall(tree: HtmlElement) -> bool:
    """Whether the page declares its article not free, schema.org's
    `isAccessibleForFree` false in JSON-LD or microdata. Its `hasPart` isn't
    read: publishers put the teaser in the part they name as gated, so the
    part's text can't tell a whole article from a cut one. Read before
    extraction changes the tree."""
    for work in _json_ld(tree):
        if _is_false(work.get("isAccessibleForFree")):
            return True
    for element in tree.xpath("//*[@itemprop='isAccessibleForFree']"):
        if _is_false(element.get("content") or element.text_content()):
            return True
    return False


def _json_ld(tree: HtmlElement) -> Iterator[dict[str, Any]]:
    """The page's JSON-LD objects, those of an `@graph` included."""
    for script in tree.iter("script"):
        if (script.get("type") or "").strip().lower() != "application/ld+json":
            continue
        try:
            data = json.loads(script.text or "")
        except (ValueError, RecursionError):
            # Not JSON, or nested past the parser's limit.
            continue
        yield from _objects(data)


def _objects(data: object, depth: int = MAX_DEPTH) -> Iterator[dict[str, Any]]:
    if depth == 0:
        return
    if isinstance(data, list):
        for value in data:
            yield from _objects(value, depth - 1)
    elif isinstance(data, dict):
        yield data
        yield from _objects(data.get("@graph"), depth - 1)


def _is_false(value: object) -> bool:
    return value is False or (
        isinstance(value, str) and value.strip().lower() == "false"
    )
