# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from articles import NOW, forget_ids, hide
from starlette.datastructures import State

from feedora.core.db import db_time, start_database
from feedora.core.http import Fetcher
from feedora.core.jobs import Pass
from feedora.filters.hidden import restore_items
from feedora.items import extraction, markdown, texts
from feedora.items.extraction import ExtractLoop
from feedora.items.markdown import plain_text, without_targets
from feedora.items.media import Media
from feedora.items.storage import Entry, decompress, store_entry
from feedora.items.texts import without_title
from feedora.sources import youtube_transcripts

HTML = {"Content-Type": "text/html; charset=utf-8"}
ARTICLE_URL = "https://blog.example.com/posts/1"
PARAGRAPH = (
    "The extract loop turns each article page into Markdown that the reader shows."
    " It keeps the headings, the images, the tables and the links of the article."
)

SECOND = (
    "Fragment mode converts the text a feed carries, for sources set to Feed and"
    " for the fallback when a page gives too little."
)


def page(body: str, lang: str | None = "en-GB", head: str = "") -> bytes:
    attribute = f' lang="{lang}"' if lang else ""
    return (
        f"<!doctype html><html{attribute}><head><title>A post</title>{head}</head>"
        "<body>"
        "<nav><a href='/'>Home</a> <a href='/about'>About</a></nav>"
        f"<main><article>{body}</article></main>"
        "<footer>Copyright the blog</footer></body></html>"
    ).encode()


ARTICLE = page(
    f"<h1>A post</h1><p>{PARAGRAPH}</p>"
    "<figure><img src='/img/chart.png' alt='A chart'></figure>"
    f"<p>{SECOND} See <a href='/posts/2'>the next post</a>.</p>"
    "<table><tr><th>Mode</th><th>Input</th></tr>"
    "<tr><td>page</td><td>the article page</td></tr></table>"
)


class Site:
    """Answers each URL with its response, or 404, and records the requests."""

    def __init__(self, answers=None, on_request=None) -> None:
        self.answers = answers or {}
        self.on_request = on_request
        self.requests: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(str(request.url))
        if self.on_request:
            self.on_request()
        answer = self.answers.get(str(request.url))
        if answer is None:
            return httpx2.Response(404, headers=HTML, content=b"Not found")
        if isinstance(answer, Exception):
            raise answer
        return answer


@dataclass
class World:
    db: sqlite3.Connection
    state: State

    def run(self, site: Site, times: int = 1) -> list[Pass]:
        async def passes():
            self.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
            loop = ExtractLoop(self.state)
            try:
                return [await loop.run_pass() for _ in range(times)]
            finally:
                await self.state.fetcher.aclose()

        return asyncio.run(passes())


@pytest.fixture
def world(tmp_path):
    db = start_database(tmp_path)
    state = State()
    state.db = db
    yield World(db.writer, state)
    db.close()


def add_source(db, text_from="page", kind="rss") -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, text_from, created_at)"
        " VALUES (?, 'https://blog.example.com/feed', 'Blog', ?,"
        " '2026-11-01T09:00:00Z') RETURNING id",
        (kind, text_from),
    ).fetchone()
    return source_id


def add_item(
    db, source_id, url=ARTICLE_URL, guid="g1", title="A post", **fields
) -> int:
    entry = Entry(guid=guid, url=url, title=title, **fields)
    return store_entry(db, source_id, entry, NOW).item_id


def stored(db, item_id):
    content_from, text_z, length, hashed, lang = db.execute(
        "SELECT content_from, t.content_md_z, content_len, text_hash, lang"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    return {
        "content_from": content_from,
        "text": decompress(text_z) if text_z is not None else None,
        "content_len": length,
        "text_hash": hashed,
        "lang": lang,
    }


def found(db, query: str) -> list[int]:
    return [
        rowid
        for [rowid] in db.execute(
            "SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (query,)
        )
    ]


# Page mode


def test_the_page_is_extracted_to_markdown_with_images_tables_and_links(world):
    item_id = add_item(world.db, add_source(world.db))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "page"
    markdown = text["text"]
    assert PARAGRAPH in markdown
    assert "![A chart](https://blog.example.com/img/chart.png)" in markdown
    assert "[the next post](https://blog.example.com/posts/2)" in markdown
    assert "| page | the article page |" in markdown
    assert "Home" not in markdown
    assert "Copyright" not in markdown


def test_a_heading_repeating_the_title_is_left_out_of_the_text(world):
    item_id = add_item(world.db, add_source(world.db))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    markdown = stored(world.db, item_id)["text"]
    assert markdown.startswith(PARAGRAPH)
    assert "A post" not in markdown


def test_a_heading_of_its_own_starts_the_text(world):
    item_id = add_item(world.db, add_source(world.db))
    body = page(f"<h1>Why we wrote it</h1><p>{PARAGRAPH}</p><p>{SECOND}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["text"].startswith("# Why we wrote it\n")


def test_feed_text_loses_a_repeated_title_too(world):
    item_id = add_item(
        world.db,
        add_source(world.db, text_from="feed"),
        content=f"<h2>A post</h2><p>{PARAGRAPH}</p>",
    )

    world.run(Site())

    assert stored(world.db, item_id)["text"] == PARAGRAPH


@pytest.mark.parametrize(
    "heading",
    ["# A post", "## a  POST", "###\tA post ##", "\n\n# A post  "],
)
def test_a_repeated_title_is_found_whatever_its_case_spacing_and_level(heading):
    assert without_title(f"{heading}\n\nThe text.", "A  post ") == "The text."


@pytest.mark.parametrize(
    "markdown",
    [
        "A post\n\nThe text.",  # no heading
        "**A post**\n\nThe text.",
        "#A post\n\nThe text.",  # no heading in Markdown either
        "# A post, part two\n\nThe text.",
        "The text.\n\n# A post",  # not the first line
    ],
)
def test_only_a_leading_heading_with_the_very_title_goes(markdown):
    assert without_title(markdown, "A post") == markdown


def test_a_repeated_title_below_the_author_and_the_date_goes():
    above = "[Ada Lovelace](https://example.com/ada)\n\n17 December 2026"
    assert without_title(f"{above}\n\n# A post\n\nThe text.", "A post") == (
        f"{above}\n\nThe text."
    )


@pytest.mark.parametrize(
    "above",
    [
        "We wrote this one in a hurry.",
        "Word " * 20,
        "- a list",
        "![A chart](https://example.com/chart.png)",
        "\n\n".join(["One", "Two", "Three", "Four", "Five", "Six"]),
        "## Another heading",
    ],
)
def test_a_title_repeated_within_the_text_stays(above):
    markdown = f"{above}\n\n# A post\n\nThe text."
    assert without_title(markdown, "A post") == markdown


def test_accounts_pictures_and_sign_in_buttons_are_left_out():
    body = page(
        '<div><a href="/login?next=%2Fpost">Upvote <b>102</b></a> +25</div>'
        '<div><a href="/ada"><img alt="Ada\'s avatar" src="/1.png"></a></div>'
        '<p><img src="https://cdn-avatars.example.com/2.png"></p>'
        '<p><img class="round avatar" src="/3.png"></p>'
        f"<p>{PARAGRAPH}</p>"
        '<p><img alt="The avatar of the film" src="/4.png"></p>'
        f'<p>{SECOND} First <a href="/login">log in to it</a>, then read.</p>'
    )
    text = markdown.page_text(body, ARTICLE_URL).markdown
    assert text is not None
    assert "Upvote" not in text
    assert not any(f"/{n}.png" in text for n in (1, 2, 3))
    assert "/4.png" in text
    assert "log in to it" in text


def test_many_sign_in_links_in_a_paragraph_are_read_quickly():
    link = 'some words <a href="/login">log in</a> '
    started = time.perf_counter()
    text = markdown.page_text(page(f"<p>{link * 15_000}</p>"), ARTICLE_URL).markdown
    # Ten seconds when each link has its whole paragraph read.
    assert time.perf_counter() - started < 5
    assert text is not None
    assert "log in" in text


def test_the_length_hash_and_search_row_come_from_the_text(world):
    item_id = add_item(world.db, add_source(world.db))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    text = stored(world.db, item_id)
    markdown = text["text"]
    assert text["content_len"] == len(plain_text(markdown))
    assert text["text_hash"] == hashlib.sha256(markdown.encode()).hexdigest()[:12]
    # The title stays indexed, the text joins it, link targets don't.
    assert found(world.db, "post") == [item_id]
    assert found(world.db, "tables") == [item_id]
    assert found(world.db, "chart") == [item_id]
    assert found(world.db, "png") == []


def test_the_page_language_wins_over_the_feed_language(world):
    item_id = add_item(world.db, add_source(world.db), lang="fr")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    assert stored(world.db, item_id)["lang"] == "en"


def test_without_a_page_language_the_feed_language_stays(world):
    item_id = add_item(world.db, add_source(world.db), lang="fr")
    body = page(f"<p>{PARAGRAPH}</p><p>{SECOND}</p>", lang=None)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["lang"] == "fr"


DATED = page(
    f"<p>{PARAGRAPH}</p><p>{SECOND}</p>",
    head="<meta property='article:published_time' content='2026-10-30T08:00:00Z'>",
)


def dates(db, item_id):
    return db.execute(
        "SELECT published_at, listed_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()


def test_an_article_without_a_date_takes_its_page_s(world):
    item_id = add_item(world.db, add_source(world.db))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=DATED)}))

    # The older date is the one its row shows, and where Newest puts it.
    assert dates(world.db, item_id) == ("2026-10-30T08:00:00Z",) * 2


