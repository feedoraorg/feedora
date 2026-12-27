# SPDX-License-Identifier: AGPL-3.0-only

"""Checks the changelog notes in changes/, or gathers them into CHANGELOG.md
for a release.

A PR whose change users would notice adds its own note, changes/<branch>.md,
instead of editing CHANGELOG.md, so that two open PRs never touch the same
file (changes/README.md). `check` checks every note's form, and the entries
still under "Unreleased". `release` puts the notes, and any entries still under
"Unreleased", under a new version heading, the highest branch number first in
each section and the "Unreleased" entries after them, then deletes the notes.
`notes` prints a released version's section, for its GitHub release.

Usage: changelog.py check
       changelog.py release VERSION [YYYY-MM-DD]
       changelog.py notes VERSION
"""

import datetime
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Keep a Changelog's sections, in its order.
SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
NOTE_NAME = re.compile(r"([1-9][0-9]*)-[a-z0-9]+(-[a-z0-9]+)*\.md")
VERSION = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta|rc)\.(0|[1-9][0-9]*))?"
)
UNRELEASED = "## Unreleased\n"


class NoteError(Exception):
    pass


def parse(text: str, where: str) -> dict[str, list[str]]:
    """The entries of each `### Section` in text, as their lines; every
    problem found raises one NoteError, one problem per line."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    errors = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            name = line.removeprefix("### ")
            if name == line or name not in SECTIONS:
                names = ", ".join(SECTIONS)
                errors.append(
                    f"{where}:{number}: a heading must be ### and one of {names}"
                )
                current = None
            elif name in sections:
                errors.append(f"{where}:{number}: ### {name} comes twice")
                current = None
            else:
                current = sections[name] = []
        elif current is None:
            if line.strip():
                errors.append(f"{where}:{number}: text outside a ### section")
        else:
            current.append(line)
    for name, lines in sections.items():
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            errors.append(f"{where}: ### {name} has no entry")
        elif not lines[0].startswith("- "):
            errors.append(f"{where}: ### {name} must start with a '- ' entry")
        elif any(not line.strip() for line in lines):
            errors.append(f"{where}: ### {name} has a blank line between its entries")
    if errors:
        raise NoteError("\n".join(errors))
    return sections


def read_notes(root: Path) -> list[tuple[Path, dict[str, list[str]]]]:
    """Every note in changes/, the highest branch number first."""
    notes = []
    errors = []
    for path in sorted((root / "changes").glob("*")):
        # README.md says how to write a note; a dotfile such as .gitkeep isn't one.
        if path.name == "README.md" or path.name.startswith("."):
            continue
        where = f"changes/{path.name}"
        match = NOTE_NAME.fullmatch(path.name)
        if not match or not path.is_file():
            errors.append(
                f"{where}: a note is a file named <issue>-<slug>.md, as its branch"
            )
            continue
        text = path.read_text(encoding="utf-8")
        try:
            sections = parse(text, where)
        except NoteError as error:
            errors.append(str(error))
            continue
        if not sections:
            errors.append(f"{where}: no ### section")
            continue
        notes.append((int(match[1]), path.name, path, sections))
    if errors:
        raise NoteError("\n".join(errors))
    notes.sort(key=lambda note: (-note[0], note[1]))
    return [(path, sections) for _, _, path, sections in notes]


def read_unreleased(text: str) -> tuple[int, int, dict[str, list[str]]]:
    """Where CHANGELOG.md's "Unreleased" section starts and ends, and its
    entries."""
    start = text.find(UNRELEASED)
    if start == -1 or (start > 0 and text[start - 1] != "\n"):
        raise NoteError("CHANGELOG.md has no '## Unreleased' heading")
    body_start = start + len(UNRELEASED)
    # From the heading's own newline, so a version right under it ends it.
    end = text.find("\n## ", body_start - 1)
    end = len(text) if end == -1 else end + 1
    return start, end, parse(text[body_start:end], "CHANGELOG.md (Unreleased)")


def check(root: Path) -> int:
    """How many notes there are; raises a NoteError if any note, or the
    entries under "Unreleased", are malformed."""
    read_unreleased((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    return len(read_notes(root))


def release(root: Path, version: str, date: str) -> list[Path]:
    """Writes the release's section into CHANGELOG.md and deletes the notes it
    took, which it returns."""
    if not VERSION.fullmatch(version):
        raise NoteError(f"{version} is not X.Y.Z or X.Y.Z-alpha.N, -beta.N or -rc.N")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date):
        raise NoteError(f"{date} is not a YYYY-MM-DD date")
    datetime.date.fromisoformat(date)
    notes = read_notes(root)
    changelog = root / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    start, end, unreleased = read_unreleased(text)
    if re.search(rf"^## {re.escape(version)} ", text, re.MULTILINE):
        raise NoteError(f"CHANGELOG.md already has {version}")

    parts = [f"## {version} - {date}\n"]
    for name in SECTIONS:
        lines = [line for _, sections in notes for line in sections.get(name, [])]
        lines += unreleased.get(name, [])
        if lines:
            parts.append(f"### {name}\n\n" + "\n".join(lines) + "\n")
    if len(parts) == 1:
        raise NoteError(
            "nothing to release: no note in changes/ and no entry under Unreleased"
        )
    rest = text[end:]
    changelog.write_text(
        text[:start]
        + UNRELEASED
        + "\n"
        + "\n".join(parts)
        + ("\n" + rest if rest else ""),
        encoding="utf-8",
    )
    for path, _ in notes:
        path.unlink()
    return [path for path, _ in notes]


def notes(root: Path, version: str) -> str:
    """The entries of version's section in CHANGELOG.md, without its heading."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    heading = re.search(
        rf"^## {re.escape(version)} - [0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}\n",
        text,
        re.MULTILINE,
    )
    if not heading:
        raise NoteError(f"CHANGELOG.md has no '## {version} - YYYY-MM-DD' section")
    end = text.find("\n## ", heading.end() - 1)
    body = text[heading.end() : None if end == -1 else end].strip()
    if not body:
        raise NoteError(f"CHANGELOG.md's {version} section has no entry")
    return body + "\n"


def main(args: list[str]) -> int:
    try:
        if args == ["check"]:
            count = check(ROOT)
            print(f"{count} changelog notes and the Unreleased entries, well formed")
        elif len(args) in (2, 3) and args[0] == "release":
            date = args[2] if len(args) == 3 else datetime.date.today().isoformat()
            taken = release(ROOT, args[1], date)
            print(f"CHANGELOG.md has {args[1]} - {date}, from {len(taken)} notes")
        elif len(args) == 2 and args[0] == "notes":
            print(notes(ROOT, args[1]), end="")
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except (NoteError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
