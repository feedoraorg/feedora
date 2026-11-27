import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from articles import add_item, add_source, hide, set_state, set_text
from test_summaries import answering, events

from feedora.ai.client import Client
from feedora.auth.accounts import create_account
from feedora.core import sse
from feedora.core.db import db_time, transaction
from feedora.digests.routes import own_links, with_headlines
from feedora.digests.selection import select

NOW = datetime.now(UTC)
OUTPUT = (
    "Une journée chargée.\n\n## La loi\nVotée mardi. [Le Monde](feedora:item/{a})\n\n"
    "## Ailleurs\nRien. [Inventé](feedora:item/999999)"
)


def ago(hours):
    return NOW - timedelta(hours=hours)


def set_up_model(app, handler, *, price_in=None, max_tokens=None):
    db = app.state.db.writer
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, price_in,"
            " extra_instructions, max_input_tokens)"
            " VALUES ('text', ?, 'gpt-4.1-mini', ?, '', ?)",
            (provider_id, price_in, max_tokens),
        )


def news(db):
    """Two sources: in A, a story of two (b scored above a), one read, one
    hidden, one too old; in B, one unscored."""
    first, second = add_source(db, "A"), add_source(db, "B")
    a = add_item(db, first, 1, seen=ago(2), title="La loi")
    b = add_item(db, first, 2, seen=ago(3), title="La loi, suite")
    read = add_item(db, first, 3, seen=ago(1))
    hidden = add_item(db, first, 4, seen=ago(1))
    old = add_item(db, first, 5, seen=ago(30))
    add_item(db, first, 8, seen=ago(24 * 7 + 1))  # past a week
    c = add_item(db, second, 6, seen=ago(5), title="Le budget")
    d = add_item(db, first, 7, seen=ago(4), title="Le climat")
    db.execute("UPDATE items SET cluster_id = ? WHERE id IN (?, ?)", (a, a, b))
    db.executemany(
        "INSERT INTO item_scores (user_id, item_id, score, first_score,"
        " model_version) VALUES (1, ?, ?, ?, 0)",
        [(a, 0.5, 0.5), (b, 0.9, 0.9), (d, 0.7, 0.7)],
    )
    set_state(db, read, read_at=NOW)
    hide(db, hidden)
    for item in (a, b, c):
        set_text(db, item, f"Le texte de {item}.")
    return first, second, {"a": a, "b": b, "c": c, "d": d, "old": old}


async def post(app, asgi_get, headers, **body):
    reply = await asgi_get(
        app,
        "/api/digests",
        {**headers, "content-type": "application/json"},
        method="POST",
        content=json.dumps(body).encode(),
    )
    if reply.headers.get("content-type", "").startswith("text/event-stream"):
        return reply.status, events(reply.body)
    return reply.status, json.loads(reply.body)


async def get(app, asgi_get, headers, path):
    reply = await asgi_get(app, path, headers)
    return reply.status, json.loads(reply.body)


def test_the_selection_keeps_one_unread_article_per_story_in_top_order(run):
    async def body(db, headers):
        first, second, ids = news(db)
        stream = select(db, 1, None, 1, NOW)
        source = select(db, 1, first, 1, NOW)
        week = select(db, 1, None, 7, NOW)
        for n in range(10, 70):
            set_text(db, add_item(db, second, n, seen=ago(6)), "Texte.")
        many = select(db, 1, None, 1, NOW)
        return ids, stream, source, week, many

    ids, stream, source, week, many = run(body)
    # b leads its story (0.9), then d (0.7), then the unscored c; the read,
    # hidden and older articles are left out.
    assert [story.item_id for story in stream.stories] == [ids["b"], ids["d"], ids["c"]]
    assert stream.articles == 4
    assert [story.item_id for story in source.stories] == [ids["b"], ids["d"]]
    assert [story.item_id for story in week.stories][-1] == ids["old"]
    assert (week.articles, len(week.stories)) == (5, 4)
    # Every story, with its text.
    assert len(many.stories) == many.found == 63
    assert many.stories[0].item_id == ids["b"]
    assert sum(1 for story in many.stories if story.text) == 62
    [best, climate, budget] = stream.stories
    assert (best.title, best.sources, best.date) == (
        "La loi, suite",
        ["A"],
        ago(3).date().isoformat(),
    )
    assert best.text == f"Le texte de {ids['b']}." and climate.text is None
    assert budget.sources == ["B"]


