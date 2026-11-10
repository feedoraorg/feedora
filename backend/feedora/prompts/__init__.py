"""The built-in prompts: one Markdown template per task, next to this file.

They change only through releases. A template's `${name}` variables are filled
by `render`, which refuses a missing or an unused one, so a template and the
code that fills it can't drift apart. A literal dollar sign is written `$$`."""

import functools
import hashlib
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).parent


@functools.cache
def template(name: str) -> str:
    """The template's text, read once."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def load() -> None:
    """Reads every template at startup, so a missing or malformed one stops
    Feedora there rather than at its first AI call."""
    for path in sorted(PROMPTS_DIR.glob("*.md")):
        if not Template(template(path.stem)).is_valid():
            raise ValueError(f"Prompt template {path.name} has a malformed variable")


def render(name: str, **variables: str) -> str:
    """The template filled with exactly its variables. The values are used as
    they are: a dollar sign in an article is never expanded."""
    filled = Template(template(name))
    unused = set(variables) - set(filled.get_identifiers())
    if unused:
        raise TypeError(f"Prompt {name} has unused variables: {sorted(unused)}")
    return filled.substitute(variables)


def prompt_hash(name: str, extra_instructions: str) -> str:
    """The prompt's version, stored with what it writes: the first 12 hex
    digits of SHA-256 over the template and the user's extra instructions."""
    data = (template(name) + extra_instructions).encode()
    return hashlib.sha256(data).hexdigest()[:12]
