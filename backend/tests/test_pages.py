# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json

import httpx2
import pytest
from articles import NOW, add_source, hide, set_state
from trafilatura.utils import load_html

from feedora.ai import thread_sites, threads
from feedora.core.http import Fetcher
from feedora.items import markdown
from feedora.items.markdown import declared_date
from feedora.items.storage import Entry, decompress, store_entry
from feedora.items.urls import url_key
from feedora.pages import saving

HTML = {"Content-Type": "text/html; charset=utf-8"}
XML = {"Content-Type": "application/rss+xml"}
PAGE_URL = "https://news.example.com/2020/a-story"
TEXT = " ".join(["The whole story, told in plenty of words."] * 20)


def article(head: str = "", text: str = TEXT) -> bytes:
    return (
        f'<!doctype html><html lang="fr-FR"><head>{head}</head>'
        f"<body><article><h1>Heading</h1><p>{text}</p></article></body></html>"
    ).encode()


STORY = article(
    "<title>A story - News</title>"
    '<meta property="og:title" content="A story">'
    '<meta property="article:published_time" content="2020-03-04T08:00:00Z">'
)


class Site:
    """Answers each URL from `answers`, else 404, and records the URLs asked."""

    def __init__(self, answers):
        self.answers = answers
        self.asked: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url))
        return self.answers.get(str(request.url), httpx2.Response(404))


@pytest.fixture
def run(app, sign_in):
    def run(site: Site, body):
        async def started():
            async with app.router.lifespan_context(app):
                await app.state.fetcher.aclose()
                app.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def call(app, asgi_get):
    async def call(headers, method, path, body=None):
        content = json.dumps(body).encode() if body is not None else b""
        reply = await asgi_get(
            app,
            path,
            {**headers, "content-type": "application/json"},
            method=method,
            content=content,
        )
        return reply.status, json.loads(reply.body) if reply.body else None

    return call


def saved_pages(db):
    return db.execute(
        "SELECT id, kind, url, title, next_fetch_at FROM sources WHERE kind = 'pages'"
    ).fetchall()


def appearances(db, item_id):
    return db.execute(
        "SELECT s.kind FROM item_sources a JOIN sources s ON s.id = a.source_id"
        " WHERE a.item_id = ? ORDER BY s.kind",
        (item_id,),
    ).fetchall()