def test_a_digest_holds_the_best_200_stories_and_counts_the_others(app, run, asgi_get):
    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 206):
            add_item(db, source, n, seen=ago(2))
        set_up_model(app, answering())
        found = select(db, 1, None, 1, NOW)
        estimate = await get(app, asgi_get, headers, "/api/digests/estimate")
        return found, estimate

    found, (status, estimate) = run(body)
    assert (len(found.stories), found.found) == (200, 205)
    assert status == 200
    assert (estimate["stories"], estimate["left_out"]) == (205, 5)


def test_the_days_count_by_the_date_rows_show_not_the_arrival(run):
    """A new feed's recent back catalog arrives at once, but each article
    falls on the day it was published, as its row shows."""

    async def body(db, headers):
        source = add_source(db, "A")
        today = add_item(db, source, 1, seen=ago(1))
        last_week = add_item(db, source, 2, seen=ago(1), published=ago(24 * 5))
        add_item(db, source, 3, seen=ago(1), published=ago(24 * 40))
        return (
            today,
            last_week,
            select(db, 1, None, 1, NOW),
            select(db, 1, None, 7, NOW),
        )

    today, last_week, day, week = run(body)
    assert [story.item_id for story in day.stories] == [today]
    assert [story.item_id for story in week.stories] == [today, last_week]
    assert (day.articles, week.articles) == (1, 2)


def test_the_estimate_counts_the_prompt_and_asks_as_a_summary_does(app, run, asgi_get):
    async def body(db, headers):
        first, _, _ = news(db)
        set_up_model(app, answering(), price_in=2.0)
        path = "/api/digests/estimate"
        return (
            await get(app, asgi_get, headers, f"{path}?days=1"),
            await get(app, asgi_get, headers, f"{path}?source={first}&days=7"),
            await get(app, asgi_get, headers, f"{path}?source=999&days=1"),
            await get(app, asgi_get, headers, f"{path}?days=31"),
        )

    stream, source, missing, too_long = run(body)
    assert stream[0] == 200
    estimate = stream[1]
    assert (estimate["articles"], estimate["stories"]) == (4, 3)
    # The unscored story has no text: a brief.
    assert (estimate["headlines"], estimate["left_out"]) == (1, 0)
    assert estimate["cost"] == estimate["tokens"] * 2.0 / 1e6
    assert 300 < estimate["tokens"] < 1_000 and estimate["asks"] is False
    assert (source[1]["articles"], source[1]["stories"]) == (4, 3)
    assert missing[0] == 404 and too_long[0] == 422


def test_an_empty_scope_estimates_nothing(app, run, asgi_get):
    async def body(db, headers):
        set_up_model(app, answering())
        return await get(app, asgi_get, headers, "/api/digests/estimate")

    status, estimate = run(body)
    assert status == 200 and estimate["stories"] == 0 and estimate["tokens"] == 0


def test_an_empty_scope_writes_nothing(app, run, asgi_get):
    async def body(db, headers):
        set_up_model(app, answering())
        return await post(app, asgi_get, headers, days=1)

    status, problem = run(body)
    assert status == 409 and problem["code"] == "digest_empty"


