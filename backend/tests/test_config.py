# SPDX-License-Identifier: AGPL-3.0-only

import logging
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from feedora.core.config import ConfigError, load_config

PUBLIC_URL = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}


def test_defaults():
    config = load_config(PUBLIC_URL)
    assert config.public_url == "https://feedora.example.com"
    assert config.data_dir == Path("/data")
    assert config.host == "0.0.0.0"
    assert config.port == 7755
    assert config.log_level == logging.INFO
    # The Time zone setting decides.
    assert config.tz is None


def test_all_variables():
    config = load_config(
        {
            "FEEDORA_PUBLIC_URL": "http://192.168.1.10:8080/",
            "FEEDORA_DATA_DIR": "/srv/feedora",
            "FEEDORA_HOST": "127.0.0.1",
            "FEEDORA_PORT": "9000",
            "FEEDORA_LOG_LEVEL": "debug",
            "TZ": "Europe/Paris",
        }
    )
    assert config.public_url == "http://192.168.1.10:8080"
    assert config.data_dir == Path("/srv/feedora")
    assert config.host == "127.0.0.1"
    assert config.port == 9000
    assert config.log_level == logging.DEBUG
    assert config.tz == ZoneInfo("Europe/Paris")


def test_empty_values_use_defaults():
    env = {name: "" for name in ("FEEDORA_DATA_DIR", "FEEDORA_HOST", "FEEDORA_PORT")}
    config = load_config({**PUBLIC_URL, **env, "FEEDORA_LOG_LEVEL": "", "TZ": ""})
    assert (config.port, config.log_level, config.tz) == (7755, logging.INFO, None)


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("HTTPS://Feedora.Example.com:443/", "https://feedora.example.com"),
        ("http://feedora.example.com:80", "http://feedora.example.com"),
        ("https://feedora.example.com:8443", "https://feedora.example.com:8443"),
        ("http://[FD00::1]:8080", "http://[fd00::1]:8080"),
        ("https://Actualités.example.com", "https://xn--actualits-i4a.example.com"),
    ],
)
def test_public_url_is_normalized_like_an_origin(url, origin):
    assert load_config({"FEEDORA_PUBLIC_URL": url}).public_url == origin


@pytest.mark.parametrize(
    "env", [{}, {"FEEDORA_PUBLIC_URL": ""}, {"FEEDORA_PUBLIC_URL": " "}]
)
def test_public_url_is_optional(env):
    assert load_config(env).public_url is None


@pytest.mark.parametrize(
    "url",
    [
        "feedora.example.com",
        "ftp://feedora.example.com",
        "https://",
        "https://feedora.example.com:99999",
        "https://feedora.example.com/feedora",
        "https://feedora.example.com/?a=1",
        "https://user:pass@feedora.example.com",
        "https://feedora..example.com",
    ],
)
def test_invalid_public_url(url):
    with pytest.raises(ConfigError, match="FEEDORA_PUBLIC_URL"):
        load_config({"FEEDORA_PUBLIC_URL": url})


@pytest.mark.parametrize(
    "tz",
    [
        "Europe",
        "Mars/Olympus",
        "/etc/localtime",
        "../UTC",
        # Files of a system's tz database that no browser knows.
        "localtime",
        "posixrules",
        "right/UTC",
    ],
)
def test_invalid_tz(tz):
    with pytest.raises(ConfigError, match="TZ must be an IANA time zone name"):
        load_config({**PUBLIC_URL, "TZ": tz})


@pytest.mark.parametrize("port", ["0", "65536", "-1", "http", "80.5", "²"])
def test_invalid_port(port):
    with pytest.raises(ConfigError, match="FEEDORA_PORT"):
        load_config({**PUBLIC_URL, "FEEDORA_PORT": port})


def test_invalid_log_level():
    with pytest.raises(ConfigError, match="FEEDORA_LOG_LEVEL"):
        load_config({**PUBLIC_URL, "FEEDORA_LOG_LEVEL": "VERBOSE"})


def test_secret_key_is_optional():
    assert load_config(PUBLIC_URL).secret_key is None
    assert load_config({**PUBLIC_URL, "FEEDORA_SECRET_KEY": ""}).secret_key is None


