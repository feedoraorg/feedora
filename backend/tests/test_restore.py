# SPDX-License-Identifier: AGPL-3.0-only

import gzip
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from articles import add_item, add_source

from feedora.core.config import load_config
from feedora.core.db import start_database, transaction
from feedora.system import restore as module
from feedora.system.restore import restore

NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
FEEDORA = [sys.executable, "-c", "from feedora.cli import main; exit(main())"]
KEPT = "before-restore-20261230T090000Z"


def config(data_dir):
    return load_config({"FEEDORA_DATA_DIR": str(data_dir)})


def fill(data_dir, title, audio="1-1-5.mp3"):
    """A stopped Feedora with an account, a source and an episode's audio."""
    db = start_database(data_dir)
    with transaction(db.writer):
        db.writer.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (1, 'reader', 'hash', 'admin', '2026-12-01T00:00:00Z')"
        )
    add_item(db.writer, add_source(db.writer, title=title), 1)
    db.close()
    (data_dir / "audio" / "previews").mkdir(parents=True)
    (data_dir / "audio" / audio).write_text(title)
    (data_dir / "audio" / "previews" / "voice.mp3").write_text("voice")
    return data_dir


def titles(database: Path):
    with closing(sqlite3.connect(database)) as db:
        return [title for [title] in db.execute("SELECT title FROM sources")]


def files(folder: Path):
    """Every file under a folder with its content."""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def current(tmp_path):
    data_dir = fill(tmp_path / "data", "Current")
    (data_dir / "backups").mkdir()
    (data_dir / "backups" / "pre-0088.db").write_text("before the upgrade")
    return data_dir


@pytest.fixture
def copy(tmp_path):
    return fill(tmp_path / "other", "Copy") / "feedora.db"


@pytest.mark.parametrize("compressed", [False, True])
def test_a_copy_takes_the_place_of_the_database_which_is_kept(
    current, copy, compressed, capsys
):
    if compressed:
        copy.write_bytes(gzip.compress(copy.read_bytes()))
    copy.chmod(0o644)

    assert restore(config(current), str(copy), NOW) == 0

    assert titles(current / "feedora.db") == ["Copy"]
    kept = current / "backups" / KEPT
    assert titles(kept / "feedora.db") == ["Current"]
    # The copies made before its upgrades went with it: a later upgrade must
    # not take one for a copy of the restored database.
    assert (kept / "pre-0088.db").read_text() == "before the upgrade"
    assert [path.name for path in (current / "backups").iterdir()] == [KEPT]
    assert (kept / "audio" / "1-1-5.mp3").read_text() == "Current"
    assert (current / "audio" / "previews" / "voice.mp3").exists()
    assert not list(current.glob("*.partial"))
    out = capsys.readouterr().out
    assert "The copy is in place (articles: 1, the newest from " in out
    assert str(kept) in out


def test_the_restored_database_is_for_its_own_user_only(current, copy):
    copy.chmod(0o644)
    subprocess.run(
        [*FEEDORA, "restore", str(copy)],
        env={"FEEDORA_DATA_DIR": str(current)},
        check=True,
    )
    assert (current / "feedora.db").stat().st_mode & 0o777 == 0o600


def test_a_copy_is_read_from_standard_input(current, copy):
    done = subprocess.run(
        [*FEEDORA, "restore", "-"],
        env={"FEEDORA_DATA_DIR": str(current)},
        input=gzip.compress(copy.read_bytes()),
        capture_output=True,
    )
    assert (done.returncode, done.stderr) == (0, b"")
    assert titles(current / "feedora.db") == ["Copy"]


def test_a_new_server_has_nothing_to_keep(tmp_path, copy, capsys):
    assert restore(config(tmp_path / "new"), str(copy), NOW) == 0
    assert titles(tmp_path / "new" / "feedora.db") == ["Copy"]
    assert "replaces" not in capsys.readouterr().out


def sql(path, *statements):
    with closing(sqlite3.connect(path, autocommit=True)) as db:
        for statement in statements:
            db.execute(statement)


def zero_a_page(path):
    """Damages one table only: the database still opens."""
    with closing(sqlite3.connect(path)) as db:
        [page] = db.execute(
            "SELECT rootpage FROM sqlite_schema WHERE name = 'highlights'"
        ).fetchone()
        [size] = db.execute("PRAGMA page_size").fetchone()
    with path.open("r+b") as file:
        file.seek((page - 1) * size)
        file.write(bytes(size))


