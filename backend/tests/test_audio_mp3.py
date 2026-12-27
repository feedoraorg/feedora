# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.audio.mp3 import join, mp3_seconds, segments

# A frame header: MPEG-1 layer III, 128 kbit/s, 44.1 kHz.
FRAME = bytes([0xFF, 0xFB, 0x90, 0x00])


def test_segments_end_at_paragraphs_and_fill_up_to_the_limit():
    script = "Un deux.\n\nTrois quatre.\n\n\nCinq six sept."
    assert segments(script, limit=24) == ["Un deux.\n\nTrois quatre.", "Cinq six sept."]
    assert segments(script) == ["Un deux.\n\nTrois quatre.\n\nCinq six sept."]
    assert segments("  \n\n ") == []


def test_a_long_paragraph_is_cut_at_sentences_then_words():
    paragraph = "Une phrase courte. Une autre phrase ici. Fin."
    assert segments(paragraph, limit=20) == [
        "Une phrase courte.",
        "Une autre phrase",
        "ici. Fin.",
    ]
    assert segments("abcdefghij", limit=4) == ["abcd", "efgh", "ij"]
    # Chinese sentences end with no space after them.
    assert segments("一二三。四五六。", limit=5) == ["一二三。", "四五六。"]
    assert segments("一二三。四五六。七。" + "x" * 8, limit=10) == [
        "一二三。四五六。七。",
        "x" * 8,
    ]


def test_every_segment_is_within_the_limit_and_keeps_every_word():
    script = "\n\n".join(" ".join(f"w{i}x{j}" for j in range(300)) for i in range(9))
    found = segments(script)
    assert all(len(segment) <= 4_000 for segment in found)
    assert " ".join(found).split() == script.split()


def frame(kbps=64, padding=0, mono=True):
    """An MPEG-2 layer III frame at 24 kHz, as Kokoro sends: 72 bytes a
    kilobit a second, over the rate."""
    index = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160).index(kbps)
    header = bytes(
        [0xFF, 0xF3, index << 4 | 1 << 2 | padding << 1, 0xC0 if mono else 0]
    )
    return header + bytes(72_000 * kbps // 24_000 + padding - 4)


def info(tag=b"Info", frames=67):
    """A chunk's own header frame, claiming its chunk's frames only."""
    body = bytes(9) + tag + (3).to_bytes(4, "big") + frames.to_bytes(4, "big")
    whole = frame(64)
    return whole[:4] + body + whole[4 + len(body) :]


ID3 = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 20]) + bytes(20)


def test_the_length_is_counted_from_every_frame():
    # 50 frames of 576 samples at 24 kHz, whatever their bitrates: 1.2 s.
    frames = b"".join(frame(kbps) for kbps in [32, 64, 160, 8, 48] * 10)
    assert mp3_seconds(frames) == pytest.approx(1.2)
    # Tags, a header frame and a cut last frame add nothing; a frame that
    # stray bytes follow can't be told from a false sync, so it's dropped.
    cut = 96 + 192 + 480 + 24 + 144  # after the first five frames
    noisy = ID3 + info() + frames[:cut] + b"junk" + frames[cut:] + frame()[:30]
    assert mp3_seconds(noisy) == pytest.approx(1.2 - 0.024)
    # A chunk cut short mid-frame, then the next one: the cut frame is
    # dropped, not run into the next chunk's header.
    chunk = info() + frame(64) * 10
    assert mp3_seconds(chunk[:-100] + chunk) == pytest.approx(19 * 0.024)
    # A sync in stray bytes near the end hides no frame after it.
    assert mp3_seconds(frame() * 3 + bytes([0xFF, 0xF3, 0xE4, 0]) + frame()) == (
        pytest.approx(4 * 0.024)
    )
    # A header frame with a CRC has its tag two bytes later.
    crc = frame(64)
    crc = crc[:1] + bytes([0xF2]) + crc[2:4] + bytes(2 + 9) + b"Info" + crc[19:]
    assert mp3_seconds(crc + frame() * 2) == pytest.approx(2 * 0.024)
    # MPEG-1 at 44.1 kHz, 128 kbit/s with padding: 1,152 samples a frame.
    mpeg1 = bytes([0xFF, 0xFB, 0x92, 0x00]) + bytes(418 - 4)
    assert mp3_seconds(mpeg1 * 441) == pytest.approx(11.52)


def test_chunks_are_joined_under_one_header_with_their_whole_count():
    chunk = (
        ID3
        + info()
        + b"".join(frame(kbps, n % 2) for n, kbps in enumerate([32, 64, 96] * 20))
    )
    other = info(b"Xing", frames=5) + frame(160) * 5
    joined = join([chunk, chunk, other])
    audio = b"".join(frame(kbps, n % 2) for n, kbps in enumerate([32, 64, 96] * 20))
    xing = joined[: len(joined) - 2 * len(audio) - 5 * len(frame(160))]
    # One Xing frame first, then the audio frames alone, in order.
    assert joined.endswith(audio + audio + frame(160) * 5)
    assert joined.count(b"Xing") == 1 and b"Info" not in joined and b"ID3" not in joined
    tag = xing.index(b"Xing")
    assert int.from_bytes(xing[tag + 8 : tag + 12], "big") == 125
    assert int.from_bytes(xing[tag + 12 : tag + 16], "big") == len(joined)
    assert mp3_seconds(xing) is None  # it holds no audio
    assert mp3_seconds(joined) == pytest.approx(125 * 576 / 24_000)
    # Its seek table rises from the first audio frame to near the end.
    toc = xing[tag + 16 : tag + 116]
    assert toc[0] == len(xing) * 256 // len(joined) and list(toc) == sorted(toc)


@pytest.mark.parametrize(
    "parts",
    [
        [b"not audio"],
        [frame(), b""],
        [frame(), bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)],
    ],
    ids=["no frames", "an empty segment", "different rates"],
)
def test_segments_without_frames_or_of_different_rates_cant_be_joined(parts):
    with pytest.raises(ValueError):
        join(parts)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"OggS....",
        bytes([0xFF, 0xFD, 0x90, 0x00]),
        bytes([0xFF, 0xFB, 0xF0, 0]),
        bytes([0xFF, 0xFB, 0x9C, 0]),
    ],
    ids=["empty", "not mp3", "layer II", "bad bitrate", "reserved sample rate"],
)
def test_no_length_without_a_layer_iii_frame(data):
    assert mp3_seconds(data) is None
