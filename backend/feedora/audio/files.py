# SPDX-License-Identifier: AGPL-3.0-only

"""Where the audio digests' episodes are kept (architecture §12, Files):
`<digest id>-<episode number>.mp3`, or `.wav` from a PCM-only model."""

from pathlib import Path

from feedora.ai.speech import AUDIO_DIR_NAME
from feedora.audio.formats import SUFFIXES


def audio_dir(data_dir: Path) -> Path:
    """The audio digests' folder; the Speech previews are in a folder of it."""
    return data_dir / AUDIO_DIR_NAME


def audio_path(data_dir: Path, digest_id: int, number: int, kind: str = ".mp3") -> Path:
    """An episode's audio file: an MP3, or (`kind` `.wav`) a WAV."""
    return audio_dir(data_dir) / f"{digest_id}-{number}{kind}"


def episode_files(digest_id: int, number: int) -> set[str]:
    """The names an episode's file may have, in either format: a digest's
    audio from before episodes is its episode 1, under the digest's id."""
    names = {f"{digest_id}-{number}{kind}" for kind in SUFFIXES}
    if number == 1:
        names |= {f"{digest_id}{kind}" for kind in SUFFIXES}
    return names


def remove_audio(data_dir: Path, digest_id: int, number: int | None = None) -> None:
    """Deletes an episode's audio file, or with no `number` every episode's
    of the digest, whichever format it is in."""
    folder = audio_dir(data_dir)
    if number is not None:
        names = episode_files(digest_id, number)
    elif folder.is_dir():
        names = {
            path.name
            for path in folder.glob(f"{digest_id}*")
            if path.stem == str(digest_id) or path.stem.startswith(f"{digest_id}-")
        }
    else:
        names = set()
    for name in names:
        (folder / name).unlink(missing_ok=True)
