"""The feeds some sites keep at documented addresses their pages don't link to.

A GitHub repository's page links no feed, yet `releases.atom` is always there.
Each rule maps a page's address to such feed addresses. They are only guesses:
the RSS kind fetches each one and keeps it only if it parses as a feed, so a
rule a site stops following falls back to the usual guessed paths.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_GITHUB = ("github.com", "www.github.com")
# A GitHub user, organization or repository name: ASCII letters, digits, `-`,
# `_` and `.`.
_NAME = r"[A-Za-z0-9_.-]{1,100}"
_GITHUB_USER = re.compile(rf"/({_NAME})/?")
# A repository, any page in it after its name.
_GITHUB_REPO = re.compile(rf"/({_NAME})/({_NAME})(?:/.*)?")


@dataclass(frozen=True)
class Known:
    """A page's feed addresses, in the order they are tried."""

    urls: tuple[str, ...]
    # Every one of them that parses is offered to pick from: they are
    # different feeds of one page, not one feed's possible addresses.
    every: bool = False


NONE = Known(())


def known_feeds(url: str) -> Known:
    """The documented feed addresses of the page at `url`, if any."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return NONE
    host = (parts.hostname or "").lower()
    if host in _GITHUB:
        return _github(parts.path)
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
