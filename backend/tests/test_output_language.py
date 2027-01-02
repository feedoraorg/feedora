# SPDX-License-Identifier: AGPL-3.0-only

import json
from typing import get_args

import pytest

from feedora.ai.language import INTERFACE_LANGUAGES, output_language
from feedora.ai.tasks.base import Language
from feedora.core.db import transaction
from feedora.core.settings import CatalogLanguage


async def patch(app, asgi_get, headers, body):
    reply = await asgi_get(
        app,
        "/api/settings",
        {**headers, "content-type": "application/json"},
        method="PATCH",
        content=json.dumps(body).encode(),
    )
    return reply.status, json.loads(reply.body)


def user_id(db):
    return db.execute("SELECT id FROM users").fetchone()[0]


@pytest.mark.parametrize(
    ("change", "language"),
    [
        # Until one is picked: the interface language, on Automatic as a
        # device chose it, else English.
        ({}, Language("en", "English")),
        ({"interface_language": "auto"}, Language("en", "English")),
        ({"automatic_language": "fr"}, Language("fr", "French")),
        (
            {"interface_language": "auto", "automatic_language": "fr"},
            Language("fr", "French"),
        ),
        # An explicit interface language wins over Automatic's choice.
        (
            {"interface_language": "en", "automatic_language": "fr"},
            Language("en", "English"),
        ),
        ({"interface_language": "en"}, Language("en", "English")),
        ({"interface_language": "fr"}, Language("fr", "French")),
        (
            {"interface_language": "zh-Hant"},
            Language("zh-Hant", "Traditional Chinese"),
        ),
        ({"automatic_language": "ar"}, Language("ar", "Arabic")),
        # A picked language wins over the interface's.
        (
            {
                "interface_language": "fr",
                "ai_output_language": {"tag": "pt-BR", "name": "Brazilian Portuguese"},
            },
            Language("pt-BR", "Brazilian Portuguese"),
        ),
        (
            {"interface_language": "fr", "ai_output_language": "interface"},
            Language("fr", "French"),
        ),
    ],
)
def test_the_output_language_resolves_in_order(run, app, asgi_get, change, language):
    async def body(db, headers):
        if change:
            status, _ = await patch(app, asgi_get, headers, change)
            assert status == 200
        return output_language(db, user_id(db))

    assert run(body) == language


def test_a_picked_language_is_stored_for_the_instance(run, app, asgi_get):
    picked = {"tag": "zh-Hans", "name": " Simplified Chinese "}

    async def body(db, headers):
        answer = await patch(app, asgi_get, headers, {"ai_output_language": picked})
        rows = db.execute(
            "SELECT user_id, value_json FROM settings WHERE key = 'ai_output_language'"
        ).fetchall()
        return answer, rows

    (status, settings), rows = run(body)
    stored = {"tag": "zh-Hans", "name": "Simplified Chinese"}
    assert (status, settings["ai_output_language"]) == (200, stored)
    assert [(owner, json.loads(value)) for owner, value in rows] == [(None, stored)]


@pytest.mark.parametrize(
    "value",
    [
        "auto",
        "fr",
        {"tag": "fr"},
        {"tag": "fr", "name": ""},
        {"tag": "fr", "name": "   "},
        {"tag": "fr", "name": "x" * 101},
        {"tag": "fr", "name": "Fr\tench"},
        {"tag": "FR", "name": "French"},
        {"tag": "f", "name": "French"},
        {"tag": "fr-fr", "name": "French"},
        {"tag": "zh-hans", "name": "Chinese"},
        {"tag": "fr-FR-x-private", "name": "French"},
        {"tag": "en-US-u-hc-h23", "name": "English"},
        {"tag": "fr_FR", "name": "French"},
        {"tag": "fr", "name": "French", "other": 1},
    ],
)
def test_invalid_output_languages_are_refused(run, app, asgi_get, value):
    async def body(db, headers):
        return await patch(app, asgi_get, headers, {"ai_output_language": value})

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_a_stored_language_no_longer_valid_reads_as_the_interface(run, app, asgi_get):
    async def body(db, headers):
        await patch(app, asgi_get, headers, {"interface_language": "fr"})
        with transaction(db):
            db.execute(
                "INSERT INTO settings (user_id, key, value_json)"
                " VALUES (NULL, 'ai_output_language', '{\"tag\": \"FR\"}')"
            )
        reply = await asgi_get(app, "/api/settings", headers)
        return json.loads(reply.body), output_language(db, user_id(db))

    settings, language = run(body)
    assert settings["ai_output_language"] == "interface"
    assert language == Language("fr", "French")


@pytest.mark.parametrize("value", ["auto", "eo", "FR", "fr-FR", "zh-TW", "zh", ""])
def test_automatic_language_takes_only_a_catalog_language(run, app, asgi_get, value):
    async def body(db, headers):
        return await patch(app, asgi_get, headers, {"automatic_language": value})

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_every_interface_language_has_its_name_in_the_prompts():
    assert list(INTERFACE_LANGUAGES) == list(get_args(CatalogLanguage))
