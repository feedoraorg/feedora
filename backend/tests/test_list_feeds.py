# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import xml.etree.ElementTree as ET
from datetime import timedelta

import pytest
from articles import NOW, add_item, add_source, hide, set_state

from feedora.app import create_app
from feedora.auth.accounts import create_account
from feedora.core.config import load_config
from feedora.core.db import transaction
from feedora.published.atom import starred_name

A = "{http://www.w3.org/2005/Atom}"


@pytest.fixture
def app(tmp_path):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    return create_app(load_config(env))


@pytest.fixture
def run(app, sign_in):
    def run(body):
        async def started():
            async with app.router.lifespan_context(app):
                return await body(app.state.db.writer, sign_in(app))

        return asyncio.run(started())

    return run


async def send(app, asgi_get, headers, method, path, body=None):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


async def publish(app, asgi_get, headers, **body):
    status, feed = await send(app, asgi_get, headers, "POST", "/api/list-feeds", body)
    assert status == 200, feed
    return feed


async def fetch(app, asgi_get, url, headers=None):
    """The feed at `url`, as a feed reader asks: no cookie, no origin."""
    return await asgi_get(app, url.removeprefix("https://feedora.example.com"), headers)


def entries(reply):
    root = ET.fromstring(reply.body)
    return [
        (entry.findtext(f"{A}title"), one(entry, f"{A}link").get("href"))
        for entry in root.iter(f"{A}entry")
    ]


def one(parent, path):
    found = parent.find(path)
    assert found is not None, path
    return found


def add_topic(db, name, user_id=1) -> int:
    with transaction(db):
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (?, ?, '', '', 0.77) RETURNING id",
            (user_id, name),
        ).fetchone()
    return topic


def tag(db, item_id, topic_id) -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
            " VALUES (?, ?, 1.0, 'user')",
            (item_id, topic_id),
        )


def add_summary(db, item_id, text, lang="en") -> None:
    with transaction(db):
        db.execute(
            "INSERT INTO summaries (item_id, kind, lang, text, model, prompt_hash,"
            " shortened, created_at) VALUES (?, 'article', ?, ?, 'm', 'p', 0,"
            " '2026-11-01T00:00:00Z')",
            (item_id, lang, text),
        )


def test_starred_feed_lists_the_stars_newest_first_without_a_session(
    run, asgi_get, app
):
    async def body(db, headers):
        source = add_source(db, "Example")
        older, newer, _plain, hidden = (add_item(db, source, n) for n in range(4))
        set_state(db, older, starred_at=NOW)
        set_state(db, newer, starred_at=NOW + timedelta(hours=1))
        set_state(db, hidden, starred_at=NOW + timedelta(hours=2))
        hide(db, hidden)
        feed = await publish(app, asgi_get, headers, view="starred")
        assert feed["view"] == "starred"
        assert feed["list_id"] is None and feed["name"] is None
        assert feed["url"].startswith("https://feedora.example.com/feeds/")
        reply = await fetch(app, asgi_get, feed["url"])
        assert reply.status == 200
        assert reply.headers["content-type"] == "application/atom+xml; charset=utf-8"
        assert reply.headers["cache-control"] == "private, max-age=900"
        assert reply.headers["x-robots-tag"] == "noindex"
        assert entries(reply) == [
            ("A1", "https://example.com/1"),
            ("A0", "https://example.com/0"),
        ]
        root = ET.fromstring(reply.body)
        assert root.findtext(f"{A}title") == "Starred · Feedora"
        assert root.findtext(f"{A}id", "").startswith(
            f"tag:feedora.example.com,2026:feed/{feed['id']}/20"
        )
        entry = one(root, f"{A}entry")
        assert entry.findtext(f"{A}id") == "https://example.com/1"
        related = one(entry, f"{A}link[@rel='related']")
        assert related.get("href") == (
            f"https://feedora.example.com/starred/item/{newer}"
        )
        assert one(entry, f"{A}category").get("term") == "Example"
        assert entry.findtext(f"{A}updated") == "2026-11-01T10:00:00Z"

    run(body)


