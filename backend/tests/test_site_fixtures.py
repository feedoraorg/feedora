# SPDX-License-Identifier: AGPL-3.0-only

"""The page-data kinds' parsers on real pages (architecture §7.7, Shared tests).

Each `tests/fixtures/<site>/<name>.html` is a page the site served, trimmed:
its structure as captured, its words and pictures made up. Beside it,
`<name>.expected.json` is what the parser reads from it: the feed, or the
reason it gives none. A page the site serves in a new shape is added beside
the old ones, which stay while the site may still serve them.

To write the expected file of a new fixture, or after a deliberate change to
what the parser reads, run the tests with `FEEDORA_WRITE_EXPECTED=1`: each
fails once it has written its file, so that a write run never passes. Read
the diff, then run them again before committing it.
"""

import json
import os
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from feedora.sources.facebook import read_plugin
from feedora.sources.kinds import Feed
from feedora.sources.registry import KINDS
from feedora.sources.x import read_page

FIXTURES = Path(__file__).parent / "fixtures"
PARSERS: dict[str, Callable[[str], Feed | str]] = {
    "x": read_page,
    "facebook": read_plugin,
}
WRITE = os.environ.get("FEEDORA_WRITE_EXPECTED") == "1"


def as_json(read: Feed | str) -> Any:
    if isinstance(read, str):
        return {"no_source": read}
    return json.loads(json.dumps(asdict(read), default=str))


PAGES = sorted(
    (site, page) for site in PARSERS for page in (FIXTURES / site).glob("*.html")
)


def test_every_page_data_kind_has_fixtures():
    assert {site for site, _ in PAGES} == set(PARSERS)
    assert set(PARSERS) <= {kind.name for kind in KINDS}


def test_every_expected_file_has_its_page():
    for site in PARSERS:
        for expected in (FIXTURES / site).glob("*.expected.json"):
            assert expected.with_name(
                expected.name.replace(".expected.json", ".html")
            ).exists()


@pytest.mark.parametrize(
    ("site", "page"), PAGES, ids=[f"{site}/{page.stem}" for site, page in PAGES]
)
def test_a_captured_page_reads_as_expected(site, page):
    read = as_json(PARSERS[site](page.read_text(encoding="utf-8")))
    expected = page.with_suffix(".expected.json")
    if WRITE:
        text = json.dumps(read, indent=1, ensure_ascii=False, sort_keys=True)
        expected.write_text(text + "\n", encoding="utf-8")
        pytest.fail(f"{expected.name} written: read its diff, then run again")

    assert read == json.loads(expected.read_text(encoding="utf-8"))
