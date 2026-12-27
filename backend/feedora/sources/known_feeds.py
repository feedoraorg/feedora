# SPDX-License-Identifier: AGPL-3.0-only

"""The feeds some sites keep at documented addresses their pages don't link to.

A GitHub repository's page links no feed, yet `releases.atom` is always there;
an arXiv list, a Stack Exchange or Medium tag, a Lemmy or Discourse category and
a Steam game have such feeds too.
Each rule maps a page's address to such feed addresses. They are only guesses:
the RSS kind fetches each one and keeps it only if it parses as a feed, so a
rule a site stops following falls back to the usual guessed paths.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_GITHUB = ("github.com", "www.github.com")
_ARXIV = ("arxiv.org", "www.arxiv.org", "export.arxiv.org")
_MEDIUM = ("medium.com", "www.medium.com")
_STEAM = ("store.steampowered.com",)
_REDDIT = (
    "reddit.com",
    "www.reddit.com",
    "old.reddit.com",
    "new.reddit.com",
    "np.reddit.com",
)
# A GitHub user, organization or repository name: ASCII letters, digits, `-`,
# `_` and `.`.
_NAME = r"[A-Za-z0-9_.-]{1,100}"
_GITHUB_USER = re.compile(rf"/({_NAME})/?")
# A repository, any page in it after its name.
_GITHUB_REPO = re.compile(rf"/({_NAME})/({_NAME})(?:/.*)?")
# An arXiv category: `cs.AI`, `math.CO`, `astro-ph`, `hep-th`.
_ARXIV_LIST = re.compile(
    r"/(?:list|archive)/([A-Za-z-]{1,30}(?:\.[A-Za-z-]{1,30})?)(?:/.*)?"
)
# Stack Exchange's tag pages, on any of its sites.
_TAGGED = re.compile(r"/questions/tagged/([^/]{1,200})/?")
_MEDIUM_TAG = re.compile(r"/tag/([^/]{1,200})(?:/.*)?")
# A Lemmy community (`/c/technology`, `/c/rust@programming.dev`), or a
# Discourse category, with any id or page after it (`/c/users/7`).
_COMMUNITY = re.compile(r"/c/([^/]{1,200})/?")
_CATEGORY = re.compile(r"/c/[^?#]{1,500}")
_STEAM_APP = re.compile(r"/(?:news/)?app/([0-9]{1,12})(?:/.*)?")


@dataclass(frozen=True)
class Known:
    """A page's feed addresses, in the order they are tried."""

    urls: tuple[str, ...]
    # Every one of them that parses is offered to pick from: they are
    # different feeds of one page, not one feed's possible addresses.
    every: bool = False
    # The site keeps no feed anywhere: no path is guessed.
    none_guessed: bool = False


NONE = Known(())
NO_FEEDS = Known((), none_guessed=True)


def known_feeds(url: str) -> Known:
    """The documented feed addresses of the page at `url`, if any."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return NONE
    host = (parts.hostname or "").lower()
    path = parts.path
    base = f"{parts.scheme}://{parts.netloc}"
    if host in _GITHUB:
        return _github(path)
    if host in _REDDIT:
        # Reddit's feeds ended on 13 November 2026, and it answers each
        # guessed path with a refusal, soon a 429.
        return NO_FEEDS
    if host in _ARXIV and (category := _ARXIV_LIST.fullmatch(path)):
        return Known((f"https://rss.arxiv.org/rss/{category[1]}",))
    if host in _MEDIUM and (tag := _MEDIUM_TAG.fullmatch(path)):
        return Known((f"https://medium.com/feed/tag/{tag[1]}",))
    if host in _STEAM and (app := _STEAM_APP.fullmatch(path)):
        return Known((f"https://{host}/feeds/news/app/{app[1]}/",))
    # The rules below are shapes of path any site of that software has.
    if tags := _TAGGED.fullmatch(path):
        return Known((f"{base}/feeds/tag/{tags[1]}",))
    if _CATEGORY.fullmatch(path):
        lemmy = (
            (f"{base}/feeds/c/{community[1]}.xml",)
            if (community := _COMMUNITY.fullmatch(path))
            else ()
        )
        return Known((*lemmy, f"{base}{path.rstrip('/')}.rss"))
    return NONE


def _github(path: str) -> Known:
    """A repository's releases, tags and commits (its default branch); a user's
    public activity."""
    if user := _GITHUB_USER.fullmatch(path):
        return Known((f"https://github.com/{user[1]}.atom",))
    if repo := _GITHUB_REPO.fullmatch(path):
        owner, name = repo[1], repo[2].removesuffix(".git")
        if not name:
            return NONE
        base = f"https://github.com/{owner}/{name}"
        return Known(
            (f"{base}/releases.atom", f"{base}/tags.atom", f"{base}/commits.atom"),
            every=True,
        )
    return NONE
