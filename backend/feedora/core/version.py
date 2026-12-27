# SPDX-License-Identifier: AGPL-3.0-only

"""Feedora's version: the one the image build wrote, for an `edge` image's
`X.Y.Z-edge.N`, else the installed package's (`pyproject.toml`)."""

from importlib.metadata import version
from pathlib import Path

# Written by the Dockerfile from its FEEDORA_VERSION build argument.
BUILD_FILE = Path(__file__).parent.parent / "build-version"


def app_version(build_file: Path = BUILD_FILE) -> str:
    try:
        written = build_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        written = ""
    return written or version("feedora")


VERSION = app_version()
