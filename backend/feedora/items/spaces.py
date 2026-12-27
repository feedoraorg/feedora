# SPDX-License-Identifier: AGPL-3.0-only

"""The spaces and line breaks of a page made those that a browser shows, before
trafilatura reads it. The mark that links a heading to itself, which many sites
show only under the pointer, goes too.

A page's source is often indented. A browser shows a run of spaces as one, but
trafilatura keeps it, and Markdown reads it as code, or as an empty heading with
its text under it:

    <h2>                      ##
      <span>                      A title
        A title
      </span>
    </h2>

A `<pre>` is the opposite: its spaces and line breaks count. trafilatura (2.4.0)
reads one as code only when it recognizes it, and joins the lines of the others,
such as code colored word by word. It drops the blank lines of code too, so a
mark holds the place of each until the text is Markdown.
"""

import re

from lxml.html import HtmlElement

# Elements whose spaces may count, as in code.
_KEEP_SPACES = ("pre", "code", "textarea")
# Elements that Markdown writes on one line, or from their marker's line on.
_ONE_LINE = ("h1", "h2", "h3", "h4", "h5", "h6", "li")
_INDENT = re.compile(r"(?<=\n)[ \t]+")
_SPACES = re.compile(r"[ \t\r\n\f]+")
# What a `<pre>` holds when it is only text: with others, such as a table or a
# picture, it is left as it is.
_TEXT_TAGS = (
    {"a", "abbr", "b", "bdi", "bdo", "big", "br", "cite", "code", "data", "del"}
    | {"dfn", "div", "em", "font", "i", "ins", "kbd", "mark", "q", "s", "samp"}
    | {"small", "span", "strike", "strong", "sub", "sup", "time", "tt", "u"}
    | {"var", "wbr"}
)
# A line longer than code has: a text that the page's style wraps.
_LONG_LINE = 300
_PERMALINKS = {"", "#", "¶", "§", "🔗", "link", "Link", "Permalink"}
_INVISIBLE = "\u200b \t\r\n"
_BLANK = "feedora-blank-line"
_BLANK_LINE = re.compile(r"(?<=\n)[ \t\r]*(?=\n)")


def shown_spaces(tree: HtmlElement) -> None:
    """Rewrites the tree's text in place."""
    for pre in list(tree.iter("pre")):
        if next(pre.iterancestors("pre"), None) is None:
            _code(pre)
    for heading in tree.iter(*_ONE_LINE[:6]):
        title = heading.text_content().strip(_INVISIBLE)
        for link in list(heading.iter("a")):
            if not (link.get("href") or "").startswith("#"):
                continue
            text = link.text_content().strip(_INVISIBLE)
            if text in _PERMALINKS and next(link.iter("img"), None) is None:
                link.drop_tree()  # keeps the text that follows it
            elif text == title:
                # trafilatura takes a block that is only a link for a menu.
                link.drop_tag()
    _unindent(tree)


def blank_lines(markdown: str) -> str:
    """The Markdown of a tree given to `shown_spaces`, with the blank lines of its
    code."""
    return markdown.replace(_BLANK, "")


def _unindent(tree: HtmlElement) -> None:
    keep = {e for holder in tree.iter(*_KEEP_SPACES) for e in holder.iter()}
    one_line = {e for holder in tree.iter(*_ONE_LINE) for e in holder.iter()}
    for element in tree.iter("*"):
        if element.text and element not in keep:
            element.text = _unindented(element.text, element in one_line)
        # The text after an element is its parent's.
        parent = element.getparent()
        if element.tail and parent is not None and parent not in keep:
            element.tail = _unindented(element.tail, parent in one_line)


def _unindented(text: str, one_line: bool) -> str:
    return _SPACES.sub(" ", text) if one_line else _INDENT.sub("", text)


def _paragraphs(pre: HtmlElement) -> None:
    """Keeps the blank lines of a `<pre>` of text with links, such as a mailing
    list's message: as code, it would lose the links."""
    for element in pre.iter("*"):
        if element.text:
            element.text = _BLANK_LINE.sub(_BLANK, element.text)
        if element.tail and element is not pre:
            element.tail = _BLANK_LINE.sub(_BLANK, element.tail)


def _is_word(button: HtmlElement) -> bool:
    """Whether a button of a `<pre>` is a word of its code, which opens the word's
    type on some sites, and not a control such as Copy."""
    parent = button.getparent()
    return (
        parent is not None
        and parent.tag == "span"
        and next(button.iterancestors("code"), None) is not None
    )


def _code(pre: HtmlElement) -> None:
    """Makes a `<pre>` one `<code>` of plain text, which trafilatura writes as a
    code block with its lines as they are."""
    for button in list(pre.iter("button")):
        if _is_word(button):
            button.drop_tag()
        else:  # such as Copy
            button.drop_tree()
    inside = list(pre.iterdescendants("*"))
    if any(element.tag not in _TEXT_TAGS for element in inside):
        return
    for element in inside:
        # A line of its own: a `<br>`, or a `<div>` that ends with none.
        if element.tag == "br":
            element.tail = "\n" + (element.tail or "")
        elif element.tag == "div" and not element.text_content().endswith("\n"):
            element.tail = "\n" + (element.tail or "").removeprefix("\n")
    text = pre.text_content()
    if not text.strip():
        return
    tags = {element.tag for element in inside}
    if not tags & {"code", "span"}:
        if any(len(line) > _LONG_LINE for line in text.split("\n")):
            return
        if next(pre.iterlinks(), None) is not None:
            _paragraphs(pre)
            return
    # Its class names the language.
    named = [e for e in (*pre.iter("code"), pre) if "lang" in (e.get("class") or "")]
    code = pre.makeelement("code", {"class": named[0].get("class")} if named else {})
    # Its last line break makes a code block of a single line too.
    code.text = _BLANK_LINE.sub(_BLANK, text.strip("\r\n")) + "\n"
    pre[:] = [code]
    pre.text = None