def test_publishing_twice_gives_the_same_feed(run, asgi_get, app):
    async def body(db, headers):
        first = await publish(app, asgi_get, headers, view="starred")
        again = await publish(app, asgi_get, headers, view="starred")
        assert again == first

    run(body)


def test_topic_feed_has_its_articles_and_goes_with_the_topic(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        topic = add_topic(db, "Security")
        tagged = add_item(db, source, 1)
        add_item(db, source, 2)
        tag(db, tagged, topic)
        feed = await publish(app, asgi_get, headers, view="topic", id=topic)
        assert (feed["view"], feed["list_id"], feed["name"]) == (
            "topic",
            topic,
            "Security",
        )
        reply = await fetch(app, asgi_get, feed["url"])
        assert entries(reply) == [("A1", "https://example.com/1")]
        root = ET.fromstring(reply.body)
        assert root.findtext(f"{A}title") == "Security · Feedora"
        alternate = one(root, f"{A}link[@rel='alternate']").get("href")
        assert alternate == f"https://feedora.example.com/topic/{topic}"
        with transaction(db):
            db.execute("DELETE FROM topics WHERE id = ?", (topic,))
        assert (await fetch(app, asgi_get, feed["url"])).status == 404

    run(body)


def test_category_feed_has_its_sources_articles_and_goes_with_it(run, asgi_get, app):
    async def body(db, headers):
        inside, outside = add_source(db, "In"), add_source(db, "Out")
        add_item(db, inside, 1)
        add_item(db, outside, 2)
        status, _ = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            f"/api/sources/{inside}",
            {"category": "News"},
        )
        assert status == 200
        [category] = db.execute("SELECT id FROM categories").fetchone()
        feed = await publish(app, asgi_get, headers, view="category", id=category)
        assert (feed["view"], feed["list_id"], feed["name"]) == (
            "category",
            category,
            "News",
        )
        reply = await fetch(app, asgi_get, feed["url"])
        assert entries(reply) == [("A1", "https://example.com/1")]
        alternate = one(ET.fromstring(reply.body), f"{A}link[@rel='alternate']")
        assert (
            alternate.get("href") == f"https://feedora.example.com/category/{category}"
        )
        # Left by its last source, the category goes, and its feed.
        await send(
            app, asgi_get, headers, "PATCH", f"/api/sources/{inside}", {"category": ""}
        )
        assert (await fetch(app, asgi_get, feed["url"])).status == 404
        _, listed = await send(app, asgi_get, headers, "GET", "/api/list-feeds")
        assert listed == []

    run(body)


def test_saved_search_feed_has_its_matches_and_goes_with_it(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        add_item(db, source, 1, title="Rust release")
        add_item(db, source, 2, title="Gardening")
        status, saved = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/saved-searches",
            {"name": "Rust", "query": "rust"},
        )
        assert status == 201
        feed = await publish(app, asgi_get, headers, view="saved", id=saved["id"])
        assert feed["name"] == "Rust"
        reply = await fetch(app, asgi_get, feed["url"])
        assert entries(reply) == [("Rust release", "https://example.com/1")]
        status, _ = await send(
            app, asgi_get, headers, "DELETE", f"/api/saved-searches/{saved['id']}"
        )
        assert status == 204
        assert (await fetch(app, asgi_get, feed["url"])).status == 404

    run(body)


