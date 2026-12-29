# SPDX-License-Identifier: AGPL-3.0-only

"""An article's media file: read from feeds (architecture §7.2), stored on the
article and returned by the reader."""

import json
from dataclasses import replace

import httpx2
import pytest
from articles import NOW, add_source

from feedora.core.http import Fetched
from feedora.items.media import Media, duration, media, media_type
from feedora.items.storage import Entry, merge_item, store_entry
from feedora.sources.rss import parse

XML = {"Content-Type": "application/rss+xml; charset=utf-8"}
JSON = {"Content-Type": "application/feed+json"}
FEED = "https://podcast.example.com/feed"


def rss(items: str) -> bytes:
    return (
        '<?xml version="1.0"?><rss version="2.0"'
        ' xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"'
        ' xmlns:media="http://search.yahoo.com/mrss/"><channel><title>P</title>'
        f"<link>https://podcast.example.com/</link>{items}</channel></rss>"
    ).encode()


def entries(body: bytes, headers=XML):
    feed = parse(Fetched(FEED, 200, httpx2.Headers(headers), body), FEED)
    assert feed is not None
    return feed.entries


def test_an_episode_keeps_its_audio_enclosure_and_length():
    [entry] = entries(
        rss(
            "<item><title>Episode 1</title><link>https://podcast.example.com/1</link>"
            '<enclosure url="https://cdn.example.com/1.jpg" type="image/jpeg"/>'
            '<enclosure url="https://cdn.example.com/1.mp3" length="9"'
            ' type="audio/mpeg"/><itunes:duration>1:02:03</itunes:duration></item>'
        )
    )

    # The first audio or video enclosure: an image is no media file.
    assert entry.url == "https://podcast.example.com/1"
    assert entry.media == Media("https://cdn.example.com/1.mp3", "audio/mpeg", 3723)


def test_an_episode_without_a_page_is_kept_at_its_file():
    [entry] = entries(
        rss(
            "<item><title>Episode 2</title><guid isPermaLink='false'>ep2</guid>"
            '<description>Notes</description><enclosure url="https://cdn.example.com/2.m4a"'
            ' type=""/></item>'
            "<item><title>No page, no file</title><description>x</description></item>"
        )
    )

    # Without a type, the extension tells; the entry with neither is skipped.
    assert (entry.guid, entry.url, entry.content) == (
        "ep2",
        "https://cdn.example.com/2.m4a",
        "Notes",
    )
    assert entry.media == Media("https://cdn.example.com/2.m4a", "audio/mp4")


def test_files_with_relative_addresses_are_the_feeds():
    body = (
        b'<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>'
        b"<title>Show</title>"
        b"<item><title>1</title><guid isPermaLink='false'>1</guid>"
        b'<enclosure url="ep.mp3" type="audio/mpeg"/></item>'
        b"<item><title>2</title><link>https://example.com/2</link>"
        b'<enclosure url="" type="audio/mpeg"/>'
        b'<media:thumbnail url="/t.jpg"/>'
        b'<media:content url="v.mp4" type="video/mp4"/></item>'
        b"</channel></rss>"
    )
    url = "https://user:pass@example.com/show/feed"

    feed = parse(Fetched(url, 200, httpx2.Headers(), body), url)

    assert feed is not None
    [first, second] = feed.entries
    assert first.url == "https://example.com/show/ep.mp3"
    assert first.media == Media(first.url, "audio/mpeg")
    assert second.media == Media("https://example.com/show/v.mp4", "video/mp4")
    assert second.picture == "https://example.com/t.jpg"


def test_media_content_stands_in_for_an_enclosure():
    [entry] = entries(
        rss(
            "<item><title>Clip</title><link>https://podcast.example.com/clip</link>"
            '<media:content url="https://cdn.example.com/poster.jpg" medium="image"/>'
            '<media:content url="https://cdn.example.com/clip.webm" medium="video"/>'
            "</item>"
        )
    )

    assert entry.media == Media("https://cdn.example.com/clip.webm", "video/webm")


def test_a_json_item_keeps_its_first_audio_or_video_attachment():
    body = json.dumps(
        {
            "version": "https://jsonfeed.org/version/1.1",
            "title": "P",
            "items": [
                {
                    "id": "1",
                    "content_text": "Notes",
                    "attachments": [
                        {
                            "url": "https://cdn.example.com/c.pdf",
                            "mime_type": "application/pdf",
                        },
                        {
                            "url": "https://cdn.example.com/1.mp3",
                            "mime_type": "audio/mpeg",
                            "duration_in_seconds": 1800,
                        },
                    ],
                },
                {
                    "id": "2",
                    "url": "https://podcast.example.com/2",
                    "content_text": "x",
                },
            ],
        }
    ).encode()

    first, second = entries(body, JSON)

    assert first.url == "https://cdn.example.com/1.mp3"
    assert first.media == Media("https://cdn.example.com/1.mp3", "audio/mpeg", 1800)
    assert second.media is None


@pytest.mark.parametrize(
    ("declared", "url", "kind"),
    [
        ("audio/mpeg; charset=x", "https://c.example/a", "audio/mpeg"),
        ("Video/MP4", "https://c.example/a", "video/mp4"),
        ("application/octet-stream", "https://c.example/a.opus?x=1", "audio/opus"),
        (None, "https://c.example/a.MOV", "video/quicktime"),
        ("application/pdf", "https://c.example/a.mp3", None),
        ("", "https://c.example/a", None),
        ("", "https://c.example/a.mp3/", None),
        # A stream's playlist needs a library to play.
        ("audio/x-mpegurl", "https://c.example/a.m3u8", None),
        ("application/vnd.apple.mpegurl", "https://c.example/a.m3u8", None),
    ],
)
def test_a_files_type_is_declared_else_its_extensions(declared, url, kind):
    assert media_type(declared, url) == kind


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("90", 90),
        (" 4:05 ", 245),
        ("75:30", 4530),
        ("1:02:03", 3723),
        (1800, 1800),
        (12.7, 12),
        ("3723.0", 3723),
        ("00:45:12.000", 2712),
        ("1:75:00", None),
        ("4:65", None),
        ("0", None),
        ("9" * 5000, None),
        ("an hour", None),
        (True, None),
        (None, None),
    ],
)
def test_a_length_reads_seconds_or_a_clock_time(value, seconds):
    assert duration(value) == seconds


