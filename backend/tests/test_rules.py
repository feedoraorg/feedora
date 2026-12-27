# SPDX-License-Identifier: AGPL-3.0-only

from datetime import UTC, datetime

import pytest
from lxml.html import fromstring

from feedora.items.storage import Entry
from feedora.sources import rules
from feedora.sources.rules import PageTooLarge, RuleError, Rules, check, rules_from

URL = "https://example.com/blog/"

BLOG = """<!doctype html><html><head><title>Blog</title></head><body>
<nav><a href="/">Home</a> <a href="/about">About</a></nav>
<main>
  <article class="post card">
    <h2><a href="/blog/second-post">The  second
      post</a></h2>
    <time datetime="2026-11-20T08:30:00+01:00">20 November</time>
    <span class="author">Ada   Writer</span>
    <p class="excerpt">What it is <b>about</b> &amp; why.</p>
    <a class="more" href="/blog/second-post#comments">3 comments</a>
  </article>
  <article class="post card">
    <h2><a href="first-post?utm_source=home">The first post</a></h2>
    <time datetime="2026-11-18">18 November</time>
  </article>
  <article class="post card"><h2>No link here</h2></article>
  <article class="post card">
    <h2><a href="https://other.example.org/guest">A guest post</a></h2>
    <time>last week</time>
  </article>
  <article class="post card">
    <h2><a href="/blog/second-post/">The second post again</a></h2>
  </article>
  <article class="post card"><h2><a href="mailto:me@example.com">Me</a></h2></article>
</main>
<a rel="next" href="?page=2">Older</a>
</body></html>"""

RULES = Rules(
    item="//article[contains(@class, 'post')]",
    link=".//h2/a/@href",
    title=".//h2/a",
    date=".//time/@datetime",
    author=".//span[@class='author']",
    summary=".//p[contains(@class, 'excerpt')]",
    next="//a[@rel='next']/@href",
)


def listing(page: str = BLOG, found: Rules = RULES, url: str = URL) -> rules.Listing:
    return rules.read(fromstring(page), found, url)


def test_reads_each_article_once_in_page_order():
    found = listing()

    assert found.items == 6
    assert [entry.url for entry in found.entries] == [
        "https://example.com/blog/second-post",
        "https://example.com/blog/first-post?utm_source=home",
        "https://other.example.org/guest",
    ]
    assert found.entries[0] == Entry(
        guid="https://example.com/blog/second-post",
        url="https://example.com/blog/second-post",
        title="The second post",
        author="Ada Writer",
        published_at=datetime(2026, 11, 20, 7, 30, tzinfo=UTC),
        content="What it is about &amp; why.",
    )
    assert found.next_url == "https://example.com/blog/?page=2"


def test_a_comments_rule_gives_each_articles_discussion():
    """A subreddit's link post: the shared page, with the post's comments as
    its discussion; a text post is its comments page, its discussion too."""
    page = (
        "<div class='post'><a class='out' href='https://news.example.org/a'>A</a>"
        "<a class='c' href='/r/x/comments/abc/a/'>12 comments</a></div>"
        "<div class='post'><a class='out' href='/r/x/comments/def/b/'>B</a>"
        "<a class='c' href='/r/x/comments/def/b/'>3 comments</a></div>"
        "<div class='post'><a class='out' href='/c'>C</a></div>"
        "<div class='post'><a class='out' href='/d'>D</a>"
        "<a class='c' href='mailto:me@example.com'>Mail</a></div>"
    )
    found = listing(
        page,
        Rules(
            item="//div[@class='post']",
            link="./a[@class='out']",
            comments="./a[@class='c']",
        ),
        "https://www.reddit.com/r/x/",
    )

    assert [entry.comments_url for entry in found.entries] == [
        "https://www.reddit.com/r/x/comments/abc/a/",
        # A text post linking to its own comments page is its discussion.
        "https://www.reddit.com/r/x/comments/def/b/",
        None,
        None,
    ]


