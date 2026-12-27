# SPDX-License-Identifier: AGPL-3.0-only

"""Plain text that sites give, written as HTML."""

import html
import re

# An address in a description, without the punctuation that ends a sentence.
_ADDRESS = re.compile(r"https?://[^\s<>\"']+")
_TRAILING = ".,;:!?]}'\""


def description_html(text: str) -> str:
    """A plain-text description as HTML: blank lines part paragraphs, other
    line breaks stay, and http(s) addresses become links."""
    paragraphs = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    return "".join(
        "<p>" + "<br>".join(_linked(line) for line in p.split("\n")) + "</p>"
        for p in paragraphs
        if p.strip()
    )


def _linked(line: str) -> str:
    parts, end = [], 0
    for match in _ADDRESS.finditer(line):
        address = match[0].rstrip(_TRAILING)
        # A closing bracket ends the sentence's, unless the address opened it
        # (`…/wiki/Foo_(bar)`).
        while address.endswith(")") and address.count(")") > address.count("("):
            address = address[:-1].rstrip(_TRAILING)
        parts.append(html.escape(line[end : match.start()]))
        escaped = html.escape(address)
        parts.append(f'<a href="{escaped}">{escaped}</a>')
        end = match.start() + len(address)
    parts.append(html.escape(line[end:]))
    return "".join(parts)
