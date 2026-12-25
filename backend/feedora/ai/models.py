"""`/api/ai/models`: the model settings of the AI tasks, one row each in
`ai_models`. Text generation does the background writing; Chat may use a
stronger model, and with no provider it is the same as Text generation.
Speech speaks audio digests in its voice; its input price is per 1M
characters. On OpenRouter, every setting but Speech may pick a routing mode:
Nitro or Floor, sent as the model's suffix. Feed discovery reads a page once
to write the rules that find its articles; like Chat it may use a stronger
model, and with no provider it is the same as Text generation."""

import json
import sqlite3
from typing import Annotated, Any, Literal

import httpx2
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from feedora import prompts
from feedora.ai.client import Target
from feedora.ai.secrets import Secrets
from feedora.ai.tasks import Language, ModelKind, PromptOptions
from feedora.core.db import transaction
from feedora.core.ids import MAX_ID
from feedora.core.problems import Problem
from feedora.core.settings import AUTO_SUMMARY_JOB

router = APIRouter(prefix="/ai/models")

PREVIEW_SENTENCE = prompts.part("speech", "preview")
"""What Speech's Preview says: about $0.002 at ElevenLabs' price."""

DEFAULT_MAX_INPUT_TOKENS = 32_000
"""The limit when the provider's model list gives no context length."""
MIN_MAX_INPUT_TOKENS = 4_000
"""The lowest limit typed in: the longest built-in answer (2,000 tokens) and
the instructions, with room left for an article. A model list's smaller context
length is still taken, since it is the model's real limit."""
MAX_EXTRA_JSON_BYTES = 10_000
RESERVED_KEYS: dict[ModelKind, frozenset[str]] = {
    "text": frozenset({"model", "messages", "stream"}),
    "chat": frozenset({"model", "messages", "stream"}),
    "speech": frozenset({"model", "input", "voice", "response_format"}),
    "discovery": frozenset({"model", "messages", "stream"}),
}
"""Request body fields Feedora sets itself, which the extra JSON can't replace."""

ModelName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
VoiceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
# Per 1M input or output tokens (characters for speech), in the provider's
# currency.
Routing = Literal["balanced", "nitro", "floor"]
"""OpenRouter's routing mode: its default (price and speed), the fastest host
or the cheapest; the last two as the model's variant suffix."""
ROUTING_HOST = "openrouter.ai"
Price = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False, strict=True)]
Columns = (
    "provider_id",
    "model",
    "max_input_tokens",
    "price_in",
    "price_out",
    "extra_instructions",
    "extra_json",
    "voice",
    "routing",
)


class ModelSetting(BaseModel):
    # Null: not set up for Text generation and Speech, Same as Text generation
    # for Chat and Feed discovery.
    provider_id: int | None
    model: str | None
    max_input_tokens: int
    # Per 1M tokens; null when unknown, which leaves the cost unknown.
    price_in: float | None
    price_out: float | None
    # Added to every built-in prompt of the tasks on this model.
    extra_instructions: str
    # Merged into each request body, after the task's own fields.
    extra_json: dict[str, Any] | None
    # Speech only: the voice's name, as the provider knows it.
    voice: str | None
    # OpenRouter only, not for speech.
    routing: Routing

    def prompt_options(self, language: Language) -> PromptOptions:
        return {
            "language": language,
            "extra_instructions": self.extra_instructions,
            "max_input_tokens": self.max_input_tokens,
        }


class ModelSettings(BaseModel):
    text: ModelSetting
    chat: ModelSetting
    speech: ModelSetting
    discovery: ModelSetting
    # The characters of Speech's preview, what its first call for a voice
    # bills: Preview's help gives its cost at the speech price.
    preview_characters: int