def test_a_saved_page_is_an_unread_article_with_its_text(run, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        status, saved = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        assert status == 200, saved
        assert saved["known"] is False
        assert (saved["source"]["kind"], saved["source"]["unread"]) == ("pages", 1)
        item = db.execute(
            "SELECT url, title, published_at, content_from, t.content_md_z, lang,"
            " hidden_at FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
            " WHERE i.id = ?",
            (saved["item_id"],),
        ).fetchone()
        [(source_id, *pages)] = saved_pages(db)
        _, sources = await call(headers, "GET", "/api/sources")
        [hit] = db.execute(
            "SELECT rowid FROM items_fts WHERE items_fts MATCH 'plenty'"
        ).fetchall()
        return saved, item, pages, sources, source_id, hit

    saved, item, pages, sources, source_id, hit = run(site, body)
    url, title, published, content_from, text_z, lang, hidden_at = item
    assert (url, title, published) == (PAGE_URL, "A story", "2020-03-04T08:00:00Z")
    assert (content_from, lang) == ("page", "fr")
    assert "plenty of words" in decompress(text_z)
    # Years old, yet the too-old filter doesn't hide it: filters never run.
    assert hidden_at is None
    assert pages == ["pages", "feedora:pages", "Saved pages", None]
    [source] = sources
    assert (source["id"], source["kind"], source["unread"]) == (source_id, "pages", 1)
    assert hit == (saved["item_id"],)
    assert site.asked == [PAGE_URL]


def test_a_saved_page_is_parsed_once(run, call, monkeypatch):
    parsed = []

    def counted(body):
        parsed.append(body)
        return load_html(body)

    monkeypatch.setattr(saving, "load_html", counted)
    monkeypatch.setattr(markdown, "load_html", counted)
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        status, _ = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        assert status == 200

    run(site, body)
    assert len(parsed) == 1


def test_saving_again_stores_nothing_new_and_fetches_nothing(run, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        _, first = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        _, again = await call(
            headers, "POST", "/api/pages", {"url": f" {PAGE_URL}?utm_source=x "}
        )
        return first, again, appearances(db, first["item_id"])

    first, again, kinds = run(site, body)
    assert (again["item_id"], again["known"]) == (first["item_id"], True)
    assert kinds == [("pages",)]
    assert site.asked == [PAGE_URL]


def test_a_page_known_from_a_feed_gains_the_appearance_and_shows_again(run, call):
    site = Site({})

    async def body(db, headers):
        feed_id = add_source(db)
        entry = Entry(guid="g1", url=PAGE_URL, title="From the feed")
        item_id = store_entry(db, feed_id, entry, NOW).item_id
        set_state(db, item_id, read_at=NOW)
        hide(db, item_id)
        status, saved = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        row = db.execute(
            "SELECT title, hidden_at, (SELECT read_at FROM item_state"
            " WHERE item_id = items.id) FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
        return status, saved, item_id, row, appearances(db, item_id)

    status, saved, item_id, row, kinds = run(site, body)
    assert status == 200
    assert (saved["item_id"], saved["known"]) == (item_id, True)
    assert row == ("From the feed", None, "2026-11-01T10:00:00Z")
    assert kinds == [("pages",), ("rss",)]
    assert site.asked == []


def test_a_page_whose_canonical_url_is_known_is_not_stored_twice(run, call):
    canonical = "https://news.example.com/a-story"
    page = article(f'<title>A story</title><link rel="canonical" href="{canonical}">')
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=page)})

    async def body(db, headers):
        entry = Entry(guid="g1", url=canonical, title="From the feed")
        item_id = store_entry(db, add_source(db), entry, NOW).item_id
        _, saved = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        [count] = db.execute("SELECT count(*) FROM items").fetchone()
        return item_id, saved, count

    item_id, saved, count = run(site, body)
    assert (saved["item_id"], saved["known"]) == (item_id, True)
    assert count == 1


def test_a_new_page_takes_its_canonical_url(run, call):
    canonical = "https://news.example.com/a-story"
    page = article(f'<title>A story</title><link rel="canonical" href="{canonical}">')
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=page)})

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        return db.execute(
            "SELECT url, url_key FROM items WHERE id = ?", (saved["item_id"],)
        ).fetchone()

    assert run(site, body) == (canonical, url_key(canonical))


def test_a_page_with_no_text_is_title_only_and_a_pdf_takes_its_file_name(run, call):
    pdf_url = "https://news.example.com/files/annual%0Areport%00.pdf"
    empty = b"<!doctype html><html><head><title>Only \x1b a title</title></head></html>"
    site = Site(
        {
            PAGE_URL: httpx2.Response(200, headers=HTML, content=empty),
            pdf_url: httpx2.Response(
                200, headers={"Content-Type": "application/pdf"}, content=b"%PDF"
            ),
        }
    )

    async def body(db, headers):
        rows = []
        for url in (PAGE_URL, pdf_url):
            _, saved = await call(headers, "POST", "/api/pages", {"url": url})
            rows.append(
                db.execute(
                    "SELECT title, content_from FROM items WHERE id = ?",
                    (saved["item_id"],),
                ).fetchone()
            )
        return rows

    assert run(site, body) == [("Only a title", "none"), ("annual report .pdf", "pdf")]


@pytest.mark.parametrize(
    ("url", "answer", "code"),
    [
        ("ftp://news.example.com/a", None, "unsupported_url"),
        ("not a url", None, "unsupported_url"),
        (PAGE_URL, httpx2.Response(404), "source_unreachable"),
        (
            PAGE_URL,
            httpx2.Response(
                200, headers={**HTML, "cf-mitigated": "challenge"}, content=STORY
            ),
            "source_unreachable",
        ),
        (PAGE_URL, httpx2.Response(200, headers=XML, content=b"<rss/>"), "not_a_page"),
        (
            PAGE_URL,
            httpx2.Response(200, headers={"Content-Type": "image/png"}, content=b"x"),
            "not_a_page",
        ),
    ],
)
def test_a_page_that_cant_be_saved_stores_nothing(run, call, url, answer, code):
    site = Site({PAGE_URL: answer} if answer else {})

    async def body(db, headers):
        status, problem = await call(headers, "POST", "/api/pages", {"url": url})
        [items] = db.execute("SELECT count(*) FROM items").fetchone()
        return status, problem["code"], items, saved_pages(db)

    status, problem_code, items, pages = run(site, body)
    assert status in (422, 502)
    assert (problem_code, items, pages) == (code, 0, [])


