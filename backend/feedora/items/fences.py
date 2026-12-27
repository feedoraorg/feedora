# SPDX-License-Identifier: AGPL-3.0-only

"""Code blocks in list items, as trafilatura writes them, made Markdown again.

trafilatura (2.4.0 still) writes a multi-line `<pre>` inside an `<li>` with its
opening fence at the end of the item's line, and its code and closing fence
below at the left margin:

    - For a call such as: ```
    get_forecast(city="Paris")
    ```

That fence opens nothing in Markdown, and the item's code doesn't stay in the
item, so the closing fence opens a block instead and every later fence is
flipped: the rest of the article shows as code. The fence goes on its own line,
and the block is indented under the item's text:

    - For a call such as:
      ```
      get_forecast(city="Paris")
      ```

trafilatura escapes the backticks of a text, so a bare run of them at the end of
a line is a fence or the end of an inline code span, which the guards tell
apart. Markdown that has its fences on their own lines, as a fixed trafilatura
would write it, comes back as it was. trafilatura writes its fences without an
info string, and a list in a quote without the quote's `>`, so neither is looked
for.
"""

import re
from bisect import bisect_right

# A fence line: a run of 3 backticks or more, then an info string without any.
_FENCE = re.compile(r"[ \t]*(`{3,})[^`]*")
# A line ending in a run of 3 backticks or more, not escaped, after its text.
_GLUED = re.compile(r"(?P<head>.*?[^`\\ \t])?[ \t]*(?P<fence>`{3,})[ \t]*")
# A list item's marker, whose width the item's blocks are indented by.
_MARKER = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$)")
_RUN = re.compile(r"`+")


def code_fences(markdown: str) -> str:
    """`markdown` with each code block whose opening fence ends a line of text
    put on lines of its own, under that line's list item."""
    lines = markdown.split("\n")
    closings = _Closings(lines)
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.fullmatch(line)
        if fence:
            # A block as Markdown has it: copied up to its closing fence.
            end = _close(lines, i + 1, len(fence[1]))
            out.extend(lines[i:end])
            i = end
            continue
        glued = _GLUED.fullmatch(line) if line.rstrip().endswith("```") else None
        end = _glued_end(closings, i, glued) if glued else None
        if glued is None or end is None:
            out.append(line)
            i += 1
            continue
        head = glued["head"]
        marker = _MARKER.match(head)
        alone = marker is not None and marker.end() == len(head)
        # The item's content column, which its blocks are indented to: after
        # its marker, else the line's own indent (a later paragraph of an item).
        if alone:
            width = len(line[: glued.start("fence")].expandtabs(4))
        elif marker:
            width = len(marker[0].expandtabs(4))
        else:
            width = len(head.expandtabs(4)) - len(head.expandtabs(4).lstrip())
        indent = " " * width
        # A block already under its item is left as it is.
        shift = "" if lines[end].startswith(indent) else indent
        if alone:
            # The item holds the block alone: a fence on its marker is Markdown.
            out.append(line)
        else:
            out += [head, indent + glued["fence"]]
        out += [shift + code if code.strip() else code for code in lines[i + 1 : end]]
        out.append(shift + lines[end].strip() if shift else lines[end])
        i = end + 1
    return "\n".join(out)


def _closing(line: str) -> bool:
    return bool(line.strip()) and not line.strip().strip("`")


def _close(lines: list[str], start: int, length: int) -> int:
    """The index after the line that closes a block opened with `length`
    backticks, from `start`; the end of the text when none does."""
    for i in range(start, len(lines)):
        if _closing(lines[i]) and len(lines[i].strip()) >= length:
            return i + 1
    return len(lines)


class _Closings:
    """The fence-only lines, by the length a closing fence must reach."""

    def __init__(self, lines: list[str]) -> None:
        self._lengths = [
            (i, len(line.strip())) for i, line in enumerate(lines) if _closing(line)
        ]
        self._by_length: dict[int, list[int]] = {}

    def after(self, i: int, length: int) -> int | None:
        """The first line after `i` that closes a block opened with `length`
        backticks: one of at least as many, as in `_close`."""
        found = self._by_length.get(length)
        if found is None:
            found = [j for j, n in self._lengths if n >= length]
            self._by_length[length] = found
        k = bisect_right(found, i)
        return found[k] if k < len(found) else None


def _glued_end(closings: _Closings, i: int, glued: re.Match[str]) -> int | None:
    """The index of the line that closes the block a fence glued to line `i`
    opens; None when it's no such fence: the end of an inline code span, whose
    opening run of the same length is on the line, or a run nothing closes."""
    head, length = glued["head"], len(glued["fence"])
    if not head or any(len(run) == length for run in _RUN.findall(head)):
        return None
    return closings.after(i, length)
