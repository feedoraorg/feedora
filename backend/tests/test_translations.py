# SPDX-License-Identifier: AGPL-3.0-only

import json

import httpx2
from articles import set_text
from test_summaries import chunks, events, set_up

from feedora.ai import translations
from feedora.ai.translations import Run, checked, runs

CODE = "```\nprint('Absatz')\n\nexit()\n```"
TEXT = (
    "Erster Absatz mit [Link](https://example.com/a).\n\n"
    "Zweiter Absatz.\n\n"
    f"{CODE}\n"
    "![Bild](https://example.com/b.png)\n\n"
    "Letzter Absatz."
)
FRENCH = {"tag": "fr", "name": "French"}


def translating(seen=None, change=lambda text: text, fail_at=None):
    """A provider that translates each batch's text by swapping German words
    for French ones, after `change`; the call number `fail_at` fails."""

    def handler(request):
        body = json.loads(request.content)
        if seen is not None:
            seen.append(body["messages"][0]["content"])
        if fail_at is not None and len(seen or []) == fail_at:
            return httpx2.Response(500, json={"error": {"message": "down"}})
        inside = body["messages"][0]["content"].split("<article>\n", 1)[1]
        text = inside.split("\n</article>", 1)[0]
        for german, french in (
            ("Titel", "Titre"),
            ("Erster", "Premier"),
            ("Zweiter", "Deuxième"),
            ("Letzter", "Dernier"),
            ("Absatz", "paragraphe"),
        ):
            text = text.replace(german, french)
        return httpx2.Response(
            200,
            content=chunks(
                change(text), {"prompt_tokens": 100, "completion_tokens": 40}
            ),
            headers={"Content-Type": "text/event-stream"},
        )

    return handler


def prepared(app, handler, text=TEXT, **kwargs):
    item = set_up(app, handler, **kwargs)
    db = app.state.db.writer
    db.execute("UPDATE items SET title = 'Der Titel' WHERE id = ?", (item,))
    set_text(db, item, text)
    return item


async def translate(app, asgi_get, headers, item, asked=None):
    reply = await asgi_get(
        app,
        f"/api/items/{item}/translation",
        {**headers, "content-type": "application/json"},
        method="POST",
        content=json.dumps(asked).encode() if asked else b"",
    )
    if reply.headers["content-type"].startswith("text/event-stream"):
        return reply.status, events(reply.body)
    return reply.status, json.loads(reply.body)


def stored(db):
    return db.execute(
        "SELECT item_id, lang, title, text, model, length(prompt_hash), text_hash"
        " FROM translations"
    ).fetchall()


def test_the_text_splits_into_runs_that_join_back_into_it():
    found = runs(TEXT)
    assert "\n".join(run.source for run in found) == TEXT
    assert found == [
        Run(
            "Erster Absatz mit [Link](https://example.com/a).\n\nZweiter Absatz.",
            True,
        ),
        Run(f"\n{CODE}\n![Bild](https://example.com/b.png)\n", False),
        Run("Letzter Absatz.", True),
    ]


def test_a_code_block_with_blank_lines_or_left_open_is_one_kept_run():
    assert runs("Text.\n```\na\n\nb") == [Run("Text.", True), Run("```\na\n\nb", False)]
    assert runs("~~~~\n```\n~~~~\nAfter.") == [
        Run("~~~~\n```\n~~~~", False),
        Run("After.", True),
    ]


def test_blocks_of_links_and_list_marks_alone_are_kept():
    text = "- [One](https://a)\n- [Two](https://b)\n\n<https://c>\n\nWords."
    assert runs(text) == [
        Run("- [One](https://a)\n- [Two](https://b)\n\n<https://c>\n", False),
        Run("Words.", True),
    ]


def test_batches_end_at_their_size_with_the_blank_lines_between_kept(monkeypatch):
    monkeypatch.setattr(translations, "BATCH_TOKENS", 5)
    text = "A first paragraph.\n\nA second paragraph.\n\nThird."
    found = runs(text)
    assert [run.translated for run in found] == [True, False, True, False, True]
    assert "\n".join(run.source for run in found) == text


