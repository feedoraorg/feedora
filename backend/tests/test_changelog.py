# SPDX-License-Identifier: AGPL-3.0-only

"""The changelog notes script in .github/, which CI and release PRs run."""

import importlib.util
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "changelog.py"
_spec = importlib.util.spec_from_file_location("changelog", SCRIPT)
assert _spec and _spec.loader
changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changelog)

HEAD = "# Changelog\n\nIntro.\n\n"
OLD = "## 0.6.0 - 2026-11-26\n\n### Added\n\n- Old feature.\n"


def _root(tmp_path: Path, unreleased: str, notes: dict[str, str]) -> Path:
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes" / "README.md").write_text("# How to write a note\n")
    (tmp_path / "CHANGELOG.md").write_text(
        HEAD + "## Unreleased\n\n" + unreleased + OLD
    )
    for name, text in notes.items():
        (tmp_path / "changes" / name).write_text(text)
    return tmp_path


def test_release_gathers_the_notes_highest_branch_first_then_unreleased(
    tmp_path: Path,
) -> None:
    root = _root(
        tmp_path,
        "### Added\n\n- Merged before notes.\n\n### Fixed\n\n- Old fix.\n\n",
        {
            "590-early.md": "### Fixed\n\n- Fix of 590.\n",
            "1000-late.md": (
                "### Added\n\n- Feature of 1000,\n  on two lines.\n"
                "- Its second entry.\n\n"
                "### Fixed\n\n- Fix of 1000.\n"
            ),
            "600-middle.md": "### Changed\n\n- Change of 600.\n",
        },
    )

    taken = changelog.release(root, "0.7.0", "2026-12-03")

    assert [path.name for path in taken] == [
        "1000-late.md",
        "600-middle.md",
        "590-early.md",
    ]
    assert sorted(path.name for path in (root / "changes").iterdir()) == ["README.md"]
    assert (root / "CHANGELOG.md").read_text() == (
        HEAD
        + "## Unreleased\n\n"
        + "## 0.7.0 - 2026-12-03\n\n"
        + "### Added\n\n- Feature of 1000,\n  on two lines.\n- Its second entry.\n"
        + "- Merged before notes.\n\n"
        + "### Changed\n\n- Change of 600.\n\n"
        + "### Fixed\n\n- Fix of 1000.\n- Fix of 590.\n- Old fix.\n\n"
        + OLD
    )


def test_a_second_release_starts_from_the_empty_unreleased(tmp_path: Path) -> None:
    root = _root(tmp_path, "", {"700-a.md": "### Fixed\n\n- A.\n"})
    changelog.release(root, "0.7.0", "2026-12-03")
    (root / "changes" / "710-b.md").write_text("### Fixed\n\n- B.\n")

    changelog.release(root, "0.7.1", "2026-12-04")

    text = (root / "CHANGELOG.md").read_text()
    assert text.startswith(
        HEAD
        + "## Unreleased\n\n"
        + "## 0.7.1 - 2026-12-04\n\n### Fixed\n\n- B.\n\n"
        + "## 0.7.0 - 2026-12-03\n\n### Fixed\n\n- A.\n\n"
    )


@pytest.mark.parametrize(
    ("name", "text", "message"),
    [
        ("700-a.md", "- No heading.\n", "text outside a ### section"),
        ("700-a.md", "## Added\n\n- Wrong level.\n", "a heading must be ###"),
        ("700-a.md", "### New\n\n- Unknown section.\n", "a heading must be ###"),
        (
            "700-a.md",
            "### Fixed\n\n- A.\n\n### Fixed\n\n- B.\n",
            "### Fixed comes twice",
        ),
        ("700-a.md", "### Fixed\n\n", "### Fixed has no entry"),
        ("700-a.md", "### Fixed\n\nNot an entry.\n", "must start with a '- ' entry"),
        ("700-a.md", "### Fixed\n\n- A.\n\n- B.\n", "a blank line between its entries"),
        ("700-a.md", "\n", "no ### section"),
        ("my-fix.md", "### Fixed\n\n- A.\n", "<issue>-<slug>.md"),
        ("700-a.txt", "### Fixed\n\n- A.\n", "<issue>-<slug>.md"),
        ("700-a.md", "### Fixed\n\n- A.\n#### Detail\n", "a heading must be ###"),
    ],
)
def test_check_names_a_malformed_note(
    tmp_path: Path, name: str, text: str, message: str
) -> None:
    root = _root(tmp_path, "", {name: text, "701-good.md": "### Added\n\n- Fine.\n"})

    with pytest.raises(changelog.NoteError, match="changes/" + name) as error:
        changelog.read_notes(root)
    assert message in str(error.value)
    # A release with a malformed note changes nothing.
    with pytest.raises(changelog.NoteError):
        changelog.release(root, "0.7.0", "2026-12-03")
    assert (root / "changes" / "701-good.md").exists()
    assert "## 0.7.0" not in (root / "CHANGELOG.md").read_text()


