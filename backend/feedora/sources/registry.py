"""The source kinds, and which one a pasted URL is for."""

from feedora.sources.hn import HN
from feedora.sources.kinds import SourceKind, UnsupportedUrl
from feedora.sources.rss import RSS

# Asked in order: RSS accepts any web address, so the kinds with their own sites
# come first.
KINDS: tuple[SourceKind, ...] = (HN, RSS)
# By `sources.kind`.
BY_NAME = {kind.name: kind for kind in KINDS}
SUPPORTED = (
    "Paste the address of an RSS or Atom feed, a web page that links to one, or "
    "a Hacker News page."
)


def kind_for(url: str) -> SourceKind:
    """The kind a pasted URL is for. Raises UnsupportedUrl."""
    for kind in KINDS:
        if kind.accepts(url):
            return kind
    raise UnsupportedUrl(SUPPORTED)
