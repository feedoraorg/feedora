# SPDX-License-Identifier: AGPL-3.0-only

"""What the source kinds of single sites share (architecture §7.7): the test
of an address's host, the one fetch of a site's page with its errors said
the same way, and the reading of untrusted JSON a page holds."""

from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from feedora.core.http import (
    REFUSED,
    REFUSED_AT_FIRST,
    Fetched,
    Fetcher,
    FetchError,
    Purpose,
)
from feedora.sources.kinds import (
    NoFeedFound,
    SourceRefused,
    SourceUnreachable,
    is_web,
)

# 2004, when the oldest of these sites opened, and 2100.
_FIRST_POST = 1_072_915_200
_LAST_POST = 4_102_444_800
# How many times what precedes a page's data is looked for in it: many times
# what a page holds, few enough that a text found everywhere costs nothing.
MAX_FOUND = 1000


def on_hosts(url: str, hosts: Collection[str]) -> bool:
    """Whether `url` is an http(s) address on one of `hosts`, in lower case."""
    return is_web(url) and (urlsplit(url).hostname or "").lower() in hosts


async def fetch_page(
    fetcher: Fetcher,
    url: str,
    headers: Mapping[str, str] | None = None,
    *,
    shown: str | None = None,
    retry: bool = False,
    missing: str | None = None,
) -> Fetched:
    """A site's page, at Preview, asked as a browser when Feedora is refused:
    a failed fetch and an error status raise SourceUnreachable, a refusal
    SourceRefused, and a 404 NoFeedFound with `missing` when it is given. The
    messages name `shown`, the address the user knows, else `url`."""
    shown = shown or url
    try:
        fetched = await fetcher.fetch(
            url, Purpose.PAGE, headers, or_browser=REFUSED_AT_FIRST, retry=retry
        )
    except FetchError as error:
        raise SourceUnreachable(f"Could not fetch {shown}: {error}") from error
    if fetched.status in REFUSED:
        raise SourceRefused(f"{shown} doesn't allow feed readers")
    if fetched.status == 404 and missing is not None:
        raise NoFeedFound(missing)
    if not fetched.ok:
        raise SourceUnreachable(f"{shown} answered {fetched.status}")
    return fetched


def json_at(value: Any, *keys: str) -> Any:
    """The value at `keys` in nested JSON objects, else None."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def has_at(value: Any, *keys: str) -> bool:
    """Whether nested JSON objects hold `keys`, whatever the value, null too."""
    parent = json_at(value, *keys[:-1])
    return isinstance(parent, dict) and keys[-1] in parent


def time_at(value: Any, *keys: str, per_second: int = 1) -> datetime | None:
    """The time at `keys`, in seconds since 1970 or a part of them; None for
    a number no post's time could be, such as a count."""
    number = json_at(value, *keys)
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    if not _FIRST_POST <= number // per_second < _LAST_POST:
        return None
    return datetime.fromtimestamp(number / per_second, UTC)


def string(value: Any) -> str:
    """A JSON string, else an empty one."""
    return value if isinstance(value, str) else ""


def https(value: Any) -> str:
    """An https address from JSON, else an empty one."""
    return value if isinstance(value, str) and value.startswith("https://") else ""
