"""Whether a page is blocked, told from its structure and its answer alone, never
from phrases on it: a subscriber article by its schema.org markup or a 401 or
402, a bot check by Cloudflare's `cf-mitigated` header, a region block by a 451.
"""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from lxml.html import HtmlElement

Blocked = Literal["paywall", "challenge", "region"]

# A gated part holding this much text, in characters, is in the page whole: a
# paywall that only hides it, or a metered one. trafilatura's own minimum.
MIN_GATED_CHARS = 250
# The selectors Google's markup allows for a gated part: classes only.
_CLASS = re.compile(r"\s*\.(-?[_a-zA-Z][\w-]*)\s*")
# The gated parts' classes looked for, at most: a page names one or two, and
# a page naming thousands would hold the parsing thread.
MAX_GATED_CLASSES = 8
# How deep JSON-LD objects are looked for: a list of them, an `@graph`, and a
# `hasPart` list. Deeper nesting is no article's.
MAX_DEPTH = 3


def answer_blocked(status: int, headers: Mapping[str, str]) -> Blocked | None:
    """What an answer says of the page, whatever its body."""
    if headers.get("cf-mitigated", "").strip().lower() == "challenge":
        return "challenge"
    if status in (401, 402):
        return "paywall"
    if status == 451:
        return "region"
    return None


def declared_paywall(tree: HtmlElement) -> bool:
    """Whether the page declares its article not free, schema.org's
    `isAccessibleForFree` false in JSON-LD or microdata, and doesn't hold the
    gated part its `hasPart` names. Read before extraction changes the tree."""
    for work in _json_ld(tree):
        if _is_false(work.get("isAccessibleForFree")):
            return not _holds_gated_part(tree, work.get("hasPart"))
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


def _holds_gated_part(tree: HtmlElement, parts: object) -> bool:
    """Whether an element that a gated part's `.class` selector names holds
    MIN_GATED_CHARS of text or more, the tree walked once."""
    classes = _gated_classes(parts)
    return bool(classes) and any(
        not classes.isdisjoint(element.classes)
        and len(element.text_content().strip()) >= MIN_GATED_CHARS
        for element in tree.iter()
        if isinstance(element, HtmlElement) and element.get("class")
    )


def _gated_classes(parts: object) -> set[str]:
    classes: set[str] = set()
    for part in _objects(parts):
        selector = part.get("cssSelector")
        if not _is_false(part.get("isAccessibleForFree")) or not isinstance(
            selector, str
        ):
            continue
        for name in selector.split(","):
            if match := _CLASS.fullmatch(name):
                classes.add(match[1])
                if len(classes) == MAX_GATED_CLASSES:
                    return classes
    return classes
