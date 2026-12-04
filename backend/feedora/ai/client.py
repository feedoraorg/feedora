"""The client for OpenAI-compatible providers, on httpx2.

The key goes as `Authorization: Bearer`, omitted when there is none; a model
list from Anthropic's own host also carries `anthropic-version`, which its
native list needs, and a host whose list answers any key has the key checked
on its own endpoint first. Redirects are never followed. A provider's base URL may
point at any address, local ones included, since only the signed-in user types
it (architecture §11.1): unlike the content fetcher, there is no private-address
block here. Parsing reads only the fields Feedora needs and tolerates each
provider's quirks.

Speech is one `POST {base}/audio/speech` a segment, its MP3 bytes back
whole; its usage counts the characters sent as input.

Completions are always streamed, with at most 2 calls in flight per provider
(`limits.py`). Usage comes from the final chunk when the provider sends it, and
is estimated from the text otherwise, as for a stopped call.

Failures raise `ProviderError`, a problem whose code names the error class:
`ai_bad_key`, `ai_rate_limited`, `ai_spending_limit`, `ai_unknown_model`,
`ai_too_long`, `ai_refused`, `ai_incomplete`, `ai_unreachable` or
`ai_bad_response`.
"""

import asyncio
import json
import math
import re
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal
from urllib.parse import urlencode

import httpx2

from feedora.ai.limits import Priority, ProviderLimits
from feedora.audio.formats import PCM_RATE, from_pcm
from feedora.core.http import USER_AGENT, tls_context
from feedora.core.problems import Problem
from feedora.items.storage import one_line