def test_an_answer_that_changes_an_address_keeps_the_source():
    source = "See [this](https://a.example/x) and <https://b.example>."
    same = "Voir [ceci](https://a.example/x) et <https://b.example>."
    assert checked(source, same, first=False) == (None, same)
    for changed in (
        "Voir ceci et <https://b.example>.",
        "Voir [ceci](https://a.example/y) et <https://b.example>.",
        same + " ![x][r]\n\n[r]: https://evil.example/t.png",
        same + " https://evil.example/login",
        same + " www.evil.example",
        same + " <HTTPS://evil.example>",
        same + " <x@evil.example>",
    ):
        assert checked(source, changed, first=False) == (None, source), changed


def test_the_first_batch_needs_its_title_as_one_more_heading():
    source = "# Kapitel\n\nText."
    answer = "# Titre\n\n# Chapitre\n\nTexte."
    assert checked(source, answer, first=True) == ("Titre", "# Chapitre\n\nTexte.")
    # The title left out, written as another heading or plain: as written.
    for answer in ("# Chapitre\n\nTexte.", "## Titre\n\n# Chapitre", "Titre"):
        assert checked(source, answer, first=True) == (None, source)
    # A title alone, for an article of code.
    assert checked("", "# Titre", first=True) == ("Titre", "")


def test_a_batch_that_starts_indented_keeps_its_indent():
    assert checked("  - Punkt", "- Point", first=False) == (None, "  - Point")


def test_inline_code_opens_no_fence_and_indented_code_is_kept():
    text = "```inline``` ist ein Wort.\n\nAbsatz.\n\n    code()\n    more()"
    assert runs(text) == [
        Run("```inline``` ist ein Wort.\n\nAbsatz.", True),
        Run("\n    code()\n    more()", False),
    ]
    # An indented list item is translated; a fence indented 4 spaces closes
    # nothing.
    assert runs("    - Punkt") == [Run("    - Punkt", True)]
    assert runs("```\n    ```\nx\n```\nNach.") == [
        Run("```\n    ```\nx\n```", False),
        Run("Nach.", True),
    ]


def test_a_translation_streams_batch_by_batch_and_is_stored(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        item = prepared(app, translating(seen), price_in=1.0, price_out=2.0)
        status, answer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH}
        )
        article = await asgi_get(app, f"/api/items/{item}", headers)
        usage = db.execute("SELECT task, item_id FROM llm_usage").fetchall()
        return item, status, answer, json.loads(article.body), stored(db), usage

    item, status, answer, article, rows, usage = run(body)
    assert status == 200
    parts = [data for event, data in answer if event == "part"]
    assert [part["index"] for part in parts] == [0, 1, 2]
    assert parts[0]["title"] == "Der Titre"
    assert parts[1]["text"] == f"\n{CODE}\n![Bild](https://example.com/b.png)\n"
    text = "\n".join(part["text"] for part in parts).strip()
    assert text == (
        "Premier paragraphe mit [Link](https://example.com/a).\n\n"
        "Deuxième paragraphe.\n\n"
        f"{CODE}\n![Bild](https://example.com/b.png)\n\n"
        "Dernier paragraphe."
    )
    assert any(event == "delta" for event, _ in answer)
    event, done = answer[-1]
    assert event == "done"
    assert (done["tokens_in"], done["tokens_out"]) == (200, 80)
    assert done["cost"] == 2 * (100 * 1.0 + 40 * 2.0) / 1_000_000
    translation = {
        "lang": "fr",
        "title": "Der Titre",
        "text": text,
        "model": "gpt-4.1-mini",
        "text_changed": False,
    }
    assert {k: done["translation"][k] for k in translation} == translation
    [shown] = article["translations"]
    assert {k: shown[k] for k in translation} == translation
    assert rows[0][:5] == (item, "fr", "Der Titre", text, "gpt-4.1-mini")
    assert rows[0][5] == 12 and rows[0][6]
    assert usage == [("translation", item), ("translation", item)]
    # Two batches, the title in the first, the code never sent.
    assert len(seen) == 2
    assert (
        "# Der Titel\n\nErster Absatz" in seen[0]
        and "Translate the text into French" in seen[0]
    )
    assert "Titel" not in seen[1] and "Letzter Absatz." in seen[1]
    assert all("print(" not in prompt for prompt in seen)


