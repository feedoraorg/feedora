# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.items.fences import code_fences
from feedora.items.markdown import fragment_text, page_text

URL = "https://primers.example.com/agents/"
WORDS = (
    "An agent learns which tool to call, with which arguments, from the rewards"
    " its calls earn over many episodes of a task."
)


def _item(text: str, code: str) -> str:
    # As a static site generator writes it: the text, then a highlighted block.
    return (
        f"<li><p>{text}</p>"
        '<div class="language-text highlighter-rouge"><div class="highlight">'
        f'<pre class="highlight"><code>{code}</code></pre></div></div></li>'
    )


# Code blocks in list items, then the rest of the article: a heading, a table.
PRIMER = (
    "<!doctype html><html lang='en'><head><title>Agents</title></head><body>"
    f"<main><article><h1>Agents</h1><h2>Rewards</h2><p>{WORDS}</p><ul>"
    + _item("For a reference call such as:", 'forecast(\n    city="Paris",\n)\n')
    + _item("If the model instead writes:", 'forecast(\n    town="Paris",\n)\n')
    + f"</ul><p>{WORDS}</p><ul>"
    + _item("A call may run and still be wrong:", 'forecast(\n    city="Oslo",\n)\n')
    + f"</ul><h2>Results</h2><p>{WORDS}</p>"
    "<table><tr><th>Method</th><th>Gain</th></tr>"
    "<tr><td>Tool rewards</td><td>13 %</td></tr></table>"
    f"<p>{WORDS}</p></article></main></body></html>"
)


def _blocks(markdown: str) -> list[list[str]]:
    """The code blocks a Markdown reader sees: each one's lines between fences."""
    blocks, block = [], None
    for line in markdown.split("\n"):
        if line.strip().startswith("```") and (
            block is not None or line.strip() == "```"
        ):
            if block is None:
                block = []
            else:
                blocks.append(block)
                block = None
        elif block is not None:
            block.append(line.strip())
    assert block is None, "a code block runs to the end of the text"
    return blocks


def test_a_code_block_in_a_list_item_stays_a_block_of_its_item():
    markdown = page_text(PRIMER.encode(), URL).markdown or ""

    assert _blocks(markdown) == [
        ["forecast(", 'city="Paris",', ")"],
        ["forecast(", 'town="Paris",', ")"],
        ["forecast(", 'city="Oslo",', ")"],
    ]
    assert "- For a reference call such as:\n  ```\n  forecast(\n" in markdown
    # What follows the last block is text again.
    assert "\n## Results\n" in markdown
    assert "| Tool rewards | 13 % |" in markdown


def test_a_feed_text_gets_its_fences_on_their_own_lines_too():
    markdown = fragment_text(
        "<ol>" + _item("Run:", "make\nmake test\n") + "</ol><p>Done.</p>", URL
    )

    assert markdown is not None
    assert "1. Run:\n   ```\n   make\n   make test\n   ```" in markdown


@pytest.mark.parametrize(
    ("glued", "fixed"),
    [
        # After the item's text, with or without a space.
        (
            "- Such as: ```\nf(\n  x=1\n)\n```",
            "- Such as:\n  ```\n  f(\n    x=1\n  )\n  ```",
        ),
        ("1. Run:```\nmake\n```", "1. Run:\n   ```\n   make\n   ```"),
        # A nested item, its blank code lines left blank.
        ("  - Deep: ```\na\n\nb\n```", "  - Deep:\n    ```\n    a\n\n    b\n    ```"),
        # The block alone in its item.
        ("- ```\na\nb\n```", "- ```\n  a\n  b\n  ```"),
        # A longer fence, for code that holds three backticks.
        (
            "- Code:````\nhas ``` in it\n````",
            "- Code:\n  ````\n  has ``` in it\n  ````",
        ),
        # Text after the block stays where trafilatura put it.
        ("- Text ```\na\n```\nmore\n- next", "- Text\n  ```\n  a\n  ```\nmore\n- next"),
        # A later paragraph of an item: under it, at its indent.
        ("- item\n\n  More: ```\nx()\n```", "- item\n\n  More:\n  ```\n  x()\n  ```"),
        # The content column after a wide marker, or a tab.
        ("-   ```\nx()\n```", "-   ```\n    x()\n    ```"),
        ("-\tCall: ```\nx()\n```", "-\tCall:\n    ```\n    x()\n    ```"),
        # A longer closing fence closes it, as in Markdown.
        (
            "- a: ```\nx()\n````\nafter\n```\ncode\n```",
            "- a:\n  ```\n  x()\n  ````\nafter\n```\ncode\n```",
        ),
        # Outside a list, the fence only moves to its own line.
        ("Such as: ```\na\n```", "Such as:\n```\na\n```"),
    ],
)
def test_a_fence_glued_to_a_line_of_text_goes_on_its_own_line(glued, fixed):
    assert code_fences(glued) == fixed


@pytest.mark.parametrize(
    "markdown",
    [
        # As a fixed trafilatura would write it, already Markdown.
        "- Such as:\n  ```\n  f(x=1)\n  ```\n- next",
        "- ```\n  a\n  ```",
        "Text\n\n```python\nprint(1)\n```\n\nMore text",
        # A text's own backticks, which trafilatura escapes.
        "Wrap code in \\`\\`\\`\n\nthen close with \\`\\`\\`",
        "- Wrap code in \\`\\`\\`\n- then \\`\\`\\`",
        # An inline code span that ends a line, as in a table cell.
        "| a | ``` x y ``` |",
        "The span ``` a`b ```",
        "Type ```` `` ```` to get ```",
        # A glued-looking line inside a real block is code.
        "```\nexample: ```\nmore\n```\n\nafter",
        # A run nothing closes is no fence.
        "- Such as: ```\nno closing fence here",
        "- Such as: ````\na\n```",
        "",
    ],
)
def test_markdown_with_its_fences_on_their_own_lines_is_unchanged(markdown):
    assert code_fences(markdown) == markdown


def test_repairing_twice_changes_nothing_more():
    once = code_fences("- Such as: ```\na\n```\n- If: ```\nb\n```")

    assert code_fences(once) == once