def test_a_saved_page_keeps_its_save_time_when_its_page_gives_a_date(world):
    item_id = add_item(world.db, add_source(world.db, kind="pages"))
    [_, listed_at] = dates(world.db, item_id)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=DATED)}))

    assert dates(world.db, item_id) == ("2026-10-30T08:00:00Z", listed_at)


def test_an_article_with_a_date_keeps_it(world):
    published = datetime(2026, 10, 28, 7, tzinfo=UTC)
    item_id = add_item(world.db, add_source(world.db), published_at=published)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=DATED)}))

    assert dates(world.db, item_id)[0] == "2026-10-28T07:00:00Z"


@pytest.mark.parametrize(
    "declared",
    [
        # Past what a time can hold once in UTC.
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
        # Later than the article was seen, beyond what a time zone explains.
        "2031-01-01",
        "not a date",
    ],
)
def test_a_date_no_article_can_have_is_not_taken(world, declared):
    item_id = add_item(world.db, add_source(world.db))
    body = page(
        f"<p>{PARAGRAPH}</p><p>{SECOND}</p>",
        head=f"<meta property='article:published_time' content='{declared}'>",
    )

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "page"
    assert dates(world.db, item_id)[0] is None


def test_a_time_without_a_zone_may_run_a_day_ahead(world):
    item_id = add_item(world.db, add_source(world.db))
    ahead = (NOW + timedelta(hours=20)).strftime("%Y-%m-%dT%H:%M:%S")
    body = page(
        f"<p>{PARAGRAPH}</p><p>{SECOND}</p>",
        head=f"<meta property='article:published_time' content='{ahead}'>",
    )

    [_, listed_at] = dates(world.db, item_id)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    # Later than its arrival, it doesn't move it.
    assert dates(world.db, item_id) == (ahead + "Z", listed_at)


def test_a_source_set_to_feed_text_gives_no_date(world):
    source_id = add_source(world.db, text_from="feed")
    item_id = add_item(world.db, source_id, content=f"<p>{PARAGRAPH}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=DATED)}))

    assert stored(world.db, item_id)["content_from"] == "feed"
    assert dates(world.db, item_id)[0] is None


def browser_source(db) -> int:
    """A page read through the signed-in browser, as Add stores it: Feed text."""
    source_id = add_source(db, text_from="feed", kind="web")
    db.execute(
        "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
        " prompt_hash, created_at, baseline_items, via_browser)"
        " VALUES (?, '{}', 'list', 'm', 'h', '2026-11-01T09:00:00Z', 1, 1)",
        (source_id,),
    )
    return source_id


def test_a_source_read_through_the_browser_never_has_its_pages_fetched(world):
    # Its pages are behind a sign-in Feedora doesn't hold (architecture §7.6).
    item_id = add_item(
        world.db, browser_source(world.db), content=f"<p>{PARAGRAPH}</p>"
    )
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=DATED)})

    world.run(site)

    assert stored(world.db, item_id)["content_from"] == "feed"
    assert site.requests == []


def test_a_browser_sources_link_post_off_its_site_is_read_from_its_page(world):
    # A subreddit's link post: the page it shares (architecture §7.6).
    shared = "https://news.example.org/story"
    item_id = add_item(
        world.db,
        browser_source(world.db),
        url=shared,
        content="<p>A post</p>",
        comments_url="https://blog.example.com/comments/abc",
    )
    body = page("".join(f"<p>{PARAGRAPH} {n}</p>" for n in range(4)))
    site = Site({shared: httpx2.Response(200, headers=HTML, content=body)})

    world.run(site)

    assert stored(world.db, item_id)["content_from"] == "page"
    assert site.requests == [shared]


def test_a_link_post_that_leads_back_onto_the_browsers_site_keeps_its_list_text(
    world,
):
    # `v.redd.it/…` sends a reader on to the post's comments, on the site
    # that refuses feed readers: read once, never asked again.
    video = "https://video.example.org/abc"
    item_id = add_item(
        world.db, browser_source(world.db), url=video, content=f"<p>{PARAGRAPH}</p>"
    )
    site = Site(
        {
            video: httpx2.Response(302, headers={"Location": ARTICLE_URL}),
            ARTICLE_URL: httpx2.Response(403, headers=HTML, content=b"Blocked"),
        }
    )

    world.run(site)

    assert stored(world.db, item_id)["content_from"] in ("feed", "fallback")
    assert world.db.execute(
        "SELECT page_retry_at FROM items WHERE id = ?", (item_id,)
    ).fetchone() == (None,)


def test_a_link_post_whose_page_fails_keeps_its_list_text(world):
    shared = "https://news.example.org/story"
    item_id = add_item(
        world.db, browser_source(world.db), url=shared, content=f"<p>{PARAGRAPH}</p>"
    )

    world.run(Site({shared: httpx2.Response(404, headers=HTML, content=b"Gone")}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback" and PARAGRAPH in text["text"]


def test_a_page_that_is_not_the_text_shown_gives_no_date(world):
    feed = f"<p>{PARAGRAPH}</p><p>{SECOND}</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    body = page(
        "<p>Subscribe to read.</p>",
        head="<meta property='article:published_time' content='2026-10-30'>",
    )

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert dates(world.db, item_id)[0] is None


def test_a_short_page_stays_when_the_feed_has_no_more(world):
    item_id = add_item(world.db, add_source(world.db), content="<p>Short.</p>")
    body = b"<html><body><p>A short note about the release.</p></body></html>"

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "page"
    assert text["text"] == "A short note about the release."


def test_a_pdf_is_title_only(world):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    pdf = {"Content-Type": "application/pdf"}

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=pdf, content=b"%PDF")}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "pdf"
    assert text["text"] is None
    assert text["content_len"] is None
    assert text["text_hash"] is None


# The fallback to the feed text


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(404, headers=HTML, content=b"Not found"),
        httpx2.Response(200, headers={"Content-Type": "image/png"}, content=b"png"),
        httpx2.ConnectError("refused"),
        httpx2.Response(200, headers=HTML, content=b""),
    ],
    ids=["error status", "not a page", "no answer", "empty page"],
)
def test_a_failed_page_falls_back_to_the_feed_text(world, answer):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")

    world.run(Site({ARTICLE_URL: answer}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    assert text["text"] == PARAGRAPH
    assert found(world.db, "reader") == [item_id]


def test_a_short_page_falls_back_to_a_longer_feed_text(world):
    feed = f"<p>{PARAGRAPH}</p><p>{SECOND}</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    # A paywall: the page shows only a teaser.
    body = page("<p>Subscribe to read the rest.</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    assert text["text"] == f"{PARAGRAPH}\n\n{SECOND}"


def test_a_failed_page_without_feed_text_is_title_only(world):
    item_id = add_item(world.db, add_source(world.db))

    world.run(Site())

    text = stored(world.db, item_id)
    assert text["content_from"] == "none"
    assert text["text"] is None
    assert found(world.db, "post") == [item_id]


def test_a_page_trafilatura_fails_on_falls_back_to_the_feed_text(world, monkeypatch):
    def broken(body, url):
        raise RuntimeError("parser crash")

    monkeypatch.setattr(extraction, "page_text", broken)
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    assert stored(world.db, item_id)["content_from"] == "fallback"


# Fragment mode


def test_a_feed_source_converts_the_feed_text_without_fetching_the_page(world):
    feed = (
        "Contains affiliate links."
        f"<h5>A subtitle</h5><p>{PARAGRAPH}</p>"
        "<figure><img src='/img/a.png' alt='A photo'><figcaption>A photo"
        "</figcaption></figure>"
        "<div><img src='https://cdn.example.com/b.png' alt='Another'></div>"
    )
    item_id = add_item(world.db, add_source(world.db, text_from="feed"), content=feed)
    site = Site()

    world.run(site)

    assert site.requests == []
    text = stored(world.db, item_id)
    assert text["content_from"] == "feed"
    markdown = text["text"]
    assert markdown.startswith("Contains affiliate links.")
    assert "A subtitle" in markdown
    assert PARAGRAPH in markdown
    assert "![A photo](https://blog.example.com/img/a.png)" in markdown
    assert "![Another](https://cdn.example.com/b.png)" in markdown


def test_plain_feed_text_converts_too(world):
    source_id = add_source(world.db, text_from="feed")
    item_id = add_item(world.db, source_id, content="A plain one-line description.")

    world.run(Site())

    assert stored(world.db, item_id)["text"] == "A plain one-line description."


def test_a_post_linking_back_to_its_platform_uses_its_feed_text(world):
    discussion = "https://news.ycombinator.com/item?id=1"
    item_id = add_item(
        world.db,
        add_source(world.db, kind="hn"),
        url=discussion,
        content="I built a reader.<p>It extracts text.",
        comments_url=discussion,
    )
    site = Site()

    world.run(site)

    assert site.requests == []
    text = stored(world.db, item_id)
    assert text["content_from"] == "feed"
    assert text["text"] == "I built a reader.\n\nIt extracts text."


def test_a_show_hn_post_s_write_up_is_its_text_its_link_its_address(world):
    hn = add_source(world.db, kind="hn")
    item_id = add_item(
        world.db,
        hn,
        content="I built a reader.<p>It extracts text.",
        comments_url="https://news.ycombinator.com/item?id=1",
    )
    site = Site()

    world.run(site)

    assert site.requests == []
    assert stored(world.db, item_id)["content_from"] == "feed"
    [url] = world.db.execute("SELECT url FROM items WHERE id = ?", (item_id,))
    assert url == (ARTICLE_URL,)


VIDEO = "https://www.youtube.com/watch?v=abc"
VIDEO_TEXT = f"[▶ Video · youtube.com]({VIDEO})\n\nWhat this episode covers."


def add_video(db, kind="youtube") -> int:
    return add_item(
        db,
        add_source(db, kind=kind),
        url=VIDEO,
        content='<iframe src="https://www.youtube.com/embed/abc"></iframe>'
        "<p>What this episode covers.</p>",
        lang="de",
    )


def captioned(cues: str = "Hello and welcome.") -> dict:
    """The player answer and the track of a video with one track."""
    track = "https://www.youtube.com/api/timedtext?v=abc&lang=fr&fmt=srv3"
    player = {
        "playabilityStatus": {"status": "OK"},
        "captions": {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": track,
                        "languageCode": "fr-FR",
                        "kind": "asr",
                        "name": {"runs": [{"text": "French (auto-generated)"}]},
                    }
                ]
            }
        },
    }
    return {
        youtube_transcripts.PLAYER: httpx2.Response(200, json=player),
        track: httpx2.Response(
            200,
            headers={"Content-Type": "text/xml"},
            content=f'<timedtext format="3"><body><p t="0">{cues}</p></body>'
            "</timedtext>".encode(),
        ),
    }


