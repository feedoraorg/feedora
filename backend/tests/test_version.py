# SPDX-License-Identifier: AGPL-3.0-only

from importlib.metadata import version
from pathlib import Path

from feedora.core.version import app_version


def test_an_edge_build_reports_the_version_it_was_given(tmp_path: Path) -> None:
    build_file = tmp_path / "build-version"
    build_file.write_text("0.8.0-edge.612\n", encoding="utf-8")

    assert app_version(build_file) == "0.8.0-edge.612"


def test_any_other_build_reports_the_package_version(tmp_path: Path) -> None:
    assert app_version(tmp_path / "build-version") == version("feedora")


def test_an_empty_build_file_is_no_version(tmp_path: Path) -> None:
    build_file = tmp_path / "build-version"
    build_file.write_text("\n", encoding="utf-8")

    assert app_version(build_file) == version("feedora")
