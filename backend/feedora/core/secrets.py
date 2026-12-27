# SPDX-License-Identifier: AGPL-3.0-only

"""The instance secret, which encrypts the AI provider keys and the mail folders'
passwords stored in the database.

The secret is `FEEDORA_SECRET_KEY`, or else `/data/secret.key`, generated on
first start. HKDF-SHA256 derives a Fernet key from it. An encrypted check value
in the settings tells at startup whether the secret changed since they were
stored: they can then no longer be read and must be entered again. Neither the
secret nor the derived key is ever logged.
"""

import base64
import json
import logging
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_bytes

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from feedora.core.config import SECRET_MIN_LENGTH, Config
from feedora.core.db import db_time, transaction
from feedora.core.stored import forget, store, stored_json

log = logging.getLogger(__name__)

SECRET_FILE_NAME = "secret.key"
# Random bytes in a generated secret, written as base64 so they can be moved
# into FEEDORA_SECRET_KEY.
GENERATED_BYTES = 32
# Instance settings: the encrypted check value, and when a changed secret was
# found, which stays until what it encrypted is entered again.
CHECK_KEY = "secret_check"
CHANGED_KEY = "secret_changed_at"
CHECK_VALUE = "feedora"
# Binds the derived key to its one use, what the database keeps encrypted.
HKDF_INFO = b"feedora api keys"


class SecretError(Exception):
    """The secret file can't be read or is too short."""


class Secrets:
    """Encrypts and decrypts with the key derived from the instance secret."""

    def __init__(self, secret: bytes) -> None:
        key = HKDF(algorithm=SHA256(), length=32, salt=None, info=HKDF_INFO).derive(
            secret
        )
        self._fernet = Fernet(base64.urlsafe_b64encode(key))

    def __repr__(self) -> str:
        return "Secrets()"

    def encrypt(self, text: str) -> bytes:
        return self._fernet.encrypt(text.encode())

    def decrypt(self, token: bytes) -> str:
        """Raises `InvalidToken` if `token` was encrypted with another secret."""
        return self._fernet.decrypt(token).decode()


def load_secret(config: Config) -> bytes:
    """`FEEDORA_SECRET_KEY`, else the content of `secret.key`, generated if missing."""
    if config.secret_key is not None:
        # As the environment passed it, even when not valid UTF-8.
        return config.secret_key.encode("utf-8", "surrogateescape")
    path = config.data_dir / SECRET_FILE_NAME
    if not path.exists():
        try:
            created = _generate(path)
        except OSError as e:
            raise SecretError(f"{path} can't be written: {e}") from e
        if created:
            log.info(
                "Generated the secret key; its content can move into"
                " FEEDORA_SECRET_KEY",
                extra={"fields": {"path": path}},
            )
    try:
        secret = path.read_text(encoding="ascii").strip()
    except UnicodeDecodeError:
        # Not the error's text: it quotes a byte of the secret.
        raise SecretError(f"{path} must hold only ASCII characters") from None
    except OSError as e:
        raise SecretError(f"{path} can't be read: {e}") from e
    if len(secret) < SECRET_MIN_LENGTH:
        # Never its content: the message goes to the log.
        raise SecretError(
            f"{path} must hold at least {SECRET_MIN_LENGTH} characters, "
            f"it holds {len(secret)}; delete it to generate a new one"
        )
    return secret.encode()


def _generate(path: Path) -> bool:
    """Write a new secret to `path`, whole or not at all. False if another
    process wrote one first."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    # Created with its final mode, so the secret is never readable by others.
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(base64.b64encode(token_bytes(GENERATED_BYTES)).decode() + "\n")
            file.flush()
            os.fsync(file.fileno())
        # Unlike a rename, a link never replaces a file already there.
        os.link(temporary, path)
    except FileExistsError:
        return False
    finally:
        temporary.unlink(missing_ok=True)
    return True


def start_secrets(
    db: sqlite3.Connection, config: Config, now: datetime | None = None
) -> Secrets:
    """Load the secret and check it against the stored check value, on the writer
    connection. A changed secret is logged once, flagged for the System page and
    the providers, and the check value rewritten with the new secret."""
    secrets = Secrets(load_secret(config))
    check = stored_json(db, CHECK_KEY)
    if check is not None and _decrypts(secrets, check):
        # A change found at an earlier start, whose keys may all be readable now.
        with transaction(db):
            clear_secret_change(db, secrets)
        return secrets
    with transaction(db):
        if check is not None:
            log.warning(
                "Secret key changed: enter each AI provider's key and each mail"
                " folder's address again"
            )
            store(db, CHANGED_KEY, db_time(now or datetime.now(UTC)))
        store(db, CHECK_KEY, secrets.encrypt(CHECK_VALUE).decode())
    return secrets


def _decrypts(secrets: Secrets, value_json: str) -> bool:
    try:
        check = json.loads(value_json)
        return isinstance(check, str) and secrets.decrypt(check.encode()) == CHECK_VALUE
    except (ValueError, InvalidToken):
        return False


def clear_secret_change(db: sqlite3.Connection, secrets: Secrets) -> None:
    """Forget a changed secret once every stored provider key and mail password
    decrypts, in the caller's transaction. Run at startup and after each change
    of one."""
    tokens = db.execute(
        "SELECT api_key_enc FROM providers WHERE api_key_enc IS NOT NULL"
        " UNION ALL"
        " SELECT password_enc FROM sources WHERE password_enc IS NOT NULL"
    )
    for [token] in tokens:
        try:
            secrets.decrypt(token)
        except InvalidToken:
            return
    forget(db, CHANGED_KEY)


def secret_changed_at(db: sqlite3.Connection) -> datetime | None:
    """When a changed secret was found, None if all it encrypted can be read."""
    changed = stored_json(db, CHANGED_KEY)
    if changed is None:
        return None
    try:
        return datetime.fromisoformat(json.loads(changed))
    except (TypeError, ValueError):
        # Not a time, which only a hand edit can store: still changed.
        return datetime.fromtimestamp(0, UTC)
