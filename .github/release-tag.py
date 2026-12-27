# SPDX-License-Identifier: AGPL-3.0-only

"""Tags a release once its release PR is merged.

Runs on main after ci passes (ci.yml's release-tag job), with the whole
history and the tags checked out. If backend/pyproject.toml's version has no
vX.Y.Z tag yet, it tags the commit that set that version and starts
release.yml on the tag, which publishes the images and the GitHub release. A
tag made with the workflow's own token starts no workflow, hence the dispatch.

The version's commit is tagged only once ci passed on it. When a newer push
cancelled its run, a later run on main finds the version still untagged and
warns, until CI is run again on that commit.

Usage: release-tag.py   (GH_TOKEN, GITHUB_REPOSITORY and GITHUB_SHA set)
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable

PYPROJECT = "backend/pyproject.toml"
VERSION = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta|rc)\.(0|[1-9][0-9]*))?"
)

Run = Callable[[list[str]], str]


def run(args: list[str]) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def version_at(git: Run, commit: str) -> str | None:
    try:
        text = git(["git", "show", f"{commit}:{PYPROJECT}"])
    except subprocess.CalledProcessError:
        return None
    return tomllib.loads(text).get("project", {}).get("version")


def version_commit(git: Run, head: str, version: str) -> str:
    """The oldest commit in head's first-parent history from which the version
    stayed the same: the one that set it."""
    commits = git(
        ["git", "log", "--first-parent", "--format=%H", head, "--", PYPROJECT]
    ).split()
    found = head
    for commit in commits:
        if version_at(git, commit) != version:
            break
        found = commit
    return found


def tagged(git: Run, tag: str) -> bool:
    try:
        git(["git", "rev-parse", "--quiet", "--verify", f"refs/tags/{tag}"])
    except subprocess.CalledProcessError:
        return False
    return True


def ci_passed(gh: Run, repo: str, commit: str) -> bool:
    runs = json.loads(
        gh(["gh", "api", f"repos/{repo}/commits/{commit}/check-runs?check_name=ci"])
    )["check_runs"]
    return any(check["conclusion"] == "success" for check in runs)


def release_tag(git: Run, gh: Run, repo: str, head: str) -> str:
    """Tags and starts the release if one is due; returns what it did, as a
    line for the log (a ::warning:: line when it couldn't)."""
    version = version_at(git, head)
    if version is None or not VERSION.fullmatch(version):
        return (
            f"::warning::{PYPROJECT} has version {version}, not X.Y.Z"
            " or X.Y.Z-alpha.N, -beta.N or -rc.N: not tagged"
        )
    tag = f"v{version}"
    if tagged(git, tag):
        return f"{tag} is already tagged"
    commit = version_commit(git, head, version)
    # This job runs only once ci passed on head.
    if commit != head and not ci_passed(gh, repo, commit):
        return (
            f"::warning::{tag} is not tagged: ci didn't pass on {commit[:7]},"
            " which set the version; run CI again on it"
        )
    gh(
        [
            "gh",
            "api",
            f"repos/{repo}/git/refs",
            "-f",
            f"ref=refs/tags/{tag}",
            "-f",
            f"sha={commit}",
        ]
    )
    gh(
        [
            "gh",
            "api",
            f"repos/{repo}/actions/workflows/release.yml/dispatches",
            "-f",
            f"ref={tag}",
        ]
    )
    return f"Tagged {tag} on {commit[:7]} and started the release workflow"


def main() -> int:
    print(
        release_tag(run, run, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