CONNECT_TIMEOUT = 10.0
# Between two reads of a body: the idle limit of a stream (§11.1).
READ_TIMEOUT = 60.0
# OpenRouter lists a few hundred models in about 1 MB.
MAX_MODELS_BYTES = 8 * 1024 * 1024
# Anthropic's native list comes in pages (`has_more`, `last_id`).
MAX_MODEL_PAGES = 10
PAGE_LIMIT = 1000
# That list is Anthropic's native API, outside its OpenAI-compatible layer: it
# refuses a request without this header (400). Sent to Anthropic's host only:
# OpenRouter then lists only its `anthropic/` models.
ANTHROPIC_HOST = "api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
# Hosts whose model list answers without a key, or with a wrong one: the path,
# under the base URL, that refuses a wrong key (401), checked before the list so
# that a test catches it. OpenRouter's `/key` describes the key it is sent.
KEY_CHECKS = {"openrouter.ai": "/key"}
# Hosts whose model list needs a query to hold more than text models:
# OpenRouter lists only those by default, so its speech models went missing.
MODEL_QUERIES = {"openrouter.ai": {"output_modalities": "text,speech"}}
# Hosts whose rate limits are per model: OpenRouter's are its upstream
# providers', so a 429 pauses only the model that got it.
PER_MODEL_LIMITS = frozenset({"openrouter.ai"})
MAX_MODELS = 5000
# Speech answers that are raw PCM (16-bit little-endian), and those that are
# a playable file whatever was asked.
PCM_TYPES = frozenset({"audio/pcm", "audio/l16"})
AUDIO_FILES = frozenset(
    {"audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/wave"}
)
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
# From the request to the first text, then between two chunks (§11.1). There
# is no overall cap.
FIRST_TOKEN_TIMEOUT = 120.0
IDLE_TIMEOUT = 60.0
# Far over any task's output, so only a broken stream reaches them: the
# answer's text (reasoning included), the raw stream, which can be 100 times
# bigger (OpenRouter sends a JSON chunk of 400-600 bytes for each reasoning
# token), and one line of it: a line read in small pieces is split again at
# each, so 256 kB keeps the worst stream's work where a 4 MB stream had it.
MAX_STREAM_TEXT = 4 * 1024 * 1024
MAX_STREAM_BYTES = 64 * 1024 * 1024
MAX_LINE_BYTES = 256 * 1024
# Read of an error answer, to tell an unknown model.
MAX_ERROR_BYTES = 64 * 1024
# Of a provider's own reason, as shown after Feedora's message.
MAX_SAID_LENGTH = 300
# The message, code or type of a 400, 404 or 422 answer that says the model is
# unknown, as OpenAI, OpenRouter, Gemini, Anthropic and Ollama word it.
UNKNOWN_MODEL = re.compile(
    r"model_not_found|no such model|not a valid model|unknown model|invalid model"
    r"|\bmodels?\b[^.|]{0,80}?(does not exist|not found|is not available)"
    r"|not.?found[^.]{0,40}\bmodel\b",
    re.IGNORECASE,
)
# The message, code or type of a 400, 413 or 422 answer, or of an error in the
# stream, that says the prompt is over the model's context, as OpenAI,
# Anthropic, LM Studio, llama.cpp and vLLM word it.
TOO_LONG = re.compile(
    r"context.?(length|window|size)|maximum context|too many (input )?tokens"
    r"|(prompt|input) is too long",
    re.IGNORECASE,
)
# The finish reasons of an answer cut before its end: by the output limit, or by
# the provider's filter.
CUT_SHORT = frozenset({"length", "content_filter"})
LINE_BREAK = re.compile(rb"\r\n|\r(?!$)|\n")
# A provider's own delay is followed up to a day.
MAX_RETRY_SECONDS = 24 * 3600
# Usage the provider doesn't report is estimated at about 4 UTF-8 bytes a token,
# as English or French run; the long-input limit's safe 3 would overstate the
# cost by a third.
USAGE_BYTES_PER_TOKEN = 4
# Each per-token price per 1M tokens, as the model settings hold them.
PER_MILLION = 1_000_000
# One speech segment, from the request to the last byte of its MP3 (§11.1): a
# slow voice such as Kokoro takes 1 to 2 minutes for one.
SPEECH_TIMEOUT = 300.0
# A segment is under 4,000 characters, about 5 min: some 5 MB at 128 kbit/s.
MAX_SPEECH_BYTES = 32 * 1024 * 1024
# Where providers report a model's context length: OpenRouter `context_length`,
# Groq `context_window`, Anthropic `max_input_tokens`.
CONTEXT_FIELDS = ("context_length", "context_window", "max_input_tokens")


class ProviderError(Problem):
    """The provider couldn't be used. Answered as 502: the request itself was
    fine, and a 401 would read as Feedora's own sign-in."""

    def __init__(
        self,
        code: str,
        detail: str,
        retry_after: int | None = None,
        said: str | None = None,
    ):
        headers = {"Retry-After": str(retry_after)} if retry_after else None
        super().__init__(502, code, detail, headers, said)
        self.retry_after = retry_after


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


@dataclass(frozen=True)
class Target:
    """Where a task's call goes: the provider and its model setting."""

    provider_id: int
    base_url: str
    key: str | None
    model: str
    # USD per 1M tokens, for the cost when the provider reports none.
    price_in: float | None = None
    price_out: float | None = None
    # Merged into the body after the task's own fields.
    extra_json: Mapping[str, Any] | None = None


@dataclass
class Usage:
    """What a call used, filled in as its stream ends or stops."""

    tokens_in: int = 0
    tokens_out: int = 0
    # USD: the provider's own figure, else tokens times prices, else unknown.
    cost: float | None = None
    # From the provider's final chunk, rather than estimated from the text.
    reported: bool = False
    # The cost is the provider's own figure.
    cost_reported: bool = False
    # The provider took the call, so it bills it, finished or stopped.
    accepted: bool = False
    # The model that answered, as the provider names it: a router or a local
    # server may answer with another than the one asked for. The one asked for
    # when the provider names none.
    model: str | None = None
    text: list[str] = field(default_factory=list, repr=False)


