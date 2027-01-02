# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta

import httpx2
import numpy as np
import pytest
from articles import add_item, add_source, hide, set_state, set_text
from test_summaries import answering, chunks, events

from feedora.ai.client import Client, Usage, summed
from feedora.auth.accounts import create_account
from feedora.core import sse
from feedora.core.db import db_time, transaction
from feedora.digests.routes import own_links
from feedora.digests.selection import select
from feedora.digests.writing import markdown_paragraphs, markdown_text
from feedora.items.listing import Scope, View, saved_scope

NOW = datetime.now(UTC)
OUTPUT = (
    "Une journée chargée.\n\n## La loi\nVotée mardi. [Le Monde](feedora:item/{a})\n\n"
    "## Ailleurs\nRien. [Inventé](feedora:item/999999)"
)


def numbers(content):
    return [int(n) for n in re.findall(r"^Number: (\d+)$", content, re.MULTILINE)]


def writer(seen=None, usage=None, sections=None, briefs=None):
    """A model that answers each call of a digest by its numbers: `sections`
    and `briefs` give each number's answer, by default its own."""
    usage = usage or {"prompt_tokens": 800, "completion_tokens": 90}

    def handler(request):
        body = json.loads(request.content)
        content = body["messages"][0]["content"]
        if seen is not None:
            seen.append(content)
        if "<headlines>" in content:
            text = "Une journée chargée."
        elif "You name the themes" in content:
            text = "\n".join(f"{n}: Thème {n}" for n in numbers(content))
        elif "sections of a news digest" in content:
            answer = sections or (lambda n: f"{n}: Titre {n}\nTexte {n}.")
            text = "\n\n".join(answer(n) for n in numbers(content))
        else:
            answer = briefs or (lambda n: f"{n}: Phrase {n}.")
            text = "\n".join(answer(n) for n in numbers(content))
        return httpx2.Response(
            200,
            content=chunks(text, usage),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler


def ago(hours):
    return NOW - timedelta(hours=hours)


def set_up_model(app, handler, *, price_in=None, price_out=None, max_tokens=None):
    db = app.state.db.writer
    app.state.ai_client = Client(transport=httpx2.MockTransport(handler))
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url) VALUES ('A', 'https://ai.example/v1')"
            " RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model, price_in, price_out,"
            " extra_instructions, max_input_tokens)"
            " VALUES ('text', ?, 'gpt-4.1-mini', ?, ?, '', ?)",
            (provider_id, price_in, price_out, max_tokens),
        )


def medium_detail(db):
    """Summary detail at Medium: 255 planned words for `news`' digest."""
    db.execute(
        "INSERT INTO settings (user_id, key, value_json)"
        " VALUES (NULL, 'summary_detail', '\"medium\"')"
    )


def news(db):
    """Two sources: in A, a story of two (b scored above a), one read, one
    hidden, one unscored without text; in B, one unscored."""
    first, second = add_source(db, "A"), add_source(db, "B")
    a = add_item(db, first, 1, seen=ago(2), title="La loi")
    b = add_item(db, first, 2, seen=ago(3), title="La loi, suite")
    read = add_item(db, first, 3, seen=ago(1))
    hidden = add_item(db, first, 4, seen=ago(1))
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
        # Long enough for a section at every level.
        set_text(db, item, f"Le texte de {item}." + " Suite." * 180)
    return first, second, {"a": a, "b": b, "c": c, "d": d}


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


def stream(db):
    return select(db, 1, View.STREAM, Scope())


async def get(app, asgi_get, headers, path):
    reply = await asgi_get(app, path, headers)
    return reply.status, json.loads(reply.body)


def test_the_selection_keeps_one_unread_article_per_story_in_top_order(run):
    async def body(db, headers):
        first, second, ids = news(db)
        ids["old"] = add_item(db, first, 5, seen=ago(24 * 60))
        everything = stream(db)
        source = select(db, 1, View.SOURCE, Scope(source=first))
        for n in range(10, 70):
            set_text(db, add_item(db, second, n, seen=ago(6)), "Texte.")
        many = stream(db)
        return ids, everything, source, many

    ids, everything, source, many = run(body)
    # b leads its story (0.9), then d (0.7), then the unscored, newest first,
    # however old; the read and hidden articles are left out.
    found = [story.item_id for story in everything.stories]
    assert found[:4] == [ids["b"], ids["d"], ids["c"], ids["old"]]
    assert (everything.articles, len(found)) == (5, 4)
    assert [story.item_id for story in source.stories] == [
        ids["b"],
        ids["d"],
        ids["old"],
    ]
    # Every story, with its text.
    assert len(many.stories) == many.found == 64
    assert many.stories[0].item_id == ids["b"]
    assert sum(1 for story in many.stories if story.text) == 62
    [best, climate, budget, *_] = everything.stories
    assert (best.title, best.sources, best.date) == (
        "La loi, suite",
        ["A"],
        ago(3).date().isoformat(),
    )
    assert best.text.startswith(f"Le texte de {ids['b']}.") and climate.text is None
    assert budget.sources == ["B"]


def test_a_digest_holds_the_best_100_stories_and_counts_the_others(app, run, asgi_get):
    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 106):
            add_item(db, source, n, seen=ago(2))
        set_up_model(app, answering())
        found = stream(db)
        estimate = await get(app, asgi_get, headers, "/api/digests/estimate")
        return found, estimate

    found, (status, estimate) = run(body)
    assert (len(found.stories), found.found) == (100, 105)
    assert status == 200
    assert (estimate["stories"], estimate["left_out"]) == (105, 5)


