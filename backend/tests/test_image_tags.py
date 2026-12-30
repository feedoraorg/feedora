# SPDX-License-Identifier: AGPL-3.0-only

"""The image tags script in .github/, which the release workflow runs."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "image-tags.py"
TAGS = "v0.9.0\nv1.0.0\nv1.0.1\nv1.0.2\nv1.0.10\nv1.1.0-rc.1\nv1.1.0\nv1.2.0-beta.1\n"


@pytest.mark.parametrize(
    "version, tags",
    [
        ("1.1.0", "1.1.0,1.1,latest"),
        # An older minor still maintained, then one of its older releases, run
        # again.
        ("1.0.10", "1.0.10,1.0"),
        ("1.0.2", "1.0.2"),
        ("0.9.0", "0.9.0,0.9"),
        ("1.1.0-rc.1", "1.1.0-rc.1"),
        ("1.2.0-beta.1", "1.2.0-beta.1"),
    ],
)
def test_a_release_moves_only_the_tags_it_is_the_newest_of(version, tags):
    done = subprocess.run(
        [sys.executable, SCRIPT, version],
        input=TAGS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == tags