def summed(usages: Sequence[Usage]) -> Usage:
    """What several calls used, under the model that answered the first."""
    costs = [usage.cost for usage in usages]
    model = next((usage.model for usage in usages if usage.model), None)
    return Usage(
        tokens_in=sum(usage.tokens_in for usage in usages),
        tokens_out=sum(usage.tokens_out for usage in usages),
        # Unknown when any call's is.
        cost=None if None in costs else sum(c for c in costs if c is not None),
        reported=all(usage.reported for usage in usages),
        cost_reported=all(usage.cost_reported for usage in usages),
        accepted=True,
        model=model,
    )


class Client:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.limits = ProviderLimits()
        # The (base URL, model) pairs that refused MP3 and took PCM.
        self._pcm_models: set[tuple[str, str]] = set()
        self._client = httpx2.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx2.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
            follow_redirects=False,
            trust_env=True,
            verify=tls_context(),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def models(self, base_url: str, key: str | None) -> list[ModelInfo]:
        """`GET {base}/models`, by id, following Anthropic's pages, after the
        key check of a host in `KEY_CHECKS`."""
        models: dict[str, ModelInfo] = {}
        host = httpx2.URL(base_url).host
        url = f"{base_url}/models"
        if (query := MODEL_QUERIES.get(host)) is not None:
            # The comma kept as is, as OpenRouter documents it.
            url = f"{url}?{urlencode(query, safe=',')}"
        headers = {"Accept": "application/json"}
        if host == ANTHROPIC_HOST:
            headers["anthropic-version"] = ANTHROPIC_VERSION
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if (check := KEY_CHECKS.get(host)) is not None:
            await self._get(f"{base_url}{check}", headers)
        for _ in range(MAX_MODEL_PAGES):
            listed = await self._get_json(url, headers)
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

    async def stream_chat(
        self,
        target: Target,
        messages: Sequence[Mapping[str, str]],
        *,
        usage: Usage,
        priority: Priority = Priority.USER,
    ) -> AsyncGenerator[str]:
        """`POST {base}/chat/completions`, streamed: yields the text as it
        comes. No temperature or output limit is sent, since reasoning models
        refuse them and each prompt sets its answer's length; the setting's
        extra JSON can add them. Once the provider has accepted the call,
        `usage` holds what was used when the generator ends, also when the
        consumer stops early (close it with `contextlib.aclosing`), which
        cancels the request."""
        limits = self.limits
        _check_pause(limits, target)
        body = {
            "model": target.model,
            "messages": list(messages),
            "stream": True,
            "stream_options": {"include_usage": True},
            **(target.extra_json or {}),
        }
        headers = {"Accept": "text/event-stream"}
        if target.key:
            headers["Authorization"] = f"Bearer {target.key}"
        request = self._client.build_request(
            "POST",
            f"{target.base_url}/chat/completions",
            json=body,
            headers=headers,
            timeout=httpx2.Timeout(None, connect=CONNECT_TIMEOUT),
        )
        try:
            async with limits.slot(target.provider_id, priority):
                # Queued calls don't go out once the provider asked for a pause.
                _check_pause(limits, target)
                deadline = asyncio.get_running_loop().time() + FIRST_TOKEN_TIMEOUT
                async with asyncio.timeout_at(deadline):
                    response = await self._client.send(request, stream=True)
                try:
                    async with asyncio.timeout_at(deadline):
                        await _check_completion(response, target, limits)
                    usage.accepted = True
                    async with aclosing(_deltas(response, usage, deadline)) as deltas:
                        async for delta in deltas:
                            yield delta
                finally:
                    await response.aclose()
            limits.succeeded(target.provider_id, paused_model(target))
        except httpx2.DecodingError:
            raise _bad_response("Its answer can't be decoded.") from None
        except TimeoutError:
            raise _unreachable("It didn't answer in time.") from None
        except httpx2.HTTPError as error:
            raise _unreachable(
                f"It can't be reached ({type(error).__name__})."
            ) from None
        finally:
            # Not when the stream's first chunk was an error (`_deltas`).
            if usage.accepted:
                _settle(usage, target, messages)

    async def speech(
        self,
        target: Target,
        text: str,
        voice: str,
        *,
        usage: Usage,
        priority: Priority = Priority.USER,
    ) -> bytes:
        """`POST {base}/audio/speech`: the MP3 of `text` in `voice`, whole, or
        a WAV for a model that returns only PCM. A model that refuses MP3 is
        asked once more for PCM, and asked for PCM from then on if it takes
        that. Once the provider has accepted the call, `usage` holds its
        characters as input and their cost at the setting's price per 1M
        characters, also when the audio then fails to arrive."""
        model = (target.base_url, target.model)
        if model in self._pcm_models:
            return await self._speech(target, text, voice, "pcm", usage, priority)
        try:
            return await self._speech(target, text, voice, "mp3", usage, priority)
        except ProviderError as refused:
            if refused.code != "ai_refused":
                raise
            try:
                audio = await self._speech(target, text, voice, "pcm", usage, priority)
            except ProviderError:
                raise refused from None
        self._pcm_models.add(model)
        return audio

    async def _speech(
        self,
        target: Target,
        text: str,
        voice: str,
        audio_format: Literal["mp3", "pcm"],
        usage: Usage,
        priority: Priority,
    ) -> bytes:
        limits = self.limits
        _check_pause(limits, target)
        body = {
            "model": target.model,
            "input": text,
            "voice": voice,
            "response_format": audio_format,
            **(target.extra_json or {}),
        }
        headers = {"Accept": "audio/pcm" if audio_format == "pcm" else "audio/mpeg"}
        if target.key:
            headers["Authorization"] = f"Bearer {target.key}"
        request = self._client.build_request(
            "POST",
            f"{target.base_url}/audio/speech",
            json=body,
            headers=headers,
            timeout=httpx2.Timeout(None, connect=CONNECT_TIMEOUT),
        )
        try:
            async with limits.slot(target.provider_id, priority):
                _check_pause(limits, target)
                async with asyncio.timeout(SPEECH_TIMEOUT):
                    response = await self._client.send(request, stream=True)
                    try:
                        await _check_completion(response, target, limits)
                        usage.accepted = True
                        audio = await _audio(response, audio_format)
                    finally:
                        await response.aclose()
            limits.succeeded(target.provider_id, paused_model(target))
            return audio
        except httpx2.DecodingError:
            raise _bad_response("Its answer can't be decoded.") from None
        except TimeoutError:
            raise _unreachable("It didn't answer in time.") from None
        except httpx2.HTTPError as error:
            raise _unreachable(
                f"It can't be reached ({type(error).__name__})."
            ) from None
        finally:
            if usage.accepted:
                usage.model = target.model
                usage.tokens_in = len(text)
                if target.price_in is not None:
                    usage.cost = len(text) * target.price_in / PER_MILLION

    async def _get_json(self, url: str, headers: Mapping[str, str]) -> Any:
        body = await self._get(url, headers)
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise _bad_response("Its model list isn't JSON.") from None

    async def _get(self, url: str, headers: Mapping[str, str]) -> bytes:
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