def test_a_digest_takes_a_topic_s_or_a_saved_search_s_unread_articles(run):
    async def body(db, headers):
        _, _, ids = news(db)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Lois', '', '', 0.77) RETURNING id"
        ).fetchone()
        db.executemany(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, 'user')",
            [(ids["b"], topic), (ids["c"], topic)],
        )
        return (
            ids,
            select(db, 1, View.TOPIC, Scope(topic=topic)),
            select(db, 1, View.SAVED, saved_scope("budget", None)),
        )

    ids, topic, saved = run(body)
    assert [story.item_id for story in topic.stories] == [ids["b"], ids["c"]]
    assert [story.item_id for story in saved.stories] == [ids["c"]]


def test_the_estimate_counts_the_prompt_and_answer_and_asks_on_the_prompt(
    app, run, asgi_get
):
    async def body(db, headers):
        first, _, _ = news(db)
        set_up_model(app, answering(), price_in=2.0, price_out=8.0)
        path = "/api/digests/estimate"
        return (
            await get(app, asgi_get, headers, path),
            await get(app, asgi_get, headers, f"{path}?view=source&id={first}"),
            await get(app, asgi_get, headers, f"{path}?view=source&id=999"),
            await get(app, asgi_get, headers, f"{path}?view=source"),
        )

    stream, source, missing, too_long = run(body)
    assert stream[0] == 200
    estimate = stream[1]
    assert (estimate["articles"], estimate["stories"]) == (4, 3)
    # The unscored story has no text: a brief.
    assert (estimate["headlines"], estimate["left_out"]) == (1, 0)
    # The answer: 60 words of opening, two Short sections of 40 (the default
    # detail) and a brief of 15, at 4 tokens a word until a digest has been
    # written.
    answer = (60 + 2 * 40 + 15) * 4
    prompt = estimate["tokens"] - answer
    assert 1_000 < prompt < 2_500 and estimate["asks"] is False
    assert estimate["cost"] == pytest.approx(prompt * 2.0 / 1e6 + answer * 8.0 / 1e6)
    assert (source[1]["articles"], source[1]["stories"]) == (3, 2)
    assert missing[0] == 404 and too_long[0] == 422