def test_saving_a_bot_check_only_its_page_tells_says_so(run, call):
    check = httpx2.Response(
        200,
        headers=HTML,
        content=b"<html><head><script src='/cdn-cgi/challenge-platform/x.js'></script>"
        b"</head><body><p>Checking your browser.</p></body></html>",
    )

    async def body(db, headers):
        reply = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        return reply, db.execute("SELECT count(*) FROM items").fetchone()

    (answered, problem), count = run(Site({PAGE_URL: check}), body)
    assert (answered, problem["code"]) == (502, "source_unreachable")
    assert problem["detail"] == "The site asked for a bot check."
    assert count == (0,)


@pytest.mark.parametrize("status", [200, 403])
def test_saving_a_bot_check_says_so_whatever_its_status(run, call, status):
    check = httpx2.Response(
        status, headers={**HTML, "cf-mitigated": "challenge"}, content=STORY
    )

    async def body(db, headers):
        return await call(headers, "POST", "/api/pages", {"url": PAGE_URL})

    answered, problem = run(Site({PAGE_URL: check}), body)
    assert (answered, problem["code"]) == (502, "source_unreachable")
    assert problem["detail"] == "The site asked for a bot check."


def test_a_link_to_a_site_turned_off_is_refused_even_after_a_redirect(
    run, call, reddit_off
):
    thread = "https://www.reddit.com/r/name/comments/abc/title/"
    site = Site({PAGE_URL: httpx2.Response(302, headers={"location": thread})})

    async def body(db, headers):
        return [
            await call(headers, "POST", "/api/pages", {"url": url})
            for url in (thread, PAGE_URL)
        ]

    answers = run(site, body)

    assert [(s, problem["code"]) for s, problem in answers] == [
        (422, "site_turned_off")
    ] * 2


