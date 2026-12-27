# SPDX-License-Identifier: AGPL-3.0-only

"""Layouts: what a file of them may hold, and which one reads a page
(architecture §7.7). What each site's own read is in test_site_fixtures.py."""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from feedora.sources import facebook, layouts, x
from feedora.sources.kinds import Feed, PageChanged
from feedora.sources.layouts import MAX_BYTES, SHIPPED, first_that_reads, parse_layouts
from feedora.sources.registry import BY_NAME
from feedora.sources.sites import json_at

FIXTURES = Path(__file__).parent / "fixtures"
FILE = json.loads(Path(layouts.__file__).with_name("layouts.json").read_text())


def changed(site: str, **fields: Any) -> bytes:
    """The shipped file with these fields of the site's first layout."""
    file = copy.deepcopy(FILE)
    file["sites"][site][0].update(fields)
    return json.dumps(file).encode()


def test_a_layout_with_other_keys_is_read():
    keys = ["data", "user", "result"]

    assert parse_layouts(changed("x", account=keys)).x[0].account == tuple(keys)


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"[]",
        b"<html></html>",
        json.dumps({**FILE, "format": 2}).encode(),
        json.dumps({**FILE, "code": "1"}).encode(),
        json.dumps({**FILE, "sites": {"x": FILE["sites"]["x"]}}).encode(),
        json.dumps({**FILE, "sites": {**FILE["sites"], "x": []}}).encode(),
        # A field no parser knows, a missing one, one of another type.
        changed("x", url=["a"]),
        changed("x", handle=None),
        changed("x", handle="core"),
        changed("x", handle=[]),
        # A key is a name: no address, markup or pattern.
        changed("x", handle=["https://e.com"]),
        changed("facebook", posts=["<script>"]),
        changed("facebook", posts=["a.*"]),
        # Text that would match nearly anything, or runs over lines.
        changed("facebook", data="("),
        changed("facebook", data="((("),
        changed("x", data='value:"\\'),
        changed("facebook", data="s.handle(\n"),
        changed("facebook", component="é" * 10),
        changed("facebook", component="a" * 81),
        json.dumps(FILE).encode() + b" " * MAX_BYTES,
    ],
)
def test_a_file_that_does_not_fit_is_refused_whole(content):
    with pytest.raises(ValueError):
        parse_layouts(content)


def test_literal_text_is_no_pattern():
    layout = SHIPPED.x[0].model_copy(update={"data": "kind:.,value:"})

    assert list(x._results(layout, 'kind:0,value:"{}"')) == []
    assert list(x._results(layout, 'kind:.,value:"{}"')) == [{}]


def test_the_first_layout_that_reads_the_page_is_used():
    asked = []

    def read(layout: str) -> str:
        asked.append(layout)
        if layout == "new":
            raise PageChanged("not new")
        return layout

    assert first_that_reads(("new", "old", "older"), read) == "old"
    assert asked == ["new", "old"]
    with pytest.raises(PageChanged, match="not new"):
        first_that_reads(("new",), read)


def paths(value: Any, *start: str) -> dict[str, tuple[str, ...]]:
    """The keys to one value of each type in nested JSON objects."""
    found = {type(value).__name__: start} if start else {}
    if isinstance(value, dict):
        for key, inner in value.items():
            found = {**paths(inner, *start, key), **found}
    return found


@pytest.mark.parametrize("site", ["x", "facebook"])
def test_a_layout_that_points_anywhere_gives_a_feed_or_a_change(site):
    page, read = {
        "x": ("x/item-content", x._read_with),
        "facebook": ("facebook/page", facebook._read_with),
    }[site]
    text = (FIXTURES / f"{page}.html").read_text(encoding="utf-8")
    [layout, *_] = getattr(SHIPPED, site)
    if site == "x":
        user: dict[str, Any] = {}
        for result in x._results(layout, text):
            x._merge(user, json_at(result, *layout.account) or {})
        items = list(x._items(layout, json_at(user, *layout.timeline)))
        values = [user, *items]
    else:
        props = facebook._props(layout, text)
        assert props is not None
        values = [props, *json_at(props, *layout.posts)]
    anywhere = {keys for value in values for keys in paths(value).values()}
    assert len(anywhere) > 5

    for field, now in layout.model_dump().items():
        if isinstance(now, str):
            continue
        for keys in anywhere:
            try:
                feed = read(layout.model_copy(update={field: keys}), text)
            except PageChanged:
                continue
            if isinstance(feed, Feed):
                kind = BY_NAME[site]
                assert kind.source_key(feed.url)
                for entry in feed.entries:
                    assert re.fullmatch(r"[\w:/.?=&-]+", entry.guid + entry.url)
