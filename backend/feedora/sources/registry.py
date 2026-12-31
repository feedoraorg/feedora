# SPDX-License-Identifier: AGPL-3.0-only

"""The source kinds, and which one a pasted URL is for."""

import json
import sqlite3
from urllib.parse import urlsplit

from feedora.ai import thread_sites
from feedora.ai.thread_sites import thread_at
from feedora.core.problems import Problem
from feedora.sources.facebook import FACEBOOK
from feedora.sources.hn import HN
from feedora.sources.kinds import IsThread, SiteTurnedOff, SourceKind, UnsupportedUrl
from feedora.sources.mail import MAIL
from feedora.sources.rss import RSS
from feedora.sources.web import WEB
from feedora.sources.x import X_KIND
from feedora.sources.youtube import YOUTUBE

# Asked in order: RSS accepts any web address, so the kinds with their own sites
# come first.
KINDS: tuple[SourceKind, ...] = (HN, YOUTUBE, X_KIND, FACEBOOK, MAIL, RSS)
# By `sources.kind`: those, and the kind no pasted URL gives.
BY_NAME: dict[str, SourceKind] = {kind.name: kind for kind in (*KINDS, WEB)}
SUPPORTED = "Paste the address of a feed, a website or an account."


def kind_for(url: str) -> SourceKind:
    """The kind a pasted URL is for. Raises UnsupportedUrl, and IsThread for
    a discussion thread, such as an HN item page: one thread is no feed, and
    its site's page would only lead to the site's own feed. It can be saved
    as an article instead. Raises NoPost for a thread address without one,
    which can't be saved either. Raises SiteTurnedOff for the address of a
    site this version turned off."""
    try:
        urlsplit(url)
    except ValueError:  # such as a broken IPv6 address
        raise UnsupportedUrl(SUPPORTED) from None
    if (site := _site_turned_off(url)) is not None:
        raise SiteTurnedOff(turned_off(site))
    # A thread is no source even on a site turned off.
    if (thread := thread_at(url, turned_off_too=True)) is not None:
        raise IsThread(
            f"This is a discussion on {thread[0].name}, not a feed: save its post"
            " as an article."
        )
    for kind in KINDS:
        if kind.accepts(url):
            if not kind.enabled:
                raise SiteTurnedOff(turned_off(kind.site))
            return kind
    raise UnsupportedUrl(SUPPORTED)


def turned_off(site: str) -> str:
    return (
        f"This version of Feedora turned off {site}: its addresses can't be"
        " added, and its sources keep their articles."
    )


def _site_turned_off(url: str) -> str | None:
    """The name of the turned-off site whose pages `url` is one of, for a site
    without a kind of its own, such as Reddit."""
    return next(
        (s.name for s in thread_sites.SITES if not s.enabled and s.owns(url)), None
    )


def turned_off_at(url: str) -> str | None:
    """The name of the site `url` is on, if this version turned it off."""
    if (site := _site_turned_off(url)) is not None:
        return site
    kind = next((kind for kind in KINDS if kind.accepts(url)), None)
    return kind.site if kind is not None and not kind.enabled else None


def refuse_turned_off(url: str) -> None:
    """Raises the problem of an address on a site this version turned off: one
    given, or the one it redirected to."""
    if (site := turned_off_at(url)) is not None:
        raise Problem(422, "site_turned_off", turned_off(site))


def is_turned_off(kind_name: str, url: str) -> bool:
    """Whether this version turned off the site of a source of this kind."""
    kind = BY_NAME.get(kind_name)
    # A page read with rules may be on a site that has a kind of its own, such
    # as a Facebook group.
    return kind is not None and (not kind.enabled or turned_off_at(url) is not None)


def turned_off_sources(db: sqlite3.Connection) -> str:
    """The ids of the sources of the sites this version turned off, which are
    never due, as the JSON list a query reads with `json_each(?)`."""
    if all(kind.enabled for kind in BY_NAME.values()) and all(
        site.enabled for site in thread_sites.SITES
    ):
        return "[]"
    rows = db.execute("SELECT id, kind, url FROM sources")
    return json.dumps([id for id, kind, url in rows if is_turned_off(kind, url)])
