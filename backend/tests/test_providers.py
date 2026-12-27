# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging

import pytest

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import start_database, transaction
from feedora.core.secrets import Secrets

BASE = "/api/providers"
KEY = "sk-live-0123456789abcdef"
OTHER_KEY = "sk-live-fedcba9876543210"


def env(tmp_path, secret=None):
    values = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    if secret is not None:
        values["FEEDORA_SECRET_KEY"] = secret
    return load_config(values)


async def send(app, asgi_get, headers, method, path, body=None):
    reply = await asgi_get(
        app,
        path,
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


async def add(app, asgi_get, headers, **body):
    status, provider = await send(app, asgi_get, headers, "POST", BASE, body)
    assert status == 201, provider
    return provider


def use(db, kind, provider_id):
    with transaction(db):
        db.execute(
            "INSERT INTO ai_models (kind, provider_id, model) VALUES (?, ?, 'm')",
            (kind, provider_id),
        )


def changed_at(db):
    row = db.execute(
        "SELECT value_json FROM settings"
        " WHERE user_id IS NULL AND key = 'secret_changed_at'"
    ).fetchone()
    return json.loads(row[0]) if row else None


def mark_changed(db):
    with transaction(db):
        db.execute(
            "INSERT INTO settings (user_id, key, value_json)"
            " VALUES (NULL, 'secret_changed_at', '\"2026-11-10T20:00:00.000000Z\"')"
        )


def test_providers_are_added_listed_by_name_changed_and_deleted(run, app, asgi_get):
    async def body(db, headers):
        ollama = await add(
            app,
            asgi_get,
            headers,
            name="  Ollama ",
            base_url=" http://192.168.1.20:11434/v1/ ",
        )
        openai = await add(
            app,
            asgi_get,
            headers,
            name="OpenAI",
            base_url="https://api.openai.com/v1",
            api_key=KEY,
        )
        _, first = await send(app, asgi_get, headers, "GET", BASE)
        renamed = await send(
            app,
            asgi_get,
            headers,
            "PATCH",
            f"{BASE}/{ollama['id']}",
            {"name": "Ollama at home", "base_url": "http://nas.lan:11434/v1"},
        )
        deleted = await send(app, asgi_get, headers, "DELETE", f"{BASE}/{openai['id']}")
        _, last = await send(app, asgi_get, headers, "GET", BASE)
        return ollama, openai, first, renamed, deleted, last

    ollama, openai, first, renamed, deleted, last = run(body)
    # Trimmed, with no trailing slash, and the key only as its last 4 characters.
    assert ollama == {
        "id": ollama["id"],
        "name": "Ollama",
        "base_url": "http://192.168.1.20:11434/v1",
        "key_last4": None,
        "needs_key": False,
        "used_by": [],
    }
    assert openai["key_last4"] == "cdef"
    assert first == [ollama, openai]
    assert renamed == (
        200,
        {**ollama, "name": "Ollama at home", "base_url": "http://nas.lan:11434/v1"},
    )
    assert deleted == (204, None)
    assert last == [renamed[1]]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "base_url": "https://api.openai.com/v1"},
        {"name": "   ", "base_url": "https://api.openai.com/v1"},
        {"name": "x" * 101, "base_url": "https://api.openai.com/v1"},
        {"base_url": "https://api.openai.com/v1"},
        {"name": "A"},
        {"name": "A", "base_url": ""},
        {"name": "A", "base_url": "ftp://api.example.com/v1"},
        {"name": "A", "base_url": "api.openai.com/v1"},
        {"name": "A", "base_url": "https:///v1"},
        {"name": "A", "base_url": "https://user:pass@api.example.com/v1"},
        {"name": "A", "base_url": "https://api.example.com/v1?key=1"},
        {"name": "A", "base_url": "https://api.example.com/v1#models"},
        {"name": "A", "base_url": "https://api.example.com:99999/v1"},
        {"name": "A", "base_url": "https://api.example.com/v 1"},
        {"name": "A", "base_url": "http://a\\b/v1"},
        {"name": "A", "base_url": "https://api.example.com/" + "v" * 2000},
        {"name": "A", "base_url": "https://api.example.com", "api_key": "a\nb"},
        {"name": "A", "base_url": "https://api.example.com", "api_key": "x" * 1001},
        {"name": "A", "base_url": "https://api.example.com", "other": 1},
    ],
)
def test_invalid_providers_are_refused(run, app, asgi_get, body):
    async def scenario(db, headers):
        reply = await send(app, asgi_get, headers, "POST", BASE, body)
        _, listed = await send(app, asgi_get, headers, "GET", BASE)
        return reply, listed

    (status, problem), listed = run(scenario)
    assert (status, problem["code"]) == (422, "validation_error")
    assert listed == []