def test_a_post_that_shares_no_page_is_its_comments_page():
    page = (
        "<div class='post'><h3>Ask: which NAS?</h3>"
        "<a class='c' href='/r/x/comments/ghi/ask/'>8 comments</a></div>"
    )
    found = listing(
        page,
        Rules(
            item="//div[@class='post']",
            link="./a[@class='out']",
            title="./h3",
            comments="./a[@class='c']",
        ),
        "https://www.reddit.com/r/x/",
    )

    [post] = found.entries
    thread = "https://www.reddit.com/r/x/comments/ghi/ask/"
    assert (post.url, post.title, post.comments_url) == (
        thread,
        "Ask: which NAS?",
        thread,
    )


def test_a_post_whose_link_is_its_comments_page_keeps_its_discussion():
    page = (
        "<div class='post'><a class='t' href='/r/x/comments/ghi/ask/'>Which NAS?</a>"
        "<a class='c' href='/r/x/comments/ghi/ask/'>8 comments</a></div>"
        "<div class='post'><a class='t' href='/blog/a'>A post</a>"
        "<a class='c' href='/blog/a#comments'>2 comments</a></div>"
    )
    found = listing(
        page,
        Rules(
            item="//div[@class='post']",
            link="./a[@class='t']",
            comments="./a[@class='c']",
        ),
        "https://old.reddit.com/r/x/",
    )

    thread = "https://old.reddit.com/r/x/comments/ghi/ask/"
    assert [(e.url, e.title, e.comments_url) for e in found.entries] == [
        (thread, "Which NAS?", thread),
        # A link to a part of its own page is no discussion apart from it.
        ("https://old.reddit.com/blog/a", "A post", None),
    ]


def test_a_text_post_without_a_title_rule_is_titled_by_its_comments_link():
    page = "<div class='post'><a>Menu</a><a class='c' href='/c/1'>Which NAS?</a></div>"
    found = listing(
        page,
        Rules(
            item="//div[@class='post']",
            link="./a[@class='out']",
            comments="./a[@class='c']",
        ),
        "https://forum.example.com/",
    )

    [post] = found.entries
    assert (post.url, post.title) == ("https://forum.example.com/c/1", "Which NAS?")


def test_a_comments_rule_writes_no_address():
    with pytest.raises(RuleError):
        rules_from({"item": "//li", "link": "./a", "comments": "concat('/', ./a)"})
    assert rules_from({"item": "//li", "link": "./a", "comments": "./a[2]"}).comments


def test_a_date_without_a_time_or_in_words():
    [_, first, guest] = listing().entries

    assert first.published_at == datetime(2026, 11, 18, tzinfo=UTC)
    assert first.guid == "https://example.com/blog/first-post"
    # "last week" is not read: the article page's own date fills it later.
    assert guest.published_at is None
    assert guest.author is None and guest.content is None


def test_a_date_that_starts_the_text_beside_the_link():
    """SQLite's `<h3>2026-10-16 - <a>Version 3.54.1</a></h3>`, GnuPG's
    "(2024-12-06)"; a number that isn't a day gives none."""
    page = (
        "<div><h3>2026-10-16 - <a href='/a'>Version 3.54.1</a></h3>"
        "<h3>(2024-12-06) <a href='/b'>GnuPG 2.5.2</a></h3>"
        "<h3>2026-13-40 - <a href='/c'>C</a></h3>"
        "<h3>Released 2026-10-16 <a href='/d'>D</a></h3></div>"
    )
    found = listing(page, Rules(item="//h3", link="./a", date="./text()[1]"))

    assert [entry.published_at for entry in found.entries] == [
        datetime(2026, 10, 16, tzinfo=UTC),
        datetime(2024, 12, 6, tzinfo=UTC),
        None,
        None,
    ]


