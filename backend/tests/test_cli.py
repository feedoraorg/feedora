import os

import pytest
from fastapi import FastAPI

from feedora import cli

CONFIG_VARIABLES = (
    "FEEDORA_PUBLIC_URL",
    "FEEDORA_DATA_DIR",
    "FEEDORA_HOST",
    "FEEDORA_PORT",
    "FEEDORA_LOG_LEVEL",
    "TZ",
)


@pytest.fixture
def uvicorn_run(monkeypatch):
    env = {k: v for k, v in os.environ.items() if k not in CONFIG_VARIABLES}
    monkeypatch.setattr(os, "environ", env)
    calls = []
    monkeypatch.setattr(
        cli.uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs))
    )
    return calls


def test_serve(monkeypatch, uvicorn_run):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_PORT", "9000")
    assert cli.main(["serve"]) == 0
    [(app, kwargs)] = uvicorn_run
    assert isinstance(app, FastAPI)
    assert app.state.config.public_url == "https://feedora.example.com"
    assert (kwargs["host"], kwargs["port"]) == ("0.0.0.0", 9000)
    assert kwargs["log_config"] is None


def test_dev_reloads_with_local_defaults(uvicorn_run):
    assert cli.main(["dev"]) == 0
    [(app, kwargs)] = uvicorn_run
    assert app == "feedora.app:create_app"
    assert kwargs["factory"] and kwargs["reload"]
    assert (kwargs["host"], kwargs["port"]) == ("127.0.0.1", 8080)


def test_dev_worker_reads_the_dev_defaults(uvicorn_run):
    cli.main(["dev"])
    config = cli.create_app().state.config
    assert str(config.data_dir) == "data"
    assert config.public_url == "http://localhost:5173"


def test_invalid_config_stops_startup(monkeypatch, uvicorn_run, capsys):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("TZ", "Mars/Olympus")
    assert cli.main(["serve"]) == 2
    assert uvicorn_run == []
    assert "TZ must be an IANA time zone name" in capsys.readouterr().err


def test_missing_public_url_stops_startup(uvicorn_run, capsys):
    assert cli.main(["serve"]) == 2
    assert "FEEDORA_PUBLIC_URL is required" in capsys.readouterr().err