@pytest.mark.parametrize(
    ("version", "date", "message"),
    [
        ("0.7", "2026-12-03", "is not X.Y.Z"),
        ("v0.7.0", "2026-12-03", "is not X.Y.Z"),
        ("0.6.0", "2026-12-03", "already has 0.6.0"),
    ],
)
def test_release_refuses_a_bad_version(
    tmp_path: Path, version: str, date: str, message: str
) -> None:
    root = _root(tmp_path, "", {"700-a.md": "### Fixed\n\n- A.\n"})

    with pytest.raises(changelog.NoteError, match=message):
        changelog.release(root, version, date)
    assert (root / "changes" / "700-a.md").exists()


@pytest.mark.parametrize("date", ["3 Dec", "20261203", "2026-W49-3", "2026-02-30"])
def test_release_refuses_a_bad_date(tmp_path: Path, date: str) -> None:
    root = _root(tmp_path, "", {"700-a.md": "### Fixed\n\n- A.\n"})

    with pytest.raises((changelog.NoteError, ValueError)):
        changelog.release(root, "0.7.0", date)
    assert "## 0.7.0" not in (root / "CHANGELOG.md").read_text()


def test_a_dotfile_in_changes_is_not_a_note(tmp_path: Path) -> None:
    root = _root(tmp_path, "", {".gitkeep": "", "700-a.md": "### Fixed\n\n- A.\n"})

    assert changelog.check(root) == 1


def test_check_reads_the_unreleased_entries_too(tmp_path: Path) -> None:
    root = _root(tmp_path, "Some prose.\n\n", {})

    with pytest.raises(changelog.NoteError, match=r"CHANGELOG.md \(Unreleased\)"):
        changelog.check(root)


def test_a_version_right_under_unreleased_ends_it(tmp_path: Path) -> None:
    root = _root(tmp_path, "", {"700-a.md": "### Fixed\n\n- A.\n"})
    path = root / "CHANGELOG.md"
    path.write_text(path.read_text().replace("## Unreleased\n\n", "## Unreleased\n"))

    changelog.release(root, "0.7.0", "2026-12-03")

    assert path.read_text() == (
        HEAD + "## Unreleased\n\n## 0.7.0 - 2026-12-03\n\n### Fixed\n\n- A.\n\n" + OLD
    )


def test_release_without_notes_or_unreleased_entries_refuses(tmp_path: Path) -> None:
    root = _root(tmp_path, "", {})

    with pytest.raises(changelog.NoteError, match="nothing to release"):
        changelog.release(root, "0.7.0", "2026-12-03")


def test_the_repository_notes_and_unreleased_entries_are_well_formed() -> None:
    changelog.check(SCRIPT.parent.parent)


def test_notes_prints_a_versions_entries_without_its_heading(tmp_path: Path) -> None:
    root = _root(tmp_path, "", {})
    newer = "## 0.7.0 - 2026-12-03\n\n### Fixed\n\n- A fix.\n\n"
    path = root / "CHANGELOG.md"
    path.write_text(path.read_text().replace("## 0.6.0", newer + "## 0.6.0"))

    assert changelog.notes(root, "0.7.0") == "### Fixed\n\n- A fix.\n"
    assert changelog.notes(root, "0.6.0") == "### Added\n\n- Old feature.\n"


@pytest.mark.parametrize("version", ["0.9.0", "0.6", "Unreleased"])
def test_notes_refuses_a_version_that_has_no_section(
    tmp_path: Path, version: str
) -> None:
    root = _root(tmp_path, "", {})
    with pytest.raises(changelog.NoteError, match="no '## "):
        changelog.notes(root, version)


def test_the_projects_version_has_its_section_for_the_github_release() -> None:
    pyproject = SCRIPT.parents[1] / "backend" / "pyproject.toml"
    version = tomllib.loads(pyproject.read_text())["project"]["version"]
    assert changelog.notes(SCRIPT.parents[1], version).startswith("### ")