def test_an_rfc_2822_date():
    page = (
        "<ul><li><a href='/a'>A</a><i>Mon, 23 Nov 2026 10:00:00 GMT</i></li>"
        "<li><a href='/b'>B</a><i>32 Nov 2026</i></li></ul>"
    )
    found = listing(page, Rules(item="//li", link="./a/@href", date="./i"))

    assert [entry.published_at for entry in found.entries] == [
        datetime(2026, 11, 23, 10, tzinfo=UTC),
        None,
    ]


def test_titles_fall_back_to_the_link_text_then_the_address():
    page = (
        "<div class='c'><a href='/x'><img src='i.png'></a>"
        "<a href='/x'>Read <b>X</b></a><a href='/tags/t'>tag</a></div>"
        "<div class='c'><a href='/y/'><img src='i.png'></a></div>"
    )
    found = listing(page, Rules(item="//div[@class='c']", link="./a[1]/@href"))

    assert [entry.title for entry in found.entries] == ["Read X", "example.com/y"]


def test_a_link_rule_may_select_the_link_element():
    page = "<p class='n'><a href='/one'>One</a></p><a class='n' href='/two'>Two</a>"
    found = listing(page, Rules(item="//*[@class='n']", link="self::a | .//a"))

    assert [(entry.url, entry.title) for entry in found.entries] == [
        ("https://example.com/one", "One"),
        ("https://example.com/two", "Two"),
    ]


def test_links_resolve_against_the_base_href():
    page = (
        "<html><head><base href='/archive/2026/'></head><body>"
        "<li><a href='post'>Post</a></li><a id='n' href='older'>Older</a></body></html>"
    )
    found = listing(page, Rules(item="//li", link="./a/@href", next="//a[@id='n']"))

    assert found.entries[0].url == "https://example.com/archive/2026/post"
    assert found.next_url == "https://example.com/archive/2026/older"


def test_links_never_take_the_pages_user_and_password():
    page = "<li><a href='/2026/post'>Post</a></li><a id='n' href='?page=2'>Older</a>"
    url = "https://reader:s3cret@example.com/blog/"
    found = listing(page, Rules(item="//li", link="./a", next="//a[@id='n']"), url)

    assert found.entries[0].url == "https://example.com/2026/post"
    assert found.next_url == "https://example.com/blog/?page=2"


def test_a_base_that_is_no_web_address_is_ignored():
    page = "<base href='javascript:void(0)'><li><a href='post'>Post</a></li>"

    [entry] = listing(page, Rules(item="//li", link="./a/@href")).entries

    assert entry.url == "https://example.com/blog/post"


@pytest.mark.parametrize(
    "href", ["javascript:alert(1)", "data:text/html,x", "ftp://example.com/f", " "]
)
def test_only_web_addresses_are_kept(href):
    page = f"<li><a href='{href}'>Post</a></li><a id='n' href='{href}'>Next</a>"
    found = listing(
        page, Rules(item="//li", link="./a/@href", next="//a[@id='n']/@href")
    )

    assert found.entries == () and found.items == 1 and found.next_url is None


def test_long_values_are_cut_and_titles_are_one_line():
    page = (
        f"<li><a href='/a'>{'t' * 400}</a><i>{'a' * 300}</i><p>{'s' * 3000}</p></li>"
        "<li><a href='/b'>Hid‮den\t title</a></li>"
    )
    [long, hidden] = listing(
        page, Rules(item="//li", link="./a/@href", author="./i", summary="./p")
    ).entries

    assert len(long.title) == 300 and len(long.author or "") == 200
    assert len(long.content or "") == 2000
    assert hidden.title == "Hidden title"


def test_at_most_200_entries():
    page = "".join(f"<li><a href='/p/{n}'>Post {n}</a></li>" for n in range(250))

    found = listing(page, Rules(item="//li", link="./a/@href"))

    assert len(found.entries) == 200 and found.items == 250
    assert found.entries[-1].url == "https://example.com/p/199"


