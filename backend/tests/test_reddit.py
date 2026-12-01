"""Reddit as a discussion site (architecture §11.5): its links, its threads
read through the signed-in browser (a fake chromedriver here), and its posts
saved from a pasted link."""

import html
import json

import httpx2
import pytest
from test_browser import FakeDriver
from test_discussion import OUTPUT, appear, failure, set_up, summarize

from feedora.ai import reddit
from feedora.ai.threads import POST, Comment
from feedora.browser import pages
from feedora.browser.webdriver import Availability, Browser, BrowserError
from feedora.core import http
from feedora.core.db import transaction
from feedora.core.http import Fetcher
from feedora.items.extraction import Text, write_text
from feedora.items.storage import decompress

POST_URL = "https://www.reddit.com/r/selfhosted/comments/1y0g6t5/a_faster_sqlite/"
JSON_URL = "https://www.reddit.com/comments/1y0g6t5/.json?limit=500&raw_json=1"
SHARED = "https://example.com/faster-sqlite"
BLOCKED = (
    "<html><body><h1>whoa there, pardner!</h1>"
    "<p>You've been blocked by network security.</p></body></html>"
)


@pytest.fixture(autouse=True)
def public(monkeypatch):
    async def resolve(host, port):
        return ["151.101.1.140"]

    monkeypatch.setattr(http, "_resolve", resolve)
    monkeypatch.setattr(pages, "SETTLE", 0.0)
    monkeypatch.setattr(pages, "POLL_INTERVAL", 0.0)
    # A page that never shows the JSON is judged as it is at once.
    monkeypatch.setattr(pages, "SHOW_TIMEOUT", 0.0)


def t1(author, body, replies=(), created=1_794_211_500):
    return {
        "kind": "t1",
        "data": {
            "author": author,
            "body": body,
            "created_utc": created,
            "replies": {"kind": "Listing", "data": {"children": list(replies)}}
            if replies
            else "",
        },
    }


def answer(post=None, comments=()):
    post = {
        "id": "1y0g6t5",
        "title": "A faster SQLite",
        "author": "poster",
        "selftext": "",
        "selftext_html": None,
        "is_self": False,
        "url": SHARED,
        "url_overridden_by_dest": SHARED,
        "permalink": "/r/selfhosted/comments/1y0g6t5/a_faster_sqlite/",
        "created_utc": 1_794_211_000.0,
        **(post or {}),
    }
    return [
        {"kind": "Listing", "data": {"children": [{"kind": "t3", "data": post}]}},
        {"kind": "Listing", "data": {"children": list(comments)}},
    ]


THREAD = answer(
    comments=[
        t1(
            "alice",
            "WAL mode  helps\na lot <b>.",
            [t1("[deleted]", "[deleted]", [t1("carol", "Agreed.")])],
        ),
        t1("bob", "synchronous=NORMAL is the cause."),
        {"kind": "more", "data": {"count": 12, "children": ["abc"]}},
    ]
)


def shown(found) -> str:
    """The page Chromium shows for a JSON answer: escaped in a `<pre>`."""
    text = html.escape(json.dumps(found), quote=False)
    return f"<html><head></head><body><pre>{text}</pre></body></html>"


def with_browser(app, driver: FakeDriver | None) -> None:
    if driver is None:
        return
    app.state.browser = Browser(
        "http://browser:4444", transport=httpx2.MockTransport(driver.handler)
    )
    app.state.browser.availability = Availability.READY


def driver_showing(page: str) -> FakeDriver:
    driver = FakeDriver()
    driver.pages[JSON_URL] = [page]
    return driver


@pytest.mark.parametrize(
    ("url", "post"),
    [
        (POST_URL, "1y0g6t5"),
        ("https://old.reddit.com/r/x/comments/ABC12/", "abc12"),
        ("http://reddit.com/comments/abc12", "abc12"),
        ("https://np.reddit.com/user/someone/comments/abc12/title/", "abc12"),
        ("https://www.reddit.com/r/x/comments/abc12/title/def34/", "abc12"),
        ("https://redd.it/abc12", "abc12"),
        ("https://www.reddit.com/r/x/comments/", None),
        ("https://www.reddit.com/r/x/comments/not-an-id/", None),
    ],
)
def test_a_posts_comments_link_names_its_post(url, post):
    assert reddit.is_thread_address(url)
    assert reddit.thread(url) == post


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/selfhosted/",
        "https://www.reddit.com/",
        "https://redd.it/",
        "https://reddit.com.example/r/x/comments/abc12/",
        "https://user@www.reddit.com/r/x/comments/abc12/",
        "ftp://www.reddit.com/r/x/comments/abc12/",
    ],
)
def test_other_addresses_are_no_thread(url):
    assert not reddit.is_thread_address(url)
    assert reddit.thread(url) is None


