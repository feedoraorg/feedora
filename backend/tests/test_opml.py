# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest

from feedora.core.db import db_time
from feedora.core.http import Fetcher
from feedora.core.problems import Problem
from feedora.sources.opml import MAX_FEEDS, Outline, feed_outlines

ORIGIN = "https://feedora.example.com"
FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = (FIXTURES / "opml" / "sources.opml").read_text()
RSS_FEED = (FIXTURES / "feeds" / "rss.xml").read_bytes()
HN_SEARCH = (FIXTURES / "hn" / "search.json").read_bytes()
XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
NEWS_PAGE = (
    b'<!doctype html><html><head><link rel="alternate"'
    b' type="application/rss+xml" href="https://news.example.com/rss.xml">'
    b"</head><body></body></html>"
)
NEWS_FEED = (
    b'<?xml version="1.0"?><rss version="2.0"><channel><title>News</title>'
    b"</channel></rss>"
)
ANSWERS = {
    "https://blog.example.com/feed/": httpx2.Response(
        200, headers=XML, content=RSS_FEED
    ),
    "https://news.example.com/": httpx2.Response(
        200, headers={"Content-Type": "text/html"}, content=NEWS_PAGE
    ),
    "https://news.example.com/rss.xml": httpx2.Response(
        200, headers=XML, content=NEWS_FEED
    ),
    "https://hn.algolia.com/api/v1/search": httpx2.Response(
        200, headers={"Content-Type": "application/json"}, content=HN_SEARCH
    ),
}


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, whose fetcher answers from
    `answers` (404 otherwise) and records the URLs asked for."""

    def run(body, answers=ANSWERS):
        asked: list[str] = []

        def answer(request: httpx2.Request) -> httpx2.Response:
            url = str(request.url).partition("?")[0]
            asked.append(url)
            return answers.get(url, httpx2.Response(404))

        async def started():
            async with app.router.lifespan_context(app):
                await app.state.fetcher.aclose()
                app.state.fetcher = Fetcher(transport=httpx2.MockTransport(answer))
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started()), asked

    return run


@pytest.fixture
def call(app, asgi_get):
    async def call(headers, method, path, body=None):
        return await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=json.dumps(body).encode() if body is not None else b"",
        )

    return call


def add_source(db, kind, url, title, custom_title=None) -> None:
    now = db_time(datetime(2026, 11, 1, tzinfo=UTC))
    db.execute(
        "INSERT INTO sources (kind, url, title, custom_title, next_fetch_at,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (kind, url, title, custom_title, now, now),
    )


def sources(db):
    return db.execute("SELECT kind, url, title FROM sources ORDER BY id").fetchall()


def folders(text: str) -> dict[str, str]:
    return {outline.url: outline.category for outline in feed_outlines(text)}


def moved(to: str, status: int = 301) -> httpx2.Response:
    return httpx2.Response(status, headers={"Location": to})


# Reading the file


def test_each_feed_with_its_nearest_folder_and_its_name():
    assert feed_outlines(SAMPLE) == [
        Outline("https://blog.example.com/feed/", "Tech", "Blog"),
        Outline("https://news.example.com/", "Deeper", "News site"),
        Outline("https://news.ycombinator.com/", "", "HN"),
        Outline("https://blog.example.com/feed/", "", "Blog again"),
        Outline("https://gone.example.com/feed", "", "Gone"),
    ]


def test_a_feed_s_name_is_its_text_else_its_title_but_no_address():
    url = "https://a.example.com/"
    text = (
        '<opml version="2.0"><body>'
        f'<outline text=" My\n blog " title="Blog" xmlUrl="{url}"/>'
        f'<outline text=" " title="Blog" xmlUrl="{url}"/>'
        f'<outline text="{url}" xmlUrl="{url}"/>'
        f'<outline text="{"x" * 400}" xmlUrl="{url}"/>'
        "</body></opml>"
    )
    names = [outline.name for outline in feed_outlines(text)]
    assert names == ["My blog", "Blog", "", "x" * 300]


def test_commented_outlines_are_left_out_with_all_they_hold():
    text = (
        '<opml version="2.0"><body>'
        '<outline text="On hold" isComment="true">'
        '<outline text="Deeper"><outline xmlUrl="https://a.example.com/"/></outline>'
        '<outline xmlUrl="https://b.example.com/"/></outline>'
        '<outline isComment="true" xmlUrl="https://c.example.com/"/>'
        '<outline isComment="false" xmlUrl="https://d.example.com/"/>'
        "</body></opml>"
    )
    assert folders(text) == {"https://d.example.com/": ""}


@pytest.mark.parametrize("name", ["xmlUrl", "xmlURL", "xmlurl"])
def test_a_feed_s_address_is_read_however_it_is_spelled(name):
    text = f'<opml><body><outline {name}="https://a.example.com/"/></body></opml>'
    assert folders(text) == {"https://a.example.com/": ""}


def test_a_folder_s_name_is_its_text_else_its_title_trimmed_and_cut():
    text = (
        '<opml version="2.0"><body>'
        '<outline title=" Blogs "><outline xmlUrl="https://a.example.com/"/></outline>'
        f'<outline text="{"x" * 120}"><outline xmlUrl="https://b.example.com/"/>'
        "</outline>"
        '<outline text="  "><outline xmlUrl="https://c.example.com/"/></outline>'
        '<outline text=" " title="Tech"><outline xmlUrl="https://d.example.com/"/>'
        "</outline></body></opml>"
    )
    assert folders(text) == {
        "https://a.example.com/": "Blogs",
        "https://b.example.com/": "x" * 100,
        "https://c.example.com/": "",
        "https://d.example.com/": "Tech",
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not xml",
        "<rss><outline xmlUrl='https://blog.example.com/feed/'/></rss>",
        "<opml><body><outline></body></opml>",
    ],
)
def test_a_file_that_isnt_opml_is_refused(text):
    with pytest.raises(Problem) as raised:
        feed_outlines(text)
    assert raised.value.code == "not_opml"


def test_entities_are_refused():
    # A few lines that would expand into gigabytes.
    text = (
        '<?xml version="1.0"?><!DOCTYPE opml [<!ENTITY a "aaaaaaaaaa">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        '<opml><body><outline xmlUrl="https://example.com/&b;"/></body></opml>'
    )
    with pytest.raises(Problem) as raised:
        feed_outlines(text)
    assert raised.value.code == "not_opml"


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("R&D", "R&D"),
        ("R&amp;D", "R&D"),
        ("Caf&eacute;&nbsp;news", "Café\xa0news"),
        ("A&B; C", "A&B; C"),
        ("&#233;&#xE9;&lt;", "éé<"),
        ("A\x08\x0bB", "AB"),
        ("&lt", "&lt"),
        ("A&#0;&#x1F;&#8;B", "AB"),
        ("A&#xD83D;&#xFFFE;&#x110000;B", "AB"),
        ("&#X41;&#9731;", "A☃"),
        ("a < b, <3 & <b>c</b>", "a < b, <3 & <b>c</b>"),
        ("a<!-- b", "a<!-- b"),
    ],
)
def test_a_malformed_value_is_read_as_meant(written, read):
    text = (
        '\n <?xml version="1.0"?><opml version="2.0"><body>'
        f'<outline text="{written}">'
        '<outline xmlUrl="https://example.com/feed?a=1&b=2&copy=3"/>'
        "</outline></body></opml>"
    )
    assert folders(text) == {"https://example.com/feed?a=1&b=2&copy=3": read}


def test_a_bare_less_than_is_read_only_where_it_is_a_character():
    url = "https://example.com/feed"
    text = (
        '<opml version="2.0"><head><title>1 < 2, a="</title></head><body>'
        '<!-- <outline text="no --><![CDATA[ a < b <x y=" ]]>'
        '<outline title=\'<"A">\'\n text = ""><outline type="rss"'
        f' xmlUrl="{url}" text="x < y"/></outline></body></opml>'
    )
    assert folders(text) == {url: '<"A">'}


def test_a_large_malformed_file_is_read_at_once():
    began = time.perf_counter()
    for part in ("<!--", '<a b="', "<a b='c'", "<a ", "&#", "<![CDATA[", "< "):
        with pytest.raises(Problem):
            feed_outlines(part * (2_000_000 // len(part)))
    assert time.perf_counter() - began < 10


def test_a_declared_encoding_doesnt_apply_to_the_decoded_text():
    text = (
        '<?xml version="1.0" encoding="ISO-8859-1"?><opml version="2.0"><body>'
        '<outline text="Café" xmlUrl="https://café.example.com/feed"/></body></opml>'
    )
    assert list(folders(text)) == ["https://café.example.com/feed"]


# Import


def test_import_adds_each_feed_as_if_pasted(run, call):
    async def body(db, headers):
        add_source(db, "rss", "https://www.blog.example.com/feed", "Blog")
        reply = await call(headers, "POST", "/api/opml", {"opml": SAMPLE})
        return reply.status, json.loads(reply.body), sources(db)

    (status, summary, stored), asked = run(body)
    assert status == 200, summary
    # The page's feed and the HN search; the blog is a source already.
    assert [(s["kind"], s["title"]) for s in summary["added"]] == [
        ("rss", "News site"),
        ("hn", "HN"),
    ]
    assert all(s["unread"] == 0 for s in summary["added"])
    assert stored[1:] == [
        ("rss", "https://news.example.com/rss.xml", "News"),
        ("hn", "https://news.ycombinator.com/", "Hacker News"),
    ]
    # The blog, a source already, is twice in the file.
    assert summary["skipped"] == 2
    assert summary["failed"] == [
        {
            "url": "https://gone.example.com/feed",
            "code": "source_unreachable",
            "detail": summary["failed"][0]["detail"],
            "site": None,
        }
    ]
    # A source already added needs no fetch.
    assert "https://blog.example.com/feed/" not in asked


def test_import_puts_each_new_source_in_its_folder_s_category(run, call):
    async def body(db, headers):
        add_source(db, "rss", "https://www.blog.example.com/feed", "Blog")
        reply = await call(headers, "POST", "/api/opml", {"opml": SAMPLE})
        assert reply.status == 200
        return db.execute(
            "SELECT s.title, c.name FROM sources s"
            " LEFT JOIN categories c ON c.id = s.category_id ORDER BY s.id"
        ).fetchall()

    stored, _ = run(body)
    # The blog, a source already, keeps its own (none): Tech isn't made.
    assert stored == [("Blog", None), ("News", "Deeper"), ("Hacker News", None)]


def test_two_urls_of_the_same_feed_add_it_once(run, call):
    opml = (
        '<opml version="2.0"><body>'
        '<outline xmlUrl="https://news.example.com/"/>'
        '<outline xmlUrl="https://news.example.com/rss.xml"/>'
        '<outline xmlUrl="https://news.example.com/"/>'
        '<outline xmlUrl="https://gone.example.com/"/>'
        '<outline xmlUrl="https://gone.example.com/"/>'
        "</body></opml>"
    )

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body), sources(db)

    (summary, stored), _ = run(body)
    assert [s["url"] for s in summary["added"]] == ["https://news.example.com/rss.xml"]
    assert (summary["skipped"], len(summary["failed"])) == (2, 1)
    assert len(stored) == 1


def test_a_youtube_feed_is_imported_as_a_youtube_source(run, call):
    feed = "https://www.youtube.com/feeds/videos.xml?channel_id=UC" + "a" * 22
    opml = f'<opml version="2.0"><body><outline xmlUrl="{feed}"/></body></opml>'
    answers = {
        "https://www.youtube.com/feeds/videos.xml": httpx2.Response(
            200,
            headers=XML,
            content=(FIXTURES / "feeds" / "youtube.xml").read_bytes(),
        )
    }

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body), sources(db)

    (summary, stored), _ = run(body, answers)
    assert [s["kind"] for s in summary["added"]] == ["youtube"]
    assert stored == [("youtube", feed, "Example Channel")]


def test_a_page_with_several_feeds_fails(run, call):
    page = (
        b"<html><head>"
        b'<link rel="alternate" type="application/rss+xml" href="/a.xml">'
        b'<link rel="alternate" type="application/rss+xml" href="/b.xml">'
        b"</head></html>"
    )
    answers = {
        "https://many.example.com/": httpx2.Response(
            200, headers={"Content-Type": "text/html"}, content=page
        )
    }
    opml = '<opml><body><outline xmlUrl="https://many.example.com/"/></body></opml>'

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body)

    summary, _ = run(body, answers)
    assert [f["code"] for f in summary["failed"]] == ["several_feeds"]
    assert summary["added"] == []


def test_failures_mask_credentials(run, call):
    opml = (
        "<opml><body>"
        '<outline xmlUrl="https://me:secret@private.example.com/feed?token=abc"/>'
        '<outline xmlUrl="ftp://example.com/feed"/>'
        "</body></opml>"
    )

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body)

    summary, _ = run(body)
    failed = summary["failed"]
    assert [f["code"] for f in failed] == ["source_unreachable", "unsupported_url"]
    assert "secret" not in json.dumps(failed)
    assert "abc" not in json.dumps(failed)


def test_import_refuses_a_file_that_isnt_opml(run, call):
    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": "<rss/>"})
        return reply.status, json.loads(reply.body)

    (status, problem), _ = run(body)
    assert (status, problem["code"]) == (422, "not_opml")


def test_import_refuses_too_many_feeds_without_fetching(run, call):
    outlines = "".join(
        f'<outline xmlUrl="https://example.com/{n}"/>' for n in range(MAX_FEEDS + 1)
    )
    opml = f"<opml><body>{outlines}</body></opml>"

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return reply.status, json.loads(reply.body)

    (status, problem), asked = run(body)
    assert (status, problem["code"]) == (422, "too_many_feeds")
    assert asked == []


def test_import_needs_feedoras_own_origin(run, call):
    async def body(db, headers):
        headers = {**headers, "origin": "https://evil.example.com"}
        reply = await call(headers, "POST", "/api/opml", {"opml": SAMPLE})
        return reply.status, sources(db)

    (status, stored), asked = run(body)
    assert status == 403
    assert (stored, asked) == ([], [])


def test_import_keeps_the_names_the_feeds_have_in_the_file(run, call):
    opml = (
        '<opml version="2.0"><body>'
        '<outline text="My news" xmlUrl="https://news.example.com/rss.xml"/>'
        '<outline text="Hacker News" xmlUrl="https://news.ycombinator.com/"/>'
        '<outline text="Renamed" xmlUrl="https://www.blog.example.com/feed"/>'
        "</body></opml>"
    )

    async def body(db, headers):
        add_source(db, "rss", "https://blog.example.com/feed/", "Blog", "Mine")
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        assert reply.status == 200
        return db.execute(
            "SELECT title, custom_title FROM sources ORDER BY id"
        ).fetchall()

    stored, _ = run(body)
    # A source already there keeps its own name; the feed's own isn't a name
    # the user chose.
    assert stored == [("Blog", "Mine"), ("News", "My news"), ("Hacker News", None)]


@pytest.mark.parametrize(
    "type", ["HTML+XPath", "XML+XPath", "JSON+DotNotation", "HTML+XPath+JSON+DotPath"]
)
def test_a_page_another_reader_reads_with_rules_fails_unfetched(run, call, type):
    opml = (
        f'<opml><body><outline type="{type}" xmlUrl="https://news.example.com/"/>'
        "</body></opml>"
    )

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body)

    summary, asked = run(body)
    # Its page links the site's general feed, which isn't what was followed.
    assert [f["code"] for f in summary["failed"]] == ["page_rules"]
    assert (summary["added"], asked) == ([], [])


@pytest.mark.parametrize("order", [("old", "rss.xml"), ("rss.xml", "old")])
def test_a_feed_moved_for_good_is_one_source(run, call, order):
    site = "https://news.example.com"
    answers = {**ANSWERS, f"{site}/old": moved(f"{site}/rss.xml", 308)}
    outlines = "".join(f'<outline xmlUrl="{site}/{path}"/>' for path in order)
    both = f"<opml><body>{outlines}</body></opml>"
    old = f'<opml><body><outline xmlUrl="{site}/old"/></body></opml>'

    async def body(db, headers):
        counts = []
        for opml in (both, old):
            reply = await call(headers, "POST", "/api/opml", {"opml": opml})
            summary = json.loads(reply.body)
            counts.append((len(summary["added"]), summary["skipped"]))
        return counts, sources(db)

    (counts, stored), _ = run(body, answers)
    assert counts == [(1, 1), (0, 1)]
    assert stored == [("rss", f"{site}/rss.xml", "News")]


def test_a_feed_moved_for_now_keeps_its_address(run, call):
    site = "https://news.example.com"
    answers = {**ANSWERS, f"{site}/old": moved(f"{site}/rss.xml", 302)}
    opml = f'<opml><body><outline xmlUrl="{site}/old"/></body></opml>'

    async def body(db, headers):
        await call(headers, "POST", "/api/opml", {"opml": opml})
        return sources(db)

    stored, _ = run(body, answers)
    assert stored == [("rss", f"{site}/old", "News")]


# Export


def test_export_writes_every_source_with_its_full_url(run, call):
    async def body(db, headers):
        add_source(db, "rss", "https://me:secret@b.example.com/feed?token=t", "B")
        add_source(db, "hn", "https://news.ycombinator.com/newest", "HN", "New HN")
        add_source(db, "rss", "https://a.example.com/feed", "A\x0b & <a>")
        return await call(headers, "GET", "/api/opml")

    reply, _ = run(body)
    assert reply.status == 200
    assert reply.headers["content-type"] == "text/x-opml; charset=utf-8"
    assert reply.headers["content-disposition"].startswith(
        'attachment; filename="feedora-'
    )
    opml = ET.fromstring(reply.body)
    assert opml.get("version") == "2.0"
    assert opml.findtext("head/title") == "Feedora sources"
    outlines = [o.attrib for o in opml.iterfind("body/outline")]
    assert outlines == [
        {
            "type": "rss",
            "text": "A & <a>",
            "title": "A & <a>",
            "xmlUrl": "https://a.example.com/feed",
        },
        {
            "type": "rss",
            "text": "B",
            "title": "B",
            "xmlUrl": "https://me:secret@b.example.com/feed?token=t",
        },
        {
            "type": "rss",
            "text": "New HN",
            "title": "New HN",
            "xmlUrl": "https://news.ycombinator.com/newest",
        },
    ]


def test_export_writes_each_category_as_a_folder_first(run, call):
    async def body(db, headers):
        add_source(db, "rss", "https://a.example.com/feed", "A")
        add_source(db, "rss", "https://b.example.com/feed", "B")
        add_source(db, "rss", "https://c.example.com/feed", "C")
        add_source(db, "rss", "https://d.example.com/feed", "D")
        for name, created in (("Zines", 1), ("blogs", 2)):
            db.execute(
                "INSERT INTO categories (name, created_at) VALUES (?, ?)",
                (name, f"2026-11-0{created}T00:00:00Z"),
            )
        db.execute("UPDATE sources SET category_id = 1 WHERE title IN ('A', 'D')")
        db.execute("UPDATE sources SET category_id = 2 WHERE title = 'C'")
        return await call(headers, "GET", "/api/opml")

    reply, _ = run(body)
    tree = [
        (o.get("text"), [c.get("text") for c in o.iterfind("outline")])
        for o in ET.fromstring(reply.body).iterfind("body/outline")
    ]
    assert tree == [("blogs", ["C"]), ("Zines", ["A", "D"]), ("B", [])]


def test_export_leaves_out_the_pages_read_with_rules(run, call):
    async def body(db, headers):
        add_source(db, "web", "https://news.example.com/latest", "News")
        add_source(db, "rss", "https://a.example.com/feed", "A")
        return await call(headers, "GET", "/api/opml")

    reply, _ = run(body)
    outlines = ET.fromstring(reply.body).iterfind("body/outline")
    assert [o.get("xmlUrl") for o in outlines] == ["https://a.example.com/feed"]


def test_an_export_imports_back(run, call):
    async def body(db, headers):
        add_source(db, "rss", "https://blog.example.com/feed/", "Blog")
        add_source(db, "hn", "https://news.ycombinator.com/", "Hacker News")
        db.execute(
            "INSERT INTO categories (name, created_at)"
            " VALUES ('Tech', '2026-11-01T00:00:00Z')"
        )
        db.execute("UPDATE sources SET category_id = 1 WHERE kind = 'hn'")
        exported = (await call(headers, "GET", "/api/opml")).body.decode()
        db.execute("DELETE FROM sources")
        db.execute("DELETE FROM categories")
        reply = await call(headers, "POST", "/api/opml", {"opml": exported})
        categorized = db.execute(
            "SELECT s.kind, c.name FROM sources s"
            " JOIN categories c ON c.id = s.category_id"
        ).fetchall()
        return json.loads(reply.body), sources(db), categorized

    (summary, stored, categorized), _ = run(body)
    assert categorized == [("hn", "Tech")]
    assert len(summary["added"]) == 2
    # Tech's first.
    assert stored == [
        ("hn", "https://news.ycombinator.com/", "Hacker News"),
        ("rss", "https://blog.example.com/feed/", "Le Journal d'exemple"),
    ]
    assert [source["title"] for source in summary["added"]] == ["Hacker News", "Blog"]


def test_opml_needs_a_session(app, asgi_get):
    async def body():
        async with app.router.lifespan_context(app):
            return [
                (await asgi_get(app, "/api/opml")).status,
                (
                    await asgi_get(app, "/api/opml", {"origin": ORIGIN}, method="POST")
                ).status,
            ]

    assert asyncio.run(body()) == [401, 401]


def test_an_outline_of_a_site_turned_off_fails_with_its_code(run, call, monkeypatch):
    from feedora.sources.x import X_KIND

    monkeypatch.setattr(X_KIND, "enabled", False)
    opml = '<opml><body><outline xmlUrl="https://x.com/NASA"/></body></opml>'

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body)

    summary, _ = run(body)
    assert [f["code"] for f in summary["failed"]] == ["site_turned_off"]
    assert summary["added"] == []


def test_an_outline_refused_on_a_known_site_names_it(run, call):
    opml = '<opml><body><outline xmlUrl="https://x.com/NASA/status/1"/></body></opml>'

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/opml", {"opml": opml})
        return json.loads(reply.body)

    summary, asked = run(body)
    assert [(f["code"], f["site"]) for f in summary["failed"]] == [
        ("unsupported_url", "x")
    ]
    assert asked == []


def test_mail_folders_are_neither_exported_nor_imported(run, call):
    folder = "imaps://me:app-pass@imap.example.com/News"
    opml = f'<opml><body><outline xmlUrl="{folder}"/></body></opml>'

    async def body(db, headers):
        add_source(db, "mail", folder, "News")
        exported = await call(headers, "GET", "/api/opml")
        db.execute("DELETE FROM sources")
        imported = await call(headers, "POST", "/api/opml", {"opml": opml})
        return exported, json.loads(imported.body)

    (exported, summary), asked = run(body)
    assert ET.fromstring(exported.body).findall("body/outline") == []
    assert summary["added"] == []
    assert [f["code"] for f in summary["failed"]] == ["unsupported_url"]
    assert "app-pass" not in json.dumps(summary)
    assert asked == []