def test_a_page_with_too_many_elements_is_not_read(monkeypatch):
    monkeypatch.setattr(rules, "MAX_PAGE_ELEMENTS", 10)
    page = "<ul>" + "<li><a href='/a'>A</a></li>" * 6 + "</ul>"

    with pytest.raises(PageTooLarge):
        listing(page, Rules(item="//li", link="./a/@href"))


def test_item_must_select_elements():
    with pytest.raises(RuleError, match="`item` must select elements"):
        listing(BLOG, Rules(item="//article/h2/a/@href", link="."))
    with pytest.raises(RuleError, match="`item` must select elements"):
        listing(BLOG, Rules(item="string(//h2)", link="."))


@pytest.mark.parametrize(
    "expression",
    [
        "//article[contains(@class, 'post')]",
        "//div[@id='list']/ul/li[position() > 1 and not(@hidden)]",
        "//li[starts-with(normalize-space(@class), 'entry')]",
        "//a[text()='Next' or text()=\"Older: posts\"]/@href",
        "//section[last()]//article | //main//article",
        "//li[@a and (@b or @c)]",
        "//li[not(@a) or (@b)]",
        "//li[@n div (2) = 1]",
        "//li[.//a and .//time]",
        "//li[position() = last()]",
        "//li[position() mod 2 = 1 and 'a' = @class]",
        "//li[contains(concat(' ', normalize-space(@class), ' '), ' post ')]",
        "//li[a[contains(@href, '/p/')]/img]/..",
        "//li[contains(.//a/@href, '/post/')]",
        "(//a[@rel='next'])[last()]",
        "//div /a",
        "//*[concat(@a, '$', @b) = 'x$y']",
        "/html/body//li/following-sibling::li",
    ],
)
def test_expressions_a_rule_may_be(expression):
    assert check("item", expression) == expression


@pytest.mark.parametrize(
    ("expression", "reason"),
    [
        ("", "is empty"),
        ("//li" + "[@a]" * 80, "over 300 characters"),
        ("//a//b//c//d//e", "more than 4 `//` steps"),
        ("//li/descendant::a", "axis descendant::"),
        ("//h2/ancestor::article", "axis ancestor::"),
        ("//li[following-sibling::*[preceding-sibling::*[last()]]]", "inside brackets"),
        ("//li[contains(normalize-space(/), 'z')]", "root in brackets"),
        ("//li[@x and//b]", "root in brackets"),
        ("//li[.//a[.//b]]", "`//` inside brackets"),
        ("//li[.//a//b]", "`//` inside brackets"),
        ("//li[..//a]", "parent inside brackets"),
        ("//li[a/.//b]", "`//` inside brackets"),
        ("(//a//b)[1]", "`//` inside brackets"),
        ("//li//following-sibling::a", "right after `//`"),
        ("/html/body/*[../*[../*[0]]]", "parent inside brackets"),
        ("//p[contains(.., 'zz')]", "parent inside brackets"),
        ("//p[parent::div]", "parent inside brackets"),
        ("//p[contains(., concat(., 'x'))]", r"contains\(\) a string in quotes"),
        ("//p[starts-with(@a, @b)]", r"starts-with\(\) a string in quotes"),
        ("/html/body[* = */@a]", "compares two paths with `=`"),
        ("//div[.//p != .//p/@a]", "compares two paths with `!=`"),
        ("//a = //b", "compares two paths"),
        ("//a/../../../../..", "more than 4 steps to a parent"),
        ("//a/parent::*/../../../..", "more than 4 steps to a parent"),
        ("//li" + "[not(@a)]" * 13, "more than 12 functions"),
        ("//li[\u00e9()]", "character '\u00e9'"),
        ("//a\x00//b", "character"),
        ("//a[@x='\x00']", "not valid XPath"),
        ("//a[@x='\ud800']", "not valid XPath"),
        ("//li[count(.//a) > 2]", r"function count\(\)"),
        ("//li[matches(., 'a+')]", r"function matches\(\)"),
        ("//li[re:test(., '(a+)+$')]", "namespace prefix"),
        ("document('file:///etc/passwd')", r"function document\(\)"),
        ("//li[string-length(.) > 3]", r"function string-length\(\)"),
        ("//li[contains (., 'a') and sum (.//x) > 1]", r"function sum\(\)"),
        ("//svg:a", "namespace prefix"),
        ("//li[@class=$name]", "variable"),
        ("//li/following::a", "axis following::"),
        ("//li/preceding::a", "axis preceding::"),
        ("//li[@class='a]", "unclosed string"),
        ("//li[", "not valid XPath"),
        ("//li[@class=']", "unclosed string"),
    ],
)
def test_expressions_a_rule_may_not_be(expression, reason):
    with pytest.raises(RuleError, match=f"`item` .*{reason}"):
        check("item", expression)