def test_saved_pages_is_never_fetched_and_only_renamed_or_deleted(run, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        [(source_id, *_)] = saved_pages(db)
        path = f"/api/sources/{source_id}"
        await call(headers, "POST", "/api/sources/refresh")
        await call(headers, "POST", f"{path}/fetch")
        [due] = db.execute(
            "SELECT next_fetch_at FROM sources WHERE id = ?", (source_id,)
        ).fetchone()
        refused = [
            await call(headers, "PATCH", path, change)
            for change in ({"paused": True}, {"text_from": "feed"}, {"url": PAGE_URL})
        ]
        status, renamed = await call(headers, "PATCH", path, {"custom_title": "Later"})
        deleted, _ = await call(headers, "DELETE", path)
        [items] = db.execute("SELECT count(*) FROM items").fetchone()
        return due, refused, status, renamed["title"], deleted, items

    due, refused, status, title, deleted, items = run(site, body)
    assert due is None
    assert [(s, p["code"]) for s, p in refused] == [(409, "saved_pages")] * 3
    assert (status, title) == (200, "Later")
    assert (deleted, items) == (204, 0)
    assert site.asked == [PAGE_URL]


def test_opml_export_leaves_saved_pages_out(run, app, asgi_get, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        add_source(db, title="A feed")
        await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        reply = await asgi_get(app, "/api/opml", headers)
        return reply.body.decode()

    opml = run(site, body)
    assert "A feed" in opml
    assert "Saved pages" not in opml
    assert "feedora:pages" not in opml


def test_opml_import_works_once_a_page_is_saved(run, call):
    feed = (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>'
        b"</channel></rss>"
    )
    feed_url = "https://blog.example.com/feed"
    opml = (
        '<?xml version="1.0"?><opml version="2.0"><body>'
        f'<outline type="rss" text="Blog" xmlUrl="{feed_url}"/></body></opml>'
    )
    site = Site(
        {
            PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY),
            feed_url: httpx2.Response(200, headers=XML, content=feed),
        }
    )

    async def body(db, headers):
        await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        return await call(headers, "POST", "/api/opml", {"opml": opml})

    status, summary = run(site, body)
    assert status == 200, summary
    assert [s["title"] for s in summary["added"]] == ["Blog"]


def test_resuming_saved_pages_is_refused_too(run, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        [(source_id, *_)] = saved_pages(db)
        return await call(
            headers, "PATCH", f"/api/sources/{source_id}", {"paused": False}
        )

    status, problem = run(site, body)
    assert (status, problem["code"]) == (409, "saved_pages")


def test_a_page_known_by_its_address_after_redirects_is_not_fetched_twice(run, call):
    short = "https://sho.rt/x"
    site = Site(
        {
            short: httpx2.Response(301, headers={"Location": PAGE_URL}),
            PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY),
        }
    )

    async def body(db, headers):
        entry = Entry(guid="g1", url=PAGE_URL, title="From the feed")
        item_id = store_entry(db, add_source(db), entry, NOW).item_id
        _, saved = await call(headers, "POST", "/api/pages", {"url": short})
        [count] = db.execute("SELECT count(*) FROM items").fetchone()
        return item_id, saved, count, appearances(db, item_id)

    item_id, saved, count, kinds = run(site, body)
    assert (saved["item_id"], saved["known"]) == (item_id, True)
    assert (count, kinds) == (1, [("pages",), ("rss",)])


def test_deleting_a_saved_page_deletes_the_article_and_keeps_the_source(run, call):
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        item_id = saved["item_id"]
        set_state(db, item_id, starred_at=NOW)
        status, _ = await call(headers, "DELETE", f"/api/pages/{item_id}")
        counts = db.execute(
            "SELECT (SELECT count(*) FROM items), (SELECT count(*) FROM item_state),"
            " (SELECT count(*) FROM item_sources),"
            " (SELECT count(*) FROM items_fts WHERE items_fts MATCH 'plenty')"
        ).fetchone()
        _, sources = await call(headers, "GET", "/api/sources")
        again, problem = await call(headers, "DELETE", f"/api/pages/{item_id}")
        return status, counts, sources, again, problem["code"]

    status, counts, sources, again, code = run(site, body)
    assert status == 204
    assert counts == (0, 0, 0, 0)
    # Kept, with no article: the sidebar hides it.
    [source] = sources
    assert (source["kind"], source["unread"], source["last_new_at"]) == (
        "pages",
        0,
        None,
    )
    assert (again, code) == (404, "not_found")


def test_deleting_a_saved_page_also_in_a_feed_only_leaves_saved_pages(run, call):
    site = Site({})

    async def body(db, headers):
        feed_id = add_source(db)
        entry = Entry(guid="g1", url=PAGE_URL, title="From the feed")
        item_id = store_entry(db, feed_id, entry, NOW).item_id
        set_state(db, item_id, read_at=NOW, starred_at=NOW)
        await call(headers, "POST", "/api/pages", {"url": PAGE_URL})
        status, _ = await call(headers, "DELETE", f"/api/pages/{item_id}")
        state = db.execute(
            "SELECT read_at, starred_at FROM item_state WHERE item_id = ?", (item_id,)
        ).fetchone()
        kept = db.execute(
            "SELECT (SELECT count(*) FROM items),"
            " (SELECT count(*) FROM items_fts WHERE rowid = ?)",
            (item_id,),
        ).fetchone()
        return status, appearances(db, item_id), state, kept

    status, kinds, state, kept = run(site, body)
    assert status == 204
    assert kinds == [("rss",)]
    assert kept == (1, 1)
    assert state == ("2026-11-01T10:00:00Z", "2026-11-01T10:00:00Z")


def test_only_saved_pages_can_be_deleted_one_by_one(run, call):
    site = Site({})

    async def body(db, headers):
        entry = Entry(guid="g1", url=PAGE_URL, title="From the feed")
        item_id = store_entry(db, add_source(db), entry, NOW).item_id
        feed = await call(headers, "DELETE", f"/api/pages/{item_id}")
        unknown = await call(headers, "DELETE", "/api/pages/999")
        [items] = db.execute("SELECT count(*) FROM items").fetchone()
        return feed, unknown, items

    feed, unknown, items = run(site, body)
    assert [(s, p["code"]) for s, p in (feed, unknown)] == [(404, "not_found")] * 2
    assert items == 1


@pytest.mark.parametrize(
    ("head", "body", "date"),
    [
        (
            '<meta name="DC.date.issued" content="2024-10-07">',
            "",
            "2024-10-07T00:00:00+00:00",
        ),
        (
            "",
            '<time itemprop="datePublished" datetime="2024-10-07T09:30:00+02:00">'
            "Oct 7</time>",
            # In UTC.
            "2024-10-07T07:30:00+00:00",
        ),
        (
            '<script type="application/ld+json">{"@type": "NewsArticle",'
            ' "datePublished": "2024-10-07T10:00:00Z"}</script>',
            "",
            "2024-10-07T10:00:00+00:00",
        ),
        ('<meta property="article:published_time" content="not a date">', "", None),
        ("", "<p>Released on 13 March 2018. Copyright 2001-2026.</p>", None),
    ],
    ids=["meta", "itemprop", "json-ld", "invalid", "only in the text"],
)
def test_a_saved_page_takes_only_the_date_it_declares(head, body, date):
    tree = load_html(f"<html><head>{head}</head><body>{body}</body></html>")
    assert tree is not None
    found = declared_date(tree)
    assert (found.isoformat() if found else None) == date


THREAD_URL = "https://news.ycombinator.com/item?id=8863"
ITEM_API = "https://hn.algolia.com/api/v1/items/8863"


def hn_item(url: str | None, text: str | None = None, **fields) -> httpx2.Response:
    story = {
        "id": 8863,
        "type": "story",
        "title": "My YC app: Dropbox",
        "author": "dhouston",
        "created_at_i": 1175714200,
        "url": url,
        "text": text,
        "children": [],
        **fields,
    }
    return httpx2.Response(
        200, json=story, headers={"Content-Type": "application/json"}
    )


def discussions(db, item_id):
    return db.execute(
        "SELECT s.kind, a.comments_url FROM item_sources a"
        " JOIN sources s ON s.id = a.source_id WHERE a.item_id = ? ORDER BY s.kind",
        (item_id,),
    ).fetchall()


def test_a_saved_thread_link_saves_the_page_it_links_to(run, call):
    site = Site(
        {
            ITEM_API: hn_item(PAGE_URL),
            PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY),
        }
    )

    async def body(db, headers):
        status, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        assert status == 200, saved
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return item, discussions(db, saved["item_id"])

    item, rows = run(site, body)
    assert (item["url"], item["title"], item["content_from"]) == (
        PAGE_URL,
        "A story",
        "page",
    )
    assert "plenty of words" in item["text"]
    # The thread is its discussion: the reader links to it and summarizes it.
    assert rows == [("pages", THREAD_URL)]
    assert item["has_discussion"] is True
    # HN's own page is never fetched.
    assert site.asked == [ITEM_API, PAGE_URL]


