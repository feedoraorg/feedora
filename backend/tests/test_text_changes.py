# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json

import httpx2
import pytest
from articles import NOW, set_texts

from feedora.core.http import Fetcher
from feedora.items.storage import Entry, compress, decompress, store_entry
from feedora.items.texts import text_hash

URL = "https://blog.example.com/posts/1"
HTML = {"Content-Type": "text/html; charset=utf-8"}
OLD = "The old text of the article, kept until a new one comes."
PAGE_TEXT = (
    "The page as it reads now, fetched again from the site. Its words replace the"
    " text the reader showed, and search finds them."
)
PAGE = (
    "<!doctype html><html lang='en'><head><title>A post</title></head><body>"
    f"<main><article><h1>A post</h1><p>{PAGE_TEXT}</p></article></main>"
    "</body></html>"
).encode()
FEED_TEXT = "<p>The text the feed itself carries, with <em>its</em> words.</p>"


@pytest.fixture
def run(app, sign_in):
    """Runs a test body in the started app, whose fetcher gets `page` for the
    article's URL: a response, or an error it raises."""

    def run(page, body):
        def answer(request: httpx2.Request) -> httpx2.Response:
            if str(request.url) != URL or page is None:
                return httpx2.Response(404, headers=HTML)
            if isinstance(page, Exception):
                raise page
            return page

        async def started():
            async with app.router.lifespan_context(app):
                await app.state.fetcher.aclose()
                app.state.fetcher = Fetcher(transport=httpx2.MockTransport(answer))
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


@pytest.fixture
def post(app, asgi_get):
    async def post(headers, path):
        reply = await asgi_get(app, path, headers, method="POST")
        return reply.status, json.loads(reply.body)

    return post


def add_article(db, feed_content: str | None = FEED_TEXT) -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, created_at) VALUES"
        " ('rss', 'https://blog.example.com/feed', 'Blog', '2026-11-01T09:00:00Z')"
        " RETURNING id"
    ).fetchone()
    entry = Entry(guid="g1", url=URL, title="A post", content=feed_content)
    item_id = store_entry(db, source_id, entry, NOW).item_id
    db.execute(
        "UPDATE items SET content_from = 'fallback',"
        " content_len = ?, text_hash = ? WHERE id = ?",
        (len(OLD), text_hash(OLD), item_id),
    )
    set_texts(db, item_id, content_md_z=compress(OLD))
    db.execute(
        "UPDATE items_fts SET title = 'A post', content = ? WHERE rowid = ?",
        (OLD, item_id),
    )
    return item_id


def stored(db, item_id):
    content_from, text_z, length, hashed, lang = db.execute(
        "SELECT content_from, t.content_md_z, content_len, text_hash, lang"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    return content_from, decompress(text_z), length, hashed, lang


def found(db, word):
    return [
        rowid
        for [rowid] in db.execute(
            "SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (word,)
        )
    ]


def test_refetch_replaces_the_text_its_search_row_and_hash(run, post):
    async def body(db, headers):
        item_id = add_article(db)
        reply = await post(headers, f"/api/items/{item_id}/refetch")
        return reply, stored(db, item_id), found(db, "fetched"), found(db, "kept")

    (status, item), (content_from, text, length, hashed, lang), new, old = run(
        httpx2.Response(200, headers=HTML, content=PAGE), body
    )

    assert status == 200
    assert item["content_from"] == "page"
    assert item["has_feed_text"] is True
    assert PAGE_TEXT in item["text"]
    assert (content_from, text, hashed, lang) == (
        "page",
        item["text"],
        text_hash(text),
        "en",
    )
    assert length == len(text)
    assert new == [1]
    assert old == []


def test_refetch_gives_an_article_without_a_date_its_page_s(run, post):
    dated = PAGE.replace(
        b"<title>",
        b"<meta property='article:published_time' content='2026-10-30'><title>",
    )

    async def body(db, headers):
        item_id = add_article(db)
        reply = await post(headers, f"/api/items/{item_id}/refetch")
        return reply, db.execute("SELECT published_at FROM items").fetchone()

    (status, item), stored_date = run(
        httpx2.Response(200, headers=HTML, content=dated), body
    )

    assert status == 200
    assert stored_date == ("2026-10-30T00:00:00Z",)
    assert item["published_at"] == "2026-10-30T00:00:00Z"


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(404, headers=HTML, content=b"Not found"),
        httpx2.Response(
            200, headers={"Content-Type": "application/pdf"}, content=b"%PDF"
        ),
        httpx2.Response(200, headers=HTML, content=b"<html><body></body></html>"),
        httpx2.ConnectError("refused"),
    ],
)
def test_a_failed_refetch_keeps_the_old_text(run, post, answer):
    async def body(db, headers):
        item_id = add_article(db)
        reply = await post(headers, f"/api/items/{item_id}/refetch")
        return reply, stored(db, item_id), found(db, "kept")

    (status, problem), (content_from, text, *_), old = run(answer, body)

    assert status == 502
    assert problem["code"] == "page_unavailable"
    assert (content_from, text) == ("fallback", OLD)
    assert old == [1]