def test_comments_are_walked_in_thread_order_without_the_deleted():
    found = reddit.comments(
        answer({"selftext": "Is it  me?"}, THREAD[1]["data"]["children"])
    )

    assert found == [
        Comment(POST, "poster", "Is it me?", 1_794_211_000, None),
        Comment(0, "alice", "WAL mode helps a lot <b>.", 1_794_211_500, None),
        # The deleted comment is left out; its answer is kept under alice's.
        Comment(2, "carol", "Agreed.", 1_794_211_500, 1),
        Comment(0, "bob", "synchronous=NORMAL is the cause.", 1_794_211_500, None),
    ]


def test_a_link_post_is_the_page_it_shares_and_a_text_post_its_text():
    link = reddit.post_entry(THREAD)
    own = reddit.post_entry(
        answer({"is_self": True, "url": POST_URL, "selftext_html": "<p>Hi</p>"})
    )

    assert link is not None and own is not None
    assert (link.url, link.content, link.comments_url) == (SHARED, None, POST_URL)
    assert (own.url, own.content, own.comments_url) == (POST_URL, "<p>Hi</p>", POST_URL)


def test_a_reddit_thread_is_read_through_the_browser_and_summarized(app, run, asgi_get):
    sent = []
    driver = driver_showing(shown(THREAD))

    async def body(db, headers):
        set_up(app, {}, seen=sent)
        with_browser(app, driver)
        item = appear(db, SHARED, POST_URL)
        return await summarize(app, asgi_get, headers, item)

    status, events = run(body)

    assert status == 200
    assert events[-1][0] == "done"
    assert "".join(d["text"] for e, d in events if e == "delta") == OUTPUT
    [message] = sent[0]["messages"]
    assert "[0] alice: WAL mode helps a lot <b>." in message["content"]
    assert "[2] carol: Agreed." in message["content"]
    assert ("POST", "/session/s1/url", {"url": JSON_URL}) in driver.requests


@pytest.mark.parametrize(
    ("driver", "code"),
    [
        (driver_showing(BLOCKED), "discussion_needs_sign_in"),
        (None, "browser_unreachable"),
        (
            driver_showing(shown({"message": "Not Found", "error": 404})),
            "discussion_removed",
        ),
        (
            driver_showing(shown({"reason": "private", "error": 403})),
            "discussion_unreachable",
        ),
        (
            driver_showing("<html><body><p>Something else</p></body></html>"),
            "discussion_unreachable",
        ),
    ],
)
def test_a_reddit_thread_that_cant_be_read_says_why(app, run, asgi_get, driver, code):
    async def body(db, headers):
        set_up(app, {})
        with_browser(app, driver)
        item = appear(db, SHARED, POST_URL)
        return await summarize(app, asgi_get, headers, item)

    assert failure(run(body))[0] == code


def test_a_pasted_reddit_link_saves_the_page_its_post_shares(app, run, asgi_get):
    page = (
        "<!doctype html><html><head><title>A faster SQLite</title></head><body>"
        f"<article><h1>A faster SQLite</h1><p>{'Plenty of words here. ' * 40}</p>"
        "</article></body></html>"
    ).encode()

    def site(request):
        if str(request.url) == SHARED:
            return httpx2.Response(
                200, content=page, headers={"Content-Type": "text/html"}
            )
        return httpx2.Response(404)

    async def body(db, headers):
        with_browser(app, driver_showing(shown(THREAD)))
        app.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
        reply = await asgi_get(
            app,
            "/api/pages",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"url": "https://redd.it/1y0g6t5"}).encode(),
        )
        saved = json.loads(reply.body)
        return reply.status, db.execute(
            "SELECT i.url, a.comments_url FROM items i JOIN item_sources a"
            " ON a.item_id = i.id WHERE i.id = ?",
            (saved["item_id"],),
        ).fetchall()

    status, rows = run(body)

    assert status == 200
    assert rows == [(SHARED, POST_URL)]


