# SPDX-License-Identifier: AGPL-3.0-only

"""The two formats speech arrives in (architecture §11.1, §12): MP3, and WAV
made from the raw PCM of a model that returns only that (Gemini TTS on
OpenRouter). The standard library writes WAV; MP3 encoding would need a native
dependency."""

import io
import wave

from feedora.audio import mp3
from feedora.audio.mp3 import mp3_seconds

PCM_RATE = 24_000
"""The rate of PCM whose answer doesn't give one: Gemini's and OpenAI's."""
MEDIA_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav"}
SUFFIXES = tuple(MEDIA_TYPES)


def from_pcm(pcm: bytes, rate: int = PCM_RATE) -> bytes:
    """16-bit little-endian mono PCM as a WAV file, which browsers play."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        # An odd last byte is half a sample.
        wav.writeframes(pcm[: len(pcm) // 2 * 2])
    return out.getvalue()


def suffix(data: bytes) -> str:
    """The file suffix of speech audio: `.wav` for a WAV, else `.mp3`."""
    return ".wav" if data[:4] == b"RIFF" and data[8:12] == b"WAVE" else ".mp3"


def join(parts: list[bytes]) -> bytes:
    """Segments as one file: MP3s as their audio frames under one Xing
    frame; WAVs as their samples under one header. ValueError for segments
    of different formats or rates, or one that can't be read: an MP3 without
    frames, a WAV without samples or of a kind `wave` doesn't read."""
    suffixes = {suffix(part) for part in parts}
    if len(suffixes) > 1:
        raise ValueError("segments of different formats")
    if suffixes != {".wav"}:
        return mp3.join(parts)
    params, frames = None, []
    for part in parts:
        try:
            with wave.open(io.BytesIO(part)) as wav:
                found = (wav.getnchannels(), wav.getsampwidth(), wav.getframerate())
                samples = wav.readframes(wav.getnframes())
        except (wave.Error, EOFError) as error:
            raise ValueError("a WAV that can't be read") from error
        if not samples:
            raise ValueError("a WAV without samples")
        if params not in (None, found):
            raise ValueError("segments of different rates")
        params = found
        frames.append(samples)
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        channels, width, rate = params or (1, 2, PCM_RATE)
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"".join(frames))
    return out.getvalue()


def seconds(data: bytes) -> float | None:
    """The audio's length: a WAV's frames over its rate, an MP3's counted
    from its frames; None when it can't be read."""
    if suffix(data) == ".mp3":
        return mp3_seconds(data)
    try:
        with wave.open(io.BytesIO(data)) as wav:
            return wav.getnframes() / wav.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        return None