class ModelSettingChange(BaseModel):
    """The whole setting. A missing limit is prefilled from the provider's
    cached model list, else 32,000: the client leaves it out when the model
    changes. Prices are prefilled by the client, which shows them first."""

    model_config = ConfigDict(extra="forbid")

    # With none, the other fields are cleared: for Chat and Feed discovery,
    # Text generation's apply.
    provider_id: Annotated[int, Field(ge=1, le=MAX_ID, strict=True)] | None = None
    model: ModelName | None = None
    max_input_tokens: (
        Annotated[int, Field(ge=MIN_MAX_INPUT_TOKENS, le=MAX_ID)] | None
    ) = None
    price_in: Price | None = None
    price_out: Price | None = None
    extra_instructions: Annotated[str, Field(max_length=4_000)] = ""
    extra_json: dict[str, Any] | None = None
    # Speech only; another setting stores none.
    voice: VoiceName | None = None
    # Not for Speech, and on OpenRouter only; another stays balanced.
    routing: Routing = "balanced"

    @model_validator(mode="after")
    def _check(self) -> "ModelSettingChange":
        if self.provider_id is not None and self.model is None:
            raise ValueError("model: needed with a provider")
        if self.extra_json is not None:
            try:
                # NaN and Infinity would make every request body invalid JSON.
                size = len(json.dumps(self.extra_json, allow_nan=False).encode())
            except ValueError:
                raise ValueError("extra_json: no NaN or Infinity") from None
            if size > MAX_EXTRA_JSON_BYTES:
                raise ValueError(f"extra_json: at most {MAX_EXTRA_JSON_BYTES} bytes")
        return self


@router.get("")
async def get_models(request: Request) -> ModelSettings:
    db = request.app.state.db.reader
    return ModelSettings(
        text=_read(db, "text"),
        chat=_read(db, "chat"),
        speech=_read(db, "speech"),
        discovery=_read(db, "discovery"),
        preview_characters=len(PREVIEW_SENTENCE),
    )


@router.put("/{kind}")
async def put_model(
    kind: Annotated[ModelKind, Path()], body: ModelSettingChange, request: Request
) -> ModelSetting:
    """Replace the setting. A provider used by one can't be deleted."""
    db = request.app.state.db.writer
    if body.provider_id is None:
        body = ModelSettingChange()
    if body.voice is not None and kind != "speech":
        raise _invalid("voice: only for speech")
    if body.routing != "balanced" and kind == "speech":
        raise _invalid("routing: not for speech")
    if body.extra_json is not None:
        reserved = sorted(RESERVED_KEYS[kind] & body.extra_json.keys())
        if reserved:
            raise _invalid(f"extra_json: can't set {', '.join(reserved)}")
    with transaction(db):
        limit = body.max_input_tokens
        if body.provider_id is not None:
            row = db.execute(
                "SELECT models_json, base_url FROM providers WHERE id = ?",
                (body.provider_id,),
            ).fetchone()
            if row is None:
                raise Problem(404, "not_found", "This provider doesn't exist.")
            if body.routing != "balanced" and not _routes(row[1]):
                raise _invalid("routing: only for OpenRouter")
            if limit is None:
                limit = _context_length(row[0], body.model)
        values = {
            **body.model_dump(),
            "max_input_tokens": limit or DEFAULT_MAX_INPUT_TOKENS,
            "extra_json": None
            if body.extra_json is None
            else json.dumps(body.extra_json),
            "routing": None if body.routing == "balanced" else body.routing,
        }
        # Its prices or routing may change: the factor learned against them
        # is learned again from the next digest or audio script.
        db.execute(
            "DELETE FROM price_factors WHERE provider_id = ? AND model = ?",
            (body.provider_id, body.model),
        )
        db.execute(
            f"INSERT INTO ai_models (kind, {', '.join(Columns)})"
            f" VALUES (:kind, {', '.join(f':{c}' for c in Columns)})"
            " ON CONFLICT (kind) DO UPDATE SET "
            + ", ".join(f"{c} = excluded.{c}" for c in Columns),
            {**values, "kind": kind},
        )
        setting = _read(db, kind)
    request.app.state.jobs.wake(AUTO_SUMMARY_JOB)
    return setting


def read_model(db: sqlite3.Connection, kind: ModelKind) -> ModelSetting:
    """The setting a task on `kind` runs on: Chat and Feed discovery with no
    provider run on Text generation's."""
    setting = _read(db, kind)
    if kind in ("chat", "discovery") and setting.provider_id is None:
        return _read(db, "text")
    return setting


