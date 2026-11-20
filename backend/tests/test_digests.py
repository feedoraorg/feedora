import json
from datetime import UTC, datetime, timedelta

import httpx2
from articles import add_item, add_source, hide, set_state, set_text
from test_summaries import answering

from feedora.ai.client import Client
from feedora.core.db import transaction
from feedora.digests.selection import select

NOW = datetime.now(UTC)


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
    # Every story, the text of the best 50 only.
    assert len(many.stories) == 63 and many.stories[0].item_id == ids["b"]
    with_text = [n for n, story in enumerate(many.stories) if story.text]
    assert with_text[-1] == 49 and len(with_text) == 49
    [best, climate, budget] = stream.stories
    assert (best.title, best.sources, best.date) == (
        "La loi, suite",
        ["A"],
        ago(3).date().isoformat(),
    )
    assert best.text == f"Le texte de {ids['b']}." and climate.text is None
    assert budget.sources == ["B"]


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
    assert (estimate["headlines"], estimate["left_out"]) == (0, 0)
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