TRANSCRIPT = (
    "## Transcription\n\n*French (auto-generated)*\n\n"
    f"[0:00]({VIDEO}&t=0s) Hello and welcome."
)


def test_a_youtube_video_is_its_card_description_and_transcript_never_its_page(
    world,
):
    item_id = add_video(world.db)
    site = Site(captioned())

    world.run(site)

    assert site.requests == list(captioned())
    text = stored(world.db, item_id)
    assert text["content_from"] == "feed"
    assert text["text"] == f"{VIDEO_TEXT}\n\n{TRANSCRIPT}"
    # Three words say too little: the feed's language stays.
    assert text["lang"] == "de"
    assert found(world.db, "welcome") == [item_id]
    assert retry(world.db, item_id) == (None, 0)


def test_a_transcripts_language_is_the_articles_from_100_words(world):
    item_id = add_video(world.db)

    world.run(Site(captioned(" ".join(["bonjour"] * 100))))

    assert stored(world.db, item_id)["lang"] == "fr"


def test_a_youtube_video_without_a_transcript_is_its_description(world):
    item_id = add_video(world.db)
    site = Site({youtube_transcripts.PLAYER: httpx2.Response(404)})

    world.run(site)

    text = stored(world.db, item_id)
    assert (text["text"], text["lang"]) == (VIDEO_TEXT, "de")
    assert retry(world.db, item_id) == (None, 0)


def test_a_bot_check_keeps_the_description_and_asks_again_later(world):
    item_id = add_video(world.db)
    bot_check = {"playabilityStatus": {"status": "LOGIN_REQUIRED"}}
    site = Site({youtube_transcripts.PLAYER: httpx2.Response(200, json=bot_check)})
    clock = Clock()

    run_at(world, site, clock)
    assert stored(world.db, item_id)["text"] == VIDEO_TEXT
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)

    clock.now = NOW + 30 * MINUTE
    run_at(world, site, clock)
    assert retry(world.db, item_id) == (db_time(clock.now + timedelta(hours=3)), 2)

    clock.now += timedelta(hours=3)
    run_at(world, site, clock)
    clock.now += timedelta(days=1)
    run_at(world, site, clock)

    assert len(site.requests) == 3
    assert retry(world.db, item_id) == (None, 0)
    assert stored(world.db, item_id)["text"] == VIDEO_TEXT


def test_a_transcript_that_fails_unforeseen_keeps_the_description(world, monkeypatch):
    async def broken(fetcher, url):
        raise ValueError("unforeseen")

    monkeypatch.setattr(extraction, "transcript", broken)
    item_id = add_video(world.db)

    world.run(Site())

    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == ("feed", VIDEO_TEXT)


def test_a_video_from_another_kind_of_source_gets_no_transcript(world):
    item_id = add_video(world.db, kind="rss")
    site = Site({VIDEO: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [VIDEO]
    assert "Transcript" not in (stored(world.db, item_id)["text"] or "")


def test_a_transcript_not_there_yet_is_asked_half_an_hour_later(world):
    item_id = add_video(world.db)
    later = captioned()
    later_player = later[youtube_transcripts.PLAYER]
    site = Answers(
        {
            youtube_transcripts.PLAYER: [
                httpx2.Response(200, json={"playabilityStatus": {"status": "OK"}}),
                later_player,
            ],
            **{
                url: [answer]
                for url, answer in later.items()
                if url != youtube_transcripts.PLAYER
            },
        }
    )
    clock = Clock()

    run_at(world, site, clock)

    assert stored(world.db, item_id)["text"] == VIDEO_TEXT
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)

    clock.now = NOW + 30 * MINUTE
    run_at(world, site, clock)

    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == (
        "feed",
        f"{VIDEO_TEXT}\n\n{TRANSCRIPT}",
    )
    assert retry(world.db, item_id) == (None, 0)


def test_an_episode_whose_address_is_its_file_is_never_fetched(world):
    file = "https://cdn.example.com/episode-1.mp3"
    item_id = add_item(
        world.db,
        add_source(world.db),
        url=file,
        content="<p>What this episode covers.</p>",
        media=Media(file, "audio/mpeg"),
    )
    site = Site()

    world.run(site)

    assert site.requests == []
    text = stored(world.db, item_id)
    assert text["content_from"] == "feed"
    assert text["text"] == "What this episode covers."


def test_an_episode_without_a_page_or_notes_is_title_only(world):
    file = "https://cdn.example.com/episode-2.mp3"
    item_id = add_item(
        world.db, add_source(world.db), url=file, media=Media(file, "audio/mpeg")
    )
    site = Site()

    world.run(site)

    assert site.requests == []
    assert stored(world.db, item_id)["content_from"] == "none"


def test_an_episode_with_a_page_reads_its_page(world):
    item_id = add_item(
        world.db,
        add_source(world.db),
        media=Media("https://cdn.example.com/episode-1.mp3", "audio/mpeg"),
    )
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


def test_an_hn_link_without_its_own_text_reads_its_page(world):
    hn = add_source(world.db, kind="hn")
    item_id = add_item(
        world.db, hn, comments_url="https://news.ycombinator.com/item?id=1"
    )
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


def test_an_article_a_feed_brought_before_hn_reads_its_page(world):
    blog, hn = add_source(world.db), add_source(world.db, kind="hn")
    item_id = add_item(world.db, blog)
    add_item(world.db, hn, guid="hn1", content="<p>My write-up.")
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_feed_source_without_feed_text_is_title_only(world):
    item_id = add_item(world.db, add_source(world.db, text_from="feed"))

    world.run(Site())

    assert stored(world.db, item_id)["content_from"] == "none"


def test_a_google_news_article_is_never_fetched_and_is_title_only(world):
    url = "https://news.google.com/rss/articles/CBMiXkFVX3lxTE1h?oc=5"
    item_id = add_item(world.db, add_source(world.db), url=url)
    site = Site({url: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == []
    assert stored(world.db, item_id)["content_from"] == "none"


def test_fetch_page_never_asks_a_google_news_article():
    asked = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(str(request.url))
        return httpx2.Response(200, headers=HTML, content=ARTICLE)

    async def fetch():
        fetcher = Fetcher(transport=httpx2.MockTransport(answer))
        try:
            return await extraction.fetch_page(
                fetcher, 1, "https://news.google.com/articles/CBMiXkFV?hl=en-US"
            )
        finally:
            await fetcher.aclose()

    page = asyncio.run(fetch())

    assert page is not None
    assert (page.markdown, page.again) == (None, False)
    assert asked == []


def test_the_first_source_of_an_article_sets_its_mode(world):
    from_page = add_source(world.db)
    from_feed = add_source(world.db, text_from="feed")
    item_id = add_item(world.db, from_page, content=f"<p>{PARAGRAPH}</p>")
    add_item(world.db, from_feed)
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


# The pass


def test_each_article_is_extracted_once(world):
    item_id = add_item(world.db, add_source(world.db))
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    passes = world.run(site, times=2)

    assert site.requests == [ARTICLE_URL]
    assert passes == [Pass(), Pass()]
    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_long_backlog_goes_on_in_the_next_pass(world, monkeypatch):
    monkeypatch.setattr(extraction, "PER_PASS", 2)
    source_id = add_source(world.db)
    for n in range(3):
        add_item(world.db, source_id, url=f"{ARTICLE_URL}?n={n}", guid=f"g{n}")

    passes = world.run(Site(), times=2)

    assert passes == [Pass(backlog=1, next_check=0), Pass()]
    assert world.db.execute(
        "SELECT count(*) FROM items WHERE content_from IS NULL"
    ).fetchone() == (0,)


def test_the_newest_articles_come_first(world, monkeypatch):
    monkeypatch.setattr(extraction, "PER_PASS", 1)
    source_id = add_source(world.db)
    add_item(world.db, source_id, url=f"{ARTICLE_URL}?old", guid="old")
    add_item(world.db, source_id, url=f"{ARTICLE_URL}?new", guid="new")
    site = Site()

    world.run(site)

    assert site.requests == [f"{ARTICLE_URL}?new"]


def test_a_hidden_article_is_not_extracted(world, monkeypatch):
    monkeypatch.setattr(extraction, "PER_PASS", 1)
    source_id = add_source(world.db)
    visible_id = add_item(world.db, source_id, url=f"{ARTICLE_URL}?old", guid="old")
    hidden_id = add_item(world.db, source_id, url=f"{ARTICLE_URL}?new", guid="new")
    world.db.execute(
        "UPDATE items SET hidden_at = '2026-11-01T09:00:00Z' WHERE id = ?",
        (hidden_id,),
    )
    site = Site()

    passes = world.run(site, times=2)

    # The hidden article neither takes a place in the pass nor counts as backlog.
    assert site.requests == [f"{ARTICLE_URL}?old"]
    assert passes == [Pass(), Pass()]
    assert stored(world.db, visible_id)["content_from"] == "none"
    assert stored(world.db, hidden_id)["content_from"] is None


def test_hidden_articles_are_no_backlog(world, monkeypatch):
    monkeypatch.setattr(extraction, "PER_PASS", 1)
    source_id = add_source(world.db)
    for n in range(3):
        add_item(world.db, source_id, url=f"{ARTICLE_URL}?n={n}", guid=f"g{n}")
    world.db.execute("UPDATE items SET hidden_at = '2026-11-01T09:00:00Z' WHERE id = 3")

    [first] = world.run(Site())

    assert first == Pass(backlog=1, next_check=0)


def test_a_restored_article_is_extracted(world):
    item_id = add_item(world.db, add_source(world.db))
    hide(world.db, item_id)
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})
    world.run(site)
    restore_items(world.db, "id = ?", (item_id,))

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


def test_an_article_deleted_while_its_page_is_fetched_is_left_out(world):
    item_id = add_item(world.db, add_source(world.db))

    def delete():
        world.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        world.db.execute("DELETE FROM items_fts WHERE rowid = ?", (item_id,))

    site = Site(
        {ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)},
        on_request=delete,
    )

    [done] = world.run(site)

    assert done == Pass()
    assert world.db.execute("SELECT count(*) FROM items_fts").fetchone() == (0,)


