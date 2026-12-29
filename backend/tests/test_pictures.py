# SPDX-License-Identifier: AGPL-3.0-only

"""Article pictures (architecture §7.2, §7.4): where an article's picture comes
from, the picture loop that downloads and shrinks it, and how it is served."""

import asyncio
import io
import json
from datetime import timedelta

import httpx2
import pytest
from articles import NOW, add_item, add_source, hide
from lxml.html import fromstring
from PIL import Image
from starlette.datastructures import State

from feedora.core.db import db_time, start_database, transaction
from feedora.core.http import Fetched, Fetcher, HostPaused
from feedora.core.settings import PICTURE_JOB, SettingsChange, save_settings
from feedora.items.picture_loop import PAUSED_RECHECK, PER_PASS, PictureLoop
from feedora.items.pictures import (
    HEIGHT,
    WIDTH,
    page_picture,
    picture_address,
    shrink,
    text_picture,
)
from feedora.items.storage import Entry, merge_item, store_entry
from feedora.items.texts import Text, write_text
from feedora.sources.rss import parse

FEED = "https://news.example.com/feed"
XML = {"Content-Type": "application/rss+xml"}
JSON = {"Content-Type": "application/feed+json"}


def picture_bytes(size=(800, 600), mode="RGB", color="red", form="JPEG") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, form)
    return out.getvalue()


def entries(body: bytes, headers=XML):
    feed = parse(Fetched(FEED, 200, httpx2.Headers(headers), body), FEED)
    assert feed is not None
    return feed.entries


def rss(item: str) -> bytes:
    return (
        '<?xml version="1.0"?><rss version="2.0"'
        ' xmlns:media="http://search.yahoo.com/mrss/"><channel><title>N</title>'
        f"<link>https://news.example.com/</link><item><title>A</title>"
        f"<link>https://news.example.com/a</link>{item}</item></channel></rss>"
    ).encode()


@pytest.mark.parametrize(
    ("item", "picture"),
    [
        # YouTube's feed names each video's this way.
        (
            '<media:group><media:thumbnail url="https://i.example.com/t.jpg"'
            ' width="480" height="360"/></media:group>',
            "https://i.example.com/t.jpg",
        ),
        (
            '<media:content url="https://i.example.com/c.mp3" type="audio/mpeg"/>'
            '<media:content url="https://i.example.com/c.jpg" medium="image"/>',
            "https://i.example.com/c.jpg",
        ),
        (
            '<enclosure url="https://i.example.com/e.png" type="image/png"/>',
            "https://i.example.com/e.png",
        ),
        ('<enclosure url="https://i.example.com/e.mp3" type="audio/mpeg"/>', None),
        ('<media:thumbnail url="javascript:alert(1)"/>', None),
        ("", None),
    ],
)
def test_a_feed_entry_names_its_picture(item, picture):
    [entry] = entries(rss(item))

    assert entry.picture == picture


def test_a_json_item_names_its_image_else_its_banner():
    body = json.dumps(
        {
            "version": "https://jsonfeed.org/version/1.1",
            "title": "N",
            "items": [
                {"id": "1", "url": "https://news.example.com/1", "image": "/1.jpg"},
                {
                    "id": "2",
                    "url": "https://news.example.com/2",
                    "banner_image": "https://i.example.com/2.jpg",
                },
                {"id": "3", "url": "https://news.example.com/3"},
            ],
        }
    ).encode()

    pictures = {e.guid: e.picture for e in entries(body, JSON)}

    # Resolved against the feed's address.
    assert pictures == {
        "1": "https://news.example.com/1.jpg",
        "2": "https://i.example.com/2.jpg",
        "3": None,
    }


@pytest.mark.parametrize(
    ("url", "base", "address"),
    [
        ("https://i.example.com/a.jpg#x", None, "https://i.example.com/a.jpg"),
        ("/a.jpg", "https://example.com/post", "https://example.com/a.jpg"),
        ("data:image/png;base64,AAAA", None, None),
        ("https://[broken/a.jpg", None, None),
        ("https://i.example.com/" + "a" * 2048, None, None),
        ("  ", None, None),
        (None, None, None),
    ],
)
def test_only_a_web_address_of_reasonable_length_is_a_picture(url, base, address):
    assert picture_address(url, base) == address