def paused_model(target: Target) -> str | None:
    """The model a 429 pauses on its own, on a provider whose limits are per
    model; None for the whole provider."""
    try:
        host = httpx2.URL(target.base_url).host
    except httpx2.InvalidURL:
        return None
    return target.model if host in PER_MODEL_LIMITS else None


def paused_for(limits: ProviderLimits, target: Target) -> int | None:
    """Whole seconds left in the pause that holds the target's calls."""
    return limits.paused_for(target.provider_id, paused_model(target))


def _check_pause(limits: ProviderLimits, target: Target) -> None:
    if (paused := paused_for(limits, target)) is not None:
        raise _rate_limited(paused)


async def _check_completion(
    response: httpx2.Response, target: Target, limits: ProviderLimits
) -> None:
    if response.is_success:
        return
    if response.status_code in (400, 402, 404, 413, 422, 429):
        try:
            body = await _read_capped(response, MAX_ERROR_BYTES)
        except (TimeoutError, httpx2.HTTPError):
            # A 429 still pauses the provider without its body, and a 402 is
            # still a refusal for credit.
            if response.status_code not in (402, 429):
                raise
            body = b""
        answer = _json(body)
        if response.status_code == 402:
            raise _spending_limit(_said(answer))
        error = _error_text(answer)
        if response.status_code == 429:
            if "insufficient_quota" in error:
                raise _spending_limit()
            seconds = limits.rate_limited(
                target.provider_id,
                retry_after(response.headers),
                paused_model(target),
            )
            raise _rate_limited(seconds)
        if (named := _named_error(error)) is not None:
            raise named
        # The request reached the model: the base URL is right.
        if response.status_code == 413:
            raise _too_long()
        if response.status_code != 404:
            raise ProviderError(
                "ai_refused",
                f"It refused the request ({response.status_code}): check the"
                " model's extra JSON.",
            )
    _check_status(response)


