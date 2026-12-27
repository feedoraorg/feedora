# SPDX-License-Identifier: AGPL-3.0-only

"""Where the page-data kinds find their values in a site's page, as data
(architecture §7.7, Layouts).

A layout is the literal text that starts the page's data and the keys that
lead to each value the parser reads. A site has a list of them, the newest
first, since it may serve an old shape beside a new one: the first that reads
the page is used. A layout holds no address, pattern, HTML or code: what is
requested, how a value becomes an article and its escaping stay in the parser.
"""

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from feedora.core.http import BODY_CAPS, Purpose
from feedora.sources.kinds import PageChanged

MAX_BYTES = BODY_CAPS[Purpose.LAYOUTS]

# How many times a layout's `data` is looked for in a page: many times what a
# page holds, few enough that a text found everywhere costs nothing.
MAX_FOUND = 1000

# Text as it stands in the page, matched as it is. It holds a letter, and
# doesn't end inside an escape of the string that follows it.
Literally = Annotated[
    str,
    Field(
        min_length=3,
        max_length=80,
        pattern=r"^[ -~]*[A-Za-z]([ -~]*[ -\[\]-~])?$",
    ),
]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,60}$")]
# The keys that lead to a value in nested JSON objects.
Keys = Annotated[tuple[Key, ...], Field(min_length=1, max_length=10)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class XLayout(_Strict):
    """An account's page on X."""

    data: Literally
    """What precedes each query's result, a JavaScript string of JSON."""
    account: Keys
    """The account, in a query's result."""
    id: Keys
    handle: Keys
    """The account's handle and name, in it and in a post's `author`."""
    name: Keys
    protected: Keys
    timeline: Keys
    """The list of the timeline's instructions, in the account."""
    post: Keys
    """A post, in an entry of the timeline; what follows is in the post."""
    post_id: Keys
    author: Keys
    created: Keys
    text: Keys
    shown_text: Keys
    links: Keys
    long_text: Keys
    long_text_links: Keys
    language: Keys
    media: Keys
    quoted: Keys


class FacebookLayout(_Strict):
    """A Page's plugin on Facebook."""

    data: Literally
    """What precedes each JSON object the page's scripts pass on."""
    component: Literally
    """The component whose props hold the Page."""
    id: Keys
    name: Keys
    address: Keys
    posts: Keys
    """The list of posts; what follows is in a post."""
    created: Keys
    text: Keys
    shared: Keys
    attachment: Keys
    photo: Keys
    album: Keys
    album_count: Keys
    video_duration: Keys
    link_title: Keys
    link_domain: Keys


class Sites(_Strict):
    x: Annotated[tuple[XLayout, ...], Field(min_length=1, max_length=10)]
    facebook: Annotated[tuple[FacebookLayout, ...], Field(min_length=1, max_length=10)]


class _File(_Strict):
    format: Literal[1]
    sites: Sites


def parse_layouts(content: bytes) -> Sites:
    """A layouts file's content. Raises ValueError for one that is too long
    or doesn't fit, in any part."""
    if len(content) > MAX_BYTES:
        raise ValueError(f"a layouts file is {MAX_BYTES:,} bytes at most")
    return _File.model_validate_json(content).sites


SHIPPED = parse_layouts(Path(__file__).with_name("layouts.json").read_bytes())


# The layouts downloaded since this version (site_fixes.py), while in use.
_downloaded: Sites | None = None


def use_downloaded(sites: Sites | None) -> None:
    global _downloaded
    _downloaded = sites


def x_layouts() -> tuple[XLayout, ...]:
    """The shipped layouts, then the downloaded ones this version lacks: what
    is downloaded never changes how a page they read is read."""
    more = _downloaded.x if _downloaded else ()
    return tuple(dict.fromkeys((*SHIPPED.x, *more)))


def facebook_layouts() -> tuple[FacebookLayout, ...]:
    """As `x_layouts`."""
    more = _downloaded.facebook if _downloaded else ()
    return tuple(dict.fromkeys((*SHIPPED.facebook, *more)))


def first_that_reads[L, T](layouts: Iterable[L], read: Callable[[L], T]) -> T:
    """What `read` gives with the first layout that fits the page. Raises
    PageChanged when none does, as the first said it."""
    changed: PageChanged | None = None
    for layout in layouts:
        try:
            return read(layout)
        except PageChanged as error:
            changed = changed or error
    raise changed or PageChanged("no layout to read the page with")
