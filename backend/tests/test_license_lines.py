# SPDX-License-Identifier: AGPL-3.0-only

"""Every source file says its license, so a file copied out of the project
still does."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMENTS = {".py": "# ", ".sh": "# ", ".ts": "// ", ".tsx": "// ", ".css": "/* "}
# Written by `npm run api-types`.
GENERATED = {"frontend/src/lib/apiTypes.d.ts"}


def test_source_files_name_their_license() -> None:
    names = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    missing = []
    for name in names:
        comment = COMMENTS.get(Path(name).suffix)
        if comment is None or name in GENERATED or not (ROOT / name).exists():
            continue
        # The first line, or the second after a shebang; an empty file has none.
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()[:2]
        if lines and not any(
            line.startswith(f"{comment}SPDX-License-Identifier: AGPL-3.0-only")
            for line in lines
        ):
            missing.append(name)
    assert missing == []