def test_use_feed_text_replaces_the_text_with_the_feeds(run, post):
    async def body(db, headers):
        item_id = add_article(db)
        reply = await post(headers, f"/api/items/{item_id}/use-feed-text")
        return reply, stored(db, item_id), found(db, "carries")

    (status, item), (content_from, text, _, hashed, _), new = run(None, body)

    assert status == 200
    assert item["content_from"] == "feed"
    assert item["text"] == text == "The text the feed itself carries, with *its* words."
    assert content_from == "feed"
    assert hashed == text_hash(text)
    assert new == [1]


def test_use_feed_text_without_one_keeps_the_text(run, post):
    async def body(db, headers):
        item_id = add_article(db, feed_content=None)
        reply = await post(headers, f"/api/items/{item_id}/use-feed-text")
        return reply, stored(db, item_id)

    (status, problem), (content_from, text, *_) = run(None, body)

    assert status == 422
    assert problem["code"] == "no_feed_text"
    assert (content_from, text) == ("fallback", OLD)


@pytest.mark.parametrize("action", ["refetch", "use-feed-text"])
def test_an_unknown_article_is_not_found(run, post, action):
    async def body(db, headers):
        return await post(headers, f"/api/items/7/{action}")

    status, problem = run(None, body)

    assert status == 404
    assert problem["code"] == "not_found"


def test_the_reader_knows_whether_the_feed_has_a_text(run, app, asgi_get):
    async def body(db, headers):
        with_text = add_article(db)
        set_texts(db, with_text, feed_content_z=None)
        reply = await asgi_get(app, f"/api/items/{with_text}", headers)
        return json.loads(reply.body)["has_feed_text"]

    assert run(None, body) is False


def test_an_article_deleted_while_its_page_is_fetched_is_not_found(app, sign_in, post):
    async def body():
        async with app.router.lifespan_context(app):
            db = app.state.db.writer

            def answer(request):
                db.execute("DELETE FROM items_fts WHERE rowid = 1")
                db.execute("DELETE FROM items WHERE id = 1")
                return httpx2.Response(200, headers=HTML, content=PAGE)

            await app.state.fetcher.aclose()
            app.state.fetcher = Fetcher(transport=httpx2.MockTransport(answer))
            headers = sign_in(app)
            add_article(db)
            return await post(headers, "/api/items/1/refetch")

    status, problem = asyncio.run(body())

    assert status == 404
    assert problem["code"] == "not_found"


def test_a_late_text_leaves_a_new_article_with_the_same_id_alone(app, sign_in, post):
    async def body():
        async with app.router.lifespan_context(app):
            db = app.state.db.writer

            def answer(request):
                db.execute("DELETE FROM items_fts WHERE rowid = 1")
                db.execute("DELETE FROM items WHERE id = 1")
                [source_id] = db.execute("SELECT id FROM sources").fetchone()
                entry = Entry(guid="g2", url=f"{URL}/other", title="Other")
                assert store_entry(db, source_id, entry, NOW).item_id == 1
                return httpx2.Response(200, headers=HTML, content=PAGE)

            await app.state.fetcher.aclose()
            app.state.fetcher = Fetcher(transport=httpx2.MockTransport(answer))
            headers = sign_in(app)
            add_article(db)
            reply = await post(headers, "/api/items/1/refetch")
            return reply, db.execute("SELECT content_from FROM items").fetchone()

    (status, problem), row = asyncio.run(body())

    assert status == 404
    assert problem["code"] == "not_found"
    assert row[0] is None


def test_feed_text_after_the_page_takes_the_feed_language_back(run, post):
    async def body(db, headers):
        item_id = add_article(db)
        db.execute(
            "UPDATE items SET lang = 'fr', feed_lang = 'fr' WHERE id = ?", (item_id,)
        )
        await post(headers, f"/api/items/{item_id}/refetch")
        page_lang = stored(db, item_id)[4]
        await post(headers, f"/api/items/{item_id}/use-feed-text")
        return page_lang, stored(db, item_id)[4]

    page_lang, feed_lang = run(httpx2.Response(200, headers=HTML, content=PAGE), body)

    assert (page_lang, feed_lang) == ("en", "fr")


def page_blocked(db, item_id):
    [reason] = db.execute(
        "SELECT page_blocked FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    return reason


PAYWALLED = PAGE.replace(
    b"</title>",
    b'</title><script type="application/ld+json">'
    b'{"@type": "NewsArticle", "isAccessibleForFree": false}</script>',
)


def test_refetch_records_a_paywall_and_use_feed_text_keeps_it(run, post):
    async def body(db, headers):
        item_id = add_article(db)
        _, refetched = await post(headers, f"/api/items/{item_id}/refetch")
        _, from_feed = await post(headers, f"/api/items/{item_id}/use-feed-text")
        return refetched, from_feed, page_blocked(db, item_id)

    refetched, from_feed, reason = run(
        httpx2.Response(200, headers=HTML, content=PAYWALLED), body
    )

    assert refetched["page_blocked"] == "paywall"
    assert (from_feed["content_from"], from_feed["page_blocked"]) == (
        "feed",
        "paywall",
    )
    assert reason == "paywall"


def test_refetch_of_a_free_page_clears_the_reason(run, post):
    async def body(db, headers):
        item_id = add_article(db)
        db.execute(
            "UPDATE items SET page_blocked = 'challenge' WHERE id = ?", (item_id,)
        )
        _, item = await post(headers, f"/api/items/{item_id}/refetch")
        return item

    item = run(httpx2.Response(200, headers=HTML, content=PAGE), body)

    assert item["page_blocked"] is None
