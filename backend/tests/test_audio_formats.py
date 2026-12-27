# SPDX-License-Identifier: AGPL-3.0-only

import io
import wave

import pytest
from test_audio import MP3

from feedora.audio.formats import from_pcm, join, seconds, suffix

WAV = from_pcm(bytes(100))


def test_pcm_becomes_a_wav_of_its_rate():
    data = from_pcm(bytes(48_000), 24_000)
    with wave.open(io.BytesIO(data)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (
            1,
            2,
            24_000,
        )
        assert wav.getnframes() == 24_000
    assert (suffix(data), seconds(data)) == (".wav", 1.0)


def test_mp3_segments_are_joined_as_their_frames_under_one_header():
    joined = join([MP3, MP3])
    assert joined.endswith(MP3 + MP3) and joined.count(b"Xing") == 1
    assert (suffix(joined), seconds(joined)) == (
        ".mp3",
        pytest.approx(0.1567, abs=1e-4),
    )


def test_wav_segments_are_joined_as_their_samples_under_one_header():
    joined = join(
        [from_pcm(b"\x01\x00" * 10, 24_000), from_pcm(b"\x02\x00" * 5, 24_000)]
    )
    with wave.open(io.BytesIO(joined)) as wav:
        assert wav.readframes(wav.getnframes()) == b"\x01\x00" * 10 + b"\x02\x00" * 5


@pytest.mark.parametrize(
    "parts",
    [
        [MP3, from_pcm(bytes(10), 24_000)],
        [from_pcm(bytes(10), 24_000), from_pcm(bytes(10), 16_000)],
        # Floating-point samples, format 3, which `wave` doesn't read.
        [WAV[:20] + b"\x03" + WAV[21:]],
        [WAV[:20]],
        [from_pcm(b"")],
    ],
    ids=["formats", "rates", "float samples", "cut in its header", "no samples"],
)
def test_segments_that_differ_or_cant_be_read_cant_be_joined(parts):
    with pytest.raises(ValueError):
        join(parts)
