# SPDX-License-Identifier: AGPL-3.0-only

"""What Feedora keeps of a provider's model list, in the shapes that the
OpenAI-compatible providers answer it: a field it can't read is unknown."""

import math
from dataclasses import dataclass
from typing import Any

from feedora.items.storage import whole_characters

MAX_MODEL_ID_LENGTH = 500
# A model's output kinds and listed voices, as kept (OpenRouter's speech
# models list tens of voices).
MAX_OUTPUTS = 10
MAX_VOICES = 200
# OpenRouter's variant for its Batch API, whose answers come later: no task of
# Feedora's can wait for them, so it isn't offered.
BATCH_VARIANT = ":batch"
# The parameters a model takes, read for `reasoning` (OpenRouter lists 10 to 30).
MAX_PARAMETERS = 100
MAX_NAME_LENGTH = 100
# In tokens; the longest models take about 10 million.
MAX_CONTEXT_LENGTH = 1_000_000_000
# Each per-token price per 1M tokens, as the model settings hold them.
PER_MILLION = 1_000_000
# Where providers report a model's context length: OpenRouter `context_length`,
# Groq `context_window`, Anthropic `max_input_tokens`.
CONTEXT_FIELDS = ("context_length", "context_window", "max_input_tokens")


@dataclass(frozen=True)
class ModelInfo:
    id: str
    # Tokens, when the provider reports it.
    context_length: int | None = None
    # USD per 1M input and output tokens, when the provider reports them.
    price_in: float | None = None
    price_out: float | None = None
    # What it answers with ("text", "speech", ...), when the provider says;
    # unknown, it may be used for anything.
    outputs: tuple[str, ...] | None = None
    # The voices of a speech model, when the provider lists them.
    voices: tuple[str, ...] = ()
    # A reasoning model, which thinks before it answers unless told not to
    # (OpenRouter lists `reasoning` in its `supported_parameters`, and its
    # `reasoning` entry doesn't say thinking is off by default).
    reasoning: bool = False


def listed_model(entry: Any) -> ModelInfo | None:
    """The model of one entry of a list; None for an entry Feedora can't use."""
    if not isinstance(entry, dict):
        return None
    model_id = entry.get("id")
    if not isinstance(model_id, str):
        return None
    model_id = whole_characters(model_id.strip())
    if not model_id or len(model_id) > MAX_MODEL_ID_LENGTH:
        return None
    if model_id.lower().endswith(BATCH_VARIANT):
        return None
    # OpenRouter's pricing holds USD per token, as strings.
    pricing = entry.get("pricing")
    pricing = pricing if isinstance(pricing, dict) else {}
    architecture = entry.get("architecture")
    outputs = (
        _names(architecture.get("output_modalities"), MAX_OUTPUTS, lower=True)
        if isinstance(architecture, dict)
        else ()
    )
    return ModelInfo(
        id=model_id,
        context_length=_context_length(entry),
        price_in=_price(pricing.get("prompt")),
        price_out=_price(pricing.get("completion")),
        outputs=outputs or None,
        voices=_names(entry.get("supported_voices"), MAX_VOICES),
        reasoning=_thinks(entry),
    )


def _thinks(entry: dict) -> bool:
    """Whether the model thinks when a call doesn't say: it takes `reasoning`,
    and OpenRouter's `reasoning` entry doesn't say it is off by default (Gemini
    2.5 Flash-Lite, Claude Haiku), unless it can't be turned off."""
    parameters = _names(entry.get("supported_parameters"), MAX_PARAMETERS, lower=True)
    if "reasoning" not in parameters:
        return False
    listed = entry.get("reasoning")
    if not isinstance(listed, dict) or listed.get("mandatory") is True:
        return True
    return listed.get("default_enabled") is not False


def _names(value: Any, cap: int, lower: bool = False) -> tuple[str, ...]:
    """The distinct non-empty strings of a list, in order, up to `cap`."""
    if not isinstance(value, list):
        return ()
    names = dict.fromkeys(
        whole_characters(name.strip().lower() if lower else name.strip())
        for name in value
        if isinstance(name, str) and 0 < len(name.strip()) <= MAX_NAME_LENGTH
    )
    return tuple(names)[:cap]


def _context_length(entry: dict) -> int | None:
    top = entry.get("top_provider")
    candidates = [entry.get(field) for field in CONTEXT_FIELDS]
    if isinstance(top, dict):
        candidates.append(top.get("context_length"))
    for value in candidates:
        # bool is an int, and never a length.
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and 0 < value <= MAX_CONTEXT_LENGTH
        ):
            return value
    return None


def _price(value: Any) -> float | None:
    """Per 1M tokens, from a price per token. A negative price (OpenRouter's -1
    for a variable one) is unknown."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        price = float(value) * PER_MILLION
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(price) or price < 0:
        return None
    # Rounded, so that 0.000003 reads as 3.0 rather than 2.9999999999999996.
    return round(price, 6)