def test_short_secret_key_stops_startup_without_showing_it():
    with pytest.raises(ConfigError, match="at least 32 characters") as e:
        load_config({**PUBLIC_URL, "FEEDORA_SECRET_KEY": "s3cr3t-but-short"})
    assert "s3cr3t" not in str(e.value)


def test_the_fallback_user_agent_is_a_browser_by_default():
    for env in ({}, {"FEEDORA_FALLBACK_USER_AGENT": ""}):
        agent = load_config({**PUBLIC_URL, **env}).fallback_user_agent
        assert agent is not None and agent.startswith("Mozilla/5.0 ")


def test_the_fallback_user_agent_can_be_changed_or_turned_off():
    def agent(value):
        env = {**PUBLIC_URL, "FEEDORA_FALLBACK_USER_AGENT": value}
        return load_config(env).fallback_user_agent

    assert agent(" Mozilla/5.0 Firefox/140.0 ") == "Mozilla/5.0 Firefox/140.0"
    assert agent("none") is None
    assert agent("None") is None


@pytest.mark.parametrize(
    "value",
    [
        "Mozilla/5.0\nX-Injected: 1",
        "Navigateur/5.0 é",
        "Mozilla/" + "x" * 500,
        # The value that turned it off until 0.8, never sent as a User-Agent.
        "off",
    ],
)
def test_invalid_fallback_user_agent(value):
    with pytest.raises(ConfigError, match=r"FEEDORA_FALLBACK_USER_AGENT .*'none'"):
        load_config({**PUBLIC_URL, "FEEDORA_FALLBACK_USER_AGENT": value})


@pytest.mark.parametrize(
    ("value", "on"), [(None, False), ("", False), ("0", False), ("1", True)]
)
@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("FEEDORA_ALLOW_HTTP", "allow_http"),
        ("FEEDORA_TEST_LOOPBACK", "test_loopback"),
    ],
)
def test_a_switch_is_off_unless_set_to_1(name, field, value, on):
    env = PUBLIC_URL if value is None else {**PUBLIC_URL, name: value}
    assert getattr(load_config(env), field) is on


@pytest.mark.parametrize("name", ["FEEDORA_ALLOW_HTTP", "FEEDORA_TEST_LOOPBACK"])
@pytest.mark.parametrize("value", ["true", "yes", "2"])
def test_an_unclear_switch_stops_startup(name, value):
    with pytest.raises(ConfigError, match=name):
        load_config({**PUBLIC_URL, name: value})


@pytest.mark.parametrize("name", ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"])
@pytest.mark.parametrize("scheme", ["socks5", "socks5h", "SOCKS4"])
def test_a_proxy_of_another_kind_is_named_without_its_address(name, scheme):
    for variable in (name, name.lower()):
        with pytest.raises(ConfigError, match=name) as refused:
            load_config({**PUBLIC_URL, variable: f"{scheme}://user:pw@127.0.0.1:9"})
        assert "pw" not in str(refused.value)


@pytest.mark.parametrize(
    "address", ["http://user:pw@proxy.example.com:bad", "user:pw@[::1", "http://"]
)
def test_a_proxy_address_the_client_cant_read_stops_startup(address):
    with pytest.raises(ConfigError, match="HTTPS_PROXY must be an address") as refused:
        load_config({**PUBLIC_URL, "HTTPS_PROXY": address})
    assert "pw" not in str(refused.value)


@pytest.mark.parametrize(
    "env",
    [
        {"HTTPS_PROXY": "http://proxy.example.com:3128"},
        {"ALL_PROXY": "HTTPS://proxy.example.com"},
        {"HTTP_PROXY": "proxy.example.com:3128"},
        {"HTTPS_PROXY": ""},
        # The lowercase form wins, and NO_PROXY=* turns every proxy off.
        {"https_proxy": "http://proxy.example.com", "HTTPS_PROXY": "socks5://a"},
        {"ALL_PROXY": "socks5://127.0.0.1:9", "NO_PROXY": "*"},
    ],
)
def test_a_usable_proxy_starts(env):
    load_config({**PUBLIC_URL, **env})