@pytest.mark.parametrize(
    "url",
    [
        "ftp://c.example/a.mp3",
        "/a.mp3",
        "https:///a.mp3",
        "https://c.example/" + "a" * 2048 + ".mp3",
    ],
)
def test_only_a_web_address_of_reasonable_length_is_a_file(url):
    assert media(url, "audio/mpeg") is None


def stored_media(db, item_id):
    return db.execute(
        "SELECT media_url, media_type, media_seconds FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()


def test_the_file_is_stored_once_and_never_replaced(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db)
        entry = Entry(guid="g", url="https://podcast.example.com/1", title="Ep 1")
        item_id = store_entry(db, source, entry, NOW).item_id
        before = stored_media(db, item_id)
        first = Media("https://cdn.example.com/1.mp3", "audio/mpeg", 60)
        store_entry(db, source, replace(entry, media=first), NOW)
        after_first = stored_media(db, item_id)
        moved = Media("https://other.example.com/1.mp3", "audio/mpeg", 61)
        store_entry(db, source, replace(entry, media=moved), NOW)
        reply = await asgi_get(app, f"/api/items/{item_id}", headers)
        return before, after_first, stored_media(db, item_id), json.loads(reply.body)

    before, after_first, after_move, item = run(body)

    # An article without one gets it from a later fetch; one with it keeps it.
    assert before == (None, None, None)
    assert (
        after_first == after_move == ("https://cdn.example.com/1.mp3", "audio/mpeg", 60)
    )
    assert item["media"] == {
        "url": "https://cdn.example.com/1.mp3",
        "type": "audio/mpeg",
        "seconds": 60,
    }


def test_a_broken_file_address_spoils_nothing_else():
    [entry] = entries(
        rss(
            "<item><title>Broken</title><link>https://podcast.example.com/b</link>"
            '<enclosure url="http://[broken/a.mp3" type="audio/mpeg"/></item>'
        )
    )

    assert (entry.url, entry.media) == ("https://podcast.example.com/b", None)


def test_an_episode_s_guid_is_no_page():
    [entry] = entries(
        rss(
            "<item><title>Ep</title><guid>abc-123</guid>"
            '<enclosure url="https://cdn.example.com/3.mp3" type="audio/mpeg"/></item>'
        )
    )

    # RSS takes a guid for a permalink unless told otherwise, and feedparser
    # resolves it into an address on the feed's site, which is no page.
    assert entry.url == "https://cdn.example.com/3.mp3"


def test_an_atom_entry_keeps_its_enclosure_link():
    body = (
        b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        b"<title>P</title><entry><id>urn:1</id><title>Ep</title>"
        b'<link rel="enclosure" href="https://cdn.example.com/5.ogg"/>'
        b"<summary>Notes</summary></entry></feed>"
    )

    [entry] = entries(body, {"Content-Type": "application/atom+xml"})

    assert entry.url == "https://cdn.example.com/5.ogg"
    assert entry.media == Media("https://cdn.example.com/5.ogg", "audio/ogg")


def test_a_json_attachment_address_resolves_against_the_feed():
    body = json.dumps(
        {
            "version": "https://jsonfeed.org/version/1.1",
            "title": "P",
            "items": [
                {
                    "id": "1",
                    "content_text": "x",
                    "attachments": [
                        {"url": "http://[broken/a.mp3", "mime_type": "audio/mpeg"},
                        {"url": "/files/6.mp3", "mime_type": "audio/mpeg"},
                    ],
                }
            ],
        }
    ).encode()

    [entry] = entries(body, JSON)

    assert entry.media == Media("https://podcast.example.com/files/6.mp3", "audio/mpeg")


def test_a_file_goes_over_to_the_article_an_episode_merges_into(run):
    async def body(db, _headers):
        source = add_source(db)
        known = store_entry(
            db, source, Entry(guid="a", url="https://example.com/a", title="A"), NOW
        ).item_id
        episode = store_entry(
            db,
            source,
            Entry(
                guid="b",
                url="https://example.com/b",
                title="B",
                media=Media("https://cdn.example.com/b.mp3", "audio/mpeg", 9),
            ),
            NOW,
        ).item_id
        merge_item(db, episode, known)
        return stored_media(db, known)

    assert run(body) == ("https://cdn.example.com/b.mp3", "audio/mpeg", 9)


def test_a_second_source_s_file_fills_an_article_without_one(run):
    async def body(db, _headers):
        blog, podcast = add_source(db), add_source(db, title="Podcast")
        item_id = store_entry(
            db, blog, Entry(guid="a", url="https://example.com/a", title="A"), NOW
        ).item_id
        store_entry(
            db,
            podcast,
            Entry(
                guid="p",
                url="https://example.com/a",
                title="A",
                media=Media("https://cdn.example.com/a.mp3", "audio/mpeg"),
            ),
            NOW,
        )
        return stored_media(db, item_id)

    assert run(body) == ("https://cdn.example.com/a.mp3", "audio/mpeg", None)