def _named_error(error: str) -> ProviderError | None:
    """The error an error answer's text names, whether it came as a status or
    in the stream: an unknown model, or a prompt over the model's context."""
    if UNKNOWN_MODEL.search(error):
        return ProviderError(
            "ai_unknown_model", "It doesn't know this model: choose another."
        )
    if TOO_LONG.search(error):
        return _too_long()
    return None


def _said(error: Any) -> str | None:
    """An error answer's message, such as why a provider refused for credit
    (OpenRouter: the output it would have to set aside), on one line and
    cut: only the `message` field, never the request it may echo."""
    found = error.get("error", error) if isinstance(error, dict) else None
    message = found.get("message") if isinstance(found, dict) else None
    if not isinstance(message, str):
        return None
    return one_line(message)[:MAX_SAID_LENGTH] or None


def _error_text(error: Any) -> str:
    return " | ".join(_error_fields(error))


def _error_fields(error: Any, depth: int = 0) -> list[str]:
    """The message, code and type strings of an error answer, at any depth: only
    these are read, not the request it may echo."""
    if depth > 4:
        return []
    if isinstance(error, list):
        return [text for item in error[:10] for text in _error_fields(item, depth + 1)]
    if not isinstance(error, dict):
        return []
    fields = []
    for key, value in error.items():
        if key in ("message", "code", "type", "error") and isinstance(value, str):
            fields.append(value)
        elif isinstance(value, (dict, list)):
            fields += _error_fields(value, depth + 1)
    return fields


