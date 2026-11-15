"""Whether a page is blocked, told from its structure and its answer alone, never
from phrases on it: a subscriber article by its schema.org markup, a bot check by
Cloudflare's `cf-mitigated` header, a region block by a 451. A 401 or 402 is a
refusal like any other: bot blocks answer them, paywalls don't.
"""

import json
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from lxml.html import HtmlElement

Blocked = Literal["paywall", "challenge", "region"]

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
