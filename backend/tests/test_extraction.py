import asyncio
import hashlib
import sqlite3
from dataclasses import dataclass

import httpx2
import pytest
from articles import NOW
from starlette.datastructures import State

from feedora.core.db import start_database
from feedora.core.http import Fetcher
from feedora.core.jobs import Pass
from feedora.filters.hidden import restore_items
from feedora.items import extraction
from feedora.items.extraction import ExtractLoop, plain_text
from feedora.items.storage import Entry, decompress, store_entry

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


def page(body: str, lang: str | None = "en-GB") -> bytes:
    attribute = f' lang="{lang}"' if lang else ""
    return (
        f"<!doctype html><html{attribute}><head><title>A post</title></head><body>"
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


def add_item(db, source_id, url=ARTICLE_URL, guid="g1", **fields) -> int:
    entry = Entry(guid=guid, url=url, title="A post", **fields)
    return store_entry(db, source_id, entry, NOW).item_id


def stored(db, item_id):
    content_from, text_z, length, hashed, lang = db.execute(
        "SELECT content_from, content_md_z, content_len, text_hash, lang"
        " FROM items WHERE id = ?",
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


def test_a_feed_source_without_feed_text_is_title_only(world):
    item_id = add_item(world.db, add_source(world.db, text_from="feed"))

    world.run(Site())

    assert stored(world.db, item_id)["content_from"] == "none"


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
    world.db.execute(
        "UPDATE items SET hidden_by_rule_id = 1, hidden_at = first_seen_at"
        " WHERE id = ?",
        (item_id,),
    )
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


def test_plain_text_leaves_out_link_and_image_targets():
    markdown = "# Title\n\n![A chart](https://e.com/c.png) and [a link](/x)."

    assert plain_text(markdown) == "# Title\n\n![A chart]  and [a link] ."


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
    monkeypatch.setattr(extraction, "MAX_PAGE_ELEMENTS", 50)
    item_id = add_item(world.db, add_source(world.db), content=f"<p>{PARAGRAPH}</p>")
    body = page("".join(f"<p>{PARAGRAPH} {n}</p>" for n in range(60)))

    world.run(Site({ARTICLE_URL: httpx2.Response(200, headers=HTML, content=body)}))

    text = stored(world.db, item_id)
    assert text["content_from"] == "fallback"
    assert text["lang"] == "en"


def test_one_article_failing_leaves_the_others_extracted(world, monkeypatch):
    real = extraction.fragment_text

    def fragment_text(html, url):
        if "broken" in html:
            raise RuntimeError("bug")
        return real(html, url)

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
