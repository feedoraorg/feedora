# SPDX-License-Identifier: AGPL-3.0-only

"""Deployment configuration read from environment variables.

Everything else is a setting stored in the database.
"""

import functools
import logging
import zoneinfo
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx2

from feedora.core.http import DEFAULT_FALLBACK_USER_AGENT
from feedora.embeddings.model import ModelError, check_folder

DEFAULT_PORTS = {"http": 80, "https": 443}
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
# The value of FEEDORA_FALLBACK_USER_AGENT that turns the browser identity off.
NO_FALLBACK = "none"
# The shortest FEEDORA_SECRET_KEY, or content of /data/secret.key.
SECRET_MIN_LENGTH = 32
# The signed-in browser's WebDriver address, as compose.yaml names its service.
DEFAULT_BROWSER_URL = "http://feedora-browser:4444"


class ConfigError(Exception):
    """An environment variable is missing or invalid."""


@dataclass(frozen=True)
class Config:
    # None: requests are checked against their Host header (auth/origin.py).
    public_url: str | None
    data_dir: Path
    host: str
    port: int
    log_level: int
    # TZ, which overrides the Time zone setting; None: the setting decides
    # (core/settings.py `app_time_zone`).
    tz: ZoneInfo | None
    # None: the secret is in, or generated into, /data/secret.key.
    secret_key: str | None = field(default=None, repr=False)
    # The User-Agent tried when a site refuses Feedora's own; None: never.
    fallback_user_agent: str | None = DEFAULT_FALLBACK_USER_AGENT
    # The folder of another embedding model; None: the built-in one.
    embedding_model: Path | None = None
    # The signed-in browser's WebDriver address; its block in compose.yaml
    # needs no change.
    browser_url: str = DEFAULT_BROWSER_URL
    # Sign-in over plain HTTP: the session cookie isn't `Secure`.
    allow_http: bool = False
    # Only the end-to-end tests' server: the fetcher may reach loopback.
    test_loopback: bool = False


def load_config(env: Mapping[str, str]) -> Config:
    _check_proxies(env)
    return Config(
        public_url=_public_url(env.get("FEEDORA_PUBLIC_URL", "").strip()),
        data_dir=Path(env.get("FEEDORA_DATA_DIR") or "/data"),
        host=env.get("FEEDORA_HOST") or "0.0.0.0",
        port=_port(env.get("FEEDORA_PORT") or "7755"),
        log_level=_log_level(env.get("FEEDORA_LOG_LEVEL") or "INFO"),
        tz=_tz(env.get("TZ", "").strip()),
        secret_key=_secret_key(env.get("FEEDORA_SECRET_KEY", "").strip() or None),
        fallback_user_agent=_fallback_user_agent(
            env.get("FEEDORA_FALLBACK_USER_AGENT", "").strip()
        ),
        embedding_model=_embedding_model(
            env.get("FEEDORA_EMBEDDING_MODEL", "").strip()
        ),
        browser_url=_browser_url(env.get("FEEDORA_BROWSER_URL", "").strip()),
        allow_http=_switch(env, "FEEDORA_ALLOW_HTTP"),
        test_loopback=_switch(env, "FEEDORA_TEST_LOOPBACK"),
    )


def _check_proxies(env: Mapping[str, str]) -> None:
    """The outbound proxy is read by the HTTP client itself (core/http.py), which
    would fail on another kind's missing dependency. The address is left out of
    the message: it can hold a password."""

    def value(name: str) -> str:
        # The lowercase form wins when both are set.
        return env.get(name.lower(), env.get(name, "")).strip()

    if "*" in (host.strip() for host in value("NO_PROXY").split(",")):
        return
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        address = value(name)
        scheme, separator, _ = address.partition("://")
        if separator and scheme.lower() not in DEFAULT_PORTS:
            raise ConfigError(
                f"{name} must be an http:// or https:// address:"
                f" Feedora can't use a {scheme} proxy"
            )
        if address:
            # Read as the client does, which would otherwise fail only once the
            # database is upgraded.
            try:
                url = httpx2.URL(address if separator else f"http://{address}")
            except httpx2.InvalidURL:
                url = None
            if url is None or not url.host:
                raise ConfigError(
                    f"{name} must be an address such as http://proxy.example.com:3128"
                )