def test_a_written_digest_teaches_the_estimate_its_answer_s_size(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        medium_detail(db)
        # Each of the three calls answers 170 tokens: 510 for 255 planned words.
        usage = {"prompt_tokens": 800, "completion_tokens": 170}
        set_up_model(app, writer(usage=usage), price_out=8.0)
        path = "/api/digests/estimate"
        before = await get(app, asgi_get, headers, path)
        await post(app, asgi_get, headers)
        after = await get(app, asgi_get, headers, path)
        ratios = db.execute("SELECT task, tokens / words FROM output_ratios").fetchall()
        return before, after, ratios

    (_, before), (_, after), ratios = run(body)
    assert ratios == [("digest", 2.0)]
    assert before["tokens"] - after["tokens"] == 255 * 4 - 255 * 2
    # Without an input price the cost is unknown.
    assert before["cost"] is None


def test_a_reasoning_model_s_first_estimate_counts_its_thinking(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        medium_detail(db)
        set_up_model(app, writer(), price_out=8.0)
        path = "/api/digests/estimate"
        before = await get(app, asgi_get, headers, path)
        listed = [{"id": "gpt-4.1-mini", "reasoning": True}]
        db.execute("UPDATE providers SET models_json = ?", (json.dumps(listed),))
        after = await get(app, asgi_get, headers, path)
        return before, after

    (_, before), (_, after) = run(body)
    # 255 planned words at 8 tokens a word, not 4.
    assert after["tokens"] - before["tokens"] == 255 * 8 - 255 * 4


def test_a_reported_cost_teaches_the_estimate_its_price_factor(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        # Each call billed twice its tokens at the stored prices.
        listed = (800 * 2.0 + 90 * 8.0) / 1e6
        usage = {"prompt_tokens": 800, "completion_tokens": 90, "cost": 2 * listed}
        set_up_model(app, writer(usage=usage), price_in=2.0, price_out=8.0)
        path = "/api/digests/estimate"
        before = await get(app, asgi_get, headers, path)
        await post(app, asgi_get, headers)
        db.execute("DELETE FROM output_ratios")
        after = await get(app, asgi_get, headers, path)
        factors = db.execute(
            "SELECT reported_cost / listed_cost FROM price_factors"
        ).fetchall()
        return before, after, factors

    (_, before), (_, after), factors = run(body)
    assert factors == [(pytest.approx(2.0),)]
    assert after["cost"] == pytest.approx(2 * before["cost"])


def test_an_empty_scope_estimates_nothing(app, run, asgi_get):
    async def body(db, headers):
        set_up_model(app, answering())
        return await get(app, asgi_get, headers, "/api/digests/estimate")

    status, estimate = run(body)
    assert status == 200 and estimate["stories"] == 0 and estimate["tokens"] == 0


def test_an_empty_scope_writes_nothing(app, run, asgi_get):
    async def body(db, headers):
        set_up_model(app, answering())
        return await post(app, asgi_get, headers)

    status, problem = run(body)
    assert status == 409 and problem["code"] == "digest_empty"


def test_a_digest_outlives_its_source_and_loses_deleted_articles(run):
    async def body(db, headers):
        first, _, ids = news(db)
        [digest] = db.execute(
            "INSERT INTO digests (user_id, scope, scope_id, scope_name, lang, text,"
            " model, created_at) VALUES (1, 'source', ?, 'A', 'en', 'Rien.', 'm',"
            " '2026-11-20T10:00:00Z') RETURNING id",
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
            first,
            db.execute("SELECT scope, scope_id, scope_name FROM digests").fetchall(),
            db.execute("SELECT item_id FROM digest_items").fetchall(),
        )

    ids, first, digests, items = run(body)
    assert digests == [("source", first, "A")] and items == [(ids["b"],)]


def test_a_digest_streams_and_is_stored_with_its_own_links(app, run, asgi_get):
    sent = []

    def sections(n):
        # The model's own link is no link: the app writes the story's.
        return f"{n}: Titre [its source](feedora:item/999999)\nTexte **{n}**."

    async def body(db, headers):
        _, _, ids = news(db)
        set_up_model(app, writer(sent, sections=sections))
        status, answer = await post(app, asgi_get, headers)
        digest_id = answer[-1][1]["digest"]["id"]
        listed = await get(app, asgi_get, headers, "/api/digests")
        one = await get(app, asgi_get, headers, f"/api/digests/{digest_id}")
        state = db.execute(
            "SELECT count(*) FROM item_state WHERE ai_action_at IS NOT NULL"
            " OR read_at IS NOT NULL"
        ).fetchone()
        usage_rows = db.execute("SELECT task, item_id FROM llm_usage").fetchall()
        detail = db.execute("SELECT detail FROM digests").fetchone()
        ranks = db.execute(
            "SELECT item_id, rank FROM digest_items ORDER BY position"
        ).fetchall()
        return ids, status, answer, listed, one, state, usage_rows, detail, ranks

    ids, status, answer, listed, one, state, usage_rows, detail, ranks = run(body)
    assert status == 200
    # Stories b and c, with a text, are sections, c the older first; d,
    # without, a brief. Each keeps its place in Top order: b, d, c.
    text = (
        "Une journée chargée.\n\n"
        f"## Titre its source\n[B](feedora:item/{ids['c']})\n\nTexte 1.\n\n"
        f"## Titre its source\n[A](feedora:item/{ids['b']})\n\nTexte 2.\n\n"
        f"- Phrase 3. [·](feedora:item/{ids['d']})"
    )
    assert ranks == [(ids["c"], 3), (ids["b"], 1), (ids["d"], 2)]
    deltas = [data["text"] for event, data in answer if event == "delta"]
    assert len(deltas) == 3 and "".join(deltas).strip() == text
    event, done = answer[-1]
    # Three calls: the opening, the sections, the briefs.
    assert event == "done" and (done["tokens_in"], done["tokens_out"]) == (2400, 270)
    digest = done["digest"]
    assert digest["text"] == text
    assert digest["items"] == [ids["c"], ids["b"], ids["d"]]
    assert digest["scope"] == {"view": "stream", "id": None, "name": ""}
    assert digest["lang"] == "en"
    assert (digest["model"], digest["articles"]) == ("gpt-4.1-mini", 3)
    assert one == (200, digest)
    assert listed == (200, [{k: v for k, v in digest.items() if k in listed[1][0]}])
    assert detail == ("short",)
    # The opening sees the stories best first, the calls by number; no call
    # names an article's id.
    opening, *calls = sent
    assert opening.index("La loi, suite") < opening.index("Le climat")
    assert sorted(numbers(c) for c in calls) == [[1, 2], [3]]
    assert not any(f"item/{ids['c']}" in content for content in sent)
    # No read state, no ranking signal; a usage row for each call.
    assert state == (1,)  # the article read in `news`
    assert sorted(usage_rows) == [
        ("digest_briefs", None),
        ("digest_opening", None),
        ("digest_sections", None),
    ]


def test_missing_answers_are_asked_once_more_then_get_their_title(app, run, asgi_get):
    sent = []

    def briefs(n):
        # Story 3 is answered on the second ask only; 2 never is.
        asked = sum(f"Number: {n}\n" in content for content in sent)
        return f"{n}: Phrase {n}." if n == 1 or (n == 3 and asked > 1) else ""

    async def body(db, headers):
        source = add_source(db, "A")
        for n, title in enumerate(
            ["Un", "**Gras** [x](https://x.example)", "Trois"], 1
        ):
            add_item(db, source, n, seen=ago(n), title=title)
        set_up_model(app, writer(sent, briefs=briefs))
        _, answer = await post(app, asgi_get, headers)
        ratios = db.execute("SELECT count(*) FROM output_ratios").fetchone()
        return answer, ratios

    answer, ratios = run(body)
    # Asked twice, its answers don't measure the plan: no ratio is learned.
    assert ratios == (0,)
    text = answer[-1][1]["digest"]["text"]
    lines = text.split("\n\n", 1)[1].split("\n")
    assert [line.split(" [·]")[0] for line in lines] == [
        "- Phrase 1.",
        "- \\*\\*Gras\\*\\* \\[x\\]\\(https://x.example\\)",
        "- Phrase 3.",
    ]
    # One call, then one more for the missing two, and the opening.
    assert [numbers(c) for c in sent if "Number:" in c] == [[1, 2, 3], [2, 3]]


def test_a_section_never_written_is_listed_with_the_briefs(app, run, asgi_get):
    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 4):
            item = add_item(db, source, n, seen=ago(n), title=f"Titre {n}")
            if n != 2:
                set_text(db, item, "Le texte." + " Suite." * 180)
        # Sections 1 and 3 have a text: section 3, the older, comes first,
        # numbered 1, then 1, numbered 2; the brief on 2 is 3.
        set_up_model(app, writer(sections=lambda n: "" if n == 2 else f"{n}: H\nT."))
        _, answer = await post(app, asgi_get, headers)
        return answer

    text = run(body)[-1][1]["digest"]["text"]
    assert "## H" in text and "Titre 1" in text
    # In the digest's order: the untold section, then the brief on 2.
    assert text.index("- Titre 1 [·]") < text.index("- Phrase 3. [·]")


def test_a_call_that_loops_is_stopped_and_kept(app, run, asgi_get):
    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 3):
            add_item(db, source, n, seen=ago(n), title=f"Titre {n}")
        looped = "1: Phrase 1.\n" + "- Deals [·](feedora:item/769)\n" * 75 + "2: Non."
        set_up_model(app, writer(briefs=lambda n: looped if n == 1 else ""))
        _, answer = await post(app, asgi_get, headers)
        return answer

    text = run(body)[-1][1]["digest"]["text"]
    assert "Deals" not in text and "769" not in text
    # 2, the older, is brief 1.
    assert "- Phrase 1. [·]" in text and "- Titre 1 [·]" in text


def test_a_digest_the_model_wrote_nothing_for_stores_nothing(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, answering(""))
        _, answer = await post(app, asgi_get, headers)
        return answer, db.execute("SELECT count(*) FROM digests").fetchone()

    answer, stored = run(body)
    assert answer[-1][0] == "error" and answer[-1][1]["code"] == "ai_bad_response"
    assert stored == (0,)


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
            content=json.dumps({}).encode(),
        )

    reply = run(body)
    assert reply.status == 200
    head, _, rest = reply.body.partition(b"event: ")
    assert head.startswith(b": keepalive\n\n")
    assert set(head.split(b"\n\n")) == {b": keepalive", b""}
    # Each of its calls waits as long: comments between them too.
    rest = rest.replace(b": keepalive\n\n", b"")
    assert events(b"event: " + rest)[-1][0] == "done"


