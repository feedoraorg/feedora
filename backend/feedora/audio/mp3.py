# SPDX-License-Identifier: AGPL-3.0-only

"""The script's segments, one speech call each, and their MP3s joined as one
file (architecture §12, Speech).

A speech API may answer one call with many MP3 chunks, each with its own
header frame (Kokoro sends variable-bitrate MP3 so), the first of which then
claims the length of its own chunk only. Joining keeps the audio frames alone
and writes one Xing frame with their total first, so players read the whole
length and seek in it; the length is counted from the frames, so ffmpeg isn't
needed."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

SEGMENT_CHARS = 4_000
"""The longest text of one speech call, under OpenAI's 4,096 characters."""

# Chinese and Japanese sentences end with no space after them.
_CJK_ENDS = "\u3002\uff01\uff1f"
_SENTENCE_END = re.compile(rf"(?<=[.!?…])\s+|(?<=[{_CJK_ENDS}])")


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


# Kilobits a second by bitrate index, for MPEG-1 and for MPEG-2 and 2.5,
# layer III.
_BITRATES = {
    1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
# Samples a second by sample rate index, for MPEG-1, 2 and 2.5 (version bits
# 3, 2 and 0).
_RATES = {
    3: (44_100, 48_000, 32_000),
    2: (22_050, 24_000, 16_000),
    0: (11_025, 12_000, 8_000),
}

_TOC = 100
"""A Xing frame's seek table: the byte position at each percent of the time."""
_XING_BYTES = 4 + 4 + 4 + 4 + _TOC
"""Its tag, flags, frame count, byte count and seek table."""
_XING_FLAGS = 0b111


@dataclass(frozen=True)
class _Frame:
    start: int
    end: int
    version: int
    rate: int
    mono: bool
    crc: bool

    @property
    def samples(self) -> int:
        return 1152 if self.version == 3 else 576

    @property
    def side_info(self) -> int:
        """The bytes after the header before a Xing tag."""
        if self.version == 3:
            return 17 if self.mono else 32
        return 9 if self.mono else 17


def _frame(data: bytes, start: int) -> _Frame | None:
    """The layer III frame whose header starts at `start`, None if none."""
    header = data[start : start + 4]
    if len(header) < 4 or header[0] != 0xFF or header[1] & 0xE0 != 0xE0:
        return None
    version = (header[1] >> 3) & 0b11  # 3: MPEG-1, 2: MPEG-2, 0: MPEG-2.5
    layer = (header[1] >> 1) & 0b11  # 1: layer III
    index, rate_index = header[2] >> 4, (header[2] >> 2) & 0b11
    # Version 1 and sample rate 3 are reserved; bitrate 0 is free, 15 bad.
    if version == 1 or layer != 1 or not 0 < index < 15 or rate_index == 3:
        return None
    kbps = _BITRATES[1 if version == 3 else 2][index]
    rate = _RATES[version][rate_index]
    padding = (header[2] >> 1) & 1
    per_kbps = 144_000 if version == 3 else 72_000
    end = start + per_kbps * kbps // rate + padding
    mono, crc = header[3] >> 6 == 0b11, not header[1] & 1
    return _Frame(start, end, version, rate, mono, crc)


def _tag_end(data: bytes, start: int) -> int | None:
    """The end of an ID3 tag starting at `start`, None if none does."""
    if data[start : start + 3] == b"ID3" and len(data) >= start + 10:
        size = 0
        for byte in data[start + 6 : start + 10]:
            size = size << 7 | byte & 0x7F
        # A footer, flagged in the tag's header, adds 10 bytes.
        return start + 10 + size + (10 if data[start + 5] & 0x10 else 0)
    if data[start : start + 3] == b"TAG":  # ID3v1, 128 bytes
        return start + 128
    return None


def _is_header(data: bytes, frame: _Frame) -> bool:
    """A Xing, Info or VBRI frame: no audio, its own length only."""
    # A frame with a CRC has its 2 bytes after the header.
    tag = frame.start + 4 + 2 * frame.crc + frame.side_info
    return data[tag : tag + 4] in (b"Xing", b"Info") or (
        data[frame.start + 36 : frame.start + 40] == b"VBRI"
    )


def _followed(data: bytes, frame: _Frame) -> bool:
    """The frame ends where the data, a tag, or a frame of its kind starts,
    so a sync in stray bytes, or a chunk cut short, isn't taken as one."""
    if frame.end >= len(data):
        return frame.end == len(data)
    if _tag_end(data, frame.end) is not None:
        return True
    after = _frame(data, frame.end)
    return after is not None and (after.version, after.rate) == (
        frame.version,
        frame.rate,
    )


def _frames(data: bytes) -> Iterator[_Frame]:
    """The audio frames, past tags, header frames and bytes that start
    none."""
    at = 0
    while at < len(data):
        tag = _tag_end(data, at)
        if tag is not None:
            at = tag
            continue
        frame = _frame(data, at)
        if frame is None or not _followed(data, frame):
            at += 1
            continue
        if not _is_header(data, frame):
            yield frame
        at = frame.end


def join(parts: list[bytes]) -> bytes:
    """MP3 segments as one file: their audio frames after one Xing frame
    that gives their count, size and seek table. ValueError when a segment
    has no audio frame, or the segments differ in rate or version."""
    audio: list[bytes] = []
    first: _Frame | None = None
    for part in parts:
        frames = list(_frames(part))
        if not frames:
            raise ValueError("a segment without MP3 frames")
        if first is None:
            first, header = frames[0], part[frames[0].start : frames[0].start + 4]
        if any((f.version, f.rate) != (first.version, first.rate) for f in frames):
            raise ValueError("segments of different rates")
        audio.extend(part[frame.start : frame.end] for frame in frames)
    if first is None:
        raise ValueError("no segments")
    return _xing(header, first, audio) + b"".join(audio)


def _xing(source: bytes, first: _Frame, audio: list[bytes]) -> bytes:
    """A silent frame like the first audio frame, at the lowest bitrate whose
    frame holds the Xing tag, carrying the frames' count and bytes."""
    version_bits = 1 if first.version == 3 else 2
    per_kbps = 144_000 if first.version == 3 else 72_000
    needed = 4 + first.side_info + _XING_BYTES
    index = next(
        i
        for i, kbps in enumerate(_BITRATES[version_bits])
        if i and per_kbps * kbps // first.rate >= needed
    )
    size = per_kbps * _BITRATES[version_bits][index] // first.rate
    rate_index = _RATES[first.version].index(first.rate)
    header = bytes(
        [
            0xFF,
            0xE0 | first.version << 3 | 1 << 1 | 1,  # layer III, no CRC
            index << 4 | rate_index << 2,
            source[3],
        ]
    )
    total = size + sum(len(frame) for frame in audio)
    toc = bytearray(_TOC)
    position, count = size, len(audio)
    starts = []
    for frame in audio:
        starts.append(position)
        position += len(frame)
    for percent in range(_TOC):
        at = starts[min(count - 1, percent * count // _TOC)]
        toc[percent] = min(255, at * 256 // total)
    tag = (
        b"Xing"
        + _XING_FLAGS.to_bytes(4, "big")
        + count.to_bytes(4, "big")
        + total.to_bytes(4, "big")
        + bytes(toc)
    )
    body = bytes(first.side_info) + tag
    return header + body + bytes(size - 4 - len(body))


def mp3_seconds(data: bytes) -> float | None:
    """The length of an MP3 from its audio frames, each its samples over its
    rate; None when it has none."""
    total = 0.0
    found = False
    for frame in _frames(data):
        total += frame.samples / frame.rate
        found = True
    return total if found else None
