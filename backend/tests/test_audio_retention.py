import asyncio
import json
import os
from datetime import UTC, datetime, timedelta

from test_audio import MP3, add_digest

from feedora.audio.job import audio_dir, audio_path
from feedora.audio.retention import remove_old_audio
from feedora.core.db import db_time, transaction

NOW = datetime(2026, 11, 20, 12, tzinfo=UTC)


def with_audio(db, folder, days_old, now=NOW):
    """A digest whose MP3 was made `days_old` days ago."""
    digest_id = add_digest(db)
    with transaction(db):
        db.execute(
            "UPDATE digests SET audio_status = 'ready', script = 'Bonjour.',"
            " audio_file = ?, audio_created_at = ? WHERE id = ?",
            (
                f"{digest_id}.mp3",
                db_time(now - timedelta(days=days_old)),
                digest_id,
            ),
        )
    folder.mkdir(exist_ok=True)
    (folder / f"{digest_id}.mp3").write_bytes(MP3)
    return digest_id


def test_old_mp3s_go_and_their_scripts_stay(run, app):
    async def body(db, headers):
        folder = audio_dir(app.state.config.data_dir)
        old = with_audio(db, folder, 31)
        recent = with_audio(db, folder, 29)
        removed = remove_old_audio(db, folder, NOW, 30)
        forever = remove_old_audio(db, folder, NOW, 0)
        rows = db.execute(
            "SELECT id, audio_status, script, audio_file FROM digests ORDER BY id"
        ).fetchall()
        files = sorted(path.name for path in folder.glob("*.mp3"))
        return old, recent, removed, forever, rows, files

    old, recent, removed, forever, rows, files = run(body)
    assert (removed, forever) == (1, 0)
    assert rows == [
        (old, "ready", "Bonjour.", None),
        (recent, "ready", "Bonjour.", f"{recent}.mp3"),
    ]
    assert files == [f"{recent}.mp3"]


def test_stray_files_go_but_a_job_s_and_the_previews_stay(run, app):
    async def body(db, headers):
        folder = audio_dir(app.state.config.data_dir)
        kept = with_audio(db, folder, 1)
        making = add_digest(db)
        with transaction(db):
            db.execute(
                "UPDATE digests SET audio_status = 'making' WHERE id = ?", (making,)
            )
        # Being written by its job, not named yet.
        audio_path(app.state.config.data_dir, making).write_bytes(MP3)
        (folder / "999.mp3").write_bytes(MP3)
        (folder / "notes.mp3").write_bytes(MP3)
        previews = folder / "previews"
        previews.mkdir()
        (previews / "abc.mp3").write_bytes(MP3)
        # Left by a crash mid-write, and one being written now.
        crashed = folder / "tmpold.part"
        crashed.write_bytes(MP3)
        hours_ago = (NOW - timedelta(hours=2)).timestamp()
        os.utime(crashed, (hours_ago, hours_ago))
        writing = folder / "tmpnew.part"
        writing.write_bytes(MP3)
        os.utime(writing, (NOW.timestamp(), NOW.timestamp()))
        remove_old_audio(db, folder, NOW, 0)
        return (
            sorted(path.name for path in folder.glob("*.mp3"))
            + sorted(path.name for path in folder.glob("*.part")),
            (previews / "abc.mp3").exists(),
            kept,
            making,
        )

    files, preview, kept, making = run(body)
    assert files == [*sorted([f"{kept}.mp3", f"{making}.mp3"]), "tmpnew.part"]
    assert preview


def test_the_count_and_a_lower_setting_delete_at_once(run, app, asgi_get):
    async def body(db, headers):
        folder = audio_dir(app.state.config.data_dir)
        now = datetime.now(UTC)
        old = with_audio(db, folder, 40, now)
        with_audio(db, folder, 10, now)
        counts = []
        for days in (0, 7, 30, 365):
            reply = await asgi_get(
                app, f"/api/settings/audio-removal?days={days}", headers
            )
            counts.append(json.loads(reply.body)["files"])
        bad = await asgi_get(app, "/api/settings/audio-removal?days=10", headers)
        await asgi_get(
            app,
            "/api/settings",
            {**headers, "content-type": "application/json"},
            method="PATCH",
            content=json.dumps({"audio_keep_days": 7}).encode(),
        )
        for _ in range(200):
            if not audio_path(app.state.config.data_dir, old).exists():
                break
            await asyncio.sleep(0.01)
        return counts, bad.status, audio_path(app.state.config.data_dir, old).exists()

    counts, bad, still_there = run(body)
    # Forever, a week, a month, a year.
    assert counts == [0, 2, 1, 0]
    assert bad == 422
    assert not still_there


def test_a_wav_digest_s_file_stays_and_a_stray_wav_goes(run, app):
    async def body(db, headers):
        folder = audio_dir(app.state.config.data_dir)
        kept = with_audio(db, folder, 1)
        with transaction(db):
            db.execute(
                "UPDATE digests SET audio_file = ? WHERE id = ?", (f"{kept}.wav", kept)
            )
        (folder / f"{kept}.mp3").rename(folder / f"{kept}.wav")
        (folder / "999.wav").write_bytes(MP3)
        old = with_audio(db, folder, 40)
        with transaction(db):
            db.execute(
                "UPDATE digests SET audio_file = ? WHERE id = ?", (f"{old}.wav", old)
            )
        (folder / f"{old}.mp3").rename(folder / f"{old}.wav")
        remove_old_audio(db, folder, NOW, 30)
        return kept, sorted(path.name for path in folder.iterdir() if path.is_file())

    kept, files = run(body)
    assert files == [f"{kept}.wav"]