def test_a_big_digest_asks_first(app, run, asgi_get):
    sent = []

    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 21):
            item = add_item(db, source, n, seen=ago(1))
            set_text(db, item, "mot " * 6_000)
        set_up_model(app, writer(sent), max_tokens=200_000, price_in=0.1, price_out=0.4)
        _, estimate = await get(app, asgi_get, headers, "/api/digests/estimate")
        asked = await post(app, asgi_get, headers)
        confirmed = await post(app, asgi_get, headers, confirmed=True)
        return estimate, asked, confirmed

    estimate, (status, asked), (_, confirmed) = run(body)
    assert status == 200
    [(event, size)] = asked
    assert event == "confirm" and size["tokens"] > 50_000
    # The question gives the estimate shown beside Write digest.
    assert size == {"tokens": estimate["tokens"], "cost": estimate["cost"]}
    # Twenty sections in batches of five, and the opening.
    assert confirmed[-1][0] == "done" and len(sent) == 5


def test_a_failed_digest_stores_nothing(app, run, asgi_get):
    def refused(request):
        return httpx2.Response(402, json={"error": {"message": "Insufficient credits"}})

    async def body(db, headers):
        news(db)
        set_up_model(app, refused)
        _, answer = await post(app, asgi_get, headers)
        stored = db.execute("SELECT count(*) FROM digests").fetchone()
        return answer, stored

    [(event, error)], stored = run(body)
    assert event == "error" and error["code"] == "ai_spending_limit"
    assert stored == (0,)


def test_a_digest_is_deleted_and_outlives_its_source(app, run, asgi_get):
    async def body(db, headers):
        first, _, ids = news(db)
        set_up_model(app, answering("Rien."))
        _, written = await post(app, asgi_get, headers, view="source", id=first)
        _, other = await post(app, asgi_get, headers)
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
    scope = {"view": "source", "id": first, "name": "A"}
    assert written[-1][1]["digest"]["scope"] == scope
    assert deleted.status == 204 and again.status == 404
    assert [row["id"] for row in listed[1]] == [kept]
    # The source deleted: the digest stays, under its name, with its other
    # articles.
    assert after[1]["scope"] == scope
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
        _, first = await post(app, asgi_get, headers)
        _, second = await post(app, asgi_get, headers)
        user = create_account(db, "Other", "x", "user", NOW)
        [other] = db.execute(
            "INSERT INTO digests (user_id, lang, text, model, created_at)"
            " VALUES (?, 'en', 'Theirs.', 'm', ?) RETURNING id",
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
        _, written = await post(app, asgi_get, headers)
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
    assert json.loads(marked.body)["ids"] == sorted(story)
    assert sorted(via) == sorted((item, "bulk") for item in story)
    assert after[1]["unread"] == 0 and json.loads(again.body)["ids"] == []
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
        _, written = await post(app, asgi_get, headers)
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
            content=marked.body,
        )
        unread = db.execute(
            "SELECT i.id FROM items i LEFT JOIN item_state s ON s.item_id = i.id"
            " WHERE s.read_at IS NULL ORDER BY i.id"
        ).fetchall()
        return story, digest, marked, undone, unread

    (covered, other, hidden, opened), digest, marked, undone, unread = run(body)
    assert digest["items"] == [covered]
    # The story's other visible articles go with it; the hidden one doesn't.
    assert json.loads(marked.body)["ids"] == sorted([covered, other, opened])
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
        _, written = await post(app, asgi_get, headers)
        digest_id = written[-1][1]["digest"]["id"]
        set_state(db, ids["c"], read_at=NOW)
        hide(db, ids["d"])
        db.execute(
            "UPDATE digest_episodes SET audio_file = 'x.mp3', seconds = 61.5"
            " WHERE digest_id = ?",
            (digest_id,),
        )
        listed = await get(app, asgi_get, headers, "/api/digests")
        one = await get(app, asgi_get, headers, f"/api/digests/{digest_id}")
        return first, second, ids, listed[1], one[1]

    first, second, ids, listed, one = run(body)
    # b unread; c read; d hidden counts no more.
    assert (listed[0]["unread"], listed[0]["audio_seconds"]) == (1, 61.5)
    assert (one["unread"], one["audio_seconds"]) == (1, 61.5)
    # A digest without themes has one episode, the whole digest.
    assert [(e["number"], e["kind"]) for e in one["episodes"]] == [(1, "whole")]
    # The visible ones, in its order, as list rows: their sources and story.
    assert one["items"] == [ids["c"], ids["b"], ids["d"]]
    rows = one["stories"]
    assert [row["id"] for row in rows] == [ids["c"], ids["b"]]
    assert [row["read"] for row in rows] == [True, False]
    assert [source["id"] for source in rows[1]["sources"]] == [first, second]
    assert (rows[0]["story_others"], rows[1]["story_others"]) == (0, 1)


