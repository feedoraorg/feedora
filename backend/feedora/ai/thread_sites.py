# SPDX-License-Identifier: AGPL-3.0-only

"""The discussion sites (architecture §7.7, §11.5), and which one a link is a
thread on. A site is a `Site` of `ai/threads.py` in a module of its own;
another one is added here, and nothing else changes."""

import sqlite3

from feedora.ai import hn_threads, reddit
from feedora.ai.threads import Site
from feedora.core.site_switches import TURNED_OFF

SITES: tuple[Site, ...] = (
    Site(
        "Hacker News",
        hn_threads.thread,
        hn_threads.is_thread_address,
        hn_threads.fetch,
        hn_threads.post,
    ),
    Site(
        "Reddit",
        reddit.thread,
        reddit.is_thread_address,
        reddit.fetch,
        reddit.post,
        enabled="Reddit" not in TURNED_OFF,
        owns=reddit.on_reddit,
    ),
)
"""The discussion sites, tried in this order on each comments link."""


def turned_on() -> tuple[Site, ...]:
    """The sites this version reads: a turned-off one's links are no thread."""
    return tuple(site for site in SITES if site.enabled)


class NoPost(Exception):
    """A discussion site has no post at this address. The message can be shown
    to the user."""


def thread_at(url: str, turned_off_too: bool = False) -> tuple[Site, str] | None:
    """The discussion site and thread a link is, if it is one, on a site this
    version reads, or on any with `turned_off_too`. Raises NoPost for one of
    a site's thread addresses that names no thread, such as `item?id=abc`: it
    is no page of its own either."""
    for site in SITES if turned_off_too else turned_on():
        if (key := site.thread(url)) is not None:
            return site, key
        if site.is_thread_address(url):
            raise NoPost(f"This {site.name} address names no post.")
    return None


def threads_of(db: sqlite3.Connection, item_id: int) -> list[tuple[Site, str]]:
    """The discussion threads of the article's appearances, each once, in the
    order it was seen in them: from any source whose comments link is a
    thread on a known site; then the article itself, when its address is one
    and an appearance has no comments link (`discussion_link`)."""
    threads: list[tuple[Site, str]] = []
    rows = db.execute(
        "SELECT a.comments_url, i.url FROM item_sources a"
        " JOIN items i ON i.id = a.item_id WHERE a.item_id = ?"
        " ORDER BY a.first_seen_at, a.source_id",
        (item_id,),
    ).fetchall()
    links = [url for url, _ in rows if url is not None]
    if len(links) < len(rows):
        links.append(rows[0][1])
    for url in links:
        for site in turned_on():
            key = site.thread(url)
            if key is not None and (site, key) not in threads:
                threads.append((site, key))
    return threads


def discussion_link(comments_url: str | None, url: str) -> str | None:
    """An appearance's discussion: its comments link, else the article's own
    address when that is a thread on a known site, as a subreddit's post is,
    read from its feed or from a list whose rules give no comments link."""
    if comments_url is not None or site_of(url) is None:
        return comments_url
    return url


def site_of(url: str) -> str | None:
    """The name of the discussion site a comments link is a thread on, if
    any."""
    return next(
        (site.name for site in turned_on() if site.thread(url) is not None), None
    )
