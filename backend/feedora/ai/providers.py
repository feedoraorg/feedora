# SPDX-License-Identifier: AGPL-3.0-only

"""`/api/providers`: the OpenAI-compatible services the AI features call. The key
is optional (local servers need none) and write-only: it is stored encrypted
with the instance secret and answered only as its last 4 characters. A key
encrypted with a secret since replaced can't be read: its provider then needs it
entered again."""

import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from feedora.ai.client import Client
from feedora.ai.model_list import ModelInfo
from feedora.ai.tasks.base import ModelKind
from feedora.core.db import db_time, transaction
from feedora.core.ids import RowId
from feedora.core.problems import Problem
from feedora.core.secrets import Secrets, clear_secret_change
from feedora.core.settings import AUTO_SUMMARY_JOB

router = APIRouter(prefix="/providers")

# As the dialog and the in-use error name each model setting.
SETTING_NAMES: dict[ModelKind, str] = {
    "text": "Text generation",
    "chat": "Chat",
    "speech": "Speech",
    "discovery": "Feed discovery",
}
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
MAX_URL_LENGTH = 2000
MAX_KEY_LENGTH = 1000
DEFAULT_PORTS = {"http": 80, "https": 443}
SHOWN_KEY_CHARACTERS = 4


class Provider(BaseModel):
    id: int
    name: str
    # Without a trailing slash: the client appends `/models`, `/chat/completions`.
    base_url: str
    # The key's last 4 characters, null when there is no key or it can't be read.
    key_last4: str | None
    # Its key was stored with a secret since replaced: enter it again.
    needs_key: bool
    # The model settings that use it, which keep it from being deleted.
    used_by: list[ModelKind]


def _base_url(value: str | None) -> str | None:
    """`http(s)://host[:port][/path]`, trimmed of spaces and trailing slashes. Any
    host, local ones included (architecture §11.1)."""
    if value is None:
        return None
    url = value.strip().rstrip("/")
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(f"at most {MAX_URL_LENGTH} characters")
    if any(c.isspace() or not c.isprintable() or c == "\\" for c in url):
        raise ValueError("no spaces, backslashes or control characters")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("an http:// or https:// address")
    if "?" in url or "#" in url:
        raise ValueError("no query or fragment")
    if parts.username is not None or parts.password is not None:
        raise ValueError("no user or password: the key goes in its own field")
    try:
        parts.port  # noqa: B018 - raises on an invalid port
    except ValueError:
        raise ValueError("not a valid port") from None
    if not parts.hostname:
        raise ValueError("an address with a host")
    return url


def _server(base_url: str) -> tuple[str, str | None, int | None]:
    """The scheme, host and port of a stored address, which its key is for."""
    parts = urlsplit(base_url)
    return parts.scheme, parts.hostname, parts.port or DEFAULT_PORTS.get(parts.scheme)


def _key(value: SecretStr | None) -> SecretStr | None:
    """Trimmed, None when empty. Never quoted in an error: the error is answered.
    A `ValidationError`'s own text quotes the input, so it is never logged."""
    if value is None:
        return None
    key = value.get_secret_value().strip()
    if not key:
        return None
    if not all("!" <= c <= "~" for c in key):
        raise ValueError("only visible ASCII characters")
    return SecretStr(key)


BaseUrl = Annotated[str, Field(max_length=MAX_URL_LENGTH + 100)]
Key = Annotated[SecretStr, Field(max_length=MAX_KEY_LENGTH)]


