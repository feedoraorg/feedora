# SPDX-License-Identifier: AGPL-3.0-only

"""The rules of the workflows in .github/workflows/."""

import re
from pathlib import Path

import pytest

WORKFLOWS = sorted(
    (Path(__file__).resolve().parents[2] / ".github" / "workflows").glob("*.yml")
)
USES = re.compile(r"^\s*(?:- )?uses: (\S+)(.*)$", re.MULTILINE)


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_third_party_actions_are_pinned(workflow: Path) -> None:
    """A tag can be moved to other code, a commit can't. GitHub's own actions
    and this repository's workflows may use a tag or a path. The version in the
    comment is what Dependabot updates with the commit."""
    for action, comment in USES.findall(workflow.read_text()):
        if action.startswith(("actions/", "./")):
            continue
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", action), action
        assert re.fullmatch(r" # v\d+\.\d+\.\d+", comment), action


def test_the_demo_is_built_with_the_recorded_servers_version() -> None:
    """The demo's banner names the version it is built with, and System the one
    the recorded server reports: the build must be given that one."""
    demo = next(path for path in WORKFLOWS if path.name == "demo.yml").read_text()
    given = demo.index('FEEDORA_VERSION=$(docker exec "$CONTAINER"')
    assert given < demo.index("export FEEDORA_VERSION") < demo.index("build:demo")