def test_a_digest_outlives_its_source_and_loses_deleted_articles(run):
    async def body(db, headers):
        first, _, ids = news(db)
        [digest] = db.execute(
            "INSERT INTO digests (user_id, source_id, days, lang, text, model,"
            " created_at) VALUES (1, ?, 1, 'en', 'Rien.', 'm', '2026-11-20T10:00:00Z')"
            " RETURNING id",
            (first,),
        ).fetchone()
        db.executemany(
            "INSERT INTO digest_items (digest_id, item_id, position) VALUES (?, ?, ?)",
            [(digest, ids["b"], 0), (digest, ids["d"], 1)],
        )
        db.execute("DELETE FROM items WHERE id = ?", (ids["d"],))
        db.execute("DELETE FROM sources WHERE id = ?", (first,))
        return (
            ids,
            db.execute("SELECT source_id FROM digests").fetchall(),
            db.execute("SELECT item_id FROM digest_items").fetchall(),
        )

    ids, digests, items = run(body)
    assert digests == [(None,)] and items == [(ids["b"],)]


def test_a_digest_streams_and_is_stored_with_its_own_links(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        _, _, ids = news(db)
        output = OUTPUT.format(a=ids["b"])
        usage = {"prompt_tokens": 800, "completion_tokens": 90}
        set_up_model(app, answering(output, usage, sent))
        status, answer = await post(app, asgi_get, headers, days=1)
        digest_id = answer[-1][1]["digest"]["id"]
        listed = await get(app, asgi_get, headers, "/api/digests")
        one = await get(app, asgi_get, headers, f"/api/digests/{digest_id}")
        state = db.execute(
            "SELECT count(*) FROM item_state WHERE ai_action_at IS NOT NULL"
            " OR read_at IS NOT NULL"
        ).fetchone()
        usage_rows = db.execute("SELECT task, item_id FROM llm_usage").fetchall()
        return ids, output, status, answer, listed, one, state, usage_rows

    ids, output, status, answer, listed, one, state, usage_rows = run(body)
    assert status == 200
    deltas = [data["text"] for event, data in answer if event == "delta"]
    assert "".join(deltas) == output
    event, done = answer[-1]
    assert event == "done" and (done["tokens_in"], done["tokens_out"]) == (800, 90)
    digest = done["digest"]
    # The link to an article it doesn't cover is dropped, its text kept.
    assert f"[Le Monde](feedora:item/{ids['b']})" in digest["text"]
    assert "Rien. Inventé" in digest["text"] and "999999" not in digest["text"]
    # The stories it didn't link, listed by the app in their order.
    assert digest["text"].endswith(
        f"Inventé\n\n- Le climat [·](feedora:item/{ids['d']})"
        f"\n- Le budget [·](feedora:item/{ids['c']})"
    )
    assert digest["items"] == [ids["b"], ids["d"], ids["c"]]
    assert (digest["source"], digest["days"], digest["lang"]) == (None, 1, "en")
    assert (digest["model"], digest["articles"]) == ("gpt-4.1-mini", 3)
    assert one == (200, digest)
    assert listed == (200, [{k: v for k, v in digest.items() if k in listed[1][0]}])
    # One message holding the stories, best first.
    [message] = sent[0]["messages"]
    content = message["content"]
    assert content.index("La loi, suite") < content.index("Le climat")
    assert f"feedora:item/{ids['c']}" in content
    # No read state, no ranking signal; a usage row under Text generation.
    assert state == (1,)  # the article read in `news`
    assert usage_rows == [("digest", None)]


def test_a_slow_first_token_keeps_the_stream_alive(app, run, asgi_get, monkeypatch):
    # A big digest's prompt can take the model longer than a proxy waits on a
    # silent response (Cloudflare: 100 s): comments go out meanwhile.
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.02)
    answer = answering(OUTPUT.format(a=1))

    async def slow(request):
        await asyncio.sleep(0.15)
        return answer(request)

    async def body(db, headers):
        news(db)
        set_up_model(app, slow)
        return await asgi_get(
            app,
            "/api/digests",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"days": 1}).encode(),
        )

    reply = run(body)
    assert reply.status == 200
    head, _, rest = reply.body.partition(b"event: ")
    assert head.startswith(b": keepalive\n\n")
    assert set(head.split(b"\n\n")) == {b": keepalive", b""}
    assert events(b"event: " + rest)[-1][0] == "done"


