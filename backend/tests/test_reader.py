import json

from articles import NOW, add_item, add_source, set_state

from feedora.items.reader import count_words
from feedora.items.storage import Entry, compress, store_entry


async def get(app, asgi_get, headers, item_id):
    reply = await asgi_get(app, f"/api/items/{item_id}", headers)
    return reply.status, json.loads(reply.body)


def test_an_article_comes_with_its_text_sources_and_state(run, app, asgi_get):
    async def body(db, headers):
        blog = add_source(db, title="blog.example.com", custom_title="The blog")
        hn = add_source(db, title="Hacker News")
        entry = Entry(
            guid="g1",
            url="https://example.com/post",
            title="A post",
            author="Ada",
            published_at=NOW,
            lang="fr",
        )
        item_id = store_entry(db, blog, entry, NOW).item_id
        store_entry(
            db,
            hn,
            Entry(
                guid="hn1",
                url="https://example.com/post",
                title="A post",
                comments_url="https://news.ycombinator.com/item?id=1",
            ),
            NOW,
        )
        db.execute(
            "UPDATE items SET content_md_z = ?, content_from = 'page' WHERE id = ?",
            (compress("# A post\n\nSome *words* [here](https://e.com/x)."), item_id),
        )
        set_state(db, item_id, read_at=NOW, starred_at=NOW)
        db.execute("UPDATE item_state SET feedback = -1")
        return await get(app, asgi_get, headers, item_id)

    status, item = run(body)
    assert status == 200
    assert item == {
        "id": 1,
        "title": "A post",
        "url": "https://example.com/post",
        "author": "Ada",
        "published_at": "2026-11-01T10:00:00Z",
        "first_seen_at": "2026-11-01T10:00:00Z",
        "sources": [
            {"id": 1, "title": "The blog", "comments_url": None},
            {
                "id": 2,
                "title": "Hacker News",
                "comments_url": "https://news.ycombinator.com/item?id=1",
            },
        ],
        "text": "# A post\n\nSome *words* [here](https://e.com/x).",
        "content_from": "page",
        "has_feed_text": False,
        "lang": "fr",
        "word_count": 5,
        "read": True,
        "starred": True,
        "feedback": -1,
    }


def test_an_article_not_extracted_yet_has_no_text(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        return await get(app, asgi_get, headers, item_id)

    status, item = run(body)
    assert status == 200
    assert (item["text"], item["content_from"], item["word_count"]) == (None, None, 0)
    assert (item["read"], item["starred"], item["feedback"]) == (False, False, None)


def test_reading_an_article_changes_no_state(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        await get(app, asgi_get, headers, item_id)
        return db.execute("SELECT count(*) FROM item_state").fetchone()

    assert run(body) == (0,)


def test_an_unknown_article_is_not_found(run, app, asgi_get):
    async def body(db, headers):
        return [await get(app, asgi_get, headers, item_id) for item_id in (9, 0, 2**63)]

    [missing, zero, too_big] = run(body)
    assert (missing[0], missing[1]["code"]) == (404, "not_found")
    assert (zero[0], too_big[0]) == (422, 422)


def test_an_article_needs_a_session(run, app, asgi_get):
    async def body(db, headers):
        return await get(app, asgi_get, {}, add_item(db, add_source(db), 1))

    status, problem = run(body)
    assert (status, problem["code"]) == (401, "not_signed_in")


def test_words_leave_out_link_targets_and_markdown_marks():
    markdown = (
        "## Title here\n\n- one item\n- l'été\n\n> quoted\n\n"
        "![a chart](https://e.com/c.png) | cell |\n\n---\n"
    )
    assert count_words(markdown) == 9


def test_words_leave_out_link_targets_with_parentheses():
    # trafilatura writes `](<url>)` for a URL with parentheses.
    markdown = "![](<https://e.example/a_(b)_c.png>) A chart"
    assert count_words(markdown) == 2
