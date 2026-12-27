# SPDX-License-Identifier: AGPL-3.0-only

"""The paragraphs a page's source leaves unsaid, before trafilatura reads it.

A browser shows text that stands beside blocks, such as after a list or a
picture, as a paragraph of its own. trafilatura (2.4.0) breaks such text at
each bold word or link, and joins the word to the next one:

    <ul>…</ul>
    We <b>also</b> fixed a leak.       **also**fixed a leak.

It drops the caption of a figure too, or keeps only its links and bold words.
"""

from lxml.html import HtmlElement

_HOLDERS = ("article", "blockquote", "body", "center", "div", "main", "section")
# What stands in a line of text; anything else is a block.
_INLINE = (
    {"a", "abbr", "acronym", "b", "bdi", "bdo", "big", "br", "cite", "code", "data"}
    | {"del", "dfn", "em", "font", "i", "img", "ins", "kbd", "mark", "picture", "q"}
    | {"s", "samp", "small", "source", "span", "strike", "strong", "sub", "sup"}
    | {"time", "tt", "u", "var", "wbr"}
)


def shown_paragraphs(tree: HtmlElement, fragment: bool, lone_links: bool) -> None:
    """Makes a `<p>` of each line of text without one, in place. `lone_links`:
    of a line of links only too, which is a menu in a page."""
    for caption in tree.iter("figcaption"):
        caption.tag = "p" if all(map(_is_inline, caption)) else "div"
        for line in list(caption.iter("div")):
            if all(map(_is_inline, line)):
                line.tag = "p"
    for holder in list(tree.iter(*_HOLDERS)):
        if not all(map(_is_inline, holder)):
            if fragment or holder.find("p") is not None:
                _wrap(holder, lone_links)
        elif fragment and holder.tag == "div" and _has_words(holder, lone_links):
            holder.tag = "p"


def _is_inline(element: HtmlElement) -> bool:
    """Whether an element stands in a line: a comment does, a link around a
    block doesn't."""
    return not isinstance(element.tag, str) or (
        element.tag in _INLINE
        and all(
            child.tag in _INLINE or not isinstance(child.tag, str)
            for child in element.iterdescendants()
        )
    )


def _wrap(holder: HtmlElement, lone_links: bool) -> None:
    children = list(holder)
    text, run = holder.text, []
    holder.text = None
    holder[:] = []
    for child, following in zip(children, [*children[1:], None], strict=True):
        if _is_inline(child):
            run.append(child)
            if not _ends_paragraph(child, following):
                continue
            _close(holder, text, run, lone_links)
            text = None
        else:
            _close(holder, text, run, lone_links)
            text, child.tail = child.tail, None
            holder.append(child)
        run = []
    _close(holder, text, run, lone_links)


def _ends_paragraph(child: HtmlElement, following: HtmlElement | None) -> bool:
    """Whether a line break is the first of two in a row."""
    return (
        child.tag == "br"
        and not (child.tail or "").strip()
        and following is not None
        and following.tag == "br"
    )


def _has_words(line: HtmlElement, in_links: bool) -> bool:
    texts = line.xpath(".//text()" if in_links else ".//text()[not(ancestor::a)]")
    return any(c.isalnum() for text in texts for c in text)


def _close(
    holder: HtmlElement, text: str | None, run: list[HtmlElement], lone_links: bool
) -> None:
    """Writes a run: as a paragraph when it has words, else as it was."""
    paragraph = holder.makeelement("p")
    paragraph.text = text
    paragraph.extend(run)
    if _has_words(paragraph, lone_links):
        for end in {*run[:1], *run[-1:]}:
            if end.tag == "br" and not (end is run[0] and (text or "").strip()):
                end.drop_tag()
        holder.append(paragraph)
        return
    if len(holder):
        holder[-1].tail = text
    else:
        holder.text = text
    holder.extend(run)
