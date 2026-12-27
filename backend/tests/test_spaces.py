# SPDX-License-Identifier: AGPL-3.0-only

"""The spaces and line breaks of a page's text: as a browser shows them."""

import pytest

from feedora.items.markdown import fragment_text, page_text

URL = "https://site.test/post"
WORDS = "<p>" + "Some words that make a text long enough to be read. " * 8 + "</p>"


def read(html: str) -> str:
    """What `html` becomes between two paragraphs of a page, the same as in a
    feed's text."""
    page = f"<html><body><article>{WORDS}{html}{WORDS}</article></body></html>"
    markdown = page_text(page.encode(), URL).markdown
    assert markdown is not None
    assert markdown == fragment_text(WORDS + html + WORDS, URL)
    text = " ".join(WORDS[3:-4].split())
    before, found, after = markdown.split(text)
    assert (before, after) == ("", "")
    return found.strip("\n")


def test_a_title_indented_in_the_source_is_a_heading():
    html = """<h2 class="relative group">
\t<a href="#what"><span class="link"><svg></svg></span></a>
\t<span>
\t\tWhat are <em>decision</em>
\t\tmodels?
\t</span>
</h2>"""
    [line] = read(html).split("\n")
    assert " ".join(line.split()) == "## What are *decision* models?"


def test_a_title_s_link_to_itself_is_no_text():
    html = '<h2 id="use">Use <a href="#use">#</a></h2><h3><a href="#x">See C#</a></h3>'
    assert read(html).split("\n\n") == ["## Use", "### See C#"]


def test_an_item_indented_in_the_source_follows_its_marker():
    html = "<ol>\n  <li>\n    First\n    one\n  </li>\n  <li>\n    Two</li></ol>"
    lines = [" ".join(line.split()) for line in read(html).split("\n")]
    assert lines == ["1. First one", "2. Two"]


def test_text_indented_in_the_source_is_no_code():
    html = "<div>\n\n        <b>Bold</b><br>\n\n        and text</div>"
    assert not any(line.startswith("    ") for line in read(html).split("\n"))


@pytest.mark.parametrize(
    "code",
    [
        "<pre>if x &lt; 1:\n    y = [2]\n\n\n    # end</pre>",
        "<pre><code>if x &lt; 1:\n    y = [2]\n\n\n    # end\n</code></pre>",
        "<pre>\n<b>if</b> x &lt; 1:\n    y = [<i>2</i>]\n  \n\n    # end</pre>",
        "<pre><span>if</span> x &lt; 1:<br>    y = [2]<br><br><br>    # end</pre>",
        "<pre><button>Copy</button><code><div>if x &lt; 1:</div>"
        "<div>    y = [2]</div><div>\n</div><div>\n</div>"
        "<div>    # end</div></code></pre>",
    ],
)
def test_code_keeps_its_lines(code):
    assert read(code) == "```\nif x < 1:\n    y = [2]\n\n\n    # end\n```"


def test_code_keeps_its_language():
    html = (
        '<pre><code class="hljs language-python"><span>x</span> = <i>1</i></code></pre>'
    )
    assert read(html) == "```python\nx = 1\n```"


def test_code_in_an_item_stays_in_it():
    html = "<ul><li>Run:<pre>one\n\n  two</pre></li></ul>"
    assert read(html) == "- Run:\n  ```\n  one\n\n    two\n  ```"


def test_a_pre_of_prose_or_with_a_picture_is_no_code():
    assert "```" not in read(f"<pre>{'A long line. ' * 40}</pre>")
    assert "](https://site.test/a.png" in read('<pre>Look\n<img src="/a.png"></pre>')


def test_a_message_with_links_keeps_its_links_and_paragraphs():
    html = '<pre>Hello,\nsee <a href="/b">the\nnotes</a>.\n\nBye</pre>'
    assert read(html) == "Hello,\nsee [the\nnotes](https://site.test/b).\n\nBye"


def test_an_empty_pre_leaves_nothing():
    assert read("<pre>\n \n</pre><p>The end</p>") == "The end"


def test_code_keeps_the_words_that_are_buttons():
    # nodejs.org: a name in its code is a button that opens its type.
    html = (
        "<pre><code><span><span>const</span> <span><button>host</button></span>"
        "</span>\n<span><button>listen</button>(host)</span></code>"
        "<span><button>Copy</button></span></pre>"
    )
    assert read(html) == "```\nconst host\nlisten(host)\n```"


def test_a_heading_that_is_a_link_to_itself_stays():
    # trafilatura takes a block that is only a link for a menu.
    html = '<div><h2 id="a"><a href="#a">An example</a></h2></div>'
    assert read(html) == "## An example"