def test_a_big_digest_asks_first(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 21):
            item = add_item(db, source, n, seen=ago(1))
            set_text(db, item, "mot " * 6_000)
        set_up_model(app, answering(seen=sent), max_tokens=200_000)
        asked = await post(app, asgi_get, headers, days=1)
        confirmed = await post(app, asgi_get, headers, days=1, confirmed=True)
        return asked, confirmed

    (status, asked), (_, confirmed) = run(body)
    assert status == 200
    [(event, size)] = asked
    assert event == "confirm" and size["tokens"] > 50_000
    assert confirmed[-1][0] == "done" and len(sent) == 1


def test_a_failed_digest_stores_nothing(app, run, asgi_get):
    def refused(request):
        return httpx2.Response(402, json={"error": {"message": "Insufficient credits"}})

    async def body(db, headers):
        news(db)
        set_up_model(app, refused)
        _, answer = await post(app, asgi_get, headers, days=1)
        stored = db.execute("SELECT count(*) FROM digests").fetchone()
        return answer, stored

    [(event, error)], stored = run(body)
    assert event == "error" and error["code"] == "ai_spending_limit"
    assert stored == (0,)


def test_a_digest_is_deleted_and_outlives_its_source(app, run, asgi_get):
    async def body(db, headers):
        first, _, ids = news(db)
        set_up_model(app, answering("Rien."))
        _, written = await post(app, asgi_get, headers, source=first, days=1)
        _, other = await post(app, asgi_get, headers, days=1)
        kept, gone = written[-1][1]["digest"]["id"], other[-1][1]["digest"]["id"]
        with transaction(db):
            db.execute("DELETE FROM items WHERE id = ?", (ids["d"],))
            db.execute("DELETE FROM sources WHERE id = ?", (first,))
        path = f"/api/digests/{gone}"
        deleted = await asgi_get(app, path, headers, method="DELETE")
        again = await asgi_get(app, path, headers, method="DELETE")
        listed = await get(app, asgi_get, headers, "/api/digests")
        return (
            first,
            ids,
            kept,
            written,
            deleted,
            again,
            listed,
            (await get(app, asgi_get, headers, f"/api/digests/{kept}")),
        )

    first, ids, kept, written, deleted, again, listed, after = run(body)
    assert written[-1][1]["digest"]["source"] == {"id": first, "title": "A"}
    assert deleted.status == 204 and again.status == 404
    assert [row["id"] for row in listed[1]] == [kept]
    # The source deleted: the digest stays, with its other articles.
    assert after[1]["source"] is None
    assert ids["d"] not in after[1]["items"]


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("[a](feedora:item/7) [b](feedora:item/9)", "[a](feedora:item/7) b"),
        ("[b](FEEDORA:item/9)", "b"),
        ('[b](feedora:item/9 "t") [c]( <feedora:item/9> )', "b c"),
        ("<feedora:item/9>", "<feedora​:item/9>"),
        ("[b][r]\n\n[r]: feedora:item/9", "[b][r]\n\n[r]: feedora​:item/9"),
        ("[b](feedora&#58;item/9)", "b"),
        ("[b](feedora&#x3A;item/9)", "b"),
        ("[b](feedora:item/٩)", "[b](feedora:item/٩)"),
        ("[b](feedora:item/" + "7" * 5_000 + ")", "b"),
        ("[a](feedora:item/7 'Le titre')", "[a](feedora:item/7 'Le titre')"),
    ],
)
def test_only_links_to_the_digest_s_own_articles_stay(text, kept):
    assert own_links(text, {7}) == kept