def test_a_pasted_reddit_link_signed_out_says_to_sign_in(app, run, asgi_get):
    async def body(db, headers):
        with_browser(app, driver_showing(BLOCKED))
        reply = await asgi_get(
            app,
            "/api/pages",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"url": POST_URL}).encode(),
        )
        return reply.status, json.loads(reply.body)["code"]

    assert run(body) == (409, "discussion_needs_sign_in")


PROVE = "<html><body><h1>Prove your humanity</h1><p>Check the box.</p></body></html>"
LOGIN = (
    "<html><body><form><input name='u'><input type='password' name='p'>"
    "</form></body></html>"
)


@pytest.mark.parametrize(
    ("page", "code"),
    [
        (PROVE, "discussion_unreachable"),
        (LOGIN, "discussion_needs_sign_in"),
    ],
)
def test_a_bot_check_is_no_sign_out_but_a_login_page_is(app, run, asgi_get, page, code):
    async def body(db, headers):
        set_up(app, {})
        with_browser(app, driver_showing(page))
        item = appear(db, SHARED, POST_URL)
        return await summarize(app, asgi_get, headers, item)

    assert failure(run(body))[0] == code


def test_a_busy_browser_says_so(app, run, asgi_get, monkeypatch):
    async def busy(*args, **kwargs):
        raise BrowserError("The browser is busy", "busy")

    monkeypatch.setattr(reddit, "read_page", busy)

    async def body(db, headers):
        set_up(app, {})
        with_browser(app, FakeDriver())
        item = appear(db, SHARED, POST_URL)
        return await summarize(app, asgi_get, headers, item)

    assert failure(run(body))[0] == "browser_busy"


def test_the_thread_is_read_as_soon_as_it_shows_without_a_scroll(app, run, asgi_get):
    driver = driver_showing(shown(THREAD))

    async def body(db, headers):
        set_up(app, {})
        with_browser(app, driver)
        item = appear(db, SHARED, POST_URL)
        return await summarize(app, asgi_get, headers, item)

    run(body)
    sources = [r for r in driver.requests if r[1].endswith("/source")]
    scripts = [r for r in driver.requests if r[1].endswith("/execute/sync")]
    assert len(sources) == 1 and scripts == []


def test_a_post_of_reddits_own_media_is_its_thread():
    video = reddit.post_entry(
        answer({"url_overridden_by_dest": "https://v.redd.it/x1"})
    )
    gallery = reddit.post_entry(
        answer({"url_overridden_by_dest": "https://www.reddit.com/gallery/1y0g6t5"})
    )

    assert video is not None and gallery is not None
    assert video.url == gallery.url == POST_URL


@pytest.mark.parametrize(
    "found",
    [
        [{}, {}],
        [{"kind": "Listing", "data": {"children": [{"kind": "t1", "data": {}}]}}, 1],
    ],
)
def test_answers_of_another_shape_give_no_comments_and_no_post(found):
    assert reddit.comments(found) == []
    assert reddit.post_entry(found) is None


def test_a_time_out_of_range_counts_as_none():
    thing = answer(comments=[t1("a", "b", created=float("inf"))])

    assert reddit.comments(thing)[0].created == 1_794_211_000


@pytest.mark.parametrize(
    ("before", "content_from", "kept"),
    [
        (None, "feed", "Which NAS do you run?"),
        (Text("none"), "feed", "Which NAS do you run?"),
        (Text("page", "The page's own text."), "page", "The page's own text."),
    ],
)
def test_saving_a_post_known_without_text_gives_it_the_posts_text(
    app, run, asgi_get, before, content_from, kept
):
    """A subreddit's post read from its list is title only, or not yet
    extracted; saved, it gains the post's own text. A text it has stays."""
    text_post = answer(
        {
            "is_self": True,
            "url": POST_URL,
            "selftext_html": "<p>Which NAS do you run?</p>",
        }
    )

    async def body(db, headers):
        with_browser(app, driver_showing(shown(text_post)))
        item = appear(db, POST_URL, POST_URL)
        if before is not None:
            with transaction(db):
                write_text(db, item, "A faster SQLite", before, pending_only=False)
        reply = await asgi_get(
            app,
            "/api/pages",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"url": POST_URL}).encode(),
        )
        saved = json.loads(reply.body)
        row = db.execute(
            "SELECT i.content_from, t.content_md_z FROM items i"
            " JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
            (item,),
        ).fetchone()
        return saved["known"], saved["item_id"] == item, row

    known, same, (stored_from, text) = run(body)

    assert known and same
    assert stored_from == content_from and kept in decompress(text)