def test_a_page_names_its_open_graph_picture_before_its_twitter_one():
    tree = fromstring(
        "<html><head>"
        '<meta name="twitter:image" content="https://i.example.com/t.jpg">'
        '<meta property="og:image" content="/og.jpg">'
        '<meta property="og:image" content="/second.jpg">'
        "</head><body></body></html>"
    )
    twitter_only = fromstring(
        '<html><head><meta name="twitter:image" content="https://i.example.com/t.jpg">'
        "</head></html>"
    )

    assert page_picture(tree, "https://example.com/post") == (
        "https://example.com/og.jpg"
    )
    assert page_picture(twitter_only, "https://example.com/post") == (
        "https://i.example.com/t.jpg"
    )


def test_a_text_names_its_first_large_image():
    text = (
        "An icon ![](https://example.com/icon.png#feedora-size=32x32) then"
        " ![A chart](https://example.com/chart.png#feedora-size=640x480)"
        " and ![](https://example.com/later.png)"
    )

    assert text_picture(text) == "https://example.com/chart.png"
    # An image that declares no size counts.
    assert text_picture('![x](<https://example.com/a.jpg> "A")') == (
        "https://example.com/a.jpg"
    )
    # A size no image has counts as none.
    endless = f"https://example.com/a.jpg#feedora-size={'9' * 5000}x1"
    assert text_picture(f"![x]({endless})") == "https://example.com/a.jpg"
    assert text_picture("No image, only [a link](https://example.com/)") is None
    assert text_picture(None) is None


def test_a_picture_is_shrunk_to_a_small_webp_cropped_around_its_center():
    wide = shrink(picture_bytes((1600, 400)))

    assert wide is not None
    with Image.open(io.BytesIO(wide)) as image:
        assert (image.format, image.size) == ("WEBP", (WIDTH, HEIGHT))
    assert len(wide) < 10_000


def test_a_transparent_picture_lies_on_white():
    picture = shrink(picture_bytes((400, 300), "RGBA", (0, 0, 0, 0), "PNG"))

    assert picture is not None
    with Image.open(io.BytesIO(picture)) as image:
        assert image.convert("RGB").getpixel((WIDTH // 2, HEIGHT // 2)) == (
            255,
            255,
            255,
        )


@pytest.mark.parametrize(
    "body",
    [
        # An icon or a tracking pixel.
        picture_bytes((120, 120)),
        picture_bytes((1, 1), form="GIF"),
        # Not a picture Feedora opens.
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        picture_bytes((400, 300), form="BMP"),
        b"",
        # Declares more pixels than any article picture has.
        picture_bytes((5000, 4100), "L", form="PNG"),
    ],
)
def test_no_picture_is_made_of_a_small_odd_or_huge_one(body):
    assert shrink(body) is None


def test_the_feeds_picture_stays_and_a_later_appearance_fills_a_gap(tmp_path):
    db = start_database(tmp_path).writer
    source = add_source(db)
    entry = Entry(guid="g", url="https://example.com/1", title="A")
    item_id = store_entry(db, source, entry, NOW).item_id
    store_entry(
        db,
        source,
        Entry("g2", entry.url, "A", picture="https://i.example.com/1.jpg"),
        NOW,
    )
    store_entry(
        db,
        source,
        Entry("g3", entry.url, "A", picture="https://i.example.com/2.jpg"),
        NOW,
    )

    assert stored(db, item_id) == "https://i.example.com/1.jpg"


def test_a_merged_article_gives_its_picture_to_one_without(tmp_path):
    db = start_database(tmp_path).writer
    source = add_source(db)
    kept = add_item(db, source, 1)
    merged = store_entry(
        db,
        source,
        Entry(
            "g2", "https://example.com/2", "B", picture="https://i.example.com/2.jpg"
        ),
        NOW,
    ).item_id
    db.execute(
        "INSERT INTO item_pictures (item_id, picture, fetched_at) VALUES (?, x'01', ?)",
        (merged, db_time(NOW)),
    )
    with transaction(db):
        merge_item(db, merged, kept)

    assert stored(db, kept) == "https://i.example.com/2.jpg"
    # Its downloaded picture too, rather than asked again.
    assert db.execute("SELECT item_id, picture FROM item_pictures").fetchall() == [
        (kept, b"\x01")
    ]


def test_a_text_names_the_picture_of_an_article_whose_feed_named_none(tmp_path):
    db = start_database(tmp_path).writer
    source = add_source(db)
    page, feed, named = (add_item(db, source, n) for n in (1, 2, 3))
    db.execute(
        "UPDATE items SET picture_url = 'https://i.example.com/feed.jpg' WHERE id = ?",
        (named,),
    )
    og = "https://example.com/og.jpg"
    inline = "Text ![](https://example.com/in.jpg) and more."
    with transaction(db):
        write_text(db, page, "A1", Text("page", inline, picture=og), False)
        # A fallback's page is not the article's: its picture doesn't count.
        write_text(db, feed, "A2", Text("fallback", inline, picture=og), False)
        write_text(db, named, "A3", Text("page", inline, picture=og), False)

    assert stored(db, page) == og
    assert stored(db, feed) == "https://example.com/in.jpg"
    assert stored(db, named) == "https://i.example.com/feed.jpg"


def stored(db, item_id) -> str | None:
    return db.execute(
        "SELECT picture_url FROM items WHERE id = ?", (item_id,)
    ).fetchone()[0]


class World:
    """The picture loop on a database of its own, with a fake web."""

    def __init__(self, tmp_path) -> None:
        self.database = start_database(tmp_path)
        self.db = self.database.writer
        self.state = State()
        self.state.db = self.database
        self.loop = PictureLoop(self.state, now=lambda: NOW)
        self.source = add_source(self.db)
        self.asked: list[str] = []
        self.agents: list[str] = []
        self.answers: dict[str, httpx2.Response] = {}

    def article(self, n: int, picture: str | None, seen=NOW) -> int:
        entry = Entry(f"g{n}", f"https://example.com/{n}", f"A{n}", picture=picture)
        return store_entry(self.db, self.source, entry, seen).item_id

    def turn_off(self) -> None:
        save_settings(self.db, 1, SettingsChange(article_pictures=False))

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url))
        self.agents.append(request.headers["user-agent"].split("/")[0])
        return self.answers.get(str(request.url), httpx2.Response(404))

    def run(self):
        async def one_pass():
            self.state.fetcher = Fetcher(transport=httpx2.MockTransport(self.answer))
            try:
                return await self.loop.run_pass()
            finally:
                await self.state.fetcher.aclose()

        return asyncio.run(one_pass())

    def pictures(self) -> dict[int, bytes | None]:
        return dict(self.db.execute("SELECT item_id, picture FROM item_pictures"))