def test_an_empty_or_missing_key_on_update_keeps_the_stored_key(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(
            app, asgi_get, headers, name="A", base_url="https://a.example", api_key=KEY
        )
        path = f"{BASE}/{provider['id']}"
        kept = [
            await send(app, asgi_get, headers, "PATCH", path, change)
            for change in ({"name": "B"}, {"api_key": ""}, {"api_key": "  "})
        ]
        replaced = await send(
            app, asgi_get, headers, "PATCH", path, {"api_key": OTHER_KEY}
        )
        stored = db.execute(
            "SELECT api_key_enc FROM providers WHERE id = ?", (provider["id"],)
        ).fetchone()[0]
        return kept, replaced, app.state.secrets.decrypt(stored)

    kept, replaced, stored = run(body)
    assert [(status, p["key_last4"]) for status, p in kept] == [(200, "cdef")] * 3
    assert replaced[1]["key_last4"] == "3210"
    assert stored == OTHER_KEY


@pytest.mark.parametrize(
    ("address", "kept"),
    [
        ("https://a.example/v2", True),
        ("HTTPS://A.example:443/v1", True),
        ("https://b.example/v1", False),
        ("http://a.example/v1", False),
        ("https://a.example:8443/v1", False),
    ],
)
def test_the_key_stays_only_with_the_server_it_was_entered_for(
    run, app, asgi_get, address, kept
):
    async def body(db, headers):
        provider = await add(
            app,
            asgi_get,
            headers,
            name="A",
            base_url="https://a.example/v1",
            api_key=KEY,
        )
        path = f"{BASE}/{provider['id']}"
        moved = await send(app, asgi_get, headers, "PATCH", path, {"base_url": address})
        [stored] = db.execute("SELECT api_key_enc FROM providers").fetchone()
        return moved, stored

    (status, moved), stored = run(body)
    assert (status, moved["base_url"]) == (200, address)
    assert moved["key_last4"] == ("cdef" if kept else None)
    assert (stored is not None) == kept


def test_a_key_that_cant_be_read_goes_with_its_server_and_its_notice(
    run, app, asgi_get
):
    async def body(db, headers):
        provider = await add(
            app, asgi_get, headers, name="A", base_url="https://a.example", api_key=KEY
        )
        other = Secrets(b"another secret of 32 characters.")
        with transaction(db):
            db.execute("UPDATE providers SET api_key_enc = ?", (other.encrypt(KEY),))
        mark_changed(db)
        path = f"{BASE}/{provider['id']}"
        change = {"base_url": "https://b.example"}
        _, moved = await send(app, asgi_get, headers, "PATCH", path, change)
        return moved["needs_key"], changed_at(db)

    assert run(body) == (False, None)


def test_a_new_server_and_its_key_can_be_saved_together(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(
            app, asgi_get, headers, name="A", base_url="https://a.example", api_key=KEY
        )
        change = {"base_url": "https://b.example", "api_key": OTHER_KEY}
        return await send(
            app, asgi_get, headers, "PATCH", f"{BASE}/{provider['id']}", change
        )

    status, moved = run(body)
    assert (status, moved["key_last4"]) == (200, "3210")


def test_clearing_the_key_removes_it(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(
            app, asgi_get, headers, name="A", base_url="https://a.example", api_key=KEY
        )
        cleared = await send(
            app, asgi_get, headers, "DELETE", f"{BASE}/{provider['id']}/key"
        )
        stored = db.execute(
            "SELECT api_key_enc FROM providers WHERE id = ?", (provider["id"],)
        ).fetchone()[0]
        return cleared, stored

    (status, provider), stored = run(body)
    assert (status, provider["key_last4"], provider["needs_key"]) == (200, None, False)
    assert stored is None


def test_the_key_is_stored_encrypted_and_never_answered_or_logged(
    run, app, asgi_get, caplog
):
    caplog.set_level(logging.DEBUG)

    async def body(db, headers):
        bodies = []
        provider = await add(
            app, asgi_get, headers, name="A", base_url="https://a.example", api_key=KEY
        )
        bodies.append(provider)
        path = f"{BASE}/{provider['id']}"
        for method, url, change in [
            ("GET", BASE, None),
            ("PATCH", path, {"api_key": OTHER_KEY}),
            # Refused, and the refusal doesn't quote it.
            ("PATCH", path, {"api_key": KEY[:5] + "\n" + KEY[5:]}),
            ("POST", BASE, {"name": "", "base_url": "x", "api_key": KEY + "\x00"}),
            ("POST", BASE, {"name": "B", "base_url": "https://b", "api_key": [KEY]}),
        ]:
            bodies.append((await send(app, asgi_get, headers, method, url, change))[1])
        stored = [row[0] for row in db.execute("SELECT api_key_enc FROM providers")]
        return bodies, stored

    bodies, stored = run(body)
    assert [b["code"] for b in bodies[3:]] == ["validation_error"] * 3
    logged = caplog.text + "".join(repr(r.__dict__) for r in caplog.records)
    for key in (KEY, OTHER_KEY, KEY[:-4], OTHER_KEY[:-4]):
        assert key not in json.dumps(bodies)
        assert key not in logged
        assert all(key.encode() not in value for value in stored)


def test_a_provider_used_by_a_model_setting_cant_be_deleted(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(app, asgi_get, headers, name="A", base_url="https://a")
        use(db, "text", provider["id"])
        one = await send(app, asgi_get, headers, "DELETE", f"{BASE}/{provider['id']}")
        use(db, "chat", provider["id"])
        two = await send(app, asgi_get, headers, "DELETE", f"{BASE}/{provider['id']}")
        use(db, "discovery", provider["id"])
        _, listed = await send(app, asgi_get, headers, "GET", BASE)
        return one, two, listed

    (one_status, one), (two_status, two), listed = run(body)
    assert (one_status, one["code"]) == (409, "provider_in_use")
    assert one["detail"] == "Text generation uses this provider: choose another first."
    assert (two_status, two["code"]) == (409, "provider_in_use")
    assert two["detail"].startswith("Text generation and Chat use this provider")
    assert [p["used_by"] for p in listed] == [["text", "chat", "discovery"]]


def test_unknown_providers_are_not_found(run, app, asgi_get):
    async def body(db, headers):
        return [
            await send(app, asgi_get, headers, method, path, change)
            for method, path, change in [
                ("PATCH", f"{BASE}/7", {"name": "A"}),
                ("DELETE", f"{BASE}/7", None),
                ("DELETE", f"{BASE}/7/key", None),
            ]
        ]

    assert [(s, p["code"]) for s, p in run(body)] == [(404, "not_found")] * 3


def test_the_routes_need_a_session_and_feedora_s_origin(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(app, asgi_get, headers, name="A", base_url="https://a")
        cookie_only = {"cookie": headers["cookie"]}
        origin_only = {"origin": headers["origin"]}
        path = f"{BASE}/{provider['id']}"
        refused = [
            await send(app, asgi_get, origin_only, "GET", BASE),
            await send(app, asgi_get, origin_only, "POST", BASE, {"name": "B"}),
            await send(
                app,
                asgi_get,
                cookie_only,
                "POST",
                BASE,
                {"name": "B", "base_url": "https://b"},
            ),
            await send(app, asgi_get, cookie_only, "PATCH", path, {"name": "C"}),
            await send(app, asgi_get, cookie_only, "DELETE", path),
            await send(app, asgi_get, cookie_only, "DELETE", f"{path}/key"),
        ]
        _, listed = await send(app, asgi_get, headers, "GET", BASE)
        return refused, listed

    refused, listed = run(body)
    assert [(s, p["code"]) for s, p in refused] == [
        (401, "not_signed_in"),
        (401, "not_signed_in"),
        *[(403, "origin_refused")] * 4,
    ]
    assert [p["name"] for p in listed] == ["A"]


def store_old_key(tmp_path):
    """A provider whose key was encrypted with a secret since replaced."""
    db = start_database(tmp_path)
    try:
        token = Secrets(b"the old secret, at least 32 chars").encrypt(KEY)
        with transaction(db.writer):
            db.writer.execute(
                "INSERT INTO providers (name, base_url, api_key_enc)"
                " VALUES ('A', 'https://a', ?)",
                (token,),
            )
    finally:
        db.close()


def started(app, sign_in, body):
    async def scenario():
        async with app.router.lifespan_context(app):
            return await body(app.state.db.writer, sign_in(app))

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    "fix",
    [
        ("PATCH", "", {"api_key": OTHER_KEY}),
        ("DELETE", "/key", None),
        ("DELETE", "", None),
    ],
)
def test_a_key_that_no_longer_decrypts_needs_entering_again(
    tmp_path, asgi_get, sign_in, fix
):
    store_old_key(tmp_path)
    app = create_app(env(tmp_path))
    method, suffix, change = fix

    async def body(db, headers):
        mark_changed(db)
        _, [before] = await send(app, asgi_get, headers, "GET", BASE)
        # Its key can't be shown, nor replaced with nothing.
        kept = await send(
            app, asgi_get, headers, "PATCH", f"{BASE}/{before['id']}", {"name": "B"}
        )
        flagged = changed_at(db)
        await send(
            app, asgi_get, headers, method, f"{BASE}/{before['id']}{suffix}", change
        )
        return before, kept, flagged, changed_at(db)

    before, (_, kept), flagged, after = started(app, sign_in, body)
    assert (before["key_last4"], before["needs_key"]) == (None, True)
    assert kept["needs_key"] is True
    assert flagged is not None
    # No stored key fails any more: the System notice goes.
    assert after is None


def test_the_notice_stays_while_another_key_still_fails(tmp_path, asgi_get, sign_in):
    store_old_key(tmp_path)
    store_old_key(tmp_path)
    app = create_app(env(tmp_path))

    async def body(db, headers):
        mark_changed(db)
        _, [first, _] = await send(app, asgi_get, headers, "GET", BASE)
        await send(
            app, asgi_get, headers, "PATCH", f"{BASE}/{first['id']}", {"api_key": KEY}
        )
        return changed_at(db)

    assert started(app, sign_in, body) is not None


def test_at_startup_the_notice_goes_once_every_key_decrypts(
    tmp_path, asgi_get, sign_in
):
    app = create_app(env(tmp_path))

    async def flag(db, headers):
        mark_changed(db)

    started(app, sign_in, flag)

    async def read(db, headers):
        return changed_at(db)

    # The same secret, and no stored key that fails.
    assert started(create_app(env(tmp_path)), lambda app: {}, read) is None


def test_at_startup_a_failing_key_keeps_the_notice(tmp_path, sign_in):
    store_old_key(tmp_path)

    async def flag(db, headers):
        mark_changed(db)

    started(create_app(env(tmp_path)), sign_in, flag)

    async def read(db, headers):
        return changed_at(db)

    assert started(create_app(env(tmp_path)), lambda app: {}, read) is not None


def test_a_secret_changed_at_this_start_keeps_the_notice_without_keys(tmp_path):
    async def read(db, headers):
        return changed_at(db)

    started(create_app(env(tmp_path)), lambda app: {}, read)
    other = "another secret of at least 32 chars"
    # Shown once even with no stored key; it goes at the next start.
    assert started(create_app(env(tmp_path, other)), lambda app: {}, read) is not None
    assert started(create_app(env(tmp_path, other)), lambda app: {}, read) is None


def test_a_new_address_forgets_the_cached_model_list(run, app, asgi_get):
    async def body(db, headers):
        provider = await add(app, asgi_get, headers, name="A", base_url="https://a/v1")
        with transaction(db):
            db.execute(
                "UPDATE providers SET models_json = '[]',"
                " models_fetched_at = '2026-11-10T20:00:00.000000Z'"
            )
        path = f"{BASE}/{provider['id']}"
        cached = []
        for change in (
            {"name": "B"},
            {"base_url": "https://a/v1/"},
            {"base_url": "https://b/v1"},
        ):
            await send(app, asgi_get, headers, "PATCH", path, change)
            cached.append(
                db.execute(
                    "SELECT models_json, models_fetched_at FROM providers"
                ).fetchone()
            )
        return cached

    kept, same, other = run(body)
    assert kept == same == ("[]", "2026-11-10T20:00:00.000000Z")
    assert other == (None, None)