def test_the_target_is_the_output_language_when_none_is_asked(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        item = prepared(app, translating(seen))
        status, answer = await translate(app, asgi_get, headers, item)
        return status, answer, stored(db)

    status, answer, rows = run(body)
    assert status == 200 and answer[-1][0] == "done"
    assert rows[0][1] == "en"
    assert "Translate the text into English (en)" in seen[0]


def test_translating_again_replaces_it_and_the_text_change_is_flagged(
    app, run, asgi_get
):
    async def body(db, headers):
        item = prepared(app, translating())
        await translate(app, asgi_get, headers, item, {"language": FRENCH})
        await translate(app, asgi_get, headers, item, {"language": FRENCH})
        await translate(app, asgi_get, headers, item)
        set_text(db, item, "Neuer Text.")
        article = await asgi_get(app, f"/api/items/{item}", headers)
        return [row[1] for row in stored(db)], json.loads(article.body)

    langs, article = run(body)
    assert sorted(langs) == ["en", "fr"]
    assert [t["text_changed"] for t in article["translations"]] == [True, True]


def test_a_failed_batch_ends_the_stream_and_stores_nothing(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        item = prepared(app, translating(seen, fail_at=2))
        status, answer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH}
        )
        return status, answer, stored(db)

    status, answer, rows = run(body)
    assert status == 200
    assert [event for event, _ in answer if event != "delta"] == [
        "part",
        "part",
        "error",
    ]
    assert rows == []


def test_an_article_of_code_alone_translates_its_title(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating(), text=CODE)
        status, answer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH}
        )
        return status, answer[-1][0], stored(db)

    status, last, rows = run(body)
    assert (status, last) == (200, "done")
    assert rows[0][2:4] == ("Der Titre", CODE)


def test_an_article_without_text_or_missing_is_a_problem(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating(), text="")
        empty = await translate(app, asgi_get, headers, item)
        missing = await translate(app, asgi_get, headers, 999)
        return empty, missing

    (status, problem), (missing, _) = run(body)
    assert (status, problem["code"]) == (409, "no_text")
    assert missing == 404


def test_a_long_translation_asks_first_then_runs_when_confirmed(app, run, asgi_get):
    long = "\n\n".join(f"Absatz {n} " + "Wort " * 100 for n in range(400))

    async def body(db, headers):
        item = prepared(
            app, translating(), text=long, price_in=1.0, max_tokens=1_000_000
        )
        asked = await translate(app, asgi_get, headers, item, {"language": FRENCH})
        rows = stored(db)
        confirmed = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "confirmed": True}
        )
        return asked, rows, confirmed, stored(db)

    (_, asked), before, (_, confirmed), after = run(body)
    [(event, size)] = asked
    assert event == "confirm" and size["tokens"] > 50_000
    assert size["cost"] == size["tokens"] / 1_000_000
    assert before == []
    assert confirmed[-1][0] == "done" and len(after) == 1


def test_a_batch_too_big_for_the_model_s_limit_is_refused(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating(), text="Wort " * 3_000, max_tokens=4_000)
        return await translate(app, asgi_get, headers, item)

    status, problem = run(body)
    assert (status, problem["code"]) == (409, "ai_limit_too_small")


async def runs_of(app, asgi_get, headers, item):
    reply = await asgi_get(app, f"/api/items/{item}/translation/runs", headers)
    return reply.status, json.loads(reply.body)


def on_device(given, change=lambda text: text.replace("Absatz", "paragraphe")):
    """What a device sends for the runs `given`: each translated run changed
    by `change`, the title translated."""
    return {
        "text_hash": given["text_hash"],
        "title": "Le Titre",
        "runs": [
            change(run["text"]) if run["translated"] else None for run in given["runs"]
        ],
    }


def test_the_runs_a_device_translates_are_the_provider_s(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating())
        return await runs_of(app, asgi_get, headers, item), await runs_of(
            app, asgi_get, headers, 999
        )

    (status, given), (missing, _) = run(body)
    assert status == 200 and missing == 404
    assert given["title"] == "Der Titel" and given["text_hash"]
    assert given["runs"] == [
        {"text": run.source, "translated": run.translated} for run in runs(TEXT)
    ]