OTHER_URL = "https://blog.example.com/posts/2"


def replace_with_another(world, item_id, source_id):
    """Deletes the article, then stores another one under the freed id."""
    world.db.execute("DELETE FROM items_fts WHERE rowid = ?", (item_id,))
    world.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    forget_ids(world.db)
    other = add_item(world.db, source_id, url=OTHER_URL, guid="g9", title="Other")
    assert other == item_id


def test_a_late_text_leaves_a_new_article_with_the_same_id_alone(world):
    source = add_source(world.db)
    item_id = add_item(world.db, source)
    site = Site(
        {ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)},
        on_request=lambda: replace_with_another(world, item_id, source),
    )

    world.run(site)

    assert key_of(world.db, item_id)[0] == OTHER_URL
    assert stored(world.db, item_id)["content_from"] is None
    assert found(world.db, "headings") == []


def test_plain_text_leaves_out_link_and_image_targets():
    markdown = "# Title\n\n![A chart](https://e.com/c.png) and [a link](/x)."

    assert plain_text(markdown) == "# Title\n\n![A chart]  and [a link] ."


def test_without_targets_keeps_the_text_of_links_and_images():
    markdown = (
        "[![A chart](https://img.example.com/c?to=me)](<https://example.com/a_(b)>)"
        " and [out](mailto:x@example.com), [here](/page)."
        " `calls[0](event)`, \\[x\\](https://example.com)"
    )
    assert without_targets(markdown) == (
        "[![A chart]] and [out], [here]."
        " `calls[0](event)`, \\[x\\](https://example.com)"
    )


def test_plain_text_handles_targets_with_parentheses_and_escaped_brackets():
    markdown = r"[Foo](<https://e.com/Foo_(bar)>) and \[x\](y) [b](https://e.com/b)"

    assert plain_text(markdown) == r"[Foo]  and \[x\](y) [b] "


def test_a_back_link_counts_whatever_its_spelling(world):
    item_id = add_item(
        world.db,
        add_source(world.db),
        url="https://forum.example.com/t/1",
        content="<p>A forum post.</p>",
        comments_url="http://www.forum.example.com/t/1/",
    )
    site = Site()

    world.run(site)

    assert site.requests == []
    assert stored(world.db, item_id)["content_from"] == "feed"


def test_a_page_with_a_huge_tree_is_not_extracted(world, monkeypatch):
    monkeypatch.setattr(markdown, "MAX_PAGE_ELEMENTS", 50)
    item_id = add_item(
        world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>", lang="fr"
    )
    body = page("".join(f"<p>{PARAGRAPH} {n}</p>" for n in range(60)))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    # The feed's text, in the feed's language.
    assert text["lang"] == "fr"


def test_one_article_failing_leaves_the_others_extracted(world, monkeypatch):
    real = extraction.fragment_text

    def fragment_text(html, url, discussions):
        if "broken" in html:
            raise RuntimeError("bug")
        return real(html, url, discussions)

    monkeypatch.setattr(extraction, "fragment_text", fragment_text)
    source_id = add_source(world.db, text_from="feed")
    broken = add_item(world.db, source_id, url=f"{ARTICLE_URL}?a", content="broken")
    good = add_item(
        world.db, source_id, url=f"{ARTICLE_URL}?b", guid="g2", content="ok"
    )

    [done] = world.run(Site())

    assert done == Pass()
    assert stored(world.db, broken)["content_from"] == "none"
    assert stored(world.db, good)["text"] == "ok"


def test_comments_on_the_article_page_are_no_back_link(world):
    item_id = add_item(
        world.db, add_source(world.db), comments_url=f"{ARTICLE_URL}#comments"
    )
    site = Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "page"


# Canonical URL

CANONICAL_URL = "https://blog.example.com/2026/a-post"


def with_canonical(href: str) -> bytes:
    return ARTICLE.replace(
        b"<head>", f'<head><link rel="canonical" href="{href}">'.encode()
    )


def add_user(db) -> None:
    db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1, 'admin', 'x', 'admin', '2026-11-01T09:00:00Z')"
    )


def key_of(db, item_id):
    return db.execute(
        "SELECT url, url_key FROM items WHERE id = ?", (item_id,)
    ).fetchone()


def test_the_canonical_url_becomes_the_key(world):
    item_id = add_item(world.db, add_source(world.db))
    body = with_canonical("/2026/a-post/?utm_source=rss")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    # The article opens at the page that was read, as it declares itself.
    assert key_of(world.db, item_id) == (
        "https://blog.example.com/2026/a-post/?utm_source=rss",
        CANONICAL_URL,
    )
    assert stored(world.db, item_id)["content_from"] == "page"


def test_an_entry_with_the_canonical_url_then_joins_the_article(world):
    source = add_source(world.db)
    item_id = add_item(world.db, source)
    body = with_canonical(CANONICAL_URL)
    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert add_item(world.db, source, url=CANONICAL_URL, guid="g2") == item_id


def test_a_canonical_url_another_article_has_merges_into_it(world):
    add_user(world.db)
    blog = add_source(world.db)
    hn = add_source(world.db, kind="hn")
    known = add_item(world.db, blog, url=CANONICAL_URL)
    world.db.execute("UPDATE items SET content_from = 'page' WHERE id = ?", (known,))
    item_id = add_item(
        world.db, hn, guid="hn1", comments_url="https://news.ycombinator.com/item?id=1"
    )
    world.db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via)"
        " VALUES (1, ?, '2026-11-01T10:05:00Z', 'open')",
        (known,),
    )
    world.db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at,"
        " feedback, feedback_at, read_seconds, picked_at, learned_seconds)"
        " VALUES (1, ?, '2026-11-01T10:01:00Z', 'manual', '2026-11-01T10:02:00Z',"
        " 1, '2026-11-01T10:03:00Z', 40, '2026-11-01T10:04:00Z', 30)",
        (item_id,),
    )
    body = with_canonical(CANONICAL_URL)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert world.db.execute("SELECT id FROM items").fetchall() == [(known,)]
    assert world.db.execute(
        "SELECT source_id, guid, comments_url FROM item_sources"
        " WHERE item_id = ? ORDER BY source_id",
        (known,),
    ).fetchall() == [
        (blog, "g1", None),
        (hn, "hn1", "https://news.ycombinator.com/item?id=1"),
    ]
    # Read, starred and picked all stay, the known article's own reading first.
    assert world.db.execute(
        "SELECT read_at, read_via, starred_at, feedback, read_seconds, picked_at,"
        " learned_seconds FROM item_state WHERE item_id = ?",
        (known,),
    ).fetchone() == (
        "2026-11-01T10:05:00Z",
        "open",
        "2026-11-01T10:02:00Z",
        1,
        40,
        "2026-11-01T10:04:00Z",
        30,
    )
    assert world.db.execute("SELECT count(*) FROM item_state").fetchone() == (1,)
    assert found(world.db, "post") == [known]


@pytest.mark.parametrize("removed_at", [None, "2026-11-01T10:10:00Z"])
def test_a_title_only_article_takes_the_text_of_one_merged_into_it(world, removed_at):
    source = add_source(world.db)
    known = add_item(world.db, source, url=CANONICAL_URL, title="Known")
    world.db.execute(
        "UPDATE items SET content_from = 'none', text_removed_at = ?", (removed_at,)
    )
    add_item(world.db, source, guid="g2")
    body = with_canonical(CANONICAL_URL)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert world.db.execute("SELECT id, title FROM items").fetchall() == [
        (known, "Known")
    ]
    text = stored(world.db, known)["text"]
    # What Keep article text removed stays removed.
    assert (text is None) == (removed_at is not None)
    assert found(world.db, "known") == [known]


def test_a_merged_article_keeps_its_state_without_a_state_of_its_own(world):
    add_user(world.db)
    source = add_source(world.db)
    known = add_item(world.db, source, url=CANONICAL_URL)
    item_id = add_item(world.db, source, guid="g2")
    world.db.execute(
        "INSERT INTO item_state (user_id, item_id, read_at, read_via, starred_at)"
        " VALUES (1, ?, '2026-11-01T10:01:00Z', 'manual', '2026-11-01T10:02:00Z')",
        (item_id,),
    )
    body = with_canonical(CANONICAL_URL)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert world.db.execute(
        "SELECT item_id, read_at, starred_at FROM item_state"
    ).fetchall() == [(known, "2026-11-01T10:01:00Z", "2026-11-01T10:02:00Z")]


