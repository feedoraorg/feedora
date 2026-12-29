# SPDX-License-Identifier: AGPL-3.0-only

"""Where the audio digests' episodes are kept (architecture §12, Files):
`<digest id>-<episode number>-<job>.mp3`, or `.wav` from a PCM-only model.
The job's random number makes the name the audio's own: a database restored
from a copy never finds a later digest's audio under a name it kept."""

from pathlib import Path

from feedora.ai.speech import AUDIO_DIR_NAME
from feedora.audio.formats import SUFFIXES


def audio_dir(data_dir: Path) -> Path:
    """The audio digests' folder; the Speech previews are in a folder of it."""
    return data_dir / AUDIO_DIR_NAME


def audio_path(
    data_dir: Path, digest_id: int, number: int, job: int, kind: str = ".mp3"
) -> Path:
    """The file of an episode's audio made by `job`: an MP3, or (`kind`
    `.wav`) a WAV."""
    return audio_dir(data_dir) / f"{digest_id}-{number}-{job}{kind}"


def remove_audio(data_dir: Path, digest_id: int, number: int | None = None) -> None:
    """Deletes an episode's audio files, or with no `number` every episode's
    of the digest, whichever format and job they are from. The names from
    before 1.0 had no job, and those from before episodes no number: episode
    1's."""
    folder = audio_dir(data_dir)
    if not folder.is_dir():
        return
    stem = str(digest_id) if number is None else f"{digest_id}-{number}"
    stems = {stem, str(digest_id)} if number == 1 else {stem}
    for path in folder.glob(f"{digest_id}*"):
        if path.suffix in SUFFIXES and (
            path.stem in stems or path.stem.startswith(f"{stem}-")
        ):
            path.unlink(missing_ok=True)
