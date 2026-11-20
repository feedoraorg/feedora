"""The script's segments, one speech call each, and the joined MP3's length.

The segments' MP3s are joined by byte concatenation, which players accept as
one stream, so ffmpeg isn't needed; the length comes from the first frame's
bitrate, which a speech API keeps constant."""

import re

SEGMENT_CHARS = 4_000
"""The longest text of one speech call, under OpenAI's 4,096 characters."""

# Chinese and Japanese sentences end with no space after them.
_CJK_ENDS = "\u3002\uff01\uff1f"
_SENTENCE_END = re.compile(rf"(?<=[.!?…])\s+|(?<=[{_CJK_ENDS}])")

# Kilobits a second by bitrate index, for MPEG-1 and for MPEG-2 and 2.5,
# layer III.
_BITRATES = {
    1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}


def segments(script: str, limit: int = SEGMENT_CHARS) -> list[str]:
    """The script in pieces of at most `limit` characters, each ending at a
    paragraph's end; a longer paragraph ends at a sentence's, else at a space,
    else where it must."""
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n", script):
        paragraph = " ".join(paragraph.split())
        if paragraph:
            pieces.extend(_split(paragraph, limit))
    found: list[str] = []
    for piece in pieces:
        if found and len(found[-1]) + 2 + len(piece) <= limit:
            found[-1] += "\n\n" + piece
        else:
            found.append(piece)
    return found


def _split(paragraph: str, limit: int) -> list[str]:
    """A paragraph over `limit` cut at its sentences, then words."""
    parts: list[str] = []
    for sentence in _SENTENCE_END.split(paragraph):
        if not sentence:
            continue
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit + 1)
            if cut <= 0:
                cut = limit
            parts.append(sentence[:cut].rstrip())
            sentence = sentence[cut:].lstrip()
        # No space after a Chinese or Japanese sentence.
        space = "" if parts and parts[-1][-1] in _CJK_ENDS else " "
        if parts and len(parts[-1]) + len(space) + len(sentence) <= limit:
            parts[-1] += space + sentence
        elif sentence:
            parts.append(sentence)
    return parts


def mp3_seconds(data: bytes) -> float | None:
    """The length of a constant-bitrate MP3 from its size and first frame
    header, after any ID3v2 tag; None when no layer III frame starts there."""
    start = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        size = 0
        for byte in data[6:10]:
            size = size << 7 | byte & 0x7F
        # A footer, flagged in the tag's header, adds 10 bytes.
        start = 10 + size + (10 if data[5] & 0x10 else 0)
    header = data[start : start + 4]
    if len(header) < 4 or header[0] != 0xFF or header[1] & 0xE0 != 0xE0:
        return None
    version = (header[1] >> 3) & 0b11  # 3: MPEG-1, 2: MPEG-2, 0: MPEG-2.5
    layer = (header[1] >> 1) & 0b11  # 1: layer III
    index = header[2] >> 4
    # Version 1 and sample rate 3 are reserved; bitrate 0 is free, 15 bad.
    if version == 1 or layer != 1 or not 0 < index < 15 or header[2] & 0x0C == 0x0C:
        return None
    kbps = _BITRATES[1 if version == 3 else 2][index]
    return (len(data) - start) * 8 / (kbps * 1000)