async def _deltas(
    response: httpx2.Response, usage: Usage, deadline: float
) -> AsyncGenerator[str]:
    """The text of an event stream, or of a whole answer from a server that
    doesn't stream. An answer cut before its end raises `ai_incomplete`: one
    that stopped on a `finish_reason` in `CUT_SHORT`, or ended with neither
    `[DONE]` nor any finish reason (a few servers send no `[DONE]`). An error
    raises the error it names, else `ai_bad_response`; one before any other
    chunk is the provider refusing the call, as a status would, so the call is
    no longer `accepted`: it bills nothing."""
    media_type = response.headers.get("Content-Type", "").partition(";")[0].strip()
    if media_type == "application/json":
        async with asyncio.timeout_at(deadline):
            chunk = _json(await _read_capped(response, MAX_STREAM_TEXT))
        if isinstance(chunk, dict) and chunk.get("error"):
            usage.accepted = False
            raise _stream_error(chunk, "It answered with an error.")
        _read_model(chunk, usage)
        if (text := _text(chunk, "message")) is not None:
            usage.text.append(text)
            yield text
        _read_usage(chunk, usage)
        if _finish_reason(chunk) in CUT_SHORT:
            raise _incomplete()
        return
    if media_type != "text/event-stream":
        raise _bad_response("It didn't answer with a stream: check the base URL.")
    loop = asyncio.get_running_loop()
    reads = aiter(response.aiter_bytes())
    buffer, size, started, answered = b"", 0, False, False
    # The last finish reason, and whether `[DONE]` came: the usage chunk may
    # follow a finish reason, so the answer is judged at its end.
    finished, done = None, False
    # The characters of its text and reasoning so far.
    written = 0
    while buffer is not None:
        # Never around the yield: the consumer's own awaits aren't timed.
        async with asyncio.timeout_at(deadline):
            read = await anext(reads, None)
        if read is None:
            lines, buffer = [buffer], None
        else:
            size += len(read)
            if size > MAX_STREAM_BYTES:
                raise _bad_response("Its answer is too large.")
            # A "\r" at the end may be the first half of "\r\n": kept for later.
            *lines, buffer = LINE_BREAK.split(buffer + read)
            if max(map(len, [*lines, buffer])) > MAX_LINE_BYTES:
                raise _bad_response("Its answer is too large.")
            if started:
                deadline = loop.time() + IDLE_TIMEOUT
        for line in lines:
            # Comments (": OPENROUTER PROCESSING"), event names and blank lines.
            if not line.startswith(b"data:"):
                continue
            # Any chunk counts as a token, reasoning included.
            started, deadline = True, loop.time() + IDLE_TIMEOUT
            data = line[5:].strip()
            if data == b"[DONE]":
                buffer, done = None, True
                break
            chunk = _json(data)
            if isinstance(chunk, dict) and chunk.get("error"):
                usage.accepted = answered
                raise _stream_error(chunk, "It stopped with an error.")
            answered = True
            _read_model(chunk, usage)
            _read_usage(chunk, usage)
            finished = _finish_reason(chunk) or finished
            written += _written(chunk)
            if written > MAX_STREAM_TEXT:
                raise _bad_response("Its answer is too large.")
            if text := _text(chunk, "delta"):
                usage.text.append(text)
                yield text
    if finished in CUT_SHORT or (finished is None and not done):
        raise _incomplete()


async def _audio(response: httpx2.Response, asked: str) -> bytes:
    """The audio of a speech answer: not JSON or text, which would be an error
    or a server that doesn't speak, nor empty. PCM, as its type says or as
    asked when its type names no other audio, comes back as WAV, at the rate
    its type gives, else 24 kHz."""
    content_type = response.headers.get("Content-Type", "")
    media_type, _, params = content_type.partition(";")
    media_type = media_type.strip().lower()
    if media_type == "application/json" or media_type.startswith("text/"):
        raise _bad_response("It didn't answer with audio: check the model.")
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_SPEECH_BYTES:
            raise _bad_response("Its audio is too large.")
        chunks.append(chunk)
    if not size:
        raise _bad_response("Its audio is empty.")
    audio = b"".join(chunks)
    if media_type in PCM_TYPES or (asked == "pcm" and media_type not in AUDIO_FILES):
        return from_pcm(audio, _rate(params))
    return audio


def _rate(params: str) -> int:
    """The `rate` of a PCM Content-Type's parameters, else 24 kHz."""
    for param in params.split(";"):
        name, _, value = param.partition("=")
        if name.strip().lower() == "rate" and value.strip().isdigit():
            rate = int(value.strip())
            if 1_000 <= rate <= 192_000:
                return rate
    return PCM_RATE


def _stream_error(chunk: dict, detail: str) -> ProviderError:
    """The error an error chunk names, else `ai_bad_response` with `detail`:
    its text isn't relayed: only fixed messages reach the user, and a 402's
    reason, as `said` (`_said`)."""
    return _named_error(_error_text(chunk)) or _bad_response(detail)


def _json(data: bytes) -> Any:
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


