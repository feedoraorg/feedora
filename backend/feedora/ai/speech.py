"""`POST /api/ai/speech-preview`: the Speech setting's voice saying one fixed
English sentence. It is spoken once for a provider, model and voice, stored in
`/data/audio/previews/` and returned from there without a call afterwards
(architecture §12). The call counts in usage like any speech call. Previews
are never pruned: each is a few dozen kB, paid once. A model that returns
only PCM gets a WAV preview."""

import asyncio
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from feedora.ai.calls import speak
from feedora.ai.models import read_target
from feedora.audio.formats import MEDIA_TYPES, SUFFIXES, suffix
from feedora.core.problems import Problem

router = APIRouter(prefix="/ai/speech-preview")

AUDIO_DIR_NAME = "audio"
PREVIEWS_DIR_NAME = "previews"

# About $0.002 at ElevenLabs' price, in English whatever the output language:
# a sample to judge the voice by.
SENTENCE = (
    "Hello! This is how this voice sounds in Feedora. Your audio digests"
    " will be read aloud like this, at this pace and in this tone."
)


@router.post(
    "",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def speech_preview(
    request: Request,
) -> FileResponse:
    """The stored preview of the Speech setting's provider, model and voice,
    spoken first if there is none."""
    state = request.app.state
    db = state.db.writer
    target, setting = read_target(db, state.secrets, "speech")
    if setting.voice is None:
        raise Problem(409, "speech_no_voice", "Choose a voice for Speech first.")
    found = [
        path
        for kept in SUFFIXES
        if (
            path := preview_path(
                state.config.data_dir,
                target.base_url,
                target.model,
                setting.voice,
                kept,
            )
        ).is_file()
    ]
    if found:
        path = found[0]
    else:
        audio = await speak(state.ai_client, db, target, SENTENCE, setting.voice)
        path = preview_path(
            state.config.data_dir,
            target.base_url,
            target.model,
            setting.voice,
            suffix(audio),
        )
        await asyncio.to_thread(store_whole, path, audio)
    return FileResponse(path, media_type=MEDIA_TYPES[path.suffix])


def preview_path(
    data_dir: Path, base_url: str, model: str, voice: str, kind: str = ".mp3"
) -> Path:
    """Where the preview of a provider (by its address, which a reused id
    wouldn't tell apart), model and voice is stored, as an MP3 or (`kind`
    `.wav`) a WAV."""
    parts = (base_url, model, voice)
    key = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return data_dir / AUDIO_DIR_NAME / PREVIEWS_DIR_NAME / f"{key}{kind}"


def store_whole(path: Path, audio: bytes) -> None:
    """Written to a temporary file and moved into place, so a preview or an
    audio digest is whole or absent, also when two are written at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as file:
        try:
            file.write(audio)
            file.close()
            os.replace(file.name, path)
        except OSError:
            # A full disk: no partial file stays, since previews aren't pruned.
            Path(file.name).unlink(missing_ok=True)
            raise