def read_voice(
    db: sqlite3.Connection, secrets: Secrets
) -> tuple[Target, ModelSetting, str]:
    """The Speech model and its voice, refused until both are chosen."""
    target, setting = read_target(db, secrets, "speech")
    if setting.voice is None:
        raise Problem(409, "speech_no_voice", "Choose a voice for Speech first.")
    return target, setting, setting.voice


def read_target(
    db: sqlite3.Connection, secrets: Secrets, kind: ModelKind
) -> tuple[Target, ModelSetting]:
    """Where a task on `kind` sends its call, with the setting it runs on."""
    setting = read_model(db, kind)
    if setting.provider_id is None or setting.model is None:
        if kind == "speech":
            raise Problem(
                409, "speech_not_configured", "Set up Speech in Settings first."
            )
        raise Problem(
            409, "ai_not_configured", "Set up Text generation in Settings first."
        )
    base_url, token = db.execute(
        "SELECT base_url, api_key_enc FROM providers WHERE id = ?",
        (setting.provider_id,),
    ).fetchone()
    key = None
    if token is not None:
        try:
            key = secrets.decrypt(token)
        except InvalidToken:
            raise Problem(
                409, "provider_needs_key", "Enter this provider's key again."
            ) from None
    target = Target(
        provider_id=setting.provider_id,
        base_url=base_url,
        key=key,
        model=_routed(setting, base_url),
        price_in=setting.price_in,
        price_out=setting.price_out,
        extra_json=setting.extra_json,
    )
    return target, setting


def _read(db: sqlite3.Connection, kind: ModelKind) -> ModelSetting:
    row = db.execute(
        f"SELECT {', '.join(Columns)} FROM ai_models WHERE kind = ?", (kind,)
    ).fetchone()
    if row is None:
        return ModelSetting(
            provider_id=None,
            model=None,
            max_input_tokens=DEFAULT_MAX_INPUT_TOKENS,
            price_in=None,
            price_out=None,
            extra_instructions="",
            extra_json=None,
            voice=None,
            routing="balanced",
        )
    (
        provider_id,
        model,
        limit,
        price_in,
        price_out,
        instructions,
        extra_json,
        voice,
        routing,
    ) = row
    return ModelSetting(
        provider_id=provider_id,
        model=model,
        max_input_tokens=limit or DEFAULT_MAX_INPUT_TOKENS,
        price_in=price_in,
        price_out=price_out,
        extra_instructions=instructions or "",
        extra_json=None if extra_json is None else json.loads(extra_json),
        voice=voice,
        routing=routing or "balanced",
    )


def _routes(base_url: str) -> bool:
    """Whether the provider is OpenRouter, the one that takes a routing mode."""
    try:
        return httpx2.URL(base_url).host == ROUTING_HOST
    except httpx2.InvalidURL:
        return False


def _routed(setting: ModelSetting, base_url: str) -> str:
    """The model as sent: with the routing mode's suffix on OpenRouter, unless
    the model names a variant already (OpenRouter documents no combined
    ones), or the provider's base URL left OpenRouter since."""
    model = setting.model or ""
    if setting.routing == "balanced" or ":" in model or not _routes(base_url):
        return model
    return f"{model}:{setting.routing}"


def _invalid(detail: str) -> Problem:
    """As the request's validation would answer, for a rule on its kind."""
    return Problem(422, "validation_error", detail)


def _context_length(models_json: str | None, model: str | None) -> int | None:
    """The model's context length in the provider's cached model list (written
    by Test connection), if it reports one."""
    length = _listed(models_json, model).get("context_length")
    # A bool is an int too.
    return length if type(length) is int and length > 0 else None


def reasons(db: sqlite3.Connection, setting: ModelSetting) -> bool:
    """Whether the provider's cached model list says the setting's model is a
    reasoning one."""
    row = db.execute(
        "SELECT models_json FROM providers WHERE id = ?", (setting.provider_id,)
    ).fetchone()
    return row is not None and _listed(row[0], setting.model).get("reasoning") is True


def _listed(models_json: str | None, model: str | None) -> dict[str, Any]:
    """The model's entry in a provider's cached model list, empty when it
    isn't there."""
    try:
        models = json.loads(models_json or "[]")
    except ValueError:
        return {}
    if not isinstance(models, list):
        return {}
    for entry in models:
        if isinstance(entry, dict) and entry.get("id") == model:
            return entry
    return {}