def test_a_merge_keeps_topics_digests_and_the_chat_the_known_article_s_first(world):
    db = world.db
    add_user(db)
    source = add_source(db)
    known = add_item(db, source, url=CANONICAL_URL)
    merged = add_item(db, source, guid="g2")
    db.executemany(
        "INSERT INTO topics (id, user_id, name, description, keywords, threshold)"
        " VALUES (?, 1, ?, '', '', 0.7)",
        [(1, "Added"), (2, "Refused"), (3, "Both"), (4, "By the model")],
    )
    db.executemany(
        "INSERT INTO topic_examples (topic_id, item_id, positive) VALUES (?, ?, ?)",
        [(1, merged, 1), (2, merged, 0), (3, merged, 1), (3, known, 0)],
    )
    db.executemany(
        "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
        " VALUES (?, ?, ?, ?)",
        [
            (merged, 1, None, "user"),
            (merged, 3, None, "user"),
            (merged, 4, 0.8, "model"),
            (known, 1, 0.8, "model"),
            (known, 2, 0.8, "model"),
        ],
    )
    text = f"One [·](feedora:item/{merged}), two [·](feedora:item/{merged}1)"
    db.execute(
        "INSERT INTO digests (id, user_id, lang, text, model, created_at)"
        " VALUES (1, 1, 'en', ?, 'm', '2026-11-01T10:00:00Z')",
        (text,),
    )
    db.execute(
        "INSERT INTO digest_items (digest_id, item_id, position) VALUES (1, ?, 0)",
        (merged,),
    )
    db.execute(
        "INSERT INTO chats (user_id, item_id, messages_json, updated_at)"
        " VALUES (1, ?, '[]', '2026-11-01T10:00:00Z')",
        (merged,),
    )
    body = with_canonical(CANONICAL_URL)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert db.execute("SELECT * FROM topic_examples ORDER BY topic_id").fetchall() == [
        (1, known, 1),
        (2, known, 0),
        (3, known, 0),
    ]
    assert db.execute(
        "SELECT item_id, topic_id, confidence, source FROM item_topics"
    ).fetchall() == [(known, 1, None, "user")]
    assert db.execute("SELECT item_id FROM digest_items").fetchall() == [(known,)]
    assert db.execute("SELECT text FROM digests").fetchone() == (
        f"One [·](feedora:item/{known}), two [·](feedora:item/{merged}1)",
    )
    assert db.execute("SELECT item_id FROM chats").fetchall() == [(known,)]


def test_the_canonical_url_of_a_redirected_page_counts_on_its_host(world):
    item_id = add_item(
        world.db, add_source(world.db), url="https://feeds.example.net/x"
    )
    site = Site(
        {
            "https://feeds.example.net/x": httpx2.Response(
                301, headers={"Location": ARTICLE_URL}
            ),
            ARTICLE_URL: httpx2.Response(
                200, headers=HTML, content=with_canonical(CANONICAL_URL)
            ),
        }
    )

    world.run(site)

    # Open original leads to the page that was read, not the redirecting link.
    assert key_of(world.db, item_id) == (CANONICAL_URL, CANONICAL_URL)


@pytest.mark.parametrize(
    "href",
    [
        # Another site's article, which the page can't stand for.
        "https://news.example.org/2026/a-post",
        # Another host of the site, which may be another user's.
        "https://example.com/2026/a-post",
        "https://alice.blog.example.com/2026/a-post",
        # The home page, which some sites declare on every post.
        "https://blog.example.com/",
        "/",
        "javascript:alert(1)",
        # A template left unfilled, which reads as a broken IPv6 address.
        "https://[domain]/2026/a-post",
        "",
    ],
)
def test_a_canonical_url_that_can_not_stand_for_the_page_is_ignored(world, href):
    item_id = add_item(world.db, add_source(world.db))

    world.run(
        Site(
            {
                ARTICLE_URL: httpx2.Response(
                    200, headers=HTML, content=with_canonical(href)
                )
            }
        )
    )

    assert key_of(world.db, item_id)[1] == ARTICLE_URL
    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_canonical_url_with_only_a_query_counts(world):
    item_id = add_item(world.db, add_source(world.db))
    body = with_canonical("https://blog.example.com/?p=42")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert key_of(world.db, item_id)[1] == "https://blog.example.com?p=42"


def test_a_canonical_url_with_www_is_on_the_same_host(world):
    item_id = add_item(world.db, add_source(world.db))
    body = with_canonical("http://www.blog.example.com/2026/a-post")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert key_of(world.db, item_id)[1] == CANONICAL_URL


def test_an_article_deleted_while_its_page_is_fetched_merges_nothing(world):
    source = add_source(world.db)
    known = add_item(world.db, source, url=CANONICAL_URL)
    item_id = add_item(world.db, source, guid="g2")

    def delete():
        world.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        world.db.execute("DELETE FROM items_fts WHERE rowid = ?", (item_id,))

    site = Site(
        {
            ARTICLE_URL: httpx2.Response(
                200, headers=HTML, content=with_canonical(CANONICAL_URL)
            )
        },
        on_request=delete,
    )

    world.run(site)

    assert world.db.execute("SELECT item_id, guid FROM item_sources").fetchall() == [
        (known, "g1")
    ]


def test_a_late_canonical_url_merges_no_new_article_with_the_same_id(
    world,
):
    source = add_source(world.db)
    known = add_item(world.db, source, url=CANONICAL_URL)
    item_id = add_item(world.db, source, guid="g2")
    site = Site(
        {
            ARTICLE_URL: httpx2.Response(
                200, headers=HTML, content=with_canonical(CANONICAL_URL)
            )
        },
        on_request=lambda: replace_with_another(world, item_id, source),
    )

    world.run(site)

    assert world.db.execute(
        "SELECT item_id, guid FROM item_sources ORDER BY item_id"
    ).fetchall() == [(known, "g1"), (item_id, "g9")]
    assert key_of(world.db, item_id)[0] == OTHER_URL


def test_a_hidden_article_with_the_canonical_url_takes_nothing(world):
    add_user(world.db)
    source = add_source(world.db)
    hidden = add_item(world.db, source, url=CANONICAL_URL)
    hide(world.db, hidden)
    item_id = add_item(world.db, source, guid="g2")
    world.db.execute(
        "INSERT INTO item_state (user_id, item_id, starred_at)"
        " VALUES (1, ?, '2026-11-01T10:02:00Z')",
        (item_id,),
    )
    body = with_canonical(CANONICAL_URL)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    # The purge would take the star with a hidden article: this one stays.
    assert key_of(world.db, item_id) == (ARTICLE_URL, ARTICLE_URL)
    assert stored(world.db, item_id)["content_from"] == "page"
    assert world.db.execute("SELECT item_id FROM item_state").fetchall() == [(item_id,)]


def test_two_articles_with_one_canonical_url_in_a_pass_become_one(world):
    source = add_source(world.db)
    first = add_item(world.db, source)
    second = add_item(world.db, source, url=ARTICLE_URL + "?id=1", guid="g2")
    page_ = httpx2.Response(200, headers=HTML, content=with_canonical(CANONICAL_URL))

    world.run(Site({ARTICLE_URL: page_, ARTICLE_URL + "?id=1": page_}))

    [(kept, key)] = world.db.execute("SELECT id, url_key FROM items").fetchall()
    assert kept in (first, second)
    assert key == CANONICAL_URL
    assert world.db.execute("SELECT count(*) FROM item_sources").fetchone() == (2,)


# A page that isn't the article

STUB = page(
    "<p>JavaScript is disabled in your browser. Please enable JavaScript to"
    " proceed. A required part of this site couldn't load. This may be due to a"
    " browser extension, network issues, or browser settings. Please check your"
    " connection, disable any ad blockers, or try using a different browser.</p>"
)


def test_a_short_page_unlike_the_feed_text_falls_back_to_it(world):
    item_id = add_item(
        world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>", lang="fr"
    )

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=STUB)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    assert text["text"] == PARAGRAPH
    # The feed's language, not the stub page's.
    assert text["lang"] == "fr"


def test_a_long_page_unlike_the_feed_text_stays(world):
    # An aggregator's feed text only points to the article.
    feed = "<p>Submitted by someone to the aggregator, with forty comments.</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    body = page("".join(f"<p>{PARAGRAPH}</p><p>{SECOND}</p>" for _ in range(4)))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "page"


# A feed text long enough to be the article: a page as long that shares few of
# its words is a block of the site's other headlines, as The Register's were.
LONG_FEED = "".join(f"<p>{PARAGRAPH}</p><p>{SECOND}</p>" for _ in range(4))
HEADLINE_BLOCK = "".join(
    f"<p><a href='/news/{n}'>Police arrest fifteen suspects over a pension scam"
    f" number {n}</a> Regulators warned investors about callers promising refunds"
    " for earlier losses.</p>"
    for n in range(20)
)
HEADLINES = page(HEADLINE_BLOCK)


def test_a_long_page_unlike_a_long_feed_text_falls_back_to_it(world):
    item_id = add_item(world.db, add_source(world.db), content=LONG_FEED)

    world.run(
        Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=HEADLINES)})
    )

    assert stored(world.db, item_id)["content_from"] == "fallback"