def test_digests_are_listed_newest_first_and_only_the_user_s(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, answering("Rien."))
        _, first = await post(app, asgi_get, headers, days=1)
        _, second = await post(app, asgi_get, headers, days=1)
        user = create_account(db, "Other", "x", "user", NOW)
        [other] = db.execute(
            "INSERT INTO digests (user_id, days, lang, text, model, created_at)"
            " VALUES (?, 1, 'en', 'Theirs.', 'm', ?) RETURNING id",
            (user, db_time(NOW)),
        ).fetchone()
        listed = await get(app, asgi_get, headers, "/api/digests")
        path = f"/api/digests/{other}"
        theirs = await asgi_get(app, path, headers)
        deleted = await asgi_get(app, path, headers, method="DELETE")
        kept = db.execute("SELECT count(*) FROM digests WHERE id = ?", (other,))
        ids = [answer[-1][1]["digest"]["id"] for answer in (second, first)]
        return ids, listed, theirs.status, deleted.status, kept.fetchone()

    ids, listed, theirs, deleted, kept = run(body)
    assert [row["id"] for row in listed[1]] == ids
    assert (theirs, deleted, kept) == (404, 404, (1,))


def test_mark_these_as_read_marks_the_digest_s_unread_articles(app, run, asgi_get):
    async def body(db, headers):
        _, _, ids = news(db)
        set_up_model(app, answering("Rien."))
        _, written = await post(app, asgi_get, headers, days=1)
        digest = written[-1][1]["digest"]
        set_state(db, ids["d"], read_at=NOW)
        path = f"/api/digests/{digest['id']}"
        before = await get(app, asgi_get, headers, path)
        marked = await asgi_get(app, f"{path}/mark-read", headers, method="POST")
        after = await get(app, asgi_get, headers, path)
        again = await asgi_get(app, f"{path}/mark-read", headers, method="POST")
        via = db.execute(
            "SELECT item_id, read_via FROM item_state WHERE read_via = 'bulk'"
        ).fetchall()
        missing = await asgi_get(
            app, "/api/digests/999/mark-read", headers, method="POST"
        )
        return ids, digest, before, marked, after, again, via, missing.status

    ids, digest, before, marked, after, again, via, missing = run(body)
    assert digest["unread"] == 3 and before[1]["unread"] == 2
    # b with a, the rest of its story, and c; d was read already. Undo's
    # `bulk`, as Mark all as read.
    story = [ids["a"], ids["b"], ids["c"]]
    assert json.loads(marked.body) == {"ids": sorted(story)}
    assert sorted(via) == sorted((item, "bulk") for item in story)
    assert after[1]["unread"] == 0 and json.loads(again.body) == {"ids": []}
    assert missing == 404


def test_mark_these_as_read_reads_whole_stories_and_undo_gives_them_back(
    app, run, asgi_get
):
    async def body(db, headers):
        source = add_source(db, "A")
        covered = add_item(db, source, 1, seen=ago(2))
        other = add_item(db, source, 2, seen=ago(30))  # past the digest's day
        hidden = add_item(db, source, 3, seen=ago(3))
        opened = add_item(db, source, 4, seen=ago(30))
        story = (covered, other, hidden, opened)
        db.execute(
            f"UPDATE items SET cluster_id = ? WHERE id IN ({','.join('?' * 4)})",
            (covered, *story),
        )
        hide(db, hidden)
        set_up_model(app, answering("Rien."))
        _, written = await post(app, asgi_get, headers, days=1)
        digest = written[-1][1]["digest"]
        path = f"/api/digests/{digest['id']}"
        marked = await asgi_get(app, f"{path}/mark-read", headers, method="POST")
        # Opened since, in its own right: Undo leaves it read.
        db.execute(
            "UPDATE item_state SET read_via = 'open' WHERE item_id = ?", (opened,)
        )
        undone = await asgi_get(
            app,
            "/api/items/mark-unread",
            {**headers, "content-type": "application/json"},
            method="POST",
            content=json.dumps({"ids": json.loads(marked.body)["ids"]}).encode(),
        )
        unread = db.execute(
            "SELECT i.id FROM items i LEFT JOIN item_state s ON s.item_id = i.id"
            " WHERE s.read_at IS NULL ORDER BY i.id"
        ).fetchall()
        return story, digest, marked, undone, unread

    (covered, other, hidden, opened), digest, marked, undone, unread = run(body)
    assert digest["items"] == [covered]
    # The story's other visible articles go with it; the hidden one doesn't.
    assert json.loads(marked.body) == {"ids": sorted([covered, other, opened])}
    assert json.loads(undone.body) == {"ids": sorted([covered, other])}
    assert unread == [(covered,), (other,), (hidden,)]