def test_what_a_string_holds_is_not_checked():
    expression = "//a[contains(., 'count($x) following::re:test // // // // //')]"

    assert check("item", expression) == expression


@pytest.mark.parametrize(
    "expression",
    [
        "//h2/a/@href",
        "/html/body/a",
        ".//a | //a",
        "string(//h2)",
        "concat(./a, //b)",
    ],
)
def test_an_items_rules_must_be_relative(expression):
    with pytest.raises(RuleError, match="`title` must be relative to its item"):
        check("title", expression)
    # The page's own rules may start anywhere.
    assert check("item", expression) == expression


@pytest.mark.parametrize(
    ("name", "expression", "why"),
    [
        ("link", 'concat("https://other.example/?u=", .//a/@href)', "outside brackets"),
        ("title", 'string("Written by the model")', "quoted string"),
        ("next", '"http://169.254.169.254/latest"', "quoted string"),
        ("link", "string(.//a/@href)", r"calls string\(\) outside brackets"),
        ("link", ".//a/text()", r"calls text\(\) outside brackets"),
        ("next", "normalize-space(//a[@rel='next']/@href)", "outside brackets"),
    ],
)
def test_a_rule_selects_what_the_page_holds_and_writes_nothing(name, expression, why):
    with pytest.raises(RuleError, match=f"`{name}` .*{why}"):
        check(name, expression)


def test_a_long_name_is_not_sent_back_whole():
    with pytest.raises(RuleError) as error:
        check("item", "//li[" + "x" * 280 + "()]")

    assert len(str(error.value)) < 100


@pytest.mark.parametrize(
    "expression",
    [
        ".//a[//b]",
        ".//a[@x and //b]",
        ".//a[@x and//b]",
        ".//a[2 * //b]",
        ".//a[2*//b]",
        ".//a[1 div//b]",
        ".//a[@x or/html/body]",
    ],
)
def test_no_path_from_the_root_inside_brackets(expression):
    with pytest.raises(RuleError, match="`title` must be relative to its item"):
        check("title", expression)
    with pytest.raises(RuleError, match="`next` has a path from the page's root"):
        check("next", expression)


@pytest.mark.parametrize(
    "expression",
    [
        ".//h2/a",
        "h2/a/@href",
        ".",
        ".//*/a",
        "./a[contains(@class, 'x/y')]",
        "string(.//h2)",
        "./div /a",
        ".//* /a",
        "./and/or[div and mod]",
        "following-sibling::tr[1]//span/@title",
    ],
)
def test_relative_rules(expression):
    assert check("title", expression) == expression


def test_rules_from_a_mapping():
    found = rules_from(
        {
            "name": "Blog",
            "item": " //li ",
            "link": "./a/@href",
            "title": "",
            "date": None,
            "next": "//a[@rel='next']/@href",
        }
    )

    assert found == Rules(item="//li", link="./a/@href", next="//a[@rel='next']/@href")


@pytest.mark.parametrize(
    ("found", "reason"),
    [
        ({"link": "./a/@href"}, "`item` is missing"),
        ({"item": "//li", "link": ""}, "`link` is missing"),
        ({"item": "//li", "link": ["./a"]}, "`link` is not a string"),
        ({"item": "//li", "link": "./a", "date": "//time"}, "`date` must be relative"),
    ],
)
def test_rules_that_are_refused(found, reason):
    with pytest.raises(RuleError, match=reason):
        rules_from(found)