def _switch(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").strip()
    if value not in ("", "0", "1"):
        raise ConfigError(f"{name} must be 1 or unset, got {value!r}")
    return value == "1"


def _browser_url(value: str) -> str:
    if not value:
        return DEFAULT_BROWSER_URL
    if origin_of(value) is None:
        raise ConfigError(
            "FEEDORA_BROWSER_URL must be an http(s) address,"
            f" such as {DEFAULT_BROWSER_URL}"
        )
    return value.rstrip("/")


def _public_url(value: str) -> str | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
        url.port  # noqa: B018  (raises ValueError on an invalid port)
    except ValueError as e:
        raise ConfigError(f"FEEDORA_PUBLIC_URL is not a valid URL: {e}") from e
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ConfigError(
            f"FEEDORA_PUBLIC_URL must start with https:// or http:// and name a host, "
            f"got {value!r}"
        )
    if (
        url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ConfigError(
            f"FEEDORA_PUBLIC_URL must be only a scheme and host, like "
            f"https://feedora.example.com, got {value!r}"
        )
    # Normalized the way browsers send the Origin header: a host with accents or
    # of another script as its ASCII form, "xn--…".
    try:
        host = url.hostname.encode("idna").decode()
    except UnicodeError as e:
        raise ConfigError(
            f"FEEDORA_PUBLIC_URL must name a valid host, got {value!r}"
        ) from e
    origin = origin_of(value.lower().replace(url.hostname, host, 1))
    assert origin is not None
    return origin


def origin_of(url: str) -> str | None:
    """`scheme://host[:port]` of an http(s) URL as browsers serialize an origin,
    None if `url` has none."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in DEFAULT_PORTS or not parts.hostname:
        return None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    if port not in (None, DEFAULT_PORTS[parts.scheme]):
        host += f":{port}"
    return f"{parts.scheme}://{host}"


def _port(value: str) -> int:
    if not (value.isascii() and value.isdecimal()) or not 1 <= int(value) <= 65535:
        raise ConfigError(
            f"FEEDORA_PORT must be a number from 1 to 65535, got {value!r}"
        )
    return int(value)


def _log_level(value: str) -> int:
    name = value.upper()
    if name not in LOG_LEVELS:
        raise ConfigError(
            f"FEEDORA_LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, got {value!r}"
        )
    return logging.getLevelNamesMapping()[name]


def _secret_key(value: str | None) -> str | None:
    # Stripped like the file's content, so moving it here keeps the same key.
    if value is not None and len(value) < SECRET_MIN_LENGTH:
        # Never the value itself: the message goes to the log.
        raise ConfigError(
            f"FEEDORA_SECRET_KEY must be at least {SECRET_MIN_LENGTH} characters, "
            f"got {len(value)}; `openssl rand -base64 32` makes one, or leave it "
            "unset to keep it in /data/secret.key"
        )
    return value


def _fallback_user_agent(value: str) -> str | None:
    if not value:
        return DEFAULT_FALLBACK_USER_AGENT
    if value.lower() == NO_FALLBACK:
        return None
    # What an HTTP header can carry. Every browser's has a "/", which a word such
    # as "off" lacks: it would otherwise be sent to sites.
    sendable = value.isascii() and value.isprintable() and len(value) <= 500
    if not sendable or "/" not in value:
        raise ConfigError(
            "FEEDORA_FALLBACK_USER_AGENT must be a browser's User-Agent, in at most "
            f"500 printable ASCII characters, or {NO_FALLBACK!r} to never use one"
        )
    return value


def _embedding_model(value: str) -> Path | None:
    if not value:
        return None
    folder = Path(value)
    try:
        check_folder(folder)
    except ModelError as e:
        raise ConfigError(
            f"FEEDORA_EMBEDDING_MODEL must be a folder with model.onnx, tokenizer.json "
            f"and feedora-model.toml: {e}"
        ) from e
    return folder


def _tz(value: str) -> ZoneInfo | None:
    if not value:
        return None
    if value not in time_zones():
        raise ConfigError(
            f"TZ must be an IANA time zone name like Europe/Paris, got {value!r}"
        )
    return ZoneInfo(value)


@functools.cache
def time_zones() -> frozenset[str]:
    """The names of the tz database. A system's files hold others too, such as
    "localtime", which no browser knows: the pages would fail to load."""
    return frozenset(zoneinfo.available_timezones() - {"localtime"})
