# SPDX-License-Identifier: AGPL-3.0-only

import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import FastAPI

from feedora import cli, healthcheck
from feedora.core.config import load_config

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


@pytest.fixture(autouse=True)
def restore_umask():
    """Every command sets the process's."""
    before = os.umask(0o022)
    yield
    os.umask(before)


@pytest.mark.parametrize("command", ["serve", "reset-embeddings"])
def test_what_a_command_writes_is_for_its_own_user(
    monkeypatch, uvicorn_run, tmp_path, command
):
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(tmp_path / "data"))
    cli.main([command])
    (tmp_path / "written").touch()
    assert (tmp_path / "written").stat().st_mode & 0o777 == 0o600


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
    assert (kwargs["host"], kwargs["port"]) == ("127.0.0.1", 7755)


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


def test_serve_needs_no_variable(uvicorn_run):
    assert cli.main(["serve"]) == 0
    [(app, _)] = uvicorn_run
    assert app.state.config.public_url is None


@pytest.fixture
def server(monkeypatch):
    """A stand-in for a running Feedora whose /healthz answers with `server.status`."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(httpd.status if self.path == "/healthz" else 404)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    class Server(ThreadingHTTPServer):
        status = 200

    httpd = Server(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever)
    thread.start()
    env = {k: v for k, v in os.environ.items() if k not in CONFIG_VARIABLES}
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
    monkeypatch.setenv("FEEDORA_PORT", str(httpd.server_port))
    yield httpd
    httpd.shutdown()
    thread.join()
    httpd.server_close()


def test_a_command_prints_no_warning_of_a_library():
    # A process of its own: pytest handles the warnings of this one.
    done = subprocess.run(
        [sys.executable, "-c", "import feedora.cli"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert done.stderr == ""


def test_the_images_health_check_loads_nothing_of_the_app(server):
    done = subprocess.run(
        [sys.executable, "-X", "importtime", "-m", "feedora.healthcheck"],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = {line.rpartition("|")[2].strip() for line in done.stderr.splitlines()}
    assert "urllib.request" in loaded
    assert {name for name in loaded if name.startswith("feedora")} == {"feedora"}
    assert not loaded & {"fastapi", "uvicorn", "httpx2", "numpy"}


def test_healthcheck_asks_where_the_server_listens_by_default():
    config = load_config({})
    assert (healthcheck.DEFAULT_HOST, int(healthcheck.DEFAULT_PORT)) == (
        config.host,
        config.port,
    )


def test_healthcheck_fails_on_a_port_that_isnt_one(monkeypatch, capsys):
    monkeypatch.setenv("FEEDORA_PORT", "news")
    assert healthcheck.healthcheck() == 1
    assert "health check failed" in capsys.readouterr().err


def test_healthcheck_passes_on_200(server):
    assert cli.main(["healthcheck"]) == 0


def test_healthcheck_reaches_a_server_on_all_addresses_via_loopback(
    monkeypatch, server
):
    monkeypatch.setenv("FEEDORA_HOST", "0.0.0.0")
    assert cli.main(["healthcheck"]) == 0


def test_healthcheck_ignores_the_outbound_proxy(monkeypatch, server):
    for name in list(os.environ):
        if name.lower() == "no_proxy":
            monkeypatch.delenv(name)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    assert cli.main(["healthcheck"]) == 0


def test_healthcheck_fails_on_503(server, capsys):
    server.status = 503
    assert cli.main(["healthcheck"]) == 1
    assert "health check failed: HTTP Error 503" in capsys.readouterr().err


def test_healthcheck_fails_when_nothing_listens(monkeypatch, server, capsys):
    # A bound socket that never listens keeps its port refusing connections.
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        monkeypatch.setenv("FEEDORA_PORT", str(unused.getsockname()[1]))
        assert cli.main(["healthcheck"]) == 1
    assert "health check failed" in capsys.readouterr().err


def test_healthcheck_fails_when_the_server_does_not_speak_http(monkeypatch, capsys):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        monkeypatch.setenv("FEEDORA_PUBLIC_URL", "https://feedora.example.com")
        monkeypatch.setenv("FEEDORA_HOST", "127.0.0.1")
        monkeypatch.setenv("FEEDORA_PORT", str(listener.getsockname()[1]))

        def answer_garbage():
            connection, _ = listener.accept()
            with connection:
                connection.recv(1024)
                connection.sendall(b"garbage\r\n\r\n")

        thread = threading.Thread(target=answer_garbage)
        thread.start()
        assert cli.main(["healthcheck"]) == 1
        thread.join()
    assert "health check failed" in capsys.readouterr().err


def test_healthcheck_fails_with_1_on_invalid_config(monkeypatch, server, capsys):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", "ftp://feedora.example.com")
    assert cli.main(["healthcheck"]) == 1
    assert "FEEDORA_PUBLIC_URL must start with" in capsys.readouterr().err