def test_a_long_page_carrying_a_long_feed_text_stays(world):
    item_id = add_item(world.db, add_source(world.db), content=LONG_FEED)
    # The article, then the site's other headlines.
    body = page(LONG_FEED + HEADLINE_BLOCK)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_feed_text_too_short_to_tell_keeps_the_page(world):
    feed = "<a href='https://lobste.rs/s/abc'>Comments</a>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    body = page(f"<p>{PARAGRAPH}</p><p>{SECOND}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_page_sharing_the_feed_text_words_stays(world):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{SECOND}</p>")
    body = page(f"<p>{PARAGRAPH}</p><p>{SECOND}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    assert stored(world.db, item_id)["content_from"] == "page"


# A feed text of images alone


def test_a_feed_text_of_images_alone_is_kept_as_its_images(world):
    comic = (
        "<img src='/comics/meteor.png' alt='Meteor Fear'"
        " title='A caption [with] *marks*' />"
    )
    item_id = add_item(world.db, add_source(world.db, "feed"), content=comic)

    world.run(Site())

    text = stored(world.db, item_id)
    assert text["content_from"] == "feed"
    assert text["text"] == (
        "![Meteor Fear](https://blog.example.com/comics/meteor.png)\n\n"
        r"A caption \[with\] \*marks\*"
    )
    assert found(world.db, "caption") == [item_id]


def test_an_image_with_a_broken_address_spoils_no_other(world):
    images = "<img src='https://[cdn]/a.png'><img src='/b.png' alt='B'>"
    item_id = add_item(world.db, add_source(world.db, "feed"), content=images)

    world.run(Site())

    text = stored(world.db, item_id)["text"]
    assert text == "![B](https://blog.example.com/b.png)"


def test_an_image_whose_caption_is_its_alt_shows_once(world):
    image = "<img src='https://cdn.example.com/a (1).png' alt='Same' title='Same'>"
    item_id = add_item(world.db, add_source(world.db, "feed"), content=image)

    world.run(Site())

    assert stored(world.db, item_id)["text"] == (
        "![Same](<https://cdn.example.com/a (1).png>)"
    )


def test_a_line_that_is_only_the_discussions_link_is_no_text(world):
    # The text of news.ycombinator.com/rss, when the page can't be read.
    thread = "https://news.ycombinator.com/item?id=1"
    feed = f"<a href='{thread}'>Comments</a>"
    item_id = add_item(
        world.db, add_source(world.db), content=feed, comments_url=thread
    )

    world.run(Site({ARTICLE_URL: httpx2.Response(404)}))

    assert stored(world.db, item_id)["content_from"] == "none"


def test_a_feed_text_of_links_keeps_even_a_short_page(world):
    # hnrss.org's text: links and counts, no words about the article.
    feed = (
        "<p>Article URL: <a href='https://status.example.com/1'>"
        "https://status.example.com/1</a></p><p>Comments URL: <a"
        " href='https://news.ycombinator.com/item?id=1'>"
        "https://news.ycombinator.com/item?id=1</a></p><p>Points: 120</p>"
    )
    item_id = add_item(world.db, add_source(world.db), content=feed)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)}))

    assert stored(world.db, item_id)["content_from"] == "page"


# Sources read as a browser


class Agents(Site):
    """Records the User-Agent each URL was asked with."""

    def __init__(self, answers=None) -> None:
        super().__init__(answers)
        self.agents: dict[str, str] = {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.agents[str(request.url)] = request.headers["user-agent"].split("/")[0]
        return super().__call__(request)


def test_a_page_on_the_site_of_a_source_read_as_a_browser_is_asked_as_one(world):
    source_id = add_source(world.db)
    world.db.execute("UPDATE sources SET as_browser = 1 WHERE id = ?", (source_id,))
    elsewhere = "https://other.example.org/story"
    item_id = add_item(world.db, source_id)
    add_item(world.db, source_id, url=elsewhere, guid="g2")
    site = Agents(
        {
            ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE),
            elsewhere: httpx2.Response(200, headers=HTML, content=ARTICLE),
        }
    )

    world.run(site)

    # The browser identity never leaves the site that needs it.
    assert site.agents == {ARTICLE_URL: "Mozilla", elsewhere: "Feedora"}
    assert stored(world.db, item_id)["content_from"] == "page"


def test_pages_of_other_sources_are_asked_as_feedora(world):
    add_item(world.db, add_source(world.db))
    site = Agents({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=ARTICLE)})

    world.run(site)

    assert site.agents == {ARTICLE_URL: "Feedora"}


def test_a_page_refused_to_feedora_is_not_tried_as_a_browser(world):
    item_id = add_item(world.db, add_source(world.db), content="<p>The feed text</p>")
    site = Agents({ARTICLE_URL: httpx2.Response(403)})

    world.run(site)

    assert site.requests == [ARTICLE_URL]
    assert stored(world.db, item_id)["content_from"] == "fallback"


def test_page_as_browser_follows_the_first_source_that_brought_the_article(world):
    source_id = add_source(world.db)
    item_id = add_item(world.db, source_id)
    assert not extraction.page_as_browser(world.db, item_id, ARTICLE_URL)

    world.db.execute("UPDATE sources SET as_browser = 1 WHERE id = ?", (source_id,))

    assert extraction.page_as_browser(world.db, item_id, ARTICLE_URL)
    assert not extraction.page_as_browser(world.db, item_id, "https://other.example/")
    assert not extraction.page_as_browser(world.db, item_id + 1, ARTICLE_URL)


def test_page_as_browser_counts_a_source_read_through_the_signed_in_browser(world):
    # Re-fetch article on its site never names Feedora (architecture §7.6).
    source_id = add_source(world.db, kind="web")
    world.db.execute(
        "INSERT INTO source_rules (source_id, rules_json, pattern, model,"
        " prompt_hash, created_at, baseline_items, via_browser)"
        " VALUES (?, '{}', 'list', 'm', 'h', '2026-11-01T09:00:00Z', 1, 1)",
        (source_id,),
    )
    item_id = add_item(world.db, source_id)

    assert extraction.page_as_browser(world.db, item_id, ARTICLE_URL)
    assert not extraction.page_as_browser(world.db, item_id, "https://other.example/")


# A feed text much longer than the page's


def test_a_page_that_gives_a_part_of_a_long_feed_text_falls_back_to_it(world):
    opening = f"<p>{PARAGRAPH}</p>"
    whole = opening + "".join(
        f"<p>Part {n} of the article, which only the feed carries whole. {SECOND}</p>"
        for n in range(20)
    )
    item_id = add_item(world.db, add_source(world.db), content=whole)
    teaser = page(opening + "<p>The rest is for subscribers. Subscribe to read on.</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=teaser)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    assert "Part 19 of the article" in text["text"]


def test_a_page_keeps_its_text_when_the_feed_text_is_not_twice_as_long(world):
    body = "".join(f"<p>Paragraph {n}. {PARAGRAPH}</p>" for n in range(10))
    longer = body + "".join(f"<p>More {n}. {SECOND}</p>" for n in range(4))
    item_id = add_item(world.db, add_source(world.db), content=longer)

    world.run(
        Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=page(body))})
    )

    assert stored(world.db, item_id)["content_from"] == "page"


# A page whose encoding only its header tells


def test_a_page_is_read_in_the_encoding_its_header_names(world):
    item_id = add_item(world.db, add_source(world.db))
    phrase = "Été à Oran : déjà coûté 50 € !"
    body = page(f"<p>{' '.join([phrase] * 12)}</p>").decode().encode("cp1252")
    headers = {"Content-Type": "text/html; charset=windows-1252"}

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=headers, content=body)}))

    assert phrase in stored(world.db, item_id)["text"]


# A bot check that only its page tells

CHECK_SCRIPT = '<script src="/cdn-cgi/challenge-platform/x.js"></script>'


def test_a_bot_check_without_its_header_is_no_article(world):
    item_id = add_item(world.db, add_source(world.db))
    notice = "<p>Checking your browser before you reach the site. " + "Wait. " * 15
    body = (
        f"<html><head><title>One moment</title>{CHECK_SCRIPT}</head><body>"
        f"<a href='/'>Home</a> <a href='/help'>Help</a><main>{notice}</p></main>"
        "</body></html>"
    ).encode()
    clock = Clock()

    run_at(
        world,
        Answers({ARTICLE_URL: [httpx2.Response(200, headers=HTML, content=body), OK]}),
        clock,
    )

    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == ("none", None)
    [blocked] = world.db.execute("SELECT page_blocked FROM items").fetchone()
    assert blocked == "challenge"
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)


@pytest.mark.parametrize(
    ("text", "holder", "head"),
    [
        (PARAGRAPH + SECOND, "main", ""),
        ("A short post, whole.", "article", ""),
        ("A short post.", "main", '<meta property="og:type" content="article">'),
    ],
)
def test_an_article_with_a_challenge_script_is_an_article(text, holder, head):
    body = (
        f"<html><head>{head}{CHECK_SCRIPT}</head><body><a href='/'>Home</a>"
        f"<{holder}><p>{text}</p></{holder}></body></html>"
    )

    read = markdown.page_text(body, ARTICLE_URL)

    assert read.blocked is None and text in (read.markdown or "")


def test_a_bot_check_that_loads_its_script_from_the_page_is_no_article(world):
    """Fastly's names its script in an inline one, and its words are longer than
    some checks'."""
    item_id = add_item(world.db, add_source(world.db))
    body = b"""<html lang="en"><head>
    <link href="/_fs-ch-1T1wmsGaOgGaSxcX/assets/styles.css" rel="stylesheet">
    <title>Client Challenge</title></head><body>
    <noscript><div><span>JavaScript is disabled in your browser.</span>
    <p>Please enable JavaScript to proceed.</p></div></noscript>
    <div id="loading-error" role="alert">
      A required part of this site couldn't load. This may be due to a browser
      extension, network issues, or browser settings. Please check your
      connection, disable any ad blockers, or try using a different browser.
    </div>
    <script>loadScript('/_fs-ch-1T1wmsGaOgGaSxcX/errors.js')</script>
    </body></html>"""
    answer = httpx2.Response(200, headers=HTML, content=body)

    run_at(world, Answers({ARTICLE_URL: [answer, OK]}), Clock())

    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == ("none", None)
    [blocked] = world.db.execute("SELECT page_blocked FROM items").fetchone()
    assert blocked == "challenge"
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)


