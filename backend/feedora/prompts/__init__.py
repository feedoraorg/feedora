# SPDX-License-Identifier: AGPL-3.0-only

"""The built-in prompts: every text Feedora writes for an AI model to read.

One Markdown template per task, next to this file, and the task's smaller
texts (its detail levels, the labels of its data) as parts in `parts/`, each
under a `## name` heading. They change only through releases. Their `${name}`
variables are filled by `render` and `part`, which refuse a missing or an
unused one, so a prompt and the code that fills it can't drift apart. A
literal dollar sign is written `$$`."""

import functools
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from string import Template
from types import MappingProxyType

PROMPTS_DIR = Path(__file__).parent

_PART = re.compile(r"^## +(\S+)[ \t]*$", re.MULTILINE)


@functools.cache
def template(name: str) -> str:
    """The template's text, read once."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


@functools.cache
def parts(name: str) -> Mapping[str, str]:
    """The parts of `parts/<name>.md` by name: the text under each `## name`
    heading up to the next, its lines joined by a space, so a part wrapped in
    its file still fits mid-sentence. Text before the first heading describes
    the file and is not used."""
    path = PROMPTS_DIR / "parts" / f"{name}.md"
    pieces = _PART.split(path.read_text(encoding="utf-8"))
    found: dict[str, str] = {}
    for key, text in zip(pieces[1::2], pieces[2::2], strict=True):
        text = " ".join(text.split())
        if key in found or not text:
            raise ValueError(f"Prompt parts {path.name}: {key} is repeated or empty")
        found[key] = text
    return MappingProxyType(found)


def load() -> None:
    """Reads every template and part at startup, so a missing or malformed one
    stops Feedora there rather than at its first AI call."""
    for path in sorted(PROMPTS_DIR.glob("*.md")):
        if not Template(template(path.stem)).is_valid():
            raise ValueError(f"Prompt template {path.name} has a malformed variable")
    for path in sorted((PROMPTS_DIR / "parts").glob("*.md")):
        for key, text in parts(path.stem).items():
            if not Template(text).is_valid():
                raise ValueError(f"Prompt part {path.name} {key} is malformed")


def render(name: str, /, **variables: str) -> str:
    """The template filled with exactly its variables. The values are used as
    they are: a dollar sign in an article is never expanded."""
    return _filled(f"Prompt {name}", template(name), variables)


def part(name: str, key: str, /, **variables: str) -> str:
    """The part `key` of `parts/<name>.md`, filled as `render` fills a
    template."""
    return _filled(f"Prompt part {name} {key}", parts(name)[key], variables)


def _filled(what: str, text: str, variables: Mapping[str, str]) -> str:
    filled = Template(text)
    unused = set(variables) - set(filled.get_identifiers())
    if unused:
        raise TypeError(f"{what} has unused variables: {sorted(unused)}")
    return filled.substitute(variables)


def prompt_hash(name: str, extra_instructions: str) -> str:
    """The prompt's version, stored with what it writes: the first 12 hex
    digits of SHA-256 over the template and the user's extra instructions."""
    data = (template(name) + extra_instructions).encode()
    return hashlib.sha256(data).hexdigest()[:12]
