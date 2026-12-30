# SPDX-License-Identifier: AGPL-3.0-only

"""The image tags of a release, printed as a comma-separated list.

A stable version gets its own tag, its minor's if it is that minor's newest
release, and `latest` if it is the newest of all: running an older release's
workflow again never moves a tag back. A pre-release gets only its own tag.

Usage: git tag --list 'v*' | image-tags.py X.Y.Z
"""

import re
import sys
from collections.abc import Iterable

STABLE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def image_tags(version: str, git_tags: Iterable[str]) -> list[str]:
    parsed = STABLE.fullmatch(version)
    if not parsed:
        return [version]
    this = tuple(map(int, parsed.groups()))
    released = [
        tuple(map(int, match.groups()))
        for tag in git_tags
        if (match := STABLE.fullmatch(tag.strip()))
    ]
    tags = [version]
    if this >= max(
        (other for other in released if other[:2] == this[:2]), default=this
    ):
        tags.append(f"{this[0]}.{this[1]}")
    if this >= max(released, default=this):
        tags.append("latest")
    return tags


if __name__ == "__main__":
    print(",".join(image_tags(sys.argv[1], sys.stdin)))
