# SPDX-License-Identifier: AGPL-3.0-only

import json

from articles import NOW, add_item, add_source

from feedora.auth.accounts import create_account
from feedora.core.db import transaction


def outputs(db) -> int:
    """An article with a summary, a discussion summary and a translation, the
    user's chat on it, another user's chat, and the usage of the calls."""
    item = add_item(db, add_source(db), 1)
    with transaction(db):
        other = create_account(db, "Other", "hash", "user", NOW)
        for kind in ("article", "discussion"):
            db.execute(
                "INSERT INTO summaries (item_id, kind, lang, text, model,"
                " prompt_hash, shortened, created_at) VALUES (?, ?, 'en', 'TL;DR',"
                " 'm', 'p', 0, '2026-11-01T00:00:00Z')",
                (item, kind),
            )
        db.execute(
            "INSERT INTO translations (item_id, lang, title, text, model,"
            " prompt_hash, created_at) VALUES (?, 'fr', 'T', 'Texte', 'm', 'p',"
            " '2026-11-01T00:00:00Z')",
            (item,),
        )
        for user in (1, other):
            db.execute(
                "INSERT INTO chats (user_id, item_id, messages_json, updated_at)"
                " VALUES (?, ?, '[]', '2026-11-01T00:00:00Z')",
                (user, item),
            )
        db.execute(
            "INSERT INTO llm_usage (task, model, item_id, tokens_in, tokens_out,"
            " created_at) VALUES ('summary', 'm', ?, 10, 5, '2026-11-01T00:00:00Z')",
            (item,),
        )
    return item


def count(db, table) -> int:
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_delete_ai_outputs_counts_then_deletes_summaries_and_chats(run, app, asgi_get):
    async def body(db, headers):
        outputs(db)
        counted = await asgi_get(app, "/api/ai/outputs", headers)
        deleted = await asgi_get(app, "/api/ai/outputs", headers, method="DELETE")
        after = await asgi_get(app, "/api/ai/outputs", headers)
        tables = [
            count(db, t)
            for t in ("summaries", "translations", "chats", "llm_usage", "items")
        ]
        return counted, deleted, after, tables

    counted, deleted, after, tables = run(body)

    assert json.loads(counted.body) == {"summaries": 2, "translations": 1, "chats": 1}
    assert deleted.status == 204
    assert json.loads(after.body) == {"summaries": 0, "translations": 0, "chats": 0}
    # The other user's chat, the usage and the article stay.
    assert tables == [0, 0, 1, 1, 1]


def test_delete_ai_outputs_needs_a_session_and_feedoras_origin(run, app, asgi_get):
    async def body(db, headers):
        outputs(db)
        anonymous = await asgi_get(
            app,
            "/api/ai/outputs",
            {"origin": headers["origin"]},
            method="DELETE",
        )
        foreign = await asgi_get(
            app,
            "/api/ai/outputs",
            {**headers, "origin": "https://evil.example.com"},
            method="DELETE",
        )
        return anonymous.status, foreign.status, count(db, "summaries")

    assert run(body) == (401, 403, 2)