def test_the_loop_does_nothing_while_article_pictures_is_off(tmp_path):
    world = World(tmp_path)
    world.turn_off()
    world.article(1, "https://i.example.com/1.jpg")

    done = world.run()

    assert (done.backlog, done.next_check) == (0, None)
    assert world.asked == []
    assert world.pictures() == {}


def test_the_loop_keeps_each_picture_shrunk_and_a_failure_as_none(tmp_path):
    world = World(tmp_path)
    good = world.article(1, "https://a.example.com/1.jpg")
    missing = world.article(2, "https://b.example.com/2.jpg")
    small = world.article(3, "https://c.example.com/3.jpg")
    world.article(4, None)
    world.answers = {
        "https://a.example.com/1.jpg": httpx2.Response(
            200, content=picture_bytes(), headers={"Content-Type": "image/jpeg"}
        ),
        "https://c.example.com/3.jpg": httpx2.Response(
            200, content=picture_bytes((64, 64))
        ),
    }

    done = world.run()
    again = world.run()

    pictures = world.pictures()
    assert set(pictures) == {good, missing, small}
    kept = pictures[good]
    assert kept is not None
    with Image.open(io.BytesIO(kept)) as image:
        assert image.size == (WIDTH, HEIGHT)
    assert pictures[missing] is None and pictures[small] is None
    # Asked once each: a failure is never asked again.
    assert sorted(world.asked) == [
        "https://a.example.com/1.jpg",
        "https://b.example.com/2.jpg",
        "https://c.example.com/3.jpg",
    ]
    assert (done.backlog, done.next_check, again.next_check) == (0, None, None)


@pytest.mark.parametrize(("kind", "agent"), [("web", "Mozilla"), ("rss", "Feedora")])
def test_the_pictures_of_a_page_without_a_feed_are_asked_as_a_browser(
    tmp_path, kind, agent
):
    world = World(tmp_path)
    world.db.execute("UPDATE sources SET kind = ?", (kind,))
    world.article(1, "https://cdn.example.net/1.jpg")

    world.run()

    assert world.agents == [agent]


def test_a_host_left_alone_keeps_its_pictures_waiting(tmp_path, monkeypatch):
    world = World(tmp_path)
    world.article(1, "https://paused.example.com/1.jpg")

    async def left_alone(self, url, purpose, **options):
        raise HostPaused("example.com", timedelta(minutes=15))

    monkeypatch.setattr(Fetcher, "fetch", left_alone)
    done = world.run()

    # Not asked, so not given up: asked again a while later.
    assert world.pictures() == {}
    assert (done.backlog, done.next_check) == (1, PAUSED_RECHECK)