def test_an_article_beside_cloudflares_inline_script_is_an_article():
    """Cloudflare's inline script is on ordinary pages, short ones included."""
    script = "<script>a.src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'</script>"
    body = f"<html><body><main><p>A short post, whole.</p></main>{script}</body></html>"

    read = markdown.page_text(body, ARTICLE_URL)

    assert read.blocked is None and "A short post" in (read.markdown or "")


# Another try for a page that could not be had


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self):
        return self.now


class Answers(Site):
    """Answers each URL with the next of its queued responses, the last one
    repeated."""

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(str(request.url))
        queue = self.answers.get(str(request.url))
        if not queue:
            return httpx2.Response(404, headers=HTML, content=b"Not found")
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def run_at(world, site, clock, times: int = 1) -> list[Pass]:
    """Passes of a loop on `clock`, which keeps its fetcher between them."""

    async def passes():
        world.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
        loop = ExtractLoop(world.state, now=clock)
        try:
            return [await loop.run_pass() for _ in range(times)]
        finally:
            await world.state.fetcher.aclose()

    return asyncio.run(passes())


def retry(db, item_id):
    return db.execute(
        "SELECT page_retry_at, page_tries FROM items WHERE id = ?", (item_id,)
    ).fetchone()


OK = httpx2.Response(200, headers=HTML, content=ARTICLE)
MINUTE = timedelta(minutes=1)


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(429),
        httpx2.Response(403),
        httpx2.Response(406),
        httpx2.Response(503),
        httpx2.Response(520),
        httpx2.ConnectError("no route"),
        httpx2.ReadTimeout("slow"),
    ],
)
def test_a_page_refused_for_now_is_asked_again_half_an_hour_later(world, answer):
    item_id = add_item(world.db, add_source(world.db), content="<p>The feed text</p>")
    site = Answers({ARTICLE_URL: [answer, OK]})
    clock = Clock()

    [first] = run_at(world, site, clock)

    # The feed text shows meanwhile.
    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)
    assert first == Pass(next_check=30 * 60.0)

    clock.now = NOW + 29 * MINUTE
    run_at(world, site, clock)
    assert len(site.requests) == 1

    clock.now = NOW + 30 * MINUTE
    [done] = run_at(world, site, clock)

    text = stored(world.db, item_id)
    assert text["content_from"] == "page" and PARAGRAPH in text["text"]
    assert found(world.db, "headings") == [item_id]
    assert retry(world.db, item_id) == (None, 0)
    assert done == Pass()


@pytest.mark.parametrize(
    ("asked", "wait"),
    [
        ("7200", timedelta(hours=2)),
        ("60", 30 * MINUTE),
        ("999999", timedelta(hours=12)),
    ],
)
def test_a_page_is_not_asked_again_before_its_site_allows(world, asked, wait):
    item_id = add_item(world.db, add_source(world.db))
    busy = httpx2.Response(503, headers={"Retry-After": asked})

    run_at(world, Answers({ARTICLE_URL: [busy]}), Clock())

    assert retry(world.db, item_id) == (db_time(NOW + wait), 1)


def test_a_page_that_never_comes_is_asked_three_times_in_all(world):
    item_id = add_item(world.db, add_source(world.db), content="<p>The feed text</p>")
    site = Answers({ARTICLE_URL: [httpx2.Response(429)]})
    clock = Clock()

    run_at(world, site, clock)
    clock.now = NOW + timedelta(minutes=30)
    run_at(world, site, clock)
    assert retry(world.db, item_id) == (db_time(clock.now + timedelta(hours=3)), 2)

    clock.now += timedelta(hours=3)
    [last] = run_at(world, site, clock)
    clock.now += timedelta(days=1)
    run_at(world, site, clock)

    assert len(site.requests) == 3
    assert retry(world.db, item_id) == (None, 0)
    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == ("fallback", "The feed text")
    assert last == Pass()


@pytest.mark.parametrize("status", [404, 410, 401])
def test_a_page_that_is_not_there_is_not_asked_again(world, status):
    item_id = add_item(world.db, add_source(world.db), content="<p>The feed text</p>")

    [done] = run_at(world, Answers({ARTICLE_URL: [httpx2.Response(status)]}), Clock())

    assert retry(world.db, item_id) == (None, 0)
    assert done == Pass()


def test_a_title_only_article_gets_its_text_at_another_try(world):
    item_id = add_item(world.db, add_source(world.db))
    site = Answers({ARTICLE_URL: [httpx2.Response(503), OK]})
    clock = Clock()

    run_at(world, site, clock)
    assert stored(world.db, item_id)["content_from"] == "none"

    clock.now = NOW + timedelta(hours=1)
    run_at(world, site, clock)

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_text_the_reader_chose_is_not_replaced_by_another_try(world):
    item_id = add_item(world.db, add_source(world.db), content="<p>The feed text</p>")
    site = Answers({ARTICLE_URL: [httpx2.Response(429), OK]})
    clock = Clock()
    run_at(world, site, clock)

    # As Use feed text and Re-fetch article write it.
    chosen = texts.Text("feed", "The reader's choice")
    texts.write_text(world.db, item_id, "A post", chosen, pending_only=False)
    clock.now = NOW + timedelta(hours=1)
    run_at(world, site, clock)

    assert len(site.requests) == 1
    assert stored(world.db, item_id)["text"] == "The reader's choice"


def test_another_try_that_gives_too_little_keeps_the_feed_text(world):
    feed = f"<p>{PARAGRAPH}</p><p>{SECOND}</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    stub = httpx2.Response(200, headers=HTML, content=page("<p>Enable JavaScript.</p>"))
    site = Answers({ARTICLE_URL: [httpx2.Response(429), stub]})
    clock = Clock()

    run_at(world, site, clock)
    clock.now = NOW + timedelta(hours=1)
    run_at(world, site, clock)

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert retry(world.db, item_id) == (None, 0)


# One host at a time


def test_a_pass_takes_two_articles_of_a_host_and_goes_on_with_other_hosts(world):
    source_id = add_source(world.db)
    busy = [f"https://busy.example.com/{n}" for n in range(30)]
    others = [f"https://site{n}.example.org/post" for n in range(3)]
    # The other hosts' articles are the oldest: behind 30 of one host.
    for n, url in enumerate(others + busy):
        add_item(world.db, source_id, url=url, guid=f"g{n}")
    site = Site({url: OK for url in busy + others})

    [first] = world.run(site)

    assert sorted(site.requests) == sorted([busy[-1], busy[-2], *others])
    assert first == Pass(backlog=28, next_check=0)


def test_a_host_that_keeps_refusing_is_left_alone_and_its_articles_wait(world):
    source_id = add_source(world.db)
    urls = [f"https://closed.example.com/{n}" for n in range(8)]
    ids = [
        add_item(world.db, source_id, url=url, guid=url, content="<p>The feed text</p>")
        for url in urls
    ]
    site = Site({url: httpx2.Response(403) for url in urls})
    clock = Clock()

    run_at(world, site, clock, times=4)

    # Three refusals, then no more requests: every article shows its feed text
    # and waits for another try, those not asked for with all of theirs left.
    assert len(site.requests) == 3
    assert {stored(world.db, i)["content_from"] for i in ids} == {"fallback"}
    waits = sorted((retry(world.db, i) for i in ids), key=lambda wait: wait[1])
    assert waits[5:] == [(db_time(NOW + 30 * MINUTE), 1)] * 3
    assert {tries for _, tries in waits[:5]} == {0}
    end = NOW + 15 * MINUTE
    assert all(end <= datetime.fromisoformat(at) <= end + MINUTE for at, _ in waits[:5])


def visits(world, site, hours: list[float]) -> None:
    """Passes at each of these times, with one fetcher on the same clock."""

    async def passes():
        clock, at = Clock(), 0.0
        fetcher = world.state.fetcher = Fetcher(transport=httpx2.MockTransport(site))
        fetcher._limiter.now = lambda: at * 3600
        loop = ExtractLoop(world.state, now=clock)
        try:
            for at in hours:
                clock.now = NOW + timedelta(hours=at)
                for _ in range(4):
                    await loop.run_pass()
        finally:
            await fetcher.aclose()

    asyncio.run(passes())


def test_every_article_of_a_paused_host_is_asked_once_the_pause_ends(world):
    source_id = add_source(world.db)
    urls = [f"https://busy.example.com/{n}" for n in range(8)]
    ids = [add_item(world.db, source_id, url=url, guid=url) for url in urls]
    busy = httpx2.Response(429, headers={"Retry-After": "21600"})
    # The 3 asked first are asked again with the others, after the 6 hours.
    site = Answers({url: [busy, OK] if n > 4 else [OK] for n, url in enumerate(urls)})

    visits(world, site, [0, 0.5, 3.5, 6.1, 9.2])

    assert {stored(world.db, i)["content_from"] for i in ids} == {"page"}
    assert len(site.requests) == 3 + 8


def test_a_host_that_refuses_for_good_does_not_keep_its_articles_waiting(world):
    source_id = add_source(world.db)
    urls = [f"https://closed.example.com/{n}" for n in range(30)]
    ids = [add_item(world.db, source_id, url=url, guid=url) for url in urls]
    site = Answers({url: [httpx2.Response(403)] for url in urls})

    visits(world, site, [h / 2 for h in range(8 * 24)])

    assert {retry(world.db, i) for i in ids} == {(None, 0)}


# Notices that are no article