def test_the_status_counts_the_digests_with_unread_articles(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, answering("Rien."))
        await post(app, asgi_get, headers)
        await post(app, asgi_get, headers)
        counts = [(await get(app, asgi_get, headers, "/api/status"))[1]]
        # The second covers what the first does: reading one reads both.
        [first, _] = (await get(app, asgi_get, headers, "/api/digests"))[1]
        path = f"/api/digests/{first['id']}/mark-read"
        await asgi_get(app, path, headers, method="POST")
        counts.append((await get(app, asgi_get, headers, "/api/status"))[1])
        return [status["unread_digests"] for status in counts]

    assert run(body) == [2, 0]


def test_a_failed_call_stops_the_others_at_once(app, run, asgi_get):
    sent = []
    answer = writer(sent)

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "<headlines>" not in content and numbers(content)[0] == 1:
            return httpx2.Response(402, json={"error": {"message": "No credits"}})
        return answer(request)

    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 41):
            item = add_item(db, source, n, seen=ago(1), title=f"Titre {n}")
            set_text(db, item, "Le texte." + " Suite." * 180)
        set_up_model(app, handler, max_tokens=200_000)
        _, events = await post(app, asgi_get, headers)
        return events, db.execute("SELECT count(*) FROM digests").fetchone()

    events, stored = run(body)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "ai_spending_limit"
    assert stored == (0,)
    # Eight section batches: the first fails, and no later one is sent.
    assert len(sent) < 5


# No finish reason and no [DONE]: the answer was cut short.
CUT = b'data: {"choices":[{"delta":{"content":"1: Ti"}}]}\n\n'


@pytest.mark.parametrize(
    "failure",
    [
        httpx2.Response(429, headers={"Retry-After": "1"}),
        httpx2.Response(
            200, content=CUT, headers={"Content-Type": "text/event-stream"}
        ),
    ],
    ids=["rate-limited", "cut-short"],
)
def test_a_call_that_fails_once_is_sent_again_and_the_digest_is_whole(
    app, run, asgi_get, failure
):
    sent, failed = [], []
    answer = writer(sent)

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "<headlines>" not in content and not failed:
            failed.append(content)
            return failure
        return answer(request)

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return events, db.execute("SELECT count(*) FROM digests").fetchone()

    events, stored = run(body)
    assert events[-1][0] == "done" and stored == (1,)
    assert failed[0] in sent
    text = events[-1][1]["digest"]["text"]
    assert "Titre 1" in text and "Titre" not in text.split("## ")[0]


def test_calls_queued_behind_a_pause_wait_for_it_before_their_try(app, run, asgi_get):
    # The first two batches to reach the provider get a 429 each: each, sent
    # again, is answered, and so is every batch queued meanwhile, which
    # waits for the pause rather than spending its retry on it.
    answer = writer()
    refused = []

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        first = numbers(content)[0] if "<headlines>" not in content else None
        if first is not None and first not in refused and len(refused) < 2:
            refused.append(first)
            return httpx2.Response(429, headers={"Retry-After": "1"})
        return answer(request)

    async def body(db, headers):
        source = add_source(db, "A")
        for n in range(1, 21):
            item = add_item(db, source, n, seen=ago(1), title=f"Titre {n}")
            set_text(db, item, "Le texte." + " Suite." * 180)
        set_up_model(app, handler, max_tokens=200_000)
        _, events = await post(app, asgi_get, headers)
        return events

    events = run(body)
    assert events[-1][0] == "done" and len(refused) == 2


def test_a_call_that_fails_twice_fails_the_digest(app, run, asgi_get):
    answer = writer()
    tries = []

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "<headlines>" not in content:
            tries.append(1)
            return httpx2.Response(
                200, content=CUT, headers={"Content-Type": "text/event-stream"}
            )
        return answer(request)

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return events, db.execute("SELECT count(*) FROM digests").fetchone()

    events, stored = run(body)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "ai_incomplete"
    assert stored == (0,) and len(tries) == 2


def test_a_pause_over_a_minute_fails_the_digest_at_once(app, run, asgi_get):
    answer = writer()

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "<headlines>" not in content:
            return httpx2.Response(429, headers={"Retry-After": "120"})
        return answer(request)

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return events

    events = run(body)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "ai_rate_limited"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("## ## Titre", "\\## ## Titre"),
        ("- - Faux [·][a]", "\\- - Faux [·][a]"),
        ("[a]: feedora:item/7", "\\[a]: feedora\u200b:item/7"),
        ("1. Un\n> cité\n| a | b |", "1\\. Un\n\n\\> cité\n\n\\| a | b |"),
        ("<h2>x</h2> <feedora:item/7>", "\\<h2>x\\</h2> \\<feedora\u200b:item/7>"),
        ("    du code", "du code"),
    ],
)
def test_the_model_s_paragraphs_make_no_markdown_structure(text, shown):
    assert markdown_paragraphs(text) == shown


def test_a_brief_s_sentence_starts_no_list():
    assert markdown_text("- x") == "\\- x"
    assert markdown_text("2. Deux") == "2\\. Deux"
    assert markdown_text("**Gras** [x](y)") == "\\*\\*Gras\\*\\* \\[x\\]\\(y\\)"


def test_the_cost_is_unknown_when_one_call_s_is():
    known, unknown = Usage(cost=0.5, model="m"), Usage(cost=None)
    assert summed([known, known]).cost == 1.0
    assert summed([known, unknown]).cost is None


def test_a_digest_keeps_the_name_it_was_written_with(app, run, asgi_get):
    async def body(db, headers):
        _, _, ids = news(db)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Lois', '', '', 0.77) RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, 'user')",
            (ids["b"], topic),
        )
        answer = writer()

        # Renamed while the digest is written.
        def renaming(request):
            db.execute("UPDATE topics SET name = 'Climat' WHERE id = ?", (topic,))
            return answer(request)

        set_up_model(app, renaming)
        _, written = await post(app, asgi_get, headers, view="topic", id=topic)
        return written

    written = run(body)
    assert written[-1][1]["digest"]["scope"]["name"] == "Lois"


