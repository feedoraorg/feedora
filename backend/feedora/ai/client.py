"""The client for OpenAI-compatible providers, on httpx2.

The key goes as `Authorization: Bearer`, omitted when there is none. Redirects
are never followed. A provider's base URL may point at any address, local ones
included, since only the signed-in user types it (architecture §11.1): unlike
the content fetcher, there is no private-address block here. Parsing reads only
the fields Feedora needs and tolerates each provider's quirks.

Failures raise `ProviderError`, a problem whose code names the error class:
`ai_bad_key`, `ai_rate_limited`, `ai_unreachable` or `ai_bad_response`.
"""

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx2

from feedora.core.http import USER_AGENT
from feedora.core.problems import Problem

CONNECT_TIMEOUT = 10.0
# Between two reads of a body: the idle limit of a stream (§11.1).
READ_TIMEOUT = 60.0
# OpenRouter lists a few hundred models in about 1 MB.
MAX_MODELS_BYTES = 8 * 1024 * 1024
# Anthropic's native list comes in pages (`has_more`, `last_id`).
MAX_MODEL_PAGES = 10
PAGE_LIMIT = 1000
MAX_MODELS = 5000
MAX_MODEL_ID_LENGTH = 500
# A provider's own delay is followed up to a day.
MAX_RETRY_SECONDS = 24 * 3600
# Each per-token price per 1M tokens, as the model settings hold them.
PER_MILLION = 1_000_000
# Where providers report a model's context length: OpenRouter `context_length`,
# Groq `context_window`, Anthropic `max_input_tokens`.
CONTEXT_FIELDS = ("context_length", "context_window", "max_input_tokens")


class ProviderError(Problem):
    """The provider couldn't be used. Answered as 502: the request itself was
    fine, and a 401 would read as Feedora's own sign-in."""

    def __init__(self, code: str, detail: str, retry_after: int | None = None):
        headers = {"Retry-After": str(retry_after)} if retry_after else None
        super().__init__(502, code, detail, headers)
        self.retry_after = retry_after


@dataclass(frozen=True)
class ModelInfo:
    id: str
    # Tokens, when the provider reports it.
    context_length: int | None = None
    # USD per 1M input and output tokens, when the provider reports them.
    price_in: float | None = None
    price_out: float | None = None


class Client:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._client = httpx2.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx2.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
            follow_redirects=False,
            trust_env=True,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def models(self, base_url: str, key: str | None) -> list[ModelInfo]:
        """`GET {base}/models`, by id, following Anthropic's pages."""
        models: dict[str, ModelInfo] = {}
        url = f"{base_url}/models"
        for _ in range(MAX_MODEL_PAGES):
            listed = await self._get_json(url, key)
            # OpenAI's shape `{"data": [...]}`; a few servers answer the bare list.
            entries = listed.get("data") if isinstance(listed, dict) else listed
            if not isinstance(entries, list):
                raise _bad_response("Its answer has no model list.")
            for entry in entries:
                if len(models) < MAX_MODELS and (model := _model(entry)) is not None:
                    models.setdefault(model.id, model)
            if not isinstance(listed, dict) or listed.get("has_more") is not True:
                break
            after = listed.get("last_id")
            if not isinstance(after, str):
                break
            url = str(
                httpx2.URL(
                    f"{base_url}/models",
                    params={"limit": PAGE_LIMIT, "after_id": after},
                )
            )
        return sorted(models.values(), key=lambda model: model.id)

    async def _get_json(self, url: str, key: str | None) -> Any:
        body = await self._get(url, key)
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise _bad_response("Its model list isn't JSON.") from None

    async def _get(self, url: str, key: str | None) -> bytes:
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            async with self._client.stream("GET", url, headers=headers) as response:
                _check_status(response)
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_MODELS_BYTES:
                        raise _bad_response("Its answer is too large.")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx2.DecodingError:
            raise _bad_response("Its answer can't be decoded.") from None
        except httpx2.TimeoutException:
            raise _unreachable("It didn't answer in time.") from None
        except httpx2.HTTPError as error:
            # Its type only: a message may quote the request.
            raise _unreachable(
                f"It can't be reached ({type(error).__name__})."
            ) from None


def _check_status(response: httpx2.Response) -> None:
    status = response.status_code
    if response.is_success:
        return
    if status in (401, 403):
        raise ProviderError("ai_bad_key", f"It refused the API key ({status}).")
    if status == 429:
        retry = retry_after(response.headers)
        wait = f" Try again in {retry} s." if retry else ""
        raise ProviderError("ai_rate_limited", f"Too many requests.{wait}", retry)
    if status == 402:
        raise _bad_response("It refused for credit or quota (402).")
    if status >= 500:
        raise _unreachable(f"It failed to answer ({status}).")
    if response.is_redirect:
        raise _bad_response(f"It answered with a redirect ({status}): check the URL.")
    raise _bad_response(f"It answered {status}: check the base URL.")


def retry_after(headers: Mapping[str, str], now: datetime | None = None) -> int | None:
    """`Retry-After` in whole seconds, from a delay or an HTTP date; None when
    absent, unreadable or already past."""
    value = headers.get("Retry-After", "").strip()
    if re.fullmatch(r"[0-9]{1,9}", value):
        seconds = int(value)
    else:
        try:
            at = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if at.tzinfo is None:  # "-0000": UTC, as HTTP dates are
            at = at.replace(tzinfo=UTC)
        seconds = math.ceil((at - (now or datetime.now(UTC))).total_seconds())
    return min(seconds, MAX_RETRY_SECONDS) if seconds > 0 else None


def _model(entry: Any) -> ModelInfo | None:
    if not isinstance(entry, dict):
        return None
    model_id = entry.get("id")
    if not isinstance(model_id, str):
        return None
    model_id = model_id.strip()
    if not model_id or len(model_id) > MAX_MODEL_ID_LENGTH:
        return None
    # OpenRouter's pricing holds USD per token, as strings.
    pricing = entry.get("pricing")
    pricing = pricing if isinstance(pricing, dict) else {}
    return ModelInfo(
        id=model_id,
        context_length=_context_length(entry),
        price_in=_price(pricing.get("prompt")),
        price_out=_price(pricing.get("completion")),
    )


def _context_length(entry: dict) -> int | None:
    top = entry.get("top_provider")
    candidates = [entry.get(field) for field in CONTEXT_FIELDS]
    if isinstance(top, dict):
        candidates.append(top.get("context_length"))
    for value in candidates:
        # bool is an int, and never a length.
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _price(value: Any) -> float | None:
    """Per 1M tokens, from a price per token. A negative price (OpenRouter's -1
    for a variable one) is unknown."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        per_token = float(value)
    except ValueError:
        return None
    if not math.isfinite(per_token) or per_token < 0:
        return None
    # Rounded, so that 0.000003 reads as 3.0 rather than 2.9999999999999996.
    return round(per_token * PER_MILLION, 6)


def _unreachable(detail: str) -> ProviderError:
    return ProviderError("ai_unreachable", detail)


def _bad_response(detail: str) -> ProviderError:
    return ProviderError("ai_bad_response", detail)