def test_an_animated_or_turned_picture_gives_its_first_frame_upright():
    frames = [Image.new("RGB", (400, 300), color) for color in ("blue", "red")]
    out = io.BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:])
    turned = Image.new("RGB", (300, 400), "green")
    exif = turned.getexif()
    exif[0x0112] = 6  # Orientation: turned a quarter clockwise
    jpeg = io.BytesIO()
    turned.save(jpeg, "JPEG", exif=exif)

    animated, upright = shrink(out.getvalue()), shrink(jpeg.getvalue())

    assert animated is not None and upright is not None
    with Image.open(io.BytesIO(animated)) as image:
        # Blue, the first frame's color.
        red, _, blue = image.convert("RGB").resize((1, 1)).tobytes()
        assert blue > 200 > red
    with Image.open(io.BytesIO(upright)) as image:
        assert image.size == (WIDTH, HEIGHT)


def test_a_hidden_article_gets_no_picture(tmp_path):
    world = World(tmp_path)
    hidden = world.article(1, "https://a.example.com/1.jpg")
    hide(world.db, hidden)

    world.run()

    assert world.asked == [] and world.pictures() == {}


def test_an_emails_picture_is_never_fetched_in_the_background(tmp_path):
    world = World(tmp_path)
    email = Entry("g1", "mid:1@news.example.com", "Issue 1")
    item_id = store_entry(world.db, world.source, email, NOW).item_id
    text = Text("feed", "![Cover](https://a.example.com/you.jpg)")
    with transaction(world.db):
        write_text(world.db, item_id, "Issue 1", text, pending_only=True)

    done = world.run()

    assert world.asked == [] and world.pictures() == {}
    assert done.backlog == 0


def test_the_loop_takes_the_last_7_days_newest_first_a_few_of_a_host_at_once(
    tmp_path,
):
    world = World(tmp_path)
    old = world.article(0, "https://old.example.com/0.jpg", NOW - timedelta(days=8))
    many = [
        world.article(n, f"https://one.example.com/{n}.jpg", NOW + timedelta(minutes=n))
        for n in range(1, PER_PASS + 3)
    ]
    other = world.article(99, "https://two.example.com/99.jpg")
    removed = world.article(100, "https://two.example.com/100.jpg")
    world.db.execute(
        "UPDATE items SET text_removed_at = ? WHERE id = ?", (db_time(NOW), removed)
    )

    first = world.run()

    # Two of one host at once, as the fetcher asks; the newest first.
    assert set(world.pictures()) == {many[-1], many[-2], other}
    assert (first.backlog, first.next_check) == (len(many) - 2, 0)
    while world.run().next_check == 0:
        pass
    assert set(world.pictures()) == {*many, other}
    assert old not in world.pictures() and removed not in world.pictures()


def test_a_picture_is_served_from_feedora_and_kept_by_the_browser(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        with_one, failed, without = (add_item(db, source, n) for n in (1, 2, 3))
        webp = shrink(picture_bytes())
        db.executemany(
            "INSERT INTO item_pictures (item_id, picture, fetched_at) VALUES (?, ?, ?)",
            [(with_one, webp, db_time(NOW)), (failed, None, db_time(NOW))],
        )
        replies = [
            await asgi_get(app, f"/api/items/{i}/picture", headers)
            for i in (with_one, failed, without)
        ]
        rows = await asgi_get(app, "/api/items?view=stream", headers)
        return webp, replies, json.loads(rows.body)["items"], with_one

    webp, [served, none, missing], rows, with_one = run(body)

    assert served.status == 200 and served.body == webp
    assert served.headers["content-type"] == "image/webp"
    assert served.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert served.headers["content-security-policy"].startswith("sandbox;")
    assert (none.status, missing.status) == (404, 404)
    # Its address changes with each picture, as an id can be given again.
    assert {row["id"]: row["picture"] for row in rows} == {
        with_one: f"/api/items/{with_one}/picture?v=20261101100000",
        with_one + 1: None,
        with_one + 2: None,
    }


def test_turning_article_pictures_on_wakes_the_picture_loop(
    run, app, asgi_get, monkeypatch
):
    woken: list[str] = []

    async def body(db, headers):
        monkeypatch.setattr(app.state.jobs, "wake", woken.append)
        for value in (True, False):
            await asgi_get(
                app,
                "/api/settings",
                {**headers, "content-type": "application/json"},
                method="PATCH",
                content=json.dumps({"article_pictures": value}).encode(),
            )

    run(body)

    # Turned off, it has nothing to do.
    assert woken == [PICTURE_JOB]
