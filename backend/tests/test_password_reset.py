# SPDX-License-Identifier: AGPL-3.0-only

from datetime import UTC, datetime

import pytest

from feedora import cli
from feedora.auth import password_reset
from feedora.auth.accounts import create_account
from feedora.auth.passwords import hash_password, verify_password
from feedora.auth.sessions import create_session
from feedora.core.config import load_config
from feedora.core.db import FILE_NAME, start_database, transaction

OLD_PASSWORD = "Feedora1"
NEW_PASSWORD = "Reset2Feedora"


@pytest.fixture
def config(tmp_path):
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
        }
    )


@pytest.fixture
def server(config):
    """The database of a running Feedora with its account signed in on two devices;
    its connections stay open through the test."""
    db = start_database(config.data_dir)
    now = datetime.now(UTC)
    with transaction(db.writer):
        user_id = create_account(
            db.writer, "Reader", hash_password(OLD_PASSWORD), "admin", now
        )
        create_session(db.writer, user_id, now)
        create_session(db.writer, user_id, now)
    yield db
    db.close()


class typed:
    """Stands in for getpass: the answers in turn, and the prompts it was given."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, text):
        self.prompts.append(text)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def password_hash(db):
    return db.reader.execute("SELECT password_hash FROM users").fetchone()[0]


def session_count(db):
    return db.reader.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]


def test_sets_the_new_password_and_signs_out_every_device(config, server, capsys):
    prompt = typed(NEW_PASSWORD, NEW_PASSWORD)
    assert password_reset.reset_password(config, prompt) == 0
    assert prompt.prompts == ["New password: ", "Repeat the new password: "]
    assert verify_password(NEW_PASSWORD, password_hash(server))
    assert session_count(server) == 0
    out = capsys.readouterr().out
    assert "Account: Reader" in out
    assert "Password changed" in out


def test_a_password_breaking_the_rules_changes_nothing(config, server, capsys):
    before = password_hash(server)
    prompt = typed("reader", "reader")
    assert password_reset.reset_password(config, prompt) == 1
    # Refused before it is asked again.
    assert prompt.prompts == ["New password: "]
    assert password_hash(server) == before
    assert session_count(server) == 2
    err = capsys.readouterr().err
    assert "8 to 256 characters, an uppercase letter, a digit" in err
    assert "to differ from the username" in err


def test_two_different_passwords_change_nothing(config, server, capsys):
    before = password_hash(server)
    assert password_reset.reset_password(config, typed(NEW_PASSWORD, "Other3pass")) == 1
    assert password_hash(server) == before
    assert session_count(server) == 2
    assert "The two passwords differ" in capsys.readouterr().err


@pytest.mark.parametrize("interrupt", [EOFError(), KeyboardInterrupt()])
def test_a_cancelled_prompt_changes_nothing(config, server, capsys, interrupt):
    before = password_hash(server)
    assert password_reset.reset_password(config, typed(NEW_PASSWORD, interrupt)) == 1
    assert password_hash(server) == before
    assert session_count(server) == 2
    assert "Cancelled" in capsys.readouterr().err


def test_a_username_is_shown_without_control_characters(config, server, capsys):
    with transaction(server.writer):
        server.writer.execute("UPDATE users SET username = 'Re\x1b[2Jader'")
    password_reset.reset_password(config, typed(NEW_PASSWORD, NEW_PASSWORD))
    assert "Account: Re?[2Jader" in capsys.readouterr().out


def test_before_setup_it_points_to_the_setup_code(config, capsys):
    start_database(config.data_dir).close()
    assert password_reset.reset_password(config, typed()) == 1
    assert "No account yet" in capsys.readouterr().err


def test_without_a_database_it_creates_none(config, capsys):
    assert password_reset.reset_password(config, typed()) == 1
    assert not (config.data_dir / FILE_NAME).exists()
    assert "No database at" in capsys.readouterr().err


def test_a_database_not_set_up_gives_a_message(config, capsys):
    (config.data_dir / FILE_NAME).touch()
    assert password_reset.reset_password(config, typed()) == 1
    assert "The database refused the change" in capsys.readouterr().err


def test_the_command_line_runs_it(monkeypatch, config, server):
    monkeypatch.setenv("FEEDORA_PUBLIC_URL", config.public_url)
    monkeypatch.setenv("FEEDORA_DATA_DIR", str(config.data_dir))
    monkeypatch.setattr(
        password_reset.getpass, "getpass", typed(NEW_PASSWORD, NEW_PASSWORD)
    )
    assert cli.main(["reset-password"]) == 0
    assert verify_password(NEW_PASSWORD, password_hash(server))
