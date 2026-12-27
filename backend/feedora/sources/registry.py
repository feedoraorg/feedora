# SPDX-License-Identifier: AGPL-3.0-only

"""The source kinds, and which one a pasted URL is for."""

import json
from urllib.parse import urlsplit

from feedora.ai.thread_sites import thread_at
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
    # A thread is no source even on a site turned off.
    if (thread := thread_at(url, turned_off_too=True)) is not None:
        raise IsThread(
            f"This is a discussion on {thread[0].name}, not a feed: save its post"
            " as an article."
        )
    for kind in KINDS:
        if kind.accepts(url):
            if not kind.enabled:
                raise SiteTurnedOff(turned_off(kind))
            return kind
    raise UnsupportedUrl(SUPPORTED)


def turned_off(kind: SourceKind) -> str:
    return (
        f"This version of Feedora turned off {kind.site}: its addresses can't be"
        " added, and its sources keep their articles."
    )


def turned_off_kinds() -> str:
    """The `sources.kind` of the sites this version turned off, whose sources
    are never due, as the JSON list a query reads with `json_each(?)`."""
    return json.dumps([name for name, kind in BY_NAME.items() if not kind.enabled])
