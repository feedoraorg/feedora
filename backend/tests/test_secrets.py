# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import base64
import json
import logging
import os
import stat

import pytest
from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from feedora.app import create_app
from feedora.core.config import load_config
from feedora.core.db import start_database
from feedora.core.secrets import (
    HKDF_INFO,
    SECRET_FILE_NAME,
    SecretError,
    Secrets,
    load_secret,
    start_secrets,
)

ENV_SECRET = "an environment secret of 32 chars+"


def config(tmp_path, secret: str | None = None):
    env = {
        "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
        "FEEDORA_DATA_DIR": str(tmp_path),
    }
    if secret is not None:
        env["FEEDORA_SECRET_KEY"] = secret
    return load_config(env)


def stored(db, key):
    row = db.execute(
        "SELECT value_json FROM settings WHERE user_id IS NULL AND key = ?", (key,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def start(tmp_path, secret: str | None = None) -> Secrets:
    db = start_database(tmp_path)
    try:
        return start_secrets(db.writer, load_secret(config(tmp_path, secret)))
    finally:
        db.close()


def add_provider(tmp_path, secrets: Secrets):
    """A provider whose key these secrets encrypt."""
    db = start_database(tmp_path)
    db.writer.execute(
        "INSERT INTO providers (name, base_url, api_key_enc) VALUES ('A', 'a', ?)",
        (secrets.encrypt("sk-old-key"),),
    )
    db.close()


def test_the_secret_file_is_generated_once_then_reused(tmp_path):
    secret = load_secret(config(tmp_path))
    path = tmp_path / SECRET_FILE_NAME
    assert len(base64.b64decode(path.read_text().strip(), validate=True)) == 32
    assert secret == path.read_text().strip().encode()
    assert load_secret(config(tmp_path)) == secret


def test_the_secret_file_only_its_owner_can_read(tmp_path):
    load_secret(config(tmp_path))
    mode = (tmp_path / SECRET_FILE_NAME).stat().st_mode
    assert stat.S_IMODE(mode) == 0o600


def test_the_variable_wins_and_no_file_is_written(tmp_path):
    assert load_secret(config(tmp_path, ENV_SECRET)) == ENV_SECRET.encode()
    assert not (tmp_path / SECRET_FILE_NAME).exists()


def test_a_short_secret_file_stops_startup(tmp_path):
    (tmp_path / SECRET_FILE_NAME).write_text("too short\n")
    with pytest.raises(SecretError, match="at least 32 characters"):
        load_secret(config(tmp_path))


def test_encrypt_and_decrypt_round_trip():
    secrets = Secrets(ENV_SECRET.encode())
    token = secrets.encrypt("sk-live-1234")
    assert b"sk-live" not in token
    assert secrets.decrypt(token) == "sk-live-1234"
    # Another secret derives another key.
    with pytest.raises(InvalidToken):
        Secrets(b"another secret, also 32 chars long").decrypt(token)


def test_the_key_and_the_secret_stay_out_of_repr():
    secrets = Secrets(ENV_SECRET.encode())
    assert ENV_SECRET not in repr(secrets)
    assert ENV_SECRET not in repr(config("/data", ENV_SECRET))


def test_the_check_value_is_stored_on_first_start(tmp_path):
    secrets = start(tmp_path)
    db = start_database(tmp_path)
    try:
        check = stored(db.writer, "secret_check")
        assert secrets.decrypt(check.encode())
        assert stored(db.writer, "secret_changed_at") is None
    finally:
        db.close()


def test_the_same_secret_keeps_the_check_value(tmp_path):
    start(tmp_path, ENV_SECRET)
    db = start_database(tmp_path)
    before = stored(db.writer, "secret_check")
    db.close()
    start(tmp_path, ENV_SECRET)
    db = start_database(tmp_path)
    try:
        assert stored(db.writer, "secret_check") == before
        assert stored(db.writer, "secret_changed_at") is None
    finally:
        db.close()


def test_a_changed_secret_is_detected_once(tmp_path, caplog):
    add_provider(tmp_path, start(tmp_path))
    caplog.set_level(logging.INFO)
    new = start(tmp_path, ENV_SECRET)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == [
        "Secret key changed: put the earlier one back, or enter each AI"
        " provider's key and each mail folder's address again"
    ]
    db = start_database(tmp_path)
    try:
        # Rewritten with the new secret.
        assert new.decrypt(stored(db.writer, "secret_check").encode())
        changed_at = stored(db.writer, "secret_changed_at")
        assert changed_at
    finally:
        db.close()

    caplog.clear()
    start(tmp_path, ENV_SECRET)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    db = start_database(tmp_path)
    try:
        # The flag stays until the key is entered again.
        assert stored(db.writer, "secret_changed_at") == changed_at
    finally:
        db.close()


def test_the_first_secret_put_back_reads_everything_at_once(tmp_path, caplog):
    add_provider(tmp_path, start(tmp_path))
    start(tmp_path, ENV_SECRET)
    caplog.clear()

    start(tmp_path)

    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    db = start_database(tmp_path)
    try:
        assert stored(db.writer, "secret_changed_at") is None
    finally:
        db.close()


def test_a_changed_secret_with_nothing_stored_is_no_news(tmp_path, caplog):
    start(tmp_path)
    start(tmp_path, ENV_SECRET)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_the_secret_never_reaches_a_log_line(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    start(tmp_path)
    start(tmp_path, ENV_SECRET)
    secret = (tmp_path / SECRET_FILE_NAME).read_text().strip()
    text = caplog.text + "".join(repr(r.__dict__) for r in caplog.records)
    for value in (secret.encode(), ENV_SECRET.encode()):
        key = HKDF(algorithm=SHA256(), length=32, salt=None, info=HKDF_INFO).derive(
            value
        )
        assert value.decode() not in text
        for form in (key.hex(), base64.urlsafe_b64encode(key).decode()):
            assert form not in text


def test_the_app_starts_with_its_secrets(tmp_path):
    app = create_app(config(tmp_path))

    async def started():
        async with app.router.lifespan_context(app):
            secrets = app.state.secrets
            assert secrets.decrypt(secrets.encrypt("key")) == "key"

    asyncio.run(started())
    assert (tmp_path / SECRET_FILE_NAME).exists()


@pytest.mark.parametrize("changed", [False, True])
def test_status_tells_when_the_secret_changed(tmp_path, asgi_get, sign_in, changed):
    add_provider(tmp_path, start(tmp_path))
    app = create_app(config(tmp_path, ENV_SECRET if changed else None))

    async def status():
        async with app.router.lifespan_context(app):
            reply = await asgi_get(app, "/api/status", sign_in(app))
            return json.loads(reply.body)["secret_changed_at"]

    assert (asyncio.run(status()) is not None) == changed


def test_a_data_dir_that_cant_be_written_stops_startup(tmp_path, monkeypatch):
    def refuse(source, target):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "link", refuse)
    with pytest.raises(SecretError, match="can't be written"):
        load_secret(config(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_a_secret_file_another_process_wrote_first_is_used(tmp_path, monkeypatch):
    path = tmp_path / SECRET_FILE_NAME
    theirs = "written by another process, 32+ chars"
    real_link = os.link

    def link_after_them(source, target):
        path.write_text(theirs)
        real_link(source, target)

    monkeypatch.setattr(os, "link", link_after_them)
    assert load_secret(config(tmp_path)) == theirs.encode()
    assert [p.name for p in tmp_path.iterdir()] == [SECRET_FILE_NAME]


def test_a_secret_file_not_in_ascii_stops_startup_without_showing_it(tmp_path):
    (tmp_path / SECRET_FILE_NAME).write_bytes("é".encode() * 40)
    with pytest.raises(SecretError, match="only ASCII") as e:
        load_secret(config(tmp_path))
    assert "\\xc3" not in str(e.value) and "0xc3" not in str(e.value)


def test_the_file_content_moved_into_the_variable_keeps_the_key(tmp_path, caplog):
    start(tmp_path)
    content = (tmp_path / SECRET_FILE_NAME).read_text()
    (tmp_path / SECRET_FILE_NAME).unlink()
    caplog.set_level(logging.WARNING)
    # As pasted, with its line break.
    start(tmp_path, content)
    assert not caplog.records


@pytest.mark.parametrize("readable", [True, False])
def test_a_damaged_check_value_is_replaced(tmp_path, readable):
    """What is stored tells whether the secret changed."""
    secrets = start(tmp_path)
    add_provider(tmp_path, secrets if readable else Secrets(ENV_SECRET.encode()))
    db = start_database(tmp_path)
    db.writer.execute(
        "UPDATE settings SET value_json = '\"damaged\"' WHERE key = 'secret_check'"
    )
    db.close()
    start(tmp_path)
    db = start_database(tmp_path)
    try:
        assert secrets.decrypt(stored(db.writer, "secret_check").encode())
        assert (stored(db.writer, "secret_changed_at") is None) == readable
    finally:
        db.close()


def test_startup_stops_on_an_unusable_secret_and_closes_the_database(
    tmp_path, app, caplog
):
    (tmp_path / SECRET_FILE_NAME).write_text("short")

    async def run():
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(SecretError, match="at least"):
        asyncio.run(run())
    [record] = [r for r in caplog.records if r.levelname == "CRITICAL"]
    assert record.getMessage() == "Secret key not usable, Feedora stops"
    # Closed: the WAL was folded back into the database file.
    assert not (tmp_path / "feedora.db-wal").exists()