# What the article is about, as its page declares it.
TITLE = "Le Sénat adopte le budget de la Sécurité sociale"
DESCRIBED = (
    '<meta property="og:description" content="Le Sénat adopte le budget de la'
    ' Sécurité sociale après une longue nuit de débats">'
)
NOTICES = [
    "JavaScript is disabled in your browser. Please enable JavaScript to proceed."
    " A required part of this site couldn't load. This may be due to a browser"
    " extension, network issues, or browser settings. Please check your"
    " connection, disable any ad blockers, or try using a different browser.",
    "Pour lire cette vidéo, activez JavaScript dans votre navigateur. Cette vidéo"
    " ne peut pas être lue. Partager la page. Copier le lien. Sujets associés."
    " Suivre. Lire la description. Publié il y a un jour. Sous-rubrique.",
    "This content is not available in your location. There was an error."
    " England provide emphatic backing for the head coach as they score seven"
    " tries. Available to UK users only. Read more about the match report.",
]


@pytest.mark.parametrize("notice", NOTICES)
def test_a_notice_unlike_its_description_falls_back_to_the_shortest_feed_text(
    world, notice
):
    # A photo caption: too few words to compare the page with.
    item_id = add_item(
        world.db, add_source(world.db), title=TITLE, content="<p>Au Sénat.</p>"
    )
    stub = page(f"<p>{notice}</p>", head=DESCRIBED)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=stub)}))

    text = stored(world.db, item_id)
    assert (text["content_from"], text["text"]) == ("fallback", "Au Sénat.")


def test_a_notice_unlike_its_description_without_feed_text_is_title_only(world):
    item_id = add_item(world.db, add_source(world.db), title=TITLE)
    notice = "To use the Mastodon web application, please enable JavaScript. " * 4
    stub = page(f"<p>{notice}</p>", head=DESCRIBED)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=stub)}))

    assert stored(world.db, item_id)["content_from"] == "none"


def test_a_notice_without_description_or_feed_words_stays(world):
    # The accepted gap: nothing to compare it with, and no phrase is looked for.
    item_id = add_item(
        world.db, add_source(world.db), title=TITLE, content="<p>Au Sénat.</p>"
    )
    stub = page(f"<p>{NOTICES[0]}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=stub)}))

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_site_wide_description_can_t_tell(world):
    # It shares no word with the title: a short post on such a site stays.
    item_id = add_item(
        world.db, add_source(world.db), title=TITLE, content="<p>Au Sénat.</p>"
    )
    generic = '<meta name="description" content="News and analysis from the blog">'
    stub = page(f"<p>{NOTICES[0]}</p>", head=generic)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=stub)}))

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_short_page_that_shares_its_descriptions_words_stays(world):
    item_id = add_item(
        world.db, add_source(world.db), title=TITLE, content="<p>Au Sénat.</p>"
    )
    body = (
        "<p>Le Sénat adopte le budget de la Sécurité sociale au petit matin, après"
        " une longue nuit de débats sur les retraites et les hôpitaux. Le texte"
        " repart maintenant à l'Assemblée nationale pour une lecture finale.</p>"
    )
    short = page(body, head=DESCRIBED)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=short)}))

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_long_article_unlike_its_description_stays(world):
    item_id = add_item(
        world.db, add_source(world.db), title=TITLE, content="<p>Au Sénat.</p>"
    )
    body = "".join(f"<p>Paragraph {n}. {PARAGRAPH}</p>" for n in range(8))

    world.run(
        Site(
            {
                ARTICLE_URL: httpx2.Response(
                    200, headers=HTML, content=page(body, head=DESCRIBED)
                )
            }
        )
    )

    assert stored(world.db, item_id)["content_from"] == "page"


def test_a_feed_text_with_words_is_compared_rather_than_the_description(world):
    # The page shares the feed's words, not the description's: the feed decides.
    feed = f"<p>{PARAGRAPH}</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    short = page(f"<p>{PARAGRAPH} {SECOND}</p><p>{SECOND}</p>", head=DESCRIBED)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=short)}))

    assert stored(world.db, item_id)["content_from"] == "page"


# Blocked pages


def blocked(db, item_id):
    [reason] = db.execute(
        "SELECT page_blocked FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    return reason


def json_ld(data: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


NOT_FREE = json_ld(
    {
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "isAccessibleForFree": False,
    }
)
TEASER = f"<p>{PARAGRAPH}</p><p>{SECOND}</p>"
WHOLE = "".join(f"<p>Paragraph {n}. {PARAGRAPH} {SECOND}</p>" for n in range(4))


def test_a_declared_paywall_shows_a_longer_feed_text_and_is_not_asked_again(world):
    # The feed carries more than the teaser, though not twice as much.
    feed = f"<p>{PARAGRAPH}</p><p>{SECOND}</p><p>{SECOND} {PARAGRAPH}</p>"
    item_id = add_item(world.db, add_source(world.db), content=feed)
    teaser = page(TEASER, head=NOT_FREE)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=teaser)}))

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert blocked(world.db, item_id) == "paywall"
    assert retry(world.db, item_id) == (None, 0)


@pytest.mark.parametrize(
    "markup",
    [
        json_ld(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {"@type": "WebSite", "name": "Le Journal"},
                    {"@type": "NewsArticle", "isAccessibleForFree": "False"},
                ],
            }
        ),
        json_ld([{"@type": "NewsArticle", "isAccessibleForFree": "false"}]),
        '<meta itemprop="isAccessibleForFree" content="false">',
    ],
)
def test_a_declared_paywall_keeps_a_longer_page_text(world, markup):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    teaser = page(TEASER, head=markup)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=teaser)}))

    assert stored(world.db, item_id)["content_from"] == "page"
    assert blocked(world.db, item_id) == "paywall"


def test_a_teaser_in_the_gated_part_is_still_a_paywall(world):
    # Publishers put the teaser in the part they name as gated.
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    markup = json_ld(
        {
            "@type": "NewsArticle",
            "isAccessibleForFree": False,
            "hasPart": {
                "@type": "WebPageElement",
                "isAccessibleForFree": False,
                "cssSelector": ".paid",
            },
        }
    )
    teaser = page(f"<div class='body paid'>{TEASER}{TEASER}</div>", head=markup)

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=teaser)}))

    assert stored(world.db, item_id)["content_from"] == "page"
    assert blocked(world.db, item_id) == "paywall"


@pytest.mark.parametrize(
    "markup",
    [
        json_ld({"@type": "NewsArticle", "isAccessibleForFree": True}),
        '<script type="application/ld+json">{"isAccessibleForFree": false</script>',
        # Nested past the JSON parser's limit, or past any article's.
        f'<script type="application/ld+json">{"[" * 5000}</script>',
        json_ld([[[{"isAccessibleForFree": False}]]]),
        "",
    ],
)
def test_a_free_or_unreadable_declaration_is_no_paywall(world, markup):
    item_id = add_item(world.db, add_source(world.db))

    world.run(
        Site(
            {
                ARTICLE_URL: httpx2.Response(
                    200, headers=HTML, content=page(WHOLE, head=markup)
                )
            }
        )
    )

    assert stored(world.db, item_id)["content_from"] == "page"
    assert blocked(world.db, item_id) is None


def test_a_region_block_is_recorded_and_not_asked_again(world):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(451, headers=HTML)}))

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert blocked(world.db, item_id) == "region"
    assert retry(world.db, item_id) == (None, 0)


@pytest.mark.parametrize("status", [401, 402])
def test_a_401_or_402_is_a_refusal_not_a_paywall(world, status):
    # Bot blocks answer them (DataDome, Akamai): the status says no paywall.
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")

    world.run(Site({ARTICLE_URL: httpx2.Response(status, headers=HTML)}))

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert blocked(world.db, item_id) is None
    assert retry(world.db, item_id) == (None, 0)


@pytest.mark.parametrize("status", [200, 401, 403])
def test_a_bot_check_has_no_text_and_is_asked_again(world, status):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    check = httpx2.Response(
        status, headers={**HTML, "cf-mitigated": "challenge"}, content=page(WHOLE)
    )

    run_at(world, Site({ARTICLE_URL: check}), Clock())

    assert stored(world.db, item_id)["content_from"] == "fallback"
    assert blocked(world.db, item_id) == "challenge"
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)


def test_a_page_read_at_another_try_clears_the_bot_check(world):
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    check = httpx2.Response(403, headers={**HTML, "cf-mitigated": "challenge"})
    site = Site({ARTICLE_URL: check})
    clock = Clock()
    run_at(world, site, clock)

    site.answers[ARTICLE_URL] = OK
    clock.now += 30 * MINUTE
    run_at(world, site, clock)

    assert stored(world.db, item_id)["content_from"] == "page"
    assert blocked(world.db, item_id) is None


def test_a_late_try_leaves_a_new_article_with_the_same_id_alone(world):
    source = add_source(world.db)
    item_id = add_item(world.db, source, content="<p>The feed text</p>")
    clock = Clock()
    run_at(world, Answers({ARTICLE_URL: [httpx2.Response(503)]}), clock)
    assert retry(world.db, item_id) == (db_time(NOW + 30 * MINUTE), 1)

    def replace():
        replace_with_another(world, item_id, source)
        # The new article waits for another try of its own page.
        world.db.execute(
            "UPDATE items SET content_from = 'fallback', page_retry_at = ?,"
            " page_tries = 1 WHERE id = ?",
            (db_time(NOW + 90 * MINUTE), item_id),
        )

    clock.now = NOW + 30 * MINUTE
    run_at(world, Site({ARTICLE_URL: OK}, on_request=replace), clock)

    assert stored(world.db, item_id)["text"] is None
    assert retry(world.db, item_id) == (db_time(NOW + 90 * MINUTE), 1)