def _choice(chunk: Any) -> dict:
    """`choices[0]` of a chunk, empty when it has none."""
    choices = chunk.get("choices") if isinstance(chunk, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return {}
    return choices[0]


def _text(chunk: Any, part: str) -> str | None:
    """`choices[0].delta.content` of a chunk (`message` for a whole answer)."""
    content = _choice(chunk).get(part)
    text = content.get("content") if isinstance(content, dict) else None
    return text if isinstance(text, str) else None


def _written(chunk: Any) -> int:
    """The characters a stream's chunk adds to the answer: its text and its
    reasoning (`reasoning`, as OpenRouter names it, or `reasoning_content`)."""
    content = _choice(chunk).get("delta")
    if not isinstance(content, dict):
        return 0
    fields = (
        content.get(name) for name in ("content", "reasoning", "reasoning_content")
    )
    return sum(len(field) for field in fields if isinstance(field, str))


def _finish_reason(chunk: Any) -> str | None:
    """`choices[0].finish_reason` of a chunk, when it carries one."""
    reason = _choice(chunk).get("finish_reason")
    return reason if isinstance(reason, str) and reason else None


def _read_model(chunk: Any, usage: Usage) -> None:
    model = chunk.get("model") if isinstance(chunk, dict) else None
    if isinstance(model, str) and 0 < len(model.strip()) <= MAX_MODEL_ID_LENGTH:
        usage.model = model.strip()


def _read_usage(chunk: Any, usage: Usage) -> None:
    reported = chunk.get("usage") if isinstance(chunk, dict) else None
    if not isinstance(reported, dict):
        return
    tokens_in, tokens_out = (
        reported.get("prompt_tokens"),
        reported.get("completion_tokens"),
    )
    if not (_count(tokens_in) and _count(tokens_out)):
        return
    usage.tokens_in, usage.tokens_out, usage.reported = tokens_in, tokens_out, True
    cost = reported.get("cost")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0:
        usage.cost, usage.cost_reported = float(cost), True


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _settle(
    usage: Usage, target: Target, messages: Sequence[Mapping[str, str]]
) -> None:
    """Fill what the provider didn't report: the model, estimated tokens, then
    the cost."""
    usage.model = usage.model or target.model
    if not usage.reported:
        usage.tokens_in = sum(_estimated(m.get("content", "")) for m in messages)
        usage.tokens_out = _estimated("".join(usage.text))
    if (
        usage.cost is None
        and target.price_in is not None
        and target.price_out is not None
    ):
        usage.cost = (
            usage.tokens_in * target.price_in + usage.tokens_out * target.price_out
        ) / PER_MILLION


def _estimated(text: str) -> int:
    return math.ceil(len(text.encode()) / USAGE_BYTES_PER_TOKEN)


async def _read_capped(response: httpx2.Response, cap: int) -> bytes:
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > cap:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _rate_limited(seconds: int) -> ProviderError:
    return ProviderError(
        "ai_rate_limited", f"Too many requests. Try again in {seconds} s.", seconds
    )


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
        raise _spending_limit()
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
        name.strip().lower() if lower else name.strip()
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


def _spending_limit(said: str | None = None) -> ProviderError:
    """Permanent: never retried, and the provider isn't paused. `said` is the
    provider's own reason, when it gave one."""
    return ProviderError(
        "ai_spending_limit",
        "It refused: spending limit or credit reached at the provider.",
        said=said,
    )


def _too_long() -> ProviderError:
    return ProviderError(
        "ai_too_long",
        "The prompt is longer than the model accepts: lower its max input tokens.",
    )


def _incomplete() -> ProviderError:
    return ProviderError("ai_incomplete", "It cut its answer short: try again.")


def _unreachable(detail: str) -> ProviderError:
    return ProviderError("ai_unreachable", detail)


def _bad_response(detail: str) -> ProviderError:
    return ProviderError("ai_bad_response", detail)
