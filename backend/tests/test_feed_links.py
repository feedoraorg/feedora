# SPDX-License-Identifier: AGPL-3.0-only

"""The links and boxes of a feed's own text (architecture §7.4)."""

import time

import pytest

from feedora.items.markdown import fragment_text, page_text

URL = "https://blog.example.com/posts/1"
THREAD = "https://news.ycombinator.com/item?id=1"
WORDS = "The new release of the tool is out, with the fixes of the last weeks."
TEXT = f"<p>{WORDS}</p>"


def text(html: str, url: str = URL, discussions: tuple[str, ...] = ()) -> str | None:
    return fragment_text(html, url, discussions)


@pytest.mark.parametrize("count", [4, 12])
def test_a_list_of_links_stays_with_its_heading(count):
    links = "".join(f"<li><a href='/l{n}'>Link {n}</a></li>" for n in range(count))

    markdown = text(f"{TEXT}<h2>Links</h2><ul>{links}</ul>")

    listed = "\n".join(
        f"- [Link {n}](https://blog.example.com/l{n})" for n in range(count)
    )
    assert markdown == f"{WORDS}\n\n## Links\n\n{listed}"


def test_a_post_that_is_only_a_link_keeps_it():
    assert text("<p><a href='https://e.com/a'>e.com/a</a></p>") == (
        "[e.com/a](https://e.com/a)"
    )


def test_a_links_formatting_and_the_spaces_around_it_stay():
    markdown = text(
        f"{TEXT}<p>See<a href='/a'> the <b>guide</b> </a>and"
        " <a href='https://e.com/w_(x)'><code>w</code></a>, <a href='mailto:a@e.com'>"
        "write</a>.</p>"
    )

    assert markdown == (
        f"{WORDS}\n\nSee [the **guide**](https://blog.example.com/a) and"
        " [`w`](https://e.com/w_%28x%29), [write](mailto:a@e.com)."
    )


@pytest.mark.parametrize(
    "link",
    [
        "<a href='javascript:alert(1)'>it</a>",
        "<a href='https://[broken/'>it</a>",
        "<a>it</a>",
    ],
)
def test_a_link_that_leads_nowhere_spoils_no_text(link):
    assert "it" in (text(f"<p>{WORDS} Read {link} now.</p>") or "")


def test_a_link_in_code_shows_no_mark():
    markdown = text(f"{TEXT}<pre><code>a <a href='/x'>b</a>\nc</code></pre>")

    assert "a b\nc" in (markdown or "")


def test_a_forums_link_preview_is_a_quote():
    markdown = text(
        f"{TEXT}<aside class='onebox'><header><a href='https://e.com/a'>e.com</a>"
        "</header><article><h3><a href='https://e.com/a'>A title</a></h3>"
        f"<p>What the page says.</p></article></aside>{TEXT}"
    )

    assert markdown == (
        f"{WORDS}\n\n> [e.com](https://e.com/a)\n>\n> [A title](https://e.com/a)"
        f"\n>\n> What the page says.\n\n{WORDS}"
    )


def test_a_forums_quote_is_one_quote():
    markdown = text(
        f"<aside class='quote'><blockquote>What they said.</blockquote></aside>{TEXT}"
    )

    assert [line for line in (markdown or "").splitlines() if line] == [
        "> What they said.",
        WORDS,
    ]


# What the reader shows already


@pytest.mark.parametrize(
    "line",
    [
        f"<p><a href='{URL}'>Read full topic</a></p>",
        f"<p><strong><a href='{URL}/?utm_source=rss#more-1'>Lire la suite</a>"
        "</strong></p>",
        f"<br><a href='{URL}'>Continue reading</a>",
        f"<p><a href='{THREAD}'>Comments</a></p>",
        f"<p><a href='{URL}'>Read</a> | <a href='{THREAD}'>Discuss</a></p>",
        "<ul><li><a href='https://x.com/intent/tweet?url=https%3A%2F%2F"
        "blog.example.com%2Fposts%2F1'>Tweet</a></li>"
        "<li><a href='/posts/1?share=facebook'>Facebook</a></li></ul>",
        "<ul><li><a href='#part-1'>Part 1</a></li></ul>",
    ],
)
def test_a_line_of_links_to_the_article_or_its_discussion_goes(line):
    assert text(f"<p>{WORDS}</p>{line}", discussions=(THREAD,)) == WORDS


def test_a_link_to_the_article_among_words_or_others_stays():
    markdown = text(
        f"<p>As said <a href='{URL}'>above</a>.</p>"
        f"<p><a href='{URL}'>Here</a> · <a href='https://e.com/'>There</a></p>"
    )

    assert markdown == (
        f"As said [above]({URL}).\n\n[Here]({URL}) · [There](https://e.com/)"
    )


def test_a_heading_that_links_to_its_own_place_stays():
    markdown = text(f"{TEXT}<h2><a href='{URL}#why'>Why</a></h2>{TEXT}")

    assert "Why" in (markdown or "")


def test_a_link_that_holds_a_longer_address_than_the_articles_stays():
    archived = f"https://archive.example.org/?url={URL}2"

    assert archived in (text(f"{TEXT}<p><a href='{archived}'>Archived</a></p>") or "")


def test_a_picture_that_links_to_the_article_stays():
    markdown = text(f"{TEXT}<p><a href='{URL}'><img src='/a.png' alt='A'></a></p>")

    assert "https://blog.example.com/a.png" in (markdown or "")


HNRSS = (
    f'<p>Comments URL: <a href="{THREAD}">{THREAD}</a></p>\n'
    "<p>Points: 23</p>\n<p># Comments: 5</p>"
)


def test_the_lines_hnrss_adds_go():
    # hnrss.org's forms: a story with a link, and one with a text of its own.
    link = f'<p>Article URL: <a href="{URL}">{URL}</a></p>\n{HNRSS}'

    assert text(link) is None
    assert text(f"{TEXT}\n<hr>\n{HNRSS}", THREAD, (THREAD,)) == WORDS


def test_a_text_with_points_of_its_own_keeps_them():
    assert text(f"{TEXT}<p>Points: 3</p>") == f"{WORDS}\n\nPoints: 3"


# Texts that keep today's rules


def test_a_mails_lone_links_stay_out():
    unsubscribe = "<p><a href='https://e.com/u'>Unsubscribe</a></p>"

    assert text(f"{TEXT}{unsubscribe}", "mid:1@e.com") == WORDS


def test_a_pages_lone_links_stay_out():
    menu = "<ul><li><a href='/a'>Home</a></li><li><a href='/b'>News</a></li></ul>"
    body = f"<html><body><article>{TEXT * 5}{menu}</article></body></html>"

    assert "Home" not in (page_text(body.encode(), URL).markdown or "Home")


def test_a_line_of_many_links_is_read_once():
    links = f"<a href='{URL}'>a</a> " * 20_000
    start = time.perf_counter()

    text(f"<p>{WORDS} {links}</p>")

    assert time.perf_counter() - start < 10
