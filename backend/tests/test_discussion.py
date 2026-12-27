# SPDX-License-Identifier: AGPL-3.0-only

import json
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from articles import NOW, add_source
from test_summaries import answering, events, stored

from feedora.ai import thread_sites
from feedora.ai.client import Client
from feedora.ai.discussion import trimmed
from feedora.ai.hn_threads import flattened
from feedora.ai.thread_sites import threads_of
from feedora.ai.threads import Site
from feedora.core import http
from feedora.core.db import transaction
from feedora.core.http import Fetcher
from feedora.items.storage import Entry, store_entry

THREAD = (Path(__file__).parent / "fixtures" / "hn" / "item.json").read_bytes()
URL = "https://example.com/faster-sqlite"
OUTPUT = "- WAL mode helps a lot.\n- Disputed: synchronous=NORMAL is the cause."


@pytest.fixture(autouse=True)
def retry_at_once(monkeypatch):
    """A thread fetch's one more try comes without its pause."""
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def failure(answer):
    """The stream's error, as `(code, detail)`, after the fetching step."""
    status, events = answer
    assert status == 200
    assert events[0] == ("step", {"step": "fetching"})
    [(event, data)] = events[1:]
    assert event == "error"
    return data["code"], data["detail"]


def appear(db, item_url, comments_url, n=1):
    """The article seen in one more source, with `comments_url`."""
    source_id = add_source(db, title=f"S{n}")
    entry = Entry(
        guid=f"g{n}", url=item_url, title="A faster SQLite", comments_url=comments_url
    )
    return store_entry(db, source_id, entry, NOW).item_id


def hn(story_id):
    return f"https://news.ycombinator.com/item?id={story_id}"


def thread(story_id, author="alice", text="<p>Fine."):
    return {
        "id": story_id,
        "type": "story",
        "author": "poster",
        "title": "A faster SQLite",
        "text": None,
        "children": [
            {
                "id": story_id + 1,
                "type": "comment",
                "author": author,
                "created_at_i": 1_794_211_500,
                "text": text,
                "children": [],
            }
        ],
    }


def set_up(app, threads, *, output=OUTPUT, seen=None, fetched=None, max_tokens=None):
    """A text model, and the fetcher answering `threads` (`serve`)."""
    db = app.state.db.writer
    app.state.ai_client = Client(
        transport=httpx2.MockTransport(answering(output, seen=seen))
    )

    serve(app, threads, fetched)
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, max_input_tokens)"
            " VALUES ('text', ?, 'gpt-4.1-mini', ?)",
            (provider_id, max_tokens or 32_000),
        )


def serve(app, threads, fetched=None):
    """The fetcher answering `threads` (story id -> JSON bytes, or a status)
    from Algolia's items API; the background loops' fetches get 404s."""

    def algolia(request):
        if request.url.host != "hn.algolia.com":
            return httpx2.Response(404)
        if fetched is not None:
            fetched.append(str(request.url))
        story_id = int(request.url.path.rsplit("/", 1)[1])
        answer = threads.get(story_id, 404)
        if isinstance(answer, int):
            return httpx2.Response(answer)
        return httpx2.Response(
            200, content=answer, headers={"Content-Type": "application/json"}
        )

    app.state.fetcher = Fetcher(transport=httpx2.MockTransport(algolia))


async def summarize(app, asgi_get, headers, item_id, body=None):
    if body is not None:
        headers = {**headers, "Content-Type": "application/json"}
    reply = await asgi_get(
        app,
        f"/api/items/{item_id}/discussion-summary",
        headers,
        method="POST",
        content=b"" if body is None else json.dumps(body).encode(),
    )
    if reply.headers.get("content-type", "").startswith("text/event-stream"):
        return reply.status, events(reply.body)
    return reply.status, json.loads(reply.body)


