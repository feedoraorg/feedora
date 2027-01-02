# SPDX-License-Identifier: AGPL-3.0-only

import json

from articles import NOW, add_item, add_source, set_state, set_texts

from feedora.core.db import db_time
from feedora.items.reader import expected_seconds
from feedora.items.storage import Entry, compress, store_entry


async def get(app, asgi_get, headers, item_id):
    reply = await asgi_get(app, f"/api/items/{item_id}", headers)
    return reply.status, json.loads(reply.body)


def test_an_article_comes_with_its_text_sources_and_state(run, app, asgi_get):
    async def body(db, headers):
        blog = add_source(db, title="blog.example.com", custom_title="The blog")
        hn = add_source(db, title="Ask HN")
        entry = Entry(
            guid="g1",
            url="https://example.com/post",
            title="A post",
            author="Ada",
            published_at=NOW,
            lang="fr",
            # On no discussion site Feedora knows.
            comments_url="https://example.com/post#comments",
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
        db.execute("UPDATE items SET content_from = 'page' WHERE id = ?", (item_id,))
        set_texts(
            db,
            item_id,
            content_md_z=compress("# A post\n\nSome *words* [here](https://e.com/x)."),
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
        "listed_at": "2026-11-01T10:00:00Z",
        "sources": [
            {
                "id": 1,
                "title": "The blog",
                "comments_url": "https://example.com/post#comments",
                "comments_site": None,
                "sender": None,
            },
            {
                "id": 2,
                "title": "Ask HN",
                "comments_url": "https://news.ycombinator.com/item?id=1",
                "comments_site": "Hacker News",
                "sender": None,
            },
        ],
        "text": "# A post\n\nSome *words* [here](https://e.com/x).",
        "content_from": "page",
        "text_removed": False,
        "page_blocked": None,
        "has_feed_text": False,
        "own_text": False,
        "hacker_news": {
            "author": None,
            "posted_at": None,
            "text": "page",
            "link": None,
        },
        "lang": "fr",
        "media": None,
        "expected_seconds": 1,
        "read": True,
        "starred": True,
        "picked": False,
        "feedback": -1,
        "summary": None,
        "has_discussion": True,
        "discussion_summary": None,
        "translations": [],
        "story": [],
        "topics": [],
        "highlights": [],
    }


def test_an_email_is_its_whole_text_and_names_its_sender(run, app, asgi_get):
    async def body(db, headers):
        [folder] = db.execute(
            "INSERT INTO sources (kind, url, title, created_at) VALUES"
            " ('mail', 'imaps://me:pw@imap.example.com/News', 'News', ?)"
            " RETURNING id",
            (db_time(NOW),),
        ).fetchone()
        blog = add_source(db, title="Blog")
        entry = Entry(
            guid="m1", url="mid:m1@news.example.com", title="Issue 1", author="Weekly"
        )
        email = store_entry(db, folder, entry, NOW).item_id
        post = add_item(db, blog, 2)
        for item_id, came in ((email, "feed"), (post, "feed")):
            db.execute(
                "UPDATE items SET content_from = ? WHERE id = ?", (came, item_id)
            )
            set_texts(db, item_id, content_md_z=compress("Short."))
        listed = await asgi_get(app, "/api/items?view=stream", headers)
        rows = {row["id"]: row for row in json.loads(listed.body)["items"]}
        shown = [await get(app, asgi_get, headers, i) for i in (email, post)]
        return shown, rows[email]["sources"], rows[post]["sources"]

    [(_, email), (_, post)], email_row, post_row = run(body)
    assert email_row == [{"id": 1, "title": "News", "sender": "Weekly"}]
    assert post_row == [{"id": 2, "title": "Blog", "sender": None}]
    assert email["own_text"] is True
    assert email["sources"][0]["sender"] == "Weekly"
    # A feed's excerpt is no post's own words: it may be shortened.
    assert post["own_text"] is False
    assert post["sources"][0]["sender"] is None


def test_an_article_not_extracted_yet_has_no_text(run, app, asgi_get):
    async def body(db, headers):
        item_id = add_item(db, add_source(db), 1)
        return await get(app, asgi_get, headers, item_id)

    status, item = run(body)
    assert status == 200
    assert (item["text"], item["content_from"], item["expected_seconds"]) == (
        None,
        None,
        0,
    )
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


def test_reading_counts_990_letters_a_minute_in_any_language():
    # 990 letters and digits: one minute, whatever the words' length.
    assert expected_seconds("été " * 330) == 60
    assert expected_seconds("a1 " * 495) == 60
    assert expected_seconds("aujourd'hui " * 99) == 60


def test_reading_counts_300_cjk_characters_a_minute():
    # Han, kana and Hangul, none separated by spaces; punctuation is free.
    assert expected_seconds("読書。" * 150) == 60
    assert expected_seconds("ひらがなカタカナ" * 25 + "한국어" * 100) == 100


def test_reading_leaves_out_link_targets_and_markdown_marks():
    markdown = (
        "## Title\n\n- one\n- l'été\n\n> quoted\n\n"
        "![a chart](https://e.com/c.png) | cell |\n\n---\n"
    )
    # Title one lété quoted a chart cell: 28 letters.
    assert expected_seconds(markdown * 99) == round(28 * 99 * 60 / 990)
    # trafilatura writes `](<url>)` for a URL with parentheses.
    assert expected_seconds("![](<https://e.example/a_(b)_c.png>) A chart" * 99) == 36


def test_an_article_that_is_a_thread_is_its_own_discussion(run, app, asgi_get):
    # A subreddit's newest posts, read with rules that give no comments link,
    # or a subreddit's feed: each post is its own comments page.
    thread = "https://www.reddit.com/r/selfhosted/comments/1abcde/a_post/"

    async def body(db, headers):
        source = add_source(db, title="r/selfhosted new")
        item_id = store_entry(
            db, source, Entry(guid="g1", url=thread, title="A post"), NOW
        ).item_id
        return await get(app, asgi_get, headers, item_id)

    status, item = run(body)
    assert status == 200
    assert item["sources"] == [
        {
            "id": 1,
            "title": "r/selfhosted new",
            "comments_url": thread,
            "comments_site": "Reddit",
            "sender": None,
        }
    ]
    assert item["has_discussion"] is True


def test_an_article_elsewhere_gains_no_discussion_of_its_own(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db, title="Blog")
        item_id = store_entry(
            db,
            source,
            Entry(guid="g1", url="https://www.reddit.com/r/selfhosted/", title="r"),
            NOW,
        ).item_id
        return await get(app, asgi_get, headers, item_id)

    status, item = run(body)
    assert status == 200
    assert item["sources"][0]["comments_url"] is None
    assert item["has_discussion"] is False