def test_a_saved_search_s_digest_takes_its_articles_and_only_its_own(
    app, run, asgi_get
):
    async def body(db, headers):
        _, _, ids = news(db)
        [saved] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (1, 'Budget', 'budget', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        [other] = db.execute(
            "INSERT INTO users (username, password_hash, role, created_at)"
            " VALUES ('other', 'x', 'admin', '2026-11-01T09:00:00Z') RETURNING id"
        ).fetchone()
        [theirs] = db.execute(
            "INSERT INTO saved_searches (user_id, name, query, created_at)"
            " VALUES (?, 'Theirs', 'budget', '2026-11-01T09:00:00Z') RETURNING id",
            (other,),
        ).fetchone()
        set_up_model(app, writer())
        path = "/api/digests/estimate"
        estimate = await get(app, asgi_get, headers, f"{path}?view=saved&id={saved}")
        foreign = await get(app, asgi_get, headers, f"{path}?view=saved&id={theirs}")
        _, written = await post(app, asgi_get, headers, view="saved", id=saved)
        return ids, saved, estimate, foreign, written

    ids, saved, estimate, foreign, written = run(body)
    assert (estimate[0], estimate[1]["stories"]) == (200, 1)
    assert foreign[0] == 404
    digest = written[-1][1]["digest"]
    assert digest["scope"] == {"view": "saved", "id": saved, "name": "Budget"}
    assert digest["items"] == [ids["c"]]


def test_a_topic_s_digest_keeps_its_name_once_the_topic_is_gone(app, run, asgi_get):
    async def body(db, headers):
        _, _, ids = news(db)
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, 'Lois', '', '', 0.77) RETURNING id"
        ).fetchone()
        db.execute(
            "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, 'user')",
            (ids["b"], topic),
        )
        set_up_model(app, writer())
        path = "/api/digests/estimate"
        estimate = await get(app, asgi_get, headers, f"{path}?view=topic&id={topic}")
        missing = await get(app, asgi_get, headers, f"{path}?view=topic&id=999")
        stray = await get(app, asgi_get, headers, f"{path}?view=stream&id={topic}")
        _, written = await post(app, asgi_get, headers, view="topic", id=topic)
        db.execute("DELETE FROM topics WHERE id = ?", (topic,))
        _, listed = await get(app, asgi_get, headers, "/api/digests")
        return ids, topic, estimate, missing, stray, written, listed

    ids, topic, estimate, missing, stray, written, listed = run(body)
    assert estimate[0] == 200 and estimate[1]["stories"] == 1
    assert (missing[0], stray[0]) == (404, 422)
    digest = written[-1][1]["digest"]
    assert digest["scope"] == {"view": "topic", "id": topic, "name": "Lois"}
    assert digest["items"] == [ids["b"]]
    assert listed[0]["scope"] == digest["scope"]


def test_a_category_s_digest_takes_its_sources_unread_articles(app, run, asgi_get):
    async def body(db, headers):
        _, second, ids = news(db)
        [category] = db.execute(
            "INSERT INTO categories (name, created_at)"
            " VALUES ('Budget', '2026-11-01T00:00:00Z') RETURNING id"
        ).fetchone()
        db.execute(
            "UPDATE sources SET category_id = ? WHERE id = ?", (category, second)
        )
        set_up_model(app, writer())
        _, written = await post(app, asgi_get, headers, view="category", id=category)
        return ids, category, written

    ids, category, written = run(body)
    digest = written[-1][1]["digest"]
    assert digest["scope"] == {"view": "category", "id": category, "name": "Budget"}
    assert digest["items"] == [ids["c"]]


def test_a_picked_digest_takes_the_picks_read_or_not_and_empties_them(
    app, run, asgi_get
):
    async def body(db, headers):
        _, _, ids = news(db)
        read = db.execute(
            "SELECT item_id FROM item_state WHERE read_at IS NOT NULL"
        ).fetchone()[0]
        # b and a are one story: b, the best, is told, and a goes with it.
        # d is picked in the very second the digest starts; the
        # read one, unpicked and picked again meanwhile, is for the next digest.
        now = db_time(datetime.now(UTC))
        for item_id, at in (
            (ids["d"], now),
            (read, "2026-11-01T09:00:00Z"),
            (ids["b"], "2026-11-01T09:00:00Z"),
            (ids["a"], "2026-11-01T09:00:00Z"),
        ):
            db.execute(
                "INSERT INTO item_state (user_id, item_id, picked_at) VALUES (1, ?, ?)"
                " ON CONFLICT (user_id, item_id)"
                " DO UPDATE SET picked_at = excluded.picked_at",
                (item_id, at),
            )
        answer = writer()

        # Picked while the digest is written: it stays for the next one.
        def picking(request):
            db.execute(
                "INSERT INTO item_state (user_id, item_id, picked_at)"
                " VALUES (1, ?, ?) ON CONFLICT DO NOTHING",
                (ids["c"], now),
            )
            db.execute(
                "UPDATE item_state SET picked_at = ? WHERE item_id = ?", (now, read)
            )
            return answer(request)

        set_up_model(app, picking)
        estimate = await get(
            app, asgi_get, headers, "/api/digests/estimate?view=picked"
        )
        _, written = await post(app, asgi_get, headers, view="picked")
        left = db.execute(
            "SELECT item_id FROM item_state WHERE picked_at IS NOT NULL"
        ).fetchall()
        status = await get(app, asgi_get, headers, "/api/status")
        return ids, read, estimate, written, left, status

    ids, read, estimate, written, left, status = run(body)
    assert (estimate[0], estimate[1]["stories"]) == (200, 3)
    digest = written[-1][1]["digest"]
    assert digest["scope"] == {"view": "picked", "id": None, "name": ""}
    assert sorted(digest["items"]) == sorted([ids["b"], ids["d"], read])
    assert sorted(left) == sorted([(ids["c"],), (read,)])
    assert status[1]["picked"] == 2