def test_rows_count_unread_and_the_digest_gives_its_articles_as_rows(
    app, run, asgi_get
):
    async def body(db, headers):
        first, second, ids = news(db)
        db.execute(
            "INSERT INTO item_sources (item_id, source_id, guid, first_seen_at)"
            " VALUES (?, ?, 'also', ?)",
            (ids["b"], second, db_time(NOW)),
        )
        set_up_model(app, answering("Rien."))
        _, written = await post(app, asgi_get, headers, days=1)
        digest_id = written[-1][1]["digest"]["id"]
        set_state(db, ids["c"], read_at=NOW)
        hide(db, ids["d"])
        db.execute(
            "UPDATE digests SET audio_file = 'x.mp3', audio_seconds = 61.5"
            " WHERE id = ?",
            (digest_id,),
        )
        listed = await get(app, asgi_get, headers, "/api/digests")
        one = await get(app, asgi_get, headers, f"/api/digests/{digest_id}")
        return first, second, ids, listed[1], one[1]

    first, second, ids, listed, one = run(body)
    # b unread; c read; d hidden counts no more.
    assert (listed[0]["unread"], listed[0]["audio_seconds"]) == (1, 61.5)
    assert (one["unread"], one["audio_seconds"]) == (1, 61.5)
    # The visible ones, in its order, as list rows: their sources and story.
    assert one["items"] == [ids["b"], ids["d"], ids["c"]]
    rows = one["stories"]
    assert [row["id"] for row in rows] == [ids["b"], ids["c"]]
    assert [row["read"] for row in rows] == [False, True]
    assert [source["id"] for source in rows[0]["sources"]] == [first, second]
    assert (rows[0]["story_others"], rows[1]["story_others"]) == (1, 0)


def test_the_listed_headlines_are_plain_text_and_give_no_link(app, run):
    async def body(db, headers):
        source = add_source(db, "A")
        a = add_item(db, source, 1, title="**Gras** [x](https://x.example)")
        b = add_item(db, source, 2, title="Voir feedora:item/1\n# titre")
        c = add_item(db, source, 3, title="Lié")
        text = f"## C\n[s](feedora:item/{c})\nTexte."
        # Every story linked already: the text as it was.
        assert with_headlines(db, text, [c]) == text
        return a, b, text, with_headlines(db, text, [c, a, b, 999])

    a, b, text, listed = run(body)
    assert listed == (
        f"{text}\n\n"
        f"- \\*\\*Gras\\*\\* \\[x\\]\\(https://x.example\\) [·](feedora:item/{a})\n"
        f"- Voir feedora\u200b:item/1 \\# titre [·](feedora:item/{b})"
    )


def test_the_status_counts_the_digests_with_unread_articles(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, answering("Rien."))
        await post(app, asgi_get, headers, days=1)
        await post(app, asgi_get, headers, days=1)
        counts = [(await get(app, asgi_get, headers, "/api/status"))[1]]
        # The second covers what the first does: reading one reads both.
        [first, _] = (await get(app, asgi_get, headers, "/api/digests"))[1]
        path = f"/api/digests/{first['id']}/mark-read"
        await asgi_get(app, path, headers, method="POST")
        counts.append((await get(app, asgi_get, headers, "/api/status"))[1])
        return [status["unread_digests"] for status in counts]

    assert run(body) == [2, 0]
