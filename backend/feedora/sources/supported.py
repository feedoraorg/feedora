# SPDX-License-Identifier: AGPL-3.0-only

"""What a source can be, described once (architecture §7.7, Supported sites):
the rows of the Supported sites dialog, the site a refused address names, and
the addresses `feedora check-sites` asks.

What can be added from each site and its limit are the frontend's strings
`site.<id>.add` and `site.<id>.limit`; the full reference is the documentation.
"""

from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from feedora.sources.kinds import FetchedKind
from feedora.sources.registry import is_turned_off

router = APIRouter(prefix="/sources")

SiteId = Literal[
    "feeds",
    "web",
    "youtube",
    "hn",
    "google_news",
    "github",
    "known_feeds",
    "x",
    "facebook",
    "reddit",
    "signed_in",
    "mail",
]
# The dialog's groups: read whatever the site, read in a way of its own, the
# same from data the site doesn't document, read through the signed-in browser,
# and the reader's own mailbox.
Group = Literal["any", "direct", "best_effort", "browser", "mailbox"]


@dataclass(frozen=True)
class SupportedSite:
    id: SiteId
    name: str
    """Its name, for a brand; the English one of `site.<id>.name` otherwise."""
    group: Group
    kind: FetchedKind
    """The kind of its sources."""
    example: str
    """An address of it, as the reader would paste it."""
    docs: str
    """Its page in the documentation, with its section."""
    probe: str | None = None
    """A public address it always serves, asked by `check-sites`."""


# In the dialog's order, group by group.
SITES: tuple[SupportedSite, ...] = (
    SupportedSite(
        "feeds",
        "Feeds and podcasts",
        "any",
        "rss",
        "example.com/feed.xml",
        "supported-sites/#feeds-and-podcasts",
    ),
    SupportedSite(
        "web",
        "Pages without a feed",
        "any",
        "web",
        "example.com/news",
        "supported-sites/#pages-without-a-feed",
    ),
    SupportedSite(
        "youtube",
        "YouTube",
        "direct",
        "youtube",
        "youtube.com/@name",
        "supported-sites/#youtube",
        probe="https://www.youtube.com/@NASA",
    ),
    SupportedSite(
        "hn",
        "Hacker News",
        "direct",
        "hn",
        "news.ycombinator.com/best",
        "supported-sites/#hacker-news",
        probe="https://news.ycombinator.com/",
    ),
    SupportedSite(
        "google_news",
        "Google News",
        "direct",
        "rss",
        "news.google.com/search?q=space",
        "supported-sites/#google-news",
        probe="https://news.google.com/search?q=science&hl=en-US",
    ),
    SupportedSite(
        "github",
        "GitHub",
        "direct",
        "rss",
        "github.com/owner/repository",
        "supported-sites/#github",
        probe="https://github.com/python/cpython",
    ),
    SupportedSite(
        "known_feeds",
        "arXiv, Stack Exchange, Medium, Steam, Lemmy, Discourse",
        "direct",
        "rss",
        "arxiv.org/list/cs.AI/recent",
        "supported-sites/#other-sites-with-known-feeds",
    ),
    SupportedSite(
        "x",
        "X",
        "best_effort",
        "x",
        "x.com/name",
        "supported-sites/#x",
        probe="https://x.com/NASA",
    ),
    SupportedSite(
        "facebook",
        "Facebook",
        "best_effort",
        "facebook",
        "facebook.com/name",
        "supported-sites/#facebook",
        probe="https://www.facebook.com/NASA",
    ),
    SupportedSite(
        "reddit",
        "Reddit",
        "browser",
        "web",
        "reddit.com/r/name",
        "supported-sites/#reddit",
    ),
    SupportedSite(
        "signed_in",
        "Sites that need a sign-in",
        "browser",
        "web",
        "example.com/members",
        "signed-in-browser/",
    ),
    SupportedSite(
        "mail",
        "Email newsletters",
        "mailbox",
        "mail",
        "imaps://user:password@imap.example.com/Folder",
        "email-newsletters/",
    ),
)
# The sites with a kind of their own, by it: the others share `rss` or `web`.
_OWN_KIND: dict[str, SiteId] = {
    site.kind: site.id for site in SITES if site.kind not in ("rss", "web")
}


def site_of_kind(kind: FetchedKind) -> SiteId | None:
    """The site whose sources alone are of `kind`, if one's are."""
    return _OWN_KIND.get(kind)


class SupportedSiteRow(BaseModel):
    id: SiteId
    name: str
    group: Group
    kind: FetchedKind
    example: str
    docs: str
    # Whether this version turned the site off (architecture §7.7).
    turned_off: bool


@router.get("/supported")
def list_supported() -> list[SupportedSiteRow]:
    return [
        SupportedSiteRow(
            id=site.id,
            name=site.name,
            group=site.group,
            kind=site.kind,
            example=site.example,
            docs=site.docs,
            turned_off=is_turned_off(site.kind, f"https://{site.example}"),
        )
        for site in SITES
    ]