def test_a_picked_digest_takes_no_id(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, writer())
        path = "/api/digests/estimate"
        return (
            await get(app, asgi_get, headers, f"{path}?view=picked&id=3"),
            await get(app, asgi_get, headers, f"{path}?view=picked"),
            await post(app, asgi_get, headers, view="picked"),
        )

    with_id, empty, written = run(body)
    assert with_id[0] == 422
    # Nothing picked: nothing to digest.
    assert (empty[0], empty[1]["stories"]) == (200, 0)
    assert written == (409, written[1])
    assert written[1]["detail"] == "No picked articles for this digest."


def paced(text, usage=None):
    """A provider's stream of `text` in pieces of 7 characters, a little
    apart, as a model writes."""

    async def stream():
        for line in chunks(text, usage).split(b"\n\n"):
            if line:
                yield line + b"\n\n"
                await asyncio.sleep(0.005)

    return httpx2.Response(
        200, content=stream(), headers={"Content-Type": "text/event-stream"}
    )


def shown(events):
    """What the page shows after each event: the text sent, then the draft;
    every sent text is the start of the stored one."""
    sent, draft, seen = "", "", []
    stored = events[-1][1]["digest"]["text"]
    for name, data in events:
        if name == "delta":
            sent, draft = sent + data["text"], ""
            assert stored.startswith(sent.strip()) or sent.startswith(stored)
        elif name == "draft":
            draft = draft[: data["keep"]] + data["text"]
        seen.append(sent + draft)
    assert sent.strip() == stored and draft == ""
    return seen


def test_a_digest_streams_each_part_as_the_model_writes_it(app, run, asgi_get):
    answer = writer()

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "sections of a news digest" not in content:
            return answer(request)
        text = "1: Titre un\nTexte un, long.\n\n2: Titre deux\nTexte deux."
        return paced(text, {"prompt_tokens": 800, "completion_tokens": 90})

    async def body(db, headers):
        _, _, ids = news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return ids, events

    ids, events = run(body)
    seen = shown(events)
    first = f"## Titre un\n[B](feedora:item/{ids['c']})\n\n"
    # The heading shows before its text, then its text grows as it comes.
    link = f"[B](feedora:item/{ids['c']})\n\n"
    assert any(s.endswith(link) and "Texte un" not in s for s in seen)
    assert any(s.endswith(first + "Texte un,\n\n") for s in seen)
    # The first section is sent once the second starts, before that is done.
    deltas = [data["text"] for name, data in events if name == "delta"]
    assert first + "Texte un, long.\n\n" in deltas
    assert any("Titre deux" in s and "Texte deux" not in s for s in seen)


def test_a_story_missing_from_the_answer_holds_the_drafts_after_it(app, run, asgi_get):
    sent = []

    def sections(n):
        # Story 1 is answered on the second ask only.
        return f"{n}: Titre {n}\nTexte {n}." if n == 2 or len(sent) > 3 else ""

    answer = writer(sent, sections=sections)

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        response = answer(request)
        if "sections of a news digest" not in content:
            return response
        return paced(re.sub(r"\n\n+", "\n\n", _text(response)))

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return events

    events = run(body)
    seen = shown(events)
    text = events[-1][1]["digest"]["text"]
    # Story 2 waits for story 1, asked again: it never shows before it.
    assert text.index("Titre 1") < text.index("Titre 2")
    assert not any("Titre 2" in s and "Titre 1" not in s for s in seen)


def _text(response):
    """The text of a provider's stream."""
    found = []
    for block in response.content.decode().split("\n\n"):
        data = block.removeprefix("data: ")
        if data and data != "[DONE]":
            for choice in json.loads(data)["choices"]:
                found.append(choice["delta"]["content"])
    return "".join(found)


def test_a_part_sent_stays_when_its_call_is_sent_again(app, run, asgi_get):
    tries = []
    answer = writer()

    def handler(request):
        content = json.loads(request.content)["messages"][0]["content"]
        if "sections of a news digest" not in content:
            return answer(request)
        tries.append(content)
        if len(tries) == 1:
            # Cut short: no finish reason and no [DONE].
            part = json.dumps("1: Titre A\nTexte A.\n\n2: Ti")
            body = f'data: {{"choices":[{{"delta":{{"content":{part}}}}}]}}\n\n'
            return httpx2.Response(
                200,
                content=body.encode(),
                headers={"Content-Type": "text/event-stream"},
            )
        return paced("1: Titre B\nTexte B.\n\n2: Titre 2\nTexte 2.")

    async def body(db, headers):
        news(db)
        set_up_model(app, handler)
        _, events = await post(app, asgi_get, headers)
        return events

    events = run(body)
    shown(events)
    text = events[-1][1]["digest"]["text"]
    assert len(tries) == 2
    assert "Titre A" in text and "Titre B" not in text and "Titre 2" in text


