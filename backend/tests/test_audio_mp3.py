import pytest

from feedora.audio.mp3 import mp3_seconds, segments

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


def test_the_length_comes_from_the_first_frames_bitrate():
    # 16,000 bytes at 128 kbit/s: one second.
    assert mp3_seconds(FRAME + bytes(15_996)) == pytest.approx(1.0)
    # After an ID3v2 tag of 20 bytes (its size in 7-bit bytes).
    tag = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 20]) + bytes(20)
    assert mp3_seconds(tag + FRAME + bytes(15_996)) == pytest.approx(1.0)
    # MPEG-2 layer III, 64 kbit/s, as at a 24 kHz rate.
    assert mp3_seconds(bytes([0xFF, 0xF3, 0x80, 0x00]) + bytes(7_996)) == 1.0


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
