# SPDX-License-Identifier: AGPL-3.0-only

"""The release tagging script in .github/, which CI runs on main after ci."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "release-tag.py"
_spec = importlib.util.spec_from_file_location("release_tag", SCRIPT)
assert _spec and _spec.loader
release_tag = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_tag)

REPO = "owner/app"


class Repo:
    """A git repository in a folder, with commits that set the version."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.git(["git", "init", "--quiet", "--initial-branch=main"])
        (path / "backend").mkdir()

    def git(self, args: list[str]) -> str:
        return subprocess.run(
            [
                args[0],
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                *args[1:],
            ],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def commit(self, version: str, other: str = "") -> str:
        (self.path / "backend" / "pyproject.toml").write_text(
            f'[project]\nname = "app"\nversion = "{version}"\n'
        )
        (self.path / "other.txt").write_text(other)
        self.git(["git", "add", "--all"])
        self.git(["git", "commit", "--quiet", "--allow-empty", "-m", "change"])
        return self.git(["git", "rev-parse", "HEAD"]).strip()


class GitHub:
    """Records the gh calls; ci passed on the commits in `passed`."""

    def __init__(self, passed: set[str]) -> None:
        self.passed = passed
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        path = args[2]
        if "/check-runs" in path:
            commit = path.split("/commits/")[1].split("/")[0]
            conclusion = "success" if commit in self.passed else "cancelled"
            return json.dumps({"check_runs": [{"conclusion": conclusion}]})
        return "{}"

    def writes(self) -> list[list[str]]:
        return [call for call in self.calls if "/check-runs" not in call[2]]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def test_the_release_prs_merge_is_tagged_and_starts_the_release(repo: Repo) -> None:
    repo.commit("0.8.0")
    repo.git(["git", "tag", "v0.8.0"])
    repo.commit("0.8.0", "a fix")
    head = repo.commit("0.9.0", "the release PR")
    github = GitHub(passed=set())

    line = release_tag.release_tag(repo.git, github, REPO, head)

    assert line == f"Tagged v0.9.0 on {head[:7]} and started the release workflow"
    assert github.writes() == [
        [
            "gh",
            "api",
            f"repos/{REPO}/git/refs",
            "-f",
            "ref=refs/tags/v0.9.0",
            "-f",
            f"sha={head}",
        ],
        [
            "gh",
            "api",
            f"repos/{REPO}/actions/workflows/release.yml/dispatches",
            "-f",
            "ref=v0.9.0",
        ],
    ]


def test_a_tagged_version_is_left_alone(repo: Repo) -> None:
    repo.commit("0.8.0")
    repo.git(["git", "tag", "v0.8.0"])
    head = repo.commit("0.8.0", "a later PR")
    github = GitHub(passed=set())

    assert release_tag.release_tag(repo.git, github, REPO, head) == (
        "v0.8.0 is already tagged"
    )
    assert github.calls == []


def test_a_later_run_tags_the_commit_that_set_the_version_once_ci_passed_there(
    repo: Repo,
) -> None:
    repo.commit("0.8.0")
    release = repo.commit("0.9.0", "the release PR")
    head = repo.commit("0.9.0", "a PR merged right after")
    github = GitHub(passed={release})

    line = release_tag.release_tag(repo.git, github, REPO, head)

    assert line.startswith(f"Tagged v0.9.0 on {release[:7]}")
    assert f"sha={release}" in github.writes()[0]


def test_a_later_run_warns_when_ci_never_passed_on_the_version_commit(
    repo: Repo,
) -> None:
    repo.commit("0.8.0")
    release = repo.commit("0.9.0", "the release PR")
    head = repo.commit("0.9.0", "a PR merged right after")
    github = GitHub(passed=set())

    line = release_tag.release_tag(repo.git, github, REPO, head)

    assert line.startswith("::warning::v0.9.0 is not tagged")
    assert release[:7] in line
    assert github.writes() == []


def test_a_pre_release_version_is_tagged_as_written(repo: Repo) -> None:
    repo.commit("0.8.0")
    head = repo.commit("0.9.0-rc.1", "a release candidate")
    github = GitHub(passed=set())

    release_tag.release_tag(repo.git, github, REPO, head)

    assert "ref=refs/tags/v0.9.0-rc.1" in github.writes()[0]


@pytest.mark.parametrize("version", ["0.9", "0.9.0rc1", "0.9.0-dev.1"])
def test_a_version_the_release_workflow_would_refuse_is_not_tagged(
    repo: Repo, version: str
) -> None:
    head = repo.commit(version)
    github = GitHub(passed=set())

    line = release_tag.release_tag(repo.git, github, REPO, head)

    assert line.startswith("::warning::")
    assert github.calls == []