def themed_news(db, others=2):
    """Two topics of 3 stories each, user-tagged, and `others` stories."""
    source = add_source(db, "A")
    ids = [add_item(db, source, n, seen=ago(1), title=f"Titre {n}") for n in range(6)]
    ids += [add_item(db, source, 6 + n, seen=ago(2)) for n in range(others)]
    topics = []
    for name in ("Climat", "Budget"):
        [topic] = db.execute(
            "INSERT INTO topics (user_id, name, description, keywords, threshold)"
            " VALUES (1, ?, '', '', 0.77) RETURNING id",
            (name,),
        ).fetchone()
        topics.append(topic)
    db.executemany(
        "INSERT INTO item_topics (item_id, topic_id, source) VALUES (?, ?, 'user')",
        [(item, topics[n // 3]) for n, item in enumerate(ids[:6])],
    )
    return ids, topics


def test_a_digest_of_two_themes_or_more_is_stored_and_read_by_theme(app, run, asgi_get):
    async def body(db, headers):
        ids, topics = themed_news(db)
        set_up_model(app, writer())
        _, written = await post(app, asgi_get, headers)
        digest = written[-1][1]["digest"]
        path = f"/api/digests/{digest['id']}"
        marked = await asgi_get(
            app, f"{path}/mark-read?theme=2", headers, method="POST"
        )
        rows = db.execute(
            "SELECT number, name, topic_id FROM digest_themes ORDER BY number"
        ).fetchall()
        return ids, topics, digest, json.loads(marked.body), rows

    ids, topics, digest, marked, rows = run(body)
    themes = digest["themes"]
    # Newest first in Top order: Budget's stories rank best, so it comes first.
    assert [(t["number"], t["name"]) for t in themes] == [(1, "Budget"), (2, "Climat")]
    assert sorted(themes[0]["items"]) == sorted(ids[3:6])
    assert sorted(themes[1]["items"]) == sorted(ids[:3])
    # Each theme's stories, then Other stories.
    assert digest["items"][:6] == themes[0]["items"] + themes[1]["items"]
    assert sorted(digest["items"][6:]) == sorted(ids[6:])
    assert digest["deep"] is False
    # Its audio: an overview, an episode per theme, then the other stories.
    assert [(e["number"], e["kind"], e["theme"]) for e in digest["episodes"]] == [
        (1, "overview", None),
        (2, "theme", 1),
        (3, "theme", 2),
        (4, "other", None),
    ]
    assert rows == [(1, "Budget", topics[1]), (2, "Climat", topics[0])]
    # Mark this theme read: only its stories.
    assert marked["ids"] == sorted(ids[:3])


def test_a_themed_digest_holds_the_best_100_stories_too(app, run, asgi_get):
    async def body(db, headers):
        # Its themes' stories rank best (newest), so they are in the 100.
        themed_news(db, others=199)
        set_up_model(app, writer())
        estimate = await get(app, asgi_get, headers, "/api/digests/estimate")
        _, written = await post(app, asgi_get, headers, confirmed=True)
        return estimate[1], written[-1][1]["digest"]

    estimate, digest = run(body)
    assert (estimate["stories"], estimate["left_out"]) == (205, 105)
    assert len(digest["items"]) == 100 and len(digest["themes"]) == 2


def test_a_digest_mostly_on_one_theme_is_a_deep_dive(app, run, asgi_get):
    async def body(db, headers):
        themed_news(db, others=0)
        # The second topic's stories go to the first: one theme of 6.
        db.execute("UPDATE item_topics SET topic_id = (SELECT min(id) FROM topics)")
        set_up_model(app, writer())
        _, written = await post(app, asgi_get, headers)
        return written[-1][1]["digest"]

    digest = run(body)
    assert digest["deep"] is True and digest["themes"] == []


def test_an_untold_section_is_listed_in_its_own_theme(app, run, asgi_get):
    async def body(db, headers):
        ids, _ = themed_news(db)
        # Budget's stories, the first theme, are all sections; the first is
        # never written.
        for item in ids[3:6]:
            set_text(db, item, "Le texte." + " Suite." * 180)
        set_up_model(app, writer(sections=lambda n: "" if n == 1 else f"{n}: T\nX."))
        _, written = await post(app, asgi_get, headers)
        return written[-1][1]["digest"]

    digest = run(body)
    items = digest["items"]
    linked = [int(n) for n in re.findall(r"feedora:item/(\d+)", digest["text"])]
    # Listed after its theme's sections, before the next theme's briefs.
    assert linked == [items[1], items[2], items[0], *items[3:]]
    assert f"- Titre 3 [·](feedora:item/{items[0]})" in digest["text"]


def test_themes_of_the_rest_are_named_before_the_opening_is_told_them(
    app, run, asgi_get
):
    seen = []
    answered = writer(seen)

    async def slowly(request):
        answer = answered(request)
        # As a model takes its time: the calls wait for their turn.
        await asyncio.sleep(0.01)
        return answer

    async def body(db, headers):
        ids, _ = themed_news(db)
        # The second topic's tags go; its stories make a theme by their
        # vectors.
        db.execute(
            "DELETE FROM item_topics WHERE topic_id = (SELECT max(id) FROM topics)"
        )
        vectors = app.state.embeddings.vectors
        for n, item in enumerate(ids):
            vector = np.zeros(vectors.dimension, np.float32)
            # Climat's on one axis, the former Budget's on another, the
            # others each on their own.
            vector[min(n // 3, 2) if n < 6 else n] = 1.0
            vectors.add(item, vector)
        set_up_model(app, slowly)
        _, written = await post(app, asgi_get, headers)
        rows = db.execute("SELECT task FROM llm_usage ORDER BY id").fetchall()
        return ids, written[-1][1]["digest"], [task for (task,) in rows]

    ids, digest, tasks = run(body)
    # The former Budget's stories rank first: their theme is named by the
    # model, Climat after its topic.
    assert [t["name"] for t in digest["themes"]] == ["Thème 1", "Climat"]
    assert sorted(digest["themes"][0]["items"]) == sorted(ids[3:6])
    naming = next(content for content in seen if "You name the themes" in content)
    opening = next(content for content in seen if "<headlines>" in content)
    assert seen.index(naming) < seen.index(opening)
    # It heads the text, so it doesn't wait behind every batch.
    assert seen.index(opening) < len(seen) - 1
    names = "; ".join(t["name"] for t in digest["themes"])
    assert f"in this order: {names}." in opening
    assert "digest_themes" in tasks