def test_rules_as_json():
    text = RULES.to_json()

    assert Rules.from_json(text) == RULES
    assert Rules(item="//li", link=".").to_json() == (
        '{"version": 1, "item": "//li", "link": "."}'
    )


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"item": "//li", "link": "."}',
        '{"version": 2, "item": "//li", "link": "."}',
        '{"version": 1, "item": "//li[count(a) > 1]", "link": "."}',
    ],
)
def test_stored_rules_are_checked_again(text):
    with pytest.raises(RuleError):
        Rules.from_json(text)


HOSTILE = "<div class='x'>" * 30 + "<p><a href='/a'>A</a></p>" * 40 + "</div>" * 30


def test_far_steps_run_from_one_node_at_a_time():
    found = listing(HOSTILE, Rules(item="//div//div//p", link=".//a"))

    assert found.items == 40
    assert [entry.url for entry in found.entries] == ["https://example.com/a"]


def test_rules_that_take_too_long_are_stopped():
    tree = fromstring(HOSTILE)

    with pytest.raises(RuleError, match="`item` takes too long on this page"):
        rules.read(tree, Rules(item="//div//p", link=".//a"), URL, seconds=-1)


def test_a_sibling_step_runs_from_each_node():
    page = (
        "<table><tr class='t'><td><a href='/1'>One</a></td></tr>"
        "<tr><td><span title='2026-11-20T08:30:00'>3 hours ago</span></td></tr>"
        "<tr class='t'><td><a href='/2'>Two</a></td></tr>"
        "<tr><td><span title='2026-11-21T08:30:00'>1 hour ago</span></td></tr></table>"
        "<h2>More</h2><p>no</p><ul><li><a href='/3'>Three</a></li></ul>"
    )
    row = Rules(
        item="//tr[@class='t']",
        link="./td/a",
        date="./following-sibling::tr[1]//span/@title",
    )
    after = Rules(item="//h2/following-sibling::ul[1]/li", link="a")

    assert [entry.published_at for entry in listing(page, row).entries] == [
        datetime(2026, 11, 20, 8, 30, tzinfo=UTC),
        datetime(2026, 11, 21, 8, 30, tzinfo=UTC),
    ]
    assert [entry.title for entry in listing(page, after).entries] == ["Three"]


def test_alternatives_are_read_in_their_order():
    page = "<li><h3>Small</h3><h2>Large</h2><a href='/1'>x</a></li>"
    found = listing(page, Rules(item="//li", link="a", title="h2 | h3"))

    assert [entry.title for entry in found.entries] == ["Large"]


@pytest.mark.parametrize(
    ("name", "expression"),
    [
        ("item", "//li[concat(@class)]"),
        ("item", "//li[position(1)]"),
        ("title", "position(1)"),
        ("summary", "not()"),
    ],
)
def test_a_rule_that_fails_as_it_runs(name, expression):
    found = Rules(**{"item": "//li", "link": "./a", name: expression})

    with pytest.raises(RuleError, match=f"`{name}` can't be run"):
        listing("<ul><li class='a'><a href='/1'>One</a></li></ul>", found)


def test_a_link_without_an_address_is_no_article():
    page = (
        "<li><a name='t'>Two words</a></li><li><a href=''>Three</a></li>"
        "<a class='next'>Next</a>"
    )
    found = listing(page, Rules(item="//li", link="./a", next="//a[@class='next']"))

    assert found.items == 2
    assert found.entries == ()
    assert found.next_url is None


def test_a_blank_rule_counts_as_none():
    found = rules_from({"item": " //li ", "link": "./a/@href", "title": " "})

    assert found == Rules(item="//li", link="./a/@href")


def test_rules_nested_too_deep_to_read():
    with pytest.raises(RuleError, match="not JSON"):
        Rules.from_json("[" * 100_000)