def test_summary_tldr_and_author_in_the_output_language(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        topic = add_topic(db, "T")
        english, french = add_item(db, source, 1), add_item(db, source, 2)
        db.execute("UPDATE items SET author = 'Ada' WHERE id = ?", (english,))
        for item in (english, french):
            tag(db, item, topic)
        add_summary(db, english, "The **gist**.\n- one point\n- another")
        add_summary(db, french, "L'essentiel.\n- un point", lang="fr")
        feed = await publish(app, asgi_get, headers, view="topic", id=topic)
        root = ET.fromstring((await fetch(app, asgi_get, feed["url"])).body)
        by_title = {e.findtext(f"{A}title"): e for e in root.iter(f"{A}entry")}
        summary = one(by_title["A1"], f"{A}summary")
        assert (summary.text, summary.get("type")) == ("The **gist**.", "text")
        assert by_title["A1"].findtext(f"{A}author/{A}name") == "Ada"
        assert by_title["A2"].find(f"{A}summary") is None
        assert by_title["A2"].find(f"{A}author") is None

    run(body)


def test_an_email_gives_neither_the_mailboxs_address_nor_its_message_id(
    run, asgi_get, app
):
    async def body(db, headers):
        inbox = add_source(db, "reader@example.org inbox")
        for n in (1, 2):
            mail = add_item(db, inbox, n, url=f"mid:for-reader.{n}@news.example.com")
            set_state(db, mail, starred_at=NOW + timedelta(hours=n))
        feed = await publish(app, asgi_get, headers, view="starred")
        reply = await fetch(app, asgi_get, feed["url"])
        text = reply.body.decode()
        assert "reader@example.org" not in text and "for-reader" not in text
        second, first = ET.fromstring(reply.body).iter(f"{A}entry")
        [link] = second.iter(f"{A}link")
        assert link.get("rel") == "alternate"
        assert link.get("href") == f"https://feedora.example.com/starred/item/{mail}"
        assert one(second, f"{A}category").get("term") == "Inbox"
        ids = [one(entry, f"{A}id").text or "" for entry in (first, second)]
        assert len(set(ids)) == 2
        assert all(i.startswith("tag:feedora.example.com,2026:email/") for i in ids)

    run(body)


def test_new_address_stops_the_old_one(run, asgi_get, app):
    async def body(db, headers):
        feed = await publish(app, asgi_get, headers, view="starred")
        first = await fetch(app, asgi_get, feed["url"])
        status, moved = await send(
            app, asgi_get, headers, "POST", f"/api/list-feeds/{feed['id']}/address"
        )
        assert status == 200
        assert moved["id"] == feed["id"] and moved["url"] != feed["url"]
        assert (await fetch(app, asgi_get, feed["url"])).status == 404
        reply = await fetch(app, asgi_get, moved["url"])
        assert reply.status == 200
        # The feed keeps its id across addresses.
        feed_id = ET.fromstring(reply.body).findtext(f"{A}id")
        assert feed_id == ET.fromstring(first.body).findtext(f"{A}id")

    run(body)


def test_turning_off_stops_the_address(run, asgi_get, app):
    async def body(db, headers):
        feed = await publish(app, asgi_get, headers, view="starred")
        path = f"/api/list-feeds/{feed['id']}"
        assert (await send(app, asgi_get, headers, "DELETE", path))[0] == 204
        assert (await fetch(app, asgi_get, feed["url"])).status == 404
        assert (await send(app, asgi_get, headers, "DELETE", path))[0] == 404
        status, _ = await send(app, asgi_get, headers, "POST", f"{path}/address")
        assert status == 404

    run(body)


def test_unknown_and_malformed_tokens_are_not_found(run, asgi_get, app):
    async def body(db, headers):
        await publish(app, asgi_get, headers, view="starred")
        for token in ("x" * 43, "short", "x" * 42 + "!"):
            reply = await asgi_get(app, f"/feeds/{token}")
            assert reply.status == 404, token

    run(body)


def test_unchanged_feed_answers_not_modified(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        feed = await publish(app, asgi_get, headers, view="starred")
        first = await fetch(app, asgi_get, feed["url"])
        etag = first.headers["etag"]
        again = await fetch(app, asgi_get, feed["url"], {"if-none-match": etag})
        assert again.status == 304 and again.body == b""
        weak = await fetch(app, asgi_get, feed["url"], {"if-none-match": f"W/{etag}"})
        assert weak.status == 304
        set_state(db, add_item(db, source, 1), starred_at=NOW)
        changed = await fetch(app, asgi_get, feed["url"], {"if-none-match": etag})
        assert changed.status == 200 and changed.headers["etag"] != etag

    run(body)


def test_publish_refuses_what_the_list_refuses(run, asgi_get, app):
    async def body(db, headers):
        with transaction(db):
            other = create_account(db, "Other", "hash", "user", NOW)
        theirs = add_topic(db, "Theirs", user_id=other)
        for list_body, expected in (
            ({"view": "topic"}, 422),
            ({"view": "starred", "id": 1}, 422),
            ({"view": "stream"}, 422),
            ({"view": "topic", "id": theirs}, 404),
            ({"view": "saved", "id": 99}, 404),
        ):
            status, _ = await send(
                app, asgi_get, headers, "POST", "/api/list-feeds", list_body
            )
            assert status == expected, list_body

    run(body)


def test_list_shows_starred_first_then_by_name(run, asgi_get, app):
    async def body(db, headers):
        zeta, alpha = add_topic(db, "zeta"), add_topic(db, "Alpha")
        for topic in (zeta, alpha):
            await publish(app, asgi_get, headers, view="topic", id=topic)
        await publish(app, asgi_get, headers, view="starred")
        status, feeds = await send(app, asgi_get, headers, "GET", "/api/list-feeds")
        assert status == 200
        assert [feed["name"] for feed in feeds] == [None, "Alpha", "zeta"]

    run(body)


def test_feed_addresses_need_a_session(run, asgi_get, app):
    async def body(db, headers):
        reply = await asgi_get(app, "/api/list-feeds")
        assert reply.status == 401

    run(body)


def test_text_xml_cannot_hold_is_left_out(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db, "Bad\x01 name")
        set_state(db, add_item(db, source, 1, title="Bell\x07 title"), starred_at=NOW)
        feed = await publish(app, asgi_get, headers, view="starred")
        reply = await fetch(app, asgi_get, feed["url"])
        assert entries(reply) == [("Bell title", "https://example.com/1")]
        entry = one(ET.fromstring(reply.body), f"{A}entry")
        assert one(entry, f"{A}category").get("term") == "Bad name"

    run(body)


def test_feeds_answer_head_and_refuse_other_methods(run, asgi_get, app):
    async def body(db, headers):
        feed = await publish(app, asgi_get, headers, view="starred")
        path = feed["url"].removeprefix("https://feedora.example.com")
        head = await asgi_get(app, path, method="HEAD")
        assert head.status == 200
        assert head.headers["content-type"].startswith("application/atom+xml")
        # Even from Feedora's own pages, which pass the origin check.
        posted = await asgi_get(app, path, headers, method="POST")
        assert posted.status == 405

    run(body)


def test_another_users_feed_cannot_be_changed(run, asgi_get, app):
    async def body(db, headers):
        with transaction(db):
            other = create_account(db, "Other", "hash", "user", NOW)
            [theirs] = db.execute(
                "INSERT INTO list_feeds (user_id, token, created_at)"
                " VALUES (?, ?, '2026-11-01T00:00:00Z') RETURNING id",
                (other, "t" * 43),
            ).fetchone()
        path = f"/api/list-feeds/{theirs}"
        assert (await send(app, asgi_get, headers, "POST", f"{path}/address"))[0] == 404
        assert (await send(app, asgi_get, headers, "DELETE", path))[0] == 404
        status, feeds = await send(app, asgi_get, headers, "GET", "/api/list-feeds")
        assert (status, feeds) == (200, [])
        assert (await asgi_get(app, "/feeds/" + "t" * 43)).status == 200

    run(body)


def make_web(db, source_id) -> None:
    with transaction(db):
        db.execute("UPDATE sources SET kind = 'web' WHERE id = ?", (source_id,))


def test_a_web_source_is_published_under_its_name(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db, "Page title", custom_title="Lab news")
        make_web(db, source)
        add_item(db, source, 1, title="First")
        other = add_source(db, "Other")
        add_item(db, other, 2, title="Elsewhere")
        feed = await publish(app, asgi_get, headers, view="source", id=source)
        assert feed["view"] == "source"
        assert feed["list_id"] == source and feed["name"] == "Lab news"
        again = await publish(app, asgi_get, headers, view="source", id=source)
        assert again["id"] == feed["id"]
        # Starred's feed is still its own.
        starred = await publish(app, asgi_get, headers, view="starred")
        assert starred["id"] != feed["id"]
        reply = await fetch(app, asgi_get, feed["url"])
        assert reply.status == 200
        root = ET.fromstring(reply.body)
        assert root.findtext(f"{A}title") == "Lab news · Feedora"
        assert entries(reply) == [("First", "https://example.com/1")]
        related = [
            link.get("href")
            for link in root.iter(f"{A}link")
            if link.get("rel") == "related"
        ]
        assert related == [f"https://feedora.example.com/source/{source}/item/1"]

    run(body)


def test_a_source_with_a_feed_of_its_own_is_refused(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        status, problem = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/list-feeds",
            {"view": "source", "id": source},
        )
        assert status == 422 and problem["code"] == "not_published"
        status, _ = await send(
            app, asgi_get, headers, "POST", "/api/list-feeds", {"view": "source"}
        )
        assert status == 422
        status, _ = await send(
            app,
            asgi_get,
            headers,
            "POST",
            "/api/list-feeds",
            {"view": "source", "id": 99},
        )
        assert status == 404

    run(body)


def test_deleting_the_source_deletes_its_feed(run, asgi_get, app):
    async def body(db, headers):
        source = add_source(db)
        make_web(db, source)
        feed = await publish(app, asgi_get, headers, view="source", id=source)
        with transaction(db):
            db.execute("DELETE FROM sources WHERE id = ?", (source,))
        assert (await fetch(app, asgi_get, feed["url"])).status == 404
        status, feeds = await send(app, asgi_get, headers, "GET", "/api/list-feeds")
        assert status == 200 and feeds == []

    run(body)


@pytest.mark.parametrize(
    "proto",
    [
        {},
        # A proxy header names no scheme Feedora writes: there is none to name.
        {"x-forwarded-proto": "https"},
    ],
)
def test_without_a_public_url_addresses_are_relative(
    tmp_path, sign_in, asgi_get, proto
):
    """TLS ends at the reverse proxy, which may not say so: the app writes the
    address from the browser's own origin, and a feed reader resolves the
    feed's links against the address it fetched."""
    app = create_app(load_config({"FEEDORA_DATA_DIR": str(tmp_path)}))

    async def body(db, headers):
        source = add_source(db)
        set_state(db, item := add_item(db, source, 1), starred_at=NOW)
        feed = await publish(app, asgi_get, {**headers, **proto}, view="starred")
        reply = await asgi_get(app, feed["url"], proto)
        root = ET.fromstring(reply.body)
        links = {
            (parent.tag, link.get("rel")): link.get("href")
            for parent in (root, one(root, f"{A}entry"))
            for link in parent.findall(f"{A}link")
        }
        return feed["url"], root.findtext(f"{A}id"), links, item

    async def started():
        async with app.router.lifespan_context(app):
            return await body(app.state.db.writer, sign_in(app))

    url, feed_id, links, item = asyncio.run(started())
    assert url.startswith("/feeds/")
    assert links == {
        (f"{A}feed", "self"): url,
        (f"{A}feed", "alternate"): "/starred",
        (f"{A}entry", "alternate"): "https://example.com/1",
        (f"{A}entry", "related"): f"/starred/item/{item}",
    }
    # The id names the request's Host, as it did before: it never changes.
    assert feed_id.startswith("tag:feedora.example.com,2026:feed/")


def test_starred_feed_is_named_in_its_language(run, asgi_get, app):
    async def body(db, headers):
        language = {"tag": "zh-TW", "name": "Chinese (Taiwan)"}
        status, _ = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            "/api/settings",
            {"ai_output_language": language},
        )
        assert status == 200
        feed = await publish(app, asgi_get, headers, view="starred")
        root = ET.fromstring((await fetch(app, asgi_get, feed["url"])).body)
        assert root.findtext(f"{A}title") == "收藏 · Feedora"

    run(body)


@pytest.mark.parametrize(
    ("tag", "name"),
    [
        ("fr", "Favoris"),
        ("pt-BR", "Favoritos"),
        ("zh", "收藏"),
        ("zh-Hant-HK", "收藏"),
        ("ja", "お気に入り"),
        ("eo", "Starred"),
    ],
)
def test_starred_is_named_by_the_primary_language(tag, name):
    assert starred_name(tag) == name