def test_a_recorded_thread_is_summarized_and_stored(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        set_up(app, {41000001: THREAD}, seen=sent)
        item = appear(db, URL, hn(41000001))
        status, answer = await summarize(app, asgi_get, headers, item)
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        actions = db.execute(
            "SELECT item_id FROM item_state WHERE ai_action_at IS NOT NULL"
        ).fetchall()
        usage = db.execute("SELECT task, item_id FROM llm_usage").fetchall()
        return item, status, answer, json.loads(reply.body), stored(db), actions, usage

    item, status, answer, article, rows, actions, usage = run(body)
    assert status == 200
    # Progress first: the fetch, then the model's turn.
    steps = [data["step"] for event, data in answer if event == "step"]
    assert steps == ["fetching", "writing"]
    assert answer[0][0] == "step" and answer[1] == ("step", {"step": "writing"})
    assert "".join(d["text"] for e, d in answer if e == "delta") == OUTPUT
    event, done = answer[-1]
    assert event == "done"
    summary = {
        "text": OUTPUT,
        "lang": "en",
        "model": "gpt-4.1-mini",
        "other_language": False,
        "detail": "short",
        "other_detail": False,
        "shortened": False,
    }
    assert {k: done["summary"][k] for k in summary} == summary
    assert {k: article["discussion_summary"][k] for k in summary} == summary
    assert article["summary"] is None and article["has_discussion"] is True
    [(item_id, kind, lang, text, _, _, text_hash, shortened)] = rows
    assert (item_id, kind, lang, text, text_hash, shortened) == (
        item,
        "discussion",
        "en",
        OUTPUT,
        None,
        0,
    )
    assert actions == [(item,)]
    assert usage == [("discussion_summary", item)]
    # The comments, one per line, with their depth and author, as plain text.
    [message] = sent[0]["messages"]
    assert "# A faster SQLite" in message["content"]
    assert (
        "[0] alice: WAL mode is what made the difference for us. We saw 3x on writes."
        in message["content"]
    )
    assert (
        "[1] bob: That's not quite right: synchronous=NORMAL did, see"
        " https://sqlite.org/wal.html" in message["content"]
    )
    # A deleted comment is left out, its answers kept.
    assert (
        "[1] carol: PRAGMA journal_mode=WAL; is all it takes <3" in message["content"]
    )


def test_comments_flatten_in_thread_order():
    comments = flattened(json.loads(THREAD))
    assert [(c.depth, c.author) for c in comments] == [
        (0, "alice"),
        (1, "bob"),
        (1, "carol"),
    ]


def test_the_earliest_comments_are_kept_within_the_limit():
    comments = flattened(json.loads(THREAD))
    # alice 08:05, bob 08:20, carol 09:00: room for two lines keeps the first two.
    lines = [c.line() for c in comments]
    room = sum(len(line.encode()) + 1 for line in lines[:2]) // 3 + 2
    text, shortened = trimmed([comments], room)
    assert text.splitlines() == lines[:2]
    assert shortened
    assert trimmed([comments], 10_000) == ("\n".join(lines), False)


def test_two_threads_are_merged_and_regenerate_fetches_them_again(app, run, asgi_get):
    sent, fetched = [], []

    async def body(db, headers):
        set_up(
            app,
            {
                100: json.dumps(thread(100, "first", "<p>Old post")).encode(),
                200: json.dumps(thread(200, "second", "<p>New post")).encode(),
            },
            seen=sent,
            fetched=fetched,
        )
        item = appear(db, URL, hn(100), 1)
        appear(db, URL, hn(200), 2)
        # The same thread again, from a feed of HN's front page.
        appear(db, URL, hn(100) + "#comments", 3)
        await summarize(app, asgi_get, headers, item)
        status, answer = await summarize(app, asgi_get, headers, item)
        return status, answer[-1][0], stored(db)

    status, last, rows = run(body)
    assert (status, last, len(rows)) == (200, "done", 1)
    assert (
        fetched
        == [
            "https://hn.algolia.com/api/v1/items/100",
            "https://hn.algolia.com/api/v1/items/200",
        ]
        * 2
    )
    content = sent[0]["messages"][0]["content"]
    assert content.index("[0] first: Old post") < content.index("[0] second: New post")


def test_an_article_without_a_thread_has_no_discussion(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, {})
        item = appear(db, URL, None)
        other = appear(db, "https://example.com/2", "https://lobste.rs/s/abc", 2)
        return (
            await summarize(app, asgi_get, headers, item),
            await summarize(app, asgi_get, headers, other),
            await summarize(app, asgi_get, headers, 999),
            db.execute("SELECT count(*) FROM item_state").fetchone()[0],
        )

    (status, problem), (other_status, other), (missing, _), actions = run(body)
    assert (status, problem["code"]) == (409, "no_discussion")
    assert (other_status, other["code"]) == (409, "no_discussion")
    assert missing == 404
    assert actions == 0


def test_a_failing_thread_fetch_is_an_error_before_any_call(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        set_up(app, {100: json.dumps(thread(100)).encode(), 200: 503}, seen=sent)
        item = appear(db, URL, hn(100), 1)
        appear(db, URL, hn(200), 2)
        failed = await summarize(app, asgi_get, headers, item)
        serve(app, {100: b"<html>not json</html>"})
        other = appear(db, "https://example.com/2", hn(100), 3)
        malformed = await summarize(app, asgi_get, headers, other)
        return failed, malformed, stored(db)

    failed, malformed, rows = run(body)
    assert failure(failed) == (
        "discussion_unreachable",
        "Hacker News didn't answer: try again.",
    )
    assert failure(malformed)[0] == "discussion_unreachable"
    assert sent == [] and rows == []


def test_a_long_discussion_is_flagged_shortened(app, run, asgi_get):
    many = thread(100)
    many["children"] = [
        {
            "id": 100 + n,
            "type": "comment",
            "author": f"user{n}",
            "created_at_i": 1_794_211_500 + n,
            "text": "<p>" + "word " * 200,
            "children": [],
        }
        for n in range(1, 100)
    ]

    async def body(db, headers):
        set_up(app, {100: json.dumps(many).encode()}, max_tokens=4_000)
        item = appear(db, URL, hn(100))
        status, answer = await summarize(app, asgi_get, headers, item)
        return status, answer[-1], stored(db)

    status, (event, done), [row] = run(body)
    assert (status, event) == (200, "done")
    assert done["summary"]["shortened"] is True
    assert row[-1] == 1


def comment(author, created, text="<p>Fine.", children=()):
    node = {"author": author, "text": text, "children": list(children)}
    if created is not None:
        node["created_at_i"] = created
    return node


def test_half_a_character_in_a_comment_reaches_no_provider():
    [found] = flattened({"children": [comment("a", 1, "<p>Fine \ud83d")]})
    assert found.line() == "[0] a: Fine \ufffd"


def test_a_comment_too_long_is_skipped_with_its_answers():
    story = {
        "children": [
            comment("long", 1, "<p>" + "word " * 100, [comment("reply", 5)]),
            comment("short", 2),
            comment("later", 3),
        ]
    }
    comments = flattened(story)
    room = sum(len(c.line().encode()) + 3 for c in comments[2:]) // 3 + 1
    text, shortened = trimmed([comments], room)
    assert text == "[0] short: Fine.\n[0] later: Fine."
    assert shortened


def test_the_post_is_kept_first_and_never_alone():
    # Comments dated before their post (a clock skew) still come after it.
    story = {
        "author": "poster",
        "text": "<p>The post.",
        "created_at_i": 100,
        "children": [comment("early", 1), comment("later", 2)],
    }
    comments = flattened(story)
    post, early, _ = (c.line() for c in comments)
    room = (len(post.encode()) + len(early.encode()) + 2) // 3 + 1
    assert trimmed([comments], room) == (f"{post}\n{early}", True)
    # Room for the post alone is no room for the discussion.
    assert trimmed([comments], len(post.encode()) // 3 + 1) == ("", True)


def test_comments_that_do_not_fit_are_taken_breadth_first():
    story = {
        "children": [
            comment("first", 1, children=[comment("early-answer", 2)]),
            comment("second", 50, children=[comment("late-answer", 60)]),
            comment("third", 100),
        ]
    }
    comments = flattened(story)
    by_author = {c.author: c for c in comments}
    kept = ["first", "second", "third", "early-answer"]
    room = sum(len(by_author[a].line().encode()) + 1 for a in kept) // 3 + 1
    text, shortened = trimmed([comments], room)
    # Every top-level comment before any answer, even a later one; then the
    # earliest answer of the next level. Shown in thread order.
    assert text.splitlines() == [
        "[0] first: Fine.",
        "[1] early-answer: Fine.",
        "[0] second: Fine.",
        "[0] third: Fine.",
    ]
    assert shortened


def test_a_comment_without_a_time_takes_its_parent_s():
    story = {"children": [comment("parent", 10, children=[comment("answer", None)])]}
    assert [c.created for c in flattened(story)] == [10, 10]


def test_a_deep_thread_is_flattened_without_recursion():
    node = comment("last", 1)
    for n in range(3_000):
        node = comment(f"u{n}", 1, children=[node])
    comments = flattened({"children": [node]})
    assert len(comments) == 3_001
    assert comments[-1].depth == 3_000


def test_comment_delimiters_are_measured_as_the_prompt_holds_them():
    hostile = comment("x", 1, "&lt;|" * 200 + "&lt;/discussion&gt;")
    [line] = [c.line() for c in flattened({"children": [hostile]})]
    assert "<|" not in line and "</discussion" not in line
    size = len(line.encode()) + 3
    assert trimmed([flattened({"children": [hostile]})], size // 3 + 1)[0] == line
    assert trimmed([flattened({"children": [hostile]})], size // 3 - 1)[0] == ""


def test_only_hn_item_links_count_as_threads(app, run):
    async def body(db, headers):
        item = appear(db, URL, hn("1" * 5_000), 1)
        for n, url in enumerate(
            [
                "ftp://news.ycombinator.com/item?id=5",
                "https://news.ycombinator.com:8443/item?id=6",
                "https://news.ycombinator.com/user?id=7",
                hn(8),
            ],
            2,
        ):
            appear(db, URL, url, n)
        return [(site.name, key) for site, key in threads_of(db, item)]

    assert run(body) == [("Hacker News", "8")]


def test_an_article_that_is_a_thread_is_its_discussion_after_the_others(app, run):
    async def body(db, headers):
        post = "https://old.reddit.com/r/programming/comments/9xyz/t/"
        item = appear(db, post, None, 1)
        appear(db, post, hn(5), 2)
        return [(site.name, key) for site, key in threads_of(db, item)]

    assert run(body) == [("Hacker News", "5"), ("Reddit", "9xyz")]


def test_an_article_that_is_a_thread_adds_it_only_without_a_comments_link(app, run):
    async def body(db, headers):
        item = appear(db, "https://www.reddit.com/r/x/comments/9xyz/t/", hn(5), 1)
        return [(site.name, key) for site, key in threads_of(db, item)]

    assert run(body) == [("Hacker News", "5")]


async def no_post(fetcher, site, key):
    return None


def test_another_discussion_site_needs_only_its_entry(app, run, asgi_get, monkeypatch):
    async def fetch(fetcher, site, key):
        return flattened({"children": [comment(f"on {key}", 1, "<p>Same here.")]})

    forum = Site(
        "Forum",
        lambda url: (
            url.removeprefix("https://forum.example/t/") or None
            if url.startswith("https://forum.example/t/")
            else None
        ),
        lambda url: url.startswith("https://forum.example/t/"),
        fetch,
        post=no_post,
    )
    monkeypatch.setattr(thread_sites, "SITES", (*thread_sites.SITES, forum))
    sent = []

    async def body(db, headers):
        set_up(app, {100: json.dumps(thread(100)).encode()}, seen=sent)
        item = appear(db, URL, "https://forum.example/t/7", 1)
        appear(db, URL, hn(100), 2)
        appear(db, URL, "https://forum.example/t/7", 3)
        found = [(site.name, key) for site, key in threads_of(db, item)]
        await summarize(app, asgi_get, headers, item)
        return found

    assert run(body) == [("Forum", "7"), ("Hacker News", "100")]
    [request] = sent
    prompt = request["messages"][0]["content"]
    assert "on 7: Same here." in prompt and "alice: Fine." in prompt


def test_a_slow_or_failing_site_is_asked_once_more(app, run, asgi_get):
    fetched = []

    async def body(db, headers):
        set_up(app, {}, fetched=fetched)
        answers = [httpx2.Response(500), httpx2.Response(200, content=THREAD)]

        def flaky(request):
            if request.url.host != "hn.algolia.com":
                return httpx2.Response(404)
            fetched.append(str(request.url))
            return answers.pop(0)

        app.state.fetcher = Fetcher(transport=httpx2.MockTransport(flaky))
        item = appear(db, URL, hn(41000001))
        return await summarize(app, asgi_get, headers, item)

    status, answer = run(body)
    assert (status, answer[-1][0]) == (200, "done")
    assert fetched == ["https://hn.algolia.com/api/v1/items/41000001"] * 2


def test_a_removed_story_says_so(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        set_up(app, {200: json.dumps(thread(200)).encode()}, seen=sent)
        item = appear(db, URL, hn(100), 1)
        appear(db, URL, hn(200), 2)
        both = await summarize(app, asgi_get, headers, item)
        serve(app, {})
        other = appear(db, "https://example.com/2", hn(100), 3)
        gone = await summarize(app, asgi_get, headers, other)
        serve(app, {100: b"[]"})
        listed = await summarize(app, asgi_get, headers, other)
        return both, gone, listed

    (status, answer), gone, listed = run(body)
    # A removed thread beside one HN still has: the other one is summarized.
    assert (status, answer[-1][0]) == (200, "done")
    assert failure(gone) == (
        "discussion_removed",
        "This discussion was removed from Hacker News.",
    )
    assert failure(listed)[0] == "discussion_unreachable"


def big_thread(story_id, comments):
    """A thread of `comments` top-level comments of about 1 KB each."""
    return json.dumps(
        {
            "id": story_id,
            "type": "story",
            "children": [
                {
                    "id": story_id + n,
                    "type": "comment",
                    "author": f"user{n}",
                    "created_at_i": 1_794_211_500 + n,
                    "text": "<p>" + "word " * 200,
                    "children": [],
                }
                for n in range(1, comments + 1)
            ],
        }
    ).encode()


def test_a_big_discussion_asks_first_then_runs_on_the_same_fetch(app, run, asgi_get):
    sent, fetched = [], []

    async def body(db, headers):
        # About 400 KB of comments, 133k tokens: over the limit.
        set_up(
            app,
            {300: big_thread(300, 400)},
            seen=sent,
            fetched=fetched,
            max_tokens=200_000,
        )
        app.state.ai_client = Client(
            transport=httpx2.MockTransport(
                answering(
                    OUTPUT, usage={"prompt_tokens": 120_000, "completion_tokens": 40}
                )
            )
        )
        item = appear(db, URL, hn(300))
        asked = await summarize(app, asgi_get, headers, item)
        before = (stored(db), db.execute("SELECT count(*) FROM llm_usage").fetchone())
        ran = await summarize(app, asgi_get, headers, item, {"confirmed": True})
        reply = await asgi_get(app, f"/api/items/{item}", headers)
        return asked, before, ran, json.loads(reply.body)

    asked, before, ran, article = run(body)
    status, [fetching, (event, size)] = asked
    assert fetching == ("step", {"step": "fetching"})
    assert (status, event, size["cost"]) == (200, "confirm", None)
    assert size["tokens"] > 50_000
    # Nothing was called or stored before the reader agreed.
    assert before == ([], (0,))
    assert ran[0] == 200 and ran[1][-1][0] == "done"
    # Kept threads: no fetching step this time.
    assert ("step", {"step": "fetching"}) not in ran[1]
    # The site was asked once: the confirmed call used the threads fetched.
    assert len(fetched) == 1
    assert ran[1][-1][1]["summary"]["tokens"] == 120_040
    assert article["discussion_summary"]["tokens"] == 120_040


def test_prices_never_decide(app, run, asgi_get):
    async def body(db, headers):
        set_up(app, {300: big_thread(300, 400), 400: THREAD}, max_tokens=200_000)
        item = appear(db, URL, hn(300), 1)
        small = appear(db, "https://example.com/other", hn(400), 2)
        answers = []
        for (price_in, price_out), item_id in (
            ((0.1, 0.5), item),
            ((100.0, 100.0), small),
        ):
            with transaction(db):
                db.execute(
                    "UPDATE ai_models SET price_in = ?, price_out = ?",
                    (price_in, price_out),
                )
            answers.append(await summarize(app, asgi_get, headers, item_id))
        return answers

    [cheap_big, expensive_small] = run(body)
    # 133k tokens asks, however cheap, and costs only its input.
    [_, (event, size)] = cheap_big[1]
    assert event == "confirm" and size["cost"] == size["tokens"] * 0.1 / 1e6
    # A small thread runs at once, however expensive its model.
    assert expensive_small[1][-1][0] == "done"


def test_a_confirmation_without_threads_kept_fetches_them_again(app, run, asgi_get):
    fetched = []

    async def body(db, headers):
        set_up(app, {41000001: THREAD}, fetched=fetched)
        item = appear(db, URL, hn(41000001))
        return await summarize(app, asgi_get, headers, item, {"confirmed": True})

    status, answer = run(body)
    assert status == 200 and answer[-1][0] == "done"
    assert answer[0] == ("step", {"step": "fetching"})
    assert len(fetched) == 1


def test_the_post_s_own_text_comes_first_in_its_thread(app, run, asgi_get):
    sent = []
    ask = thread(100)
    ask["text"] = "<p>Is there hope against slop?<p>Asking for a friend."
    ask["created_at_i"] = 1_794_211_000
    alone = thread(200)
    alone["text"] = "<p>Only the post."
    alone["children"] = []

    async def body(db, headers):
        set_up(
            app,
            {100: json.dumps(ask).encode(), 200: json.dumps(alone).encode()},
            seen=sent,
        )
        item = appear(db, URL, hn(100))
        other = appear(db, "https://example.com/2", hn(200), 2)
        done = await summarize(app, asgi_get, headers, item)
        empty = await summarize(app, asgi_get, headers, other)
        return done, empty

    (status, answer), empty = run(body)
    assert (status, answer[-1][0]) == (200, "done")
    content = sent[0]["messages"][0]["content"]
    assert (
        "[post] poster: Is there hope against slop? Asking for a friend.\n"
        "[0] alice: Fine." in content
    )
    assert "don't judge whether\na claim is true" in content
    # A post alone has no comments to summarize.
    assert failure(empty)[0] == "no_discussion"


def test_threads_without_comments_end_the_stream_with_no_discussion(app, run, asgi_get):
    sent = []
    empty = thread(100)
    empty["children"] = []

    async def body(db, headers):
        set_up(app, {100: json.dumps(empty).encode()}, seen=sent)
        item = appear(db, URL, hn(100))
        answer = await summarize(app, asgi_get, headers, item)
        actions = db.execute(
            "SELECT count(*) FROM item_state WHERE ai_action_at IS NOT NULL"
        ).fetchone()
        return answer, actions

    answer, actions = run(body)
    assert failure(answer) == (
        "no_discussion",
        "Its discussion threads have no comments yet.",
    )
    assert sent == [] and actions == (0,)


def test_a_thread_of_a_site_turned_off_is_no_discussion(monkeypatch):
    thread = "https://news.ycombinator.com/item?id=1"
    assert thread_sites.thread_at(thread) is not None
    off = tuple(
        replace(site, enabled=False) if site.name == "Hacker News" else site
        for site in thread_sites.SITES
    )
    monkeypatch.setattr(thread_sites, "SITES", off)

    assert thread_sites.thread_at(thread) is None
    assert thread_sites.site_of(thread) is None
    assert thread_sites.discussion_link(None, thread) is None