def test_a_saved_ask_hn_thread_is_its_own_text(run, call):
    site = Site(
        {ITEM_API: hn_item(None, "<p>What do you use?<p>Asking for <i>a</i> friend.")}
    )

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return item, discussions(db, saved["item_id"])

    item, rows = run(site, body)
    assert (item["url"], item["title"], item["content_from"]) == (
        THREAD_URL,
        "My YC app: Dropbox",
        "feed",
    )
    assert item["author"] == "dhouston"
    assert "What do you use?" in item["text"] and "friend" in item["text"]
    assert rows == [("pages", THREAD_URL)]
    assert site.asked == [ITEM_API]


@pytest.mark.parametrize(
    "landing",
    [
        # Reddit's share links land on its script check, or a refusal.
        httpx2.Response(200, headers=HTML, content=article("<title>Reddit</title>")),
        httpx2.Response(403, headers=HTML, content=b"blocked"),
    ],
)
def test_a_link_that_redirects_to_a_thread_saves_its_post(run, call, landing):
    share = "https://sho.rt/s/fNjApFwm28"
    site = Site(
        {
            share: httpx2.Response(301, headers={"Location": THREAD_URL}),
            THREAD_URL: landing,
            ITEM_API: hn_item(PAGE_URL),
            PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY),
        }
    )

    async def body(db, headers):
        status, saved = await call(headers, "POST", "/api/pages", {"url": share})
        assert status == 200, saved
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        [count] = db.execute("SELECT count(*) FROM items").fetchone()
        return item, count, discussions(db, saved["item_id"])

    item, count, rows = run(site, body)
    assert (item["url"], item["title"], count) == (PAGE_URL, "A story", 1)
    assert rows == [("pages", THREAD_URL)]
    assert site.asked == [share, THREAD_URL, ITEM_API, PAGE_URL]