@pytest.mark.parametrize(
    "spoil, reason",
    [
        (lambda p: p.write_bytes(b""), "isn't a database"),
        (lambda p: p.write_bytes(b"garbage" * 5000), "isn't a database"),
        (lambda p: p.write_bytes(p.read_bytes()[:8192]), "damaged"),
        (
            lambda p: p.write_bytes(gzip.compress(p.read_bytes())[:-2000]),
            "cut or damaged",
        ),
        (lambda p: (p.unlink(), sql(p, "CREATE TABLE t (x)")), "isn't a Feedora"),
        (lambda p: sql(p, "PRAGMA user_version = 9999"), "newer than this Feedora"),
        (lambda p: sql(p, "PRAGMA user_version = 71"), "from before Feedora 1.0"),
        (zero_a_page, "damaged"),
        (lambda p: sql(p, "DELETE FROM sources"), "rows are missing"),
        (lambda p: sql(p, "DELETE FROM users"), "no account"),
        (lambda p: p.unlink(), "No such file"),
    ],
)
def test_a_copy_that_isnt_whole_changes_nothing(current, copy, spoil, reason, capsys):
    spoil(copy)
    before = files(current)

    assert restore(config(current), str(copy), NOW) == 1

    assert reason in capsys.readouterr().err
    assert files(current) == before


def test_a_running_feedora_is_left_alone(current, copy, capsys):
    db = start_database(current)
    try:
        assert restore(config(current), str(copy), NOW) == 1
        assert "stop it first" in capsys.readouterr().err
        [title] = db.reader.execute("SELECT title FROM sources").fetchone()
        assert title == "Current"
    finally:
        db.close()


def test_the_last_changes_of_a_killed_feedora_are_kept(current, copy, tmp_path):
    db = start_database(current)
    db.writer.execute("UPDATE sources SET title = 'In the WAL'")
    killed = tmp_path / "killed"
    shutil.copytree(current, killed)
    db.close()
    assert (killed / "feedora.db-wal").stat().st_size

    assert restore(config(killed), str(copy), NOW) == 0

    assert titles(killed / "feedora.db") == ["Copy"]
    assert titles(killed / "backups" / KEPT / "feedora.db") == ["In the WAL"]


def test_a_damaged_database_is_replaced_and_kept_as_it_is(current, copy):
    (current / "feedora.db").write_bytes(b"garbage")
    (current / "feedora.db-wal").write_bytes(b"its WAL")

    assert restore(config(current), str(copy), NOW) == 0

    assert titles(current / "feedora.db") == ["Copy"]
    assert not (current / "feedora.db-wal").exists()
    kept = current / "backups" / KEPT
    assert (kept / "feedora.db").read_bytes() == b"garbage"
    assert (kept / "feedora.db-wal").read_bytes() == b"its WAL"


def test_cut_short_before_the_swap_the_database_is_whole(current, copy, monkeypatch):
    def cut(data_dir, staged):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(module, "_put", cut)
        with pytest.raises(KeyboardInterrupt):
            restore(config(current), str(copy), NOW)
    assert titles(current / "feedora.db") == ["Current"]
    assert (current / "backups" / "pre-0088.db").exists()

    later = NOW.replace(hour=10)
    assert restore(config(current), str(copy), later) == 0
    assert titles(current / "feedora.db") == ["Copy"]


def test_going_back_brings_the_audio_back(current, copy):
    restore(config(current), str(copy), NOW)
    # What the next start does with files no episode names.
    (current / "audio" / "1-1-5.mp3").unlink()

    kept = current / "backups" / KEPT / "feedora.db"
    assert restore(config(current), str(kept), NOW.replace(hour=10)) == 0

    assert titles(current / "feedora.db") == ["Current"]
    assert (current / "audio" / "1-1-5.mp3").read_text() == "Current"


def test_a_disk_without_hard_links_gets_copies(current, copy, monkeypatch):
    def refuse(source, target):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(module.os, "link", refuse)
    assert restore(config(current), str(copy), NOW) == 0
    kept = current / "backups" / KEPT
    assert titles(kept / "feedora.db") == ["Current"]
    assert (kept / "audio" / "1-1-5.mp3").read_text() == "Current"


def test_the_copy_before_an_upgrade_can_be_restored(current, copy):
    before = current / "backups" / "pre-0088.db"
    shutil.copy(copy, before)
    sql(before, "PRAGMA user_version = 87")

    assert restore(config(current), str(before), NOW) == 0

    assert titles(current / "feedora.db") == ["Copy"]
    assert titles(current / "backups" / KEPT / "pre-0088.db") == ["Copy"]