class NewProvider(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    base_url: BaseUrl
    # Optional: local servers need none.
    api_key: Key | None = None

    _check_url = field_validator("base_url")(_base_url)
    _check_key = field_validator("api_key")(_key)


class ProviderChange(BaseModel):
    """The fields to change; the others, left out, stay as they are. An empty or
    missing key keeps the stored one, unless the address moves to another server;
    `DELETE .../key` removes it."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    base_url: BaseUrl | None = None
    api_key: Key | None = None

    _check_url = field_validator("base_url")(_base_url)

    _check_key = field_validator("api_key")(_key)

    @model_validator(mode="after")
    def _no_null_name_or_url(self) -> "ProviderChange":
        for field in ("name", "base_url"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field}: null is not allowed")
        return self


@router.get("")
async def list_providers(request: Request) -> list[Provider]:
    """Every provider, by name."""
    db = request.app.state.db.reader
    ids = db.execute(
        "SELECT id FROM providers ORDER BY name COLLATE NOCASE, id"
    ).fetchall()
    return [
        _provider(db, request.app.state.secrets, provider_id) for [provider_id] in ids
    ]


@router.post("", status_code=201)
async def create(body: NewProvider, request: Request) -> Provider:
    db, secrets = request.app.state.db.writer, request.app.state.secrets
    with transaction(db):
        [provider_id] = db.execute(
            "INSERT INTO providers (name, base_url, api_key_enc) VALUES (?, ?, ?)"
            " RETURNING id",
            (body.name, body.base_url, _encrypted(secrets, body.api_key)),
        ).fetchone()
        return _provider(db, secrets, provider_id)


@router.patch("/{provider_id}")
async def change(
    provider_id: RowId, body: ProviderChange, request: Request
) -> Provider:
    """Rename, change the address, or replace the key. A key goes only to the
    server it was entered for: an address on another one drops it."""
    db, secrets = request.app.state.db.writer, request.app.state.secrets
    values = {
        "name": body.name,
        "base_url": body.base_url,
        "api_key_enc": _encrypted(secrets, body.api_key),
    }
    # Only fixed fragments are joined into the SQL; values are bound.
    changes = [f"{column} = :{column}" for column, value in values.items() if value]
    if body.base_url is not None:
        # Another address may serve other models: test it again.
        changes += [
            f"{column} = CASE WHEN base_url = :base_url THEN {column} END"
            for column in ("models_json", "models_fetched_at")
        ]
    with transaction(db):
        row = db.execute(
            "SELECT base_url FROM providers WHERE id = ?", (provider_id,)
        ).fetchone()
        if row is None:
            raise _not_found()
        moved = body.base_url is not None and _server(body.base_url) != _server(row[0])
        if moved and body.api_key is None:
            changes.append("api_key_enc = NULL")
        db.execute(
            f"UPDATE providers SET {', '.join(changes or ['id = id'])} WHERE id = :id",
            {**values, "id": provider_id},
        )
        if moved or body.api_key is not None:
            clear_secret_change(db, secrets)
        provider = _provider(db, secrets, provider_id)
    request.app.state.jobs.wake(AUTO_SUMMARY_JOB)
    return provider


@router.delete("/{provider_id}/key")
async def clear_key(provider_id: RowId, request: Request) -> Provider:
    """Remove the stored key, for a server that needs none."""
    db, secrets = request.app.state.db.writer, request.app.state.secrets
    with transaction(db):
        row = db.execute(
            "UPDATE providers SET api_key_enc = NULL WHERE id = ? RETURNING id",
            (provider_id,),
        ).fetchone()
        if row is None:
            raise _not_found()
        clear_secret_change(db, secrets)
        provider = _provider(db, secrets, provider_id)
    request.app.state.jobs.wake(AUTO_SUMMARY_JOB)
    return provider


@router.delete("/{provider_id}", status_code=204)
async def delete(provider_id: RowId, request: Request) -> Response:
    """Refused while a model setting uses it, naming the setting."""
    db, secrets = request.app.state.db.writer, request.app.state.secrets
    with transaction(db):
        used_by = _used_by(db, provider_id)
        if used_by:
            raise _in_use(used_by)
        row = db.execute(
            "DELETE FROM providers WHERE id = ? RETURNING id", (provider_id,)
        ).fetchone()
        if row is None:
            raise _not_found()
        clear_secret_change(db, secrets)
    return Response(status_code=204)


class TestResult(BaseModel):
    # How many models the provider listed.
    models: int


class Model(BaseModel):
    id: str
    # Tokens; null when the provider doesn't report it.
    context_length: int | None
    # USD per 1M input and output tokens; null when the provider doesn't report them.
    price_in: float | None
    price_out: float | None
    # What it answers with ("text", "speech", ...); null when the provider
    # doesn't say, or the list was kept before Feedora read it.
    outputs: list[str] | None = None
    # A speech model's voices, when the provider lists them.
    voices: list[str] = []
    # A reasoning model, as the provider lists it: its first estimate
    # counts more output tokens a word.
    reasoning: bool = False


class Models(BaseModel):
    # When the list was fetched, null before the first test.
    fetched_at: datetime | None
    models: list[Model]


@router.post("/{provider_id}/test")
async def test(provider_id: RowId, request: Request) -> TestResult:
    """Fetch the provider's model list and keep it for the model settings."""
    state = request.app.state
    row = state.db.reader.execute(
        "SELECT base_url, api_key_enc FROM providers WHERE id = ?", (provider_id,)
    ).fetchone()
    if row is None:
        raise _not_found()
    base_url, token = row
    key = None
    if token is not None:
        try:
            key = state.secrets.decrypt(token)
        except InvalidToken:
            raise Problem(
                409, "provider_needs_key", "Enter this provider's key again."
            ) from None
    client: Client = state.ai_client
    models = await client.models(base_url, key)
    db = state.db.writer
    with transaction(db):
        # Only for the address tested: a new one dropped the old list.
        stored = db.execute(
            "UPDATE providers SET models_json = ?, models_fetched_at = ?"
            " WHERE id = ? AND base_url = ? RETURNING id",
            (_models_json(models), db_time(datetime.now(UTC)), provider_id, base_url),
        ).fetchone()
    if stored is None:
        raise Problem(
            409, "provider_changed", "The provider changed meanwhile: test it again."
        )
    return TestResult(models=len(models))


@router.get("/{provider_id}/models")
async def list_models(provider_id: RowId, request: Request) -> Models:
    """The model list kept by the last test, by id."""
    row = request.app.state.db.reader.execute(
        "SELECT models_json, models_fetched_at FROM providers WHERE id = ?",
        (provider_id,),
    ).fetchone()
    if row is None:
        raise _not_found()
    models_json, fetched_at = row
    models = json.loads(models_json) if models_json else []
    return Models(
        fetched_at=datetime.fromisoformat(fetched_at) if fetched_at else None,
        models=[Model(**model) for model in models],
    )


def _models_json(models: list[ModelInfo]) -> str:
    return json.dumps([asdict(model) for model in models], separators=(",", ":"))


def _provider(db: sqlite3.Connection, secrets: Secrets, provider_id: int) -> Provider:
    name, base_url, token = db.execute(
        "SELECT name, base_url, api_key_enc FROM providers WHERE id = ?",
        (provider_id,),
    ).fetchone()
    key_last4, needs_key = None, False
    if token is not None:
        try:
            key = secrets.decrypt(token)
        except InvalidToken:
            needs_key = True
        else:
            key_last4 = key[-SHOWN_KEY_CHARACTERS:]
    return Provider(
        id=provider_id,
        name=name,
        base_url=base_url,
        key_last4=key_last4,
        needs_key=needs_key,
        used_by=_used_by(db, provider_id),
    )


def _used_by(db: sqlite3.Connection, provider_id: int) -> list[ModelKind]:
    kinds = {
        kind
        for [kind] in db.execute(
            "SELECT kind FROM ai_models WHERE provider_id = ?", (provider_id,)
        )
    }
    return [kind for kind in SETTING_NAMES if kind in kinds]


def _encrypted(secrets: Secrets, key: SecretStr | None) -> bytes | None:
    return None if key is None else secrets.encrypt(key.get_secret_value())


def _in_use(used_by: list[ModelKind]) -> Problem:
    names = [SETTING_NAMES[kind] for kind in used_by]
    *others, last = names
    subject = f"{', '.join(others)} and {last}" if others else last
    verb = "use" if others else "uses"
    return Problem(
        409,
        "provider_in_use",
        f"{subject} {verb} this provider: choose another first.",
    )


def _not_found() -> Problem:
    return Problem(404, "not_found", "This provider doesn't exist.")
