"""`POST /api/ai/speech-preview`: the Speech setting's voice saying one fixed
sentence in the AI output language. It is spoken once for a provider, model
and voice, stored in `/data/audio/previews/` and returned from there without a
call afterwards (architecture §12). The call counts in usage like any speech
call. Previews are never pruned: each is a few dozen kB, paid once."""

import asyncio
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse

from feedora.ai.calls import speak
from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.tasks import Language
from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem

router = APIRouter(prefix="/ai/speech-preview")

AUDIO_DIR_NAME = "audio"
PREVIEWS_DIR_NAME = "previews"

# At most 150 characters (about $0.002 at ElevenLabs' price), for the AI output
# languages the settings list; any other language gets the English one.
SENTENCES = {
    "ar": "مرحبًا! هكذا يبدو هذا الصوت في Feedora. ستُقرأ ملخصاتك الصوتية بهذه"
    " الطريقة، وبهذه السرعة وبهذه النبرة.",
    "cs": "Dobrý den! Takto zní tento hlas ve Feedoře. Vaše zvukové přehledy"
    " budou čteny takto, tímto tempem a tímto tónem.",
    "de": "Hallo! So klingt diese Stimme in Feedora. Ihre Audio-Digests werden"
    " so vorgelesen, in diesem Tempo und in diesem Ton.",
    "en": "Hello! This is how this voice sounds in Feedora. Your audio digests"
    " will be read aloud like this, at this pace and in this tone.",
    "es": "¡Hola! Así suena esta voz en Feedora. Tus resúmenes de audio se"
    " leerán así, a este ritmo y con este tono.",
    "fr": "Bonjour ! Voici comment cette voix sonne dans Feedora. Vos digests"
    " audio seront lus ainsi, à ce rythme et sur ce ton.",
    "hi": "नमस्ते! Feedora में यह आवाज़ ऐसी सुनाई देती है। आपके ऑडियो सारांश इसी"
    " तरह, इसी गति और इसी लहजे में पढ़े जाएँगे।",
    "id": "Halo! Beginilah suara ini terdengar di Feedora. Ringkasan audio Anda"
    " akan dibacakan seperti ini, dengan kecepatan dan nada ini.",
    "it": "Ciao! Ecco come suona questa voce in Feedora. I tuoi digest audio"
    " verranno letti così, a questo ritmo e con questo tono.",
    "ja": "こんにちは。これが Feedora でのこの声の聞こえ方です。音声ダイジェストは"
    "このように、この速さとこの調子で読み上げられます。",
    "ko": "안녕하세요! Feedora에서 이 목소리는 이렇게 들립니다. 오디오"
    " 다이제스트는 이런 속도와 어조로 이렇게 읽힙니다.",
    "nl": "Hallo! Zo klinkt deze stem in Feedora. Je audiodigests worden zo"
    " voorgelezen, in dit tempo en op deze toon.",
    "pl": "Cześć! Tak brzmi ten głos w Feedorze. Twoje podsumowania audio będą"
    " czytane właśnie tak, w tym tempie i tym tonem.",
    "pt": "Olá! É assim que esta voz soa no Feedora. Os seus resumos em áudio"
    " serão lidos assim, neste ritmo e neste tom.",
    "ru": "Здравствуйте! Так звучит этот голос в Feedora. Ваши аудиодайджесты"
    " будут читаться так, в этом темпе и этим тоном.",
    "sv": "Hej! Så här låter den här rösten i Feedora. Dina ljudsammanfattningar"
    " läses upp så här, i den här takten och tonen.",
    "tr": "Merhaba! Bu ses Feedora'da böyle duyuluyor. Sesli özetleriniz bu"
    " hızda ve bu tonda böyle okunacak.",  # noqa: RUF001
    "vi": "Xin chào! Đây là giọng đọc này trong Feedora. Bản tóm tắt âm thanh"
    " của bạn sẽ được đọc như thế này, với tốc độ và giọng điệu này.",
    "zh-Hans": "你好！这就是这个声音在 Feedora 中的效果。你的音频摘要将以这样的"  # noqa: RUF001
    "语速和语气朗读。",
    "zh-Hant": "你好！這就是這個聲音在 Feedora 中的效果。你的音訊摘要將以這樣的"  # noqa: RUF001
    "語速和語氣朗讀。",
}
# Chinese regions written in Traditional characters, when the tag names no
# script.
TRADITIONAL_REGIONS = frozenset({"TW", "HK", "MO"})


@router.post(
    "",
    response_class=FileResponse,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def speech_preview(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> FileResponse:
    """The stored preview of the Speech setting's provider, model and voice,
    spoken first if there is none."""
    state = request.app.state
    db = state.db.writer
    target, setting = read_target(db, state.secrets, "speech")
    if setting.voice is None:
        raise Problem(409, "speech_no_voice", "Choose a voice for Speech first.")
    path = preview_path(
        state.config.data_dir, target.base_url, target.model, setting.voice
    )
    if not path.is_file():
        sentence = preview_sentence(output_language(db, session.user_id))
        audio = await speak(state.ai_client, db, target, sentence, setting.voice)
        await asyncio.to_thread(_store, path, audio)
    return FileResponse(path, media_type="audio/mpeg")


def preview_path(data_dir: Path, base_url: str, model: str, voice: str) -> Path:
    """Where the preview of a provider (by its address, which a reused id
    wouldn't tell apart), model and voice is stored."""
    key = hashlib.sha256("\n".join((base_url, model, voice)).encode()).hexdigest()
    return data_dir / AUDIO_DIR_NAME / PREVIEWS_DIR_NAME / f"{key}.mp3"


def preview_sentence(language: Language) -> str:
    """The sentence in `language`: its script decides between Simplified
    and Traditional Chinese, else its region; a language not listed gets
    English."""
    parts = language.tag.split("-")
    base = parts[0].lower()
    if base == "zh":
        rest = set(parts[1:])
        traditional = "Hant" in rest or (
            "Hans" not in rest and bool(rest & TRADITIONAL_REGIONS)
        )
        return SENTENCES["zh-Hant" if traditional else "zh-Hans"]
    return SENTENCES.get(base, SENTENCES["en"])


def _store(path: Path, audio: bytes) -> None:
    """Written to a temporary file and moved into place, so a preview is
    whole or absent, also when two are written at once."""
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
