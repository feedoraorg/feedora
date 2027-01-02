# SPDX-License-Identifier: AGPL-3.0-only

"""The lists the app makes of the articles it keeps (the frontend's
features/offline/lists.ts) are the server's, and so are the changes it makes of
them: this writes what the server answers for a set of articles to a file,
which the frontend's tests compare theirs with. After a change of the lists or
of the states, run it with WRITE=1."""

import json
import os
from datetime import timedelta
from pathlib import Path

from articles import NOW, add_item, add_source, set_state
from json_requests import send

from feedora.core.db import db_time

FILE = Path(__file__).parent / "fixtures/offline_lists.json"
QUERIES = [
    *(
        f"view={view}{unread}&order={order}"
        for view in (
            "stream",
            "source&id=1",
            "source&id=3",
            "category&id=1",
            "topic&id=1",
        )
        for unread in ("", "&unread=true")
        for order in ("newest", "oldest", "top")
    ),
    "view=starred",
    "view=picked",
]
# Changes in the order made, of stories (65, 66, 70 and 71 minus one; 60 and 61
# are two) and of articles alone.
CHANGES = [
    (70, {"read": True, "read_via": "open"}),
    (70, {"read": False}),
    (61, {"read": True}),
    (60, {"starred": False}),
    (59, {"starred": True}),
    (59, {"starred": False}),
    (58, {"starred": True}),
    (57, {"picked": True}),
    (54, {"picked": False}),
    (53, {"feedback": -1}),
    (52, {"feedback": 1}),
    (52, {"feedback": None}),
    (50, {"read": True, "read_via": "bulk"}),
    (51, {"read": True, "read_via": "bulk"}),
    (51, {"read": False}),
    (48, {"read": False}),
    (43, {"read": True, "read_via": "open"}),
    (42, {"read": True, "read_via": "bulk"}),
    (42, {"read": False}),
    (34, {"feedback": -1}),
    (34, {"feedback": None, "read": False}),
    (33, {"read": True, "starred": True}),
]


def fill(db):
    """70 articles of three sources, one of them out of Stream: stories whose
    first article is elsewhere, read, or the best ranked or not, equal dates,
    scores that are whole numbers or missing."""
    sources = [add_source(db, name) for name in ("One", "Two", "Three")]
    db.execute("INSERT INTO categories (id, name, created_at) VALUES (1, 'News', '')")
    db.execute("UPDATE sources SET category_id = 1 WHERE id != 2")
    db.execute("UPDATE sources SET in_stream = 0 WHERE id = 3")
    db.execute(
        "INSERT INTO topics (id, user_id, name, description, keywords, threshold)"
        " VALUES (1, 1, 'Chips', '', '[]', 0.5)"
    )
    for n in range(1, 71):
        # By threes at the same time.
        seen = NOW + timedelta(minutes=n // 3)
        item = add_item(db, sources[n % 7 % 3], n, seen=seen)
        assert item == n
        set_state(
            db,
            item,
            read_at=NOW if n % 4 == 0 else None,
            starred_at=NOW + timedelta(minutes=n * 7 % 20) if n % 5 == 0 else None,
        )
        if n % 6 == 0:
            db.execute(
                "UPDATE item_state SET picked_at = ? WHERE item_id = ?",
                (db_time(NOW + timedelta(minutes=-n)), n),
            )
        if n % 3:
            db.execute(
                "INSERT INTO item_scores (user_id, item_id, score, first_score,"
                " model_version) VALUES (1, ?1, ?2, ?2, 1)",
                (n, n * 13 % 10 / 5),
            )
        if n % 2:
            db.execute(
                "INSERT INTO item_topics (item_id, topic_id, source)"
                " VALUES (?, 1, 'user')",
                (n,),
            )
        # Alone, or in the story of an article a few before; one in 11 waits.
        if n % 11:
            story = n - 5 if n % 9 in (6, 7) else n
            db.execute(
                "UPDATE items SET cluster_id ="
                " (SELECT coalesce(cluster_id, id) FROM items WHERE id = ?)"
                " WHERE id = ?",
                (story, n),
            )


def test_the_apps_lists_are_checked_against_these(run, app, asgi_get):
    async def body(db, headers):
        fill(db)

        async def ask(path):
            status, answer = await send(app, asgi_get, headers, "GET", path)
            assert status == 200, answer
            return answer

        kept = await ask("/api/offline")
        sources = await ask("/api/sources")
        lists = {}
        for query in QUERIES:
            pages, cursor = [], ""
            while cursor is not None:
                page = await ask(f"/api/items?{query}{cursor and '&cursor=' + cursor}")
                cursor = page["next_cursor"]
                pages.append({"ids": [row["id"] for row in page["items"]]})
                pages[-1]["next_cursor"] = cursor
            around = {}
            for item in (1, 20, 41, 70):
                found = await ask(f"/api/items/{item}/neighbors?{query}")
                around[item] = [
                    found[side] and found[side]["id"] for side in ("previous", "next")
                ]
            lists[query] = {"pages": pages, "neighbors": around}
        rows = [
            {key: value for key, value in row.items() if key not in ("url", "version")}
            for row in kept["items"]
        ]
        before = (await ask("/api/status"))["unread"]
        answers = []
        for n, (item, state) in enumerate(CHANGES):
            change = {
                "id": f"00000000-0000-4000-8000-{n:012}",
                "item_id": item,
                "first_seen_at": next(
                    row["first_seen_at"] for row in rows if row["id"] == item
                ),
                "seconds_ago": 0,
                "state": state,
            }
            status, answer = await send(
                app,
                asgi_get,
                headers,
                "POST",
                "/api/offline/changes",
                {"changes": [change]},
            )
            assert status == 200, answer
            [state] = answer["states"]
            del state["picked_at"]
            answers.append(state)
        states = ("read", "starred", "picked", "feedback")
        after = (await ask("/api/offline"))["items"]
        shown = ("id", "in_stream", "category_id")
        return {
            "rows": rows,
            "sources": [{key: source[key] for key in shown} for source in sources],
            "lists": lists,
            "changes": [
                {"item_id": item, "state": state, "answer": answer}
                for (item, state), answer in zip(CHANGES, answers, strict=True)
            ],
            "changed": {row["id"]: [row[key] for key in states] for row in after},
            "unread": [before, (await ask("/api/status"))["unread"]],
        }

    made = json.dumps(run(body), separators=(",", ":")) + "\n"
    if os.environ.get("WRITE"):
        FILE.write_text(made)
    assert FILE.read_text() == made, "run this test with WRITE=1"