def test_a_saved_thread_link_to_a_known_article_adds_its_discussion(run, call):
    site = Site({ITEM_API: hn_item(PAGE_URL)})

    async def body(db, headers):
        feed = add_source(db, title="Blog")
        known = store_entry(
            db, feed, Entry(guid="1", url=PAGE_URL, title="A story"), NOW
        ).item_id
        _, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        return known, saved, discussions(db, known)

    known, saved, rows = run(site, body)
    assert (saved["item_id"], saved["known"]) == (known, True)
    assert rows == [("pages", THREAD_URL), ("rss", None)]


def test_a_thread_linking_to_a_thread_is_its_own_text(run, call):
    other = "https://news.ycombinator.com/item?id=1"
    site = Site({ITEM_API: hn_item(other, "<p>See this thread.")})

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        _, again = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return saved, again, item

    saved, again, item = run(site, body)
    assert (item["url"], item["content_from"]) == (THREAD_URL, "feed")
    # HN's own pages are never fetched, and saving it again finds it.
    assert site.asked == [ITEM_API, ITEM_API]
    assert (again["item_id"], again["known"]) == (saved["item_id"], True)


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(403),
        httpx2.Response(200, headers={"Content-Type": "image/png"}, content=b"\x89PNG"),
    ],
)
@pytest.mark.parametrize(
    ("text", "content_from"), [(None, "none"), ("<p>I built this.</p>", "feed")]
)
def test_a_thread_whose_page_can_t_be_read_is_saved_as_its_post(
    run, call, answer, text, content_from
):
    site = Site({ITEM_API: hn_item(PAGE_URL, text), PAGE_URL: answer})

    async def body(db, headers):
        status, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        assert status == 200, saved
        _, again = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        assert (again["item_id"], again["known"]) == (saved["item_id"], True)
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return item, discussions(db, saved["item_id"])

    item, rows = run(site, body)
    assert (item["url"], item["title"], item["author"]) == (
        PAGE_URL,
        "My YC app: Dropbox",
        "dhouston",
    )
    assert (item["content_from"], item["text"]) == (
        content_from,
        "I built this." if text else None,
    )
    # The post's text is whole however short, and its page was asked for.
    assert item["own_text"] is (text is not None)
    assert item["hacker_news"]["text"] == ("post" if text else None)
    assert item["hacker_news"]["link"] == "unreadable"
    assert rows == [("pages", THREAD_URL)]


def test_a_linked_page_without_a_title_takes_the_post_s(run, call):
    untitled = f"<!doctype html><html><body><p>{TEXT}</p></body></html>".encode()
    site = Site(
        {
            ITEM_API: hn_item(PAGE_URL),
            PAGE_URL: httpx2.Response(200, headers=HTML, content=untitled),
        }
    )

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return item

    item = run(site, body)
    assert (item["url"], item["title"]) == (PAGE_URL, "My YC app: Dropbox")


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (httpx2.Response(404), 422, "no_post"),
        # An item that is no story and belongs to none.
        (hn_item(None, "<p>A comment", title=None, type="comment"), 422, "no_post"),
        (httpx2.Response(503), 502, "source_unreachable"),
    ],
)
def test_a_thread_link_without_a_story_saves_nothing(run, call, answer, status, code):
    site = Site({ITEM_API: answer})

    async def body(db, headers):
        answered, problem = await call(
            headers, "POST", "/api/pages", {"url": THREAD_URL}
        )
        count = db.execute("SELECT count(*) FROM items").fetchone()[0]
        return answered, problem, count

    answered, problem, count = run(site, body)
    assert (answered, problem["code"], count) == (status, code, 0)
    assert "news.ycombinator.com" not in " ".join(site.asked)