def test_a_device_translation_is_stored_without_a_call(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        item = prepared(app, translating(seen))
        _, given = await runs_of(app, asgi_get, headers, item)
        status, answer = await translate(
            app,
            asgi_get,
            headers,
            item,
            {"language": FRENCH, "device": on_device(given)},
        )
        usage = db.execute("SELECT count(*) FROM llm_usage").fetchone()
        acted = db.execute("SELECT ai_action_at FROM item_state").fetchone()
        return item, status, answer, stored(db), usage, acted

    item, status, answer, rows, usage, acted = run(body)
    assert status == 200 and seen == [] and usage == (0,) and acted[0]
    parts = [data for event, data in answer if event == "part"]
    assert [part["index"] for part in parts] == [0, 1, 2]
    assert parts[0]["title"] == "Le Titre"
    text = "\n".join(part["text"] for part in parts)
    event, done = answer[-1]
    assert event == "done"
    assert (done["tokens_in"], done["tokens_out"], done["cost"]) == (0, 0, 0)
    assert done["translation"]["model"] == "device"
    assert rows == [(item, "fr", "Le Titre", text, "device", 0, rows[0][6])]
    assert "Erster paragraphe mit [Link](https://example.com/a)." in text
    assert CODE in text


def test_a_device_run_that_loses_an_address_goes_to_the_provider(app, run, asgi_get):
    seen = []

    def lose(text):
        return text.replace("[Link](https://example.com/a)", "Link")

    async def body(db, headers):
        item = prepared(app, translating(seen))
        _, given = await runs_of(app, asgi_get, headers, item)
        device = on_device(given, lose)
        device["runs"][2] = None
        status, answer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "device": device}
        )
        return status, answer, stored(db)

    status, answer, rows = run(body)
    assert status == 200
    parts = [data for event, data in answer if event == "part"]
    # Both runs from the provider, without the title, which the device gave.
    assert len(seen) == 2 and all("Titel" not in prompt for prompt in seen)
    assert parts[0]["title"] == "Le Titre"
    assert parts[0]["text"].startswith("Premier paragraphe mit [Link](https")
    assert parts[2]["text"] == "Dernier paragraphe."
    assert answer[-1][1]["tokens_in"] == 200
    assert rows[0][4] == "gpt-4.1-mini" and rows[0][5] == 12


def test_a_long_rest_of_a_device_translation_asks_first(app, run, asgi_get):
    seen = []

    async def body(db, headers):
        text = "\n\n".join(f"Absatz {n} " + "Wort " * 800 for n in range(48))
        item = prepared(app, translating(seen), text=text, price_in=1, price_out=4)
        _, given = await runs_of(app, asgi_get, headers, item)
        whole = on_device(given)
        # The browser's translator stopped after the first paragraph.
        device = {**whole, "runs": whole["runs"][:1] + [None] * 94}
        asking = {"language": FRENCH, "device": device}
        _, asked = await translate(app, asgi_get, headers, item, asking)
        unsent, before = len(seen), stored(db)
        _, answer = await translate(
            app, asgi_get, headers, item, {**asking, "confirmed": True}
        )
        sent = len(seen)
        # Nothing left to the provider: nothing to ask.
        _, free = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "device": whole}
        )
        return asked, unsent, before, answer, sent, free, len(seen)

    asked, unsent, before, answer, sent, free, after = run(body)
    [(event, size)] = asked
    assert event == "confirm" and size["tokens"] > 50_000
    assert size["cost"] == size["tokens"] / 1_000_000
    assert (unsent, before) == (0, [])
    assert answer[-1][0] == free[-1][0] == "done"
    assert answer[0][1]["text"].startswith("paragraphe 0 ")
    assert sent == after == 47


def test_without_a_text_model_a_failing_device_run_stays_as_written(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating())
        db.execute("DELETE FROM ai_models")
        _, given = await runs_of(app, asgi_get, headers, item)
        device = on_device(given)
        device["runs"][0] = None
        status, answer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "device": device}
        )
        return status, answer, stored(db)

    status, answer, rows = run(body)
    assert status == 200 and answer[-1][0] == "done"
    assert rows[0][3].startswith("Erster Absatz mit [Link]")
    assert rows[0][3].endswith("Letzter paragraphe.")
    assert rows[0][4] == "device"


def test_a_device_translation_of_changed_text_is_refused(app, run, asgi_get):
    async def body(db, headers):
        item = prepared(app, translating())
        _, given = await runs_of(app, asgi_get, headers, item)
        device = on_device(given)
        set_text(db, item, "Neuer Text.")
        changed = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "device": device}
        )
        _, given = await runs_of(app, asgi_get, headers, item)
        device = on_device(given)
        device["runs"].append(None)
        longer = await translate(
            app, asgi_get, headers, item, {"language": FRENCH, "device": device}
        )
        return changed, longer, stored(db)

    (status, problem), (longer, again), rows = run(body)
    assert (status, problem["code"]) == (409, "text_changed")
    assert (longer, again["code"]) == (409, "text_changed")
    assert rows == []
