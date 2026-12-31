# SPDX-License-Identifier: AGPL-3.0-only

"""The user documentation in docs/, which the website builds into its pages."""

import re
import textwrap
import tomllib
from pathlib import Path

import pytest

from feedora.embeddings.model import parse_spec

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGES = sorted(DOCS.glob("*.md"))
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n\n# ([^\n]+)\n", re.DOTALL)
LINK = re.compile(r"\]\(([^)\s]+)\)")

YAML = re.compile(r"^ *```yaml\n(.*?)^ *```", re.DOTALL | re.MULTILINE)
TOML = re.compile(r"^```toml\n(.*?)^```", re.DOTALL | re.MULTILINE)


def _front_matter(page: Path) -> tuple[dict[str, str], str]:
    match = FRONT_MATTER.match(page.read_text())
    assert match, f"{page.name} starts with front matter, then its # title"
    fields = dict(line.split(": ", 1) for line in match[1].splitlines())
    return fields, match[2]


def test_the_overview_and_pages_exist():
    assert DOCS / "README.md" in PAGES
    assert len(PAGES) > 1


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_a_page_has_a_title_matching_its_heading_and_a_place(page: Path):
    fields, heading = _front_matter(page)
    if page.name == "README.md":
        assert fields["title"] == "Documentation"
    else:
        assert fields["title"] == heading
        assert fields["weight"].isdigit()


def test_page_places_are_unique():
    weights = [_front_matter(p)[0].get("weight") for p in PAGES]
    weights = [w for w in weights if w]
    assert len(weights) == len(set(weights))


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_links_to_other_pages_are_relative_and_exist(page: Path):
    for target in LINK.findall(page.read_text()):
        if target.startswith(("https://", "#")):
            continue
        name = target.split("#")[0]
        assert re.fullmatch(r"[\w-]+\.md", name), f"{page.name} links to {target}"
        assert (DOCS / name).exists(), f"{page.name} links to a missing {name}"


def test_the_settings_of_other_embedding_models_are_whole():
    files = TOML.findall((DOCS / "embedding-model.md").read_text())
    names = [parse_spec(tomllib.loads(file), "docs").name for file in files]
    assert names == ["EmbeddingGemma 300M (int8)", "Qwen3 Embedding 0.6B (int8)"]


def _first_yaml(page: Path) -> str:
    match = YAML.search(page.read_text())
    assert match, f"{page.name} shows a Compose file"
    return textwrap.dedent(match[1])


def test_the_compose_file_shown_is_the_repository_s():
    compose = (ROOT / "compose.yaml").read_text()
    assert _first_yaml(ROOT / "README.md") == compose
    # The install guide leaves out the signed-in browser, which is commented out.
    lines = [ln for ln in compose.splitlines() if not ln.lstrip().startswith("#")]
    shown = _first_yaml(DOCS / "install.md").splitlines()
    assert [ln for ln in shown if ln] == [ln for ln in lines if ln]