def test_a_comment_link_saves_its_story(run, call):
    comment = httpx2.Response(
        200,
        json={"id": 8864, "type": "comment", "text": "<p>Nice", "story_id": 8863},
        headers={"Content-Type": "application/json"},
    )
    site = Site(
        {
            "https://hn.algolia.com/api/v1/items/8864": comment,
            ITEM_API: hn_item(PAGE_URL),
            PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY),
        }
    )

    async def body(db, headers):
        url = "https://news.ycombinator.com/item?id=8864"
        status, saved = await call(headers, "POST", "/api/pages", {"url": url})
        assert status == 200, saved
        return discussions(db, saved["item_id"])

    assert run(site, body) == [("pages", THREAD_URL)]


@pytest.mark.parametrize(
    ("story", "status", "code"),
    [
        (httpx2.Response(404), 422, "no_post"),
        (httpx2.Response(503), 502, "source_unreachable"),
    ],
)
def test_a_comment_whose_story_is_gone_saves_nothing(run, call, story, status, code):
    comment = httpx2.Response(
        200,
        json={"id": 8864, "type": "comment", "text": "<p>Nice", "story_id": 8863},
        headers={"Content-Type": "application/json"},
    )
    site = Site({"https://hn.algolia.com/api/v1/items/8864": comment, ITEM_API: story})

    async def body(db, headers):
        url = "https://news.ycombinator.com/item?id=8864"
        answered, problem = await call(headers, "POST", "/api/pages", {"url": url})
        count = db.execute("SELECT count(*) FROM items").fetchone()[0]
        return answered, problem["code"], count

    assert run(site, body) == (status, code, 0)


def test_an_item_that_is_its_own_story_is_fetched_once(run, call):
    item = hn_item(None, "<p>A comment", title=None, type="comment", story_id=8863)
    site = Site({ITEM_API: item})

    async def body(db, headers):
        answered, problem = await call(
            headers, "POST", "/api/pages", {"url": THREAD_URL}
        )
        return answered, problem["code"]

    assert run(site, body) == (422, "no_post")
    assert site.asked.count(ITEM_API) == 1


def test_a_post_linking_to_a_thread_address_without_a_post_is_its_own_text(run, call):
    bad = "https://news.ycombinator.com/item?id=abc"
    site = Site({ITEM_API: hn_item(bad, "<p>The post's own words")})

    async def body(db, headers):
        status, saved = await call(headers, "POST", "/api/pages", {"url": THREAD_URL})
        assert status == 200, saved
        _, item = await call(headers, "GET", f"/api/items/{saved['item_id']}")
        return item

    item = run(site, body)
    assert (item["url"], item["content_from"]) == (THREAD_URL, "feed")
    assert site.asked == [ITEM_API]


@pytest.mark.parametrize(
    "url",
    [
        "https://news.ycombinator.com/item?id=abc",
        "https://news.ycombinator.com/item",
        "https://news.ycombinator.com/item?id=",
    ],
)
def test_a_thread_address_without_a_post_is_refused_unasked(run, call, url):
    site = Site({})

    async def body(db, headers):
        status, problem = await call(headers, "POST", "/api/pages", {"url": url})
        count = db.execute("SELECT count(*) FROM items").fetchone()[0]
        return status, problem["code"], count

    assert run(site, body) == (422, "no_post", 0)
    assert site.asked == []


def test_another_discussion_site_s_thread_is_saved_from_its_entry(
    run, call, monkeypatch
):
    thread_url = "https://forum.example/t/7"

    async def post(fetcher, site, key):
        return Entry(
            guid=key, url=PAGE_URL, title="On the forum", comments_url=thread_url
        )

    async def no_comments(fetcher, site, key):
        return []

    forum = threads.Site(
        "Forum",
        lambda url: (
            url.removeprefix("https://forum.example/t/") or None
            if url.startswith("https://forum.example/t/")
            else None
        ),
        lambda url: url.startswith("https://forum.example/t/"),
        no_comments,
        post,
    )
    monkeypatch.setattr(thread_sites, "SITES", (*thread_sites.SITES, forum))
    site = Site({PAGE_URL: httpx2.Response(200, headers=HTML, content=STORY)})

    async def body(db, headers):
        _, saved = await call(headers, "POST", "/api/pages", {"url": thread_url})
        return discussions(db, saved["item_id"])

    assert run(site, body) == [("pages", thread_url)]
    assert site.asked == [PAGE_URL]
