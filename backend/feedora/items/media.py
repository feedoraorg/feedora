# SPDX-License-Identifier: AGPL-3.0-only

"""An article's media file: the audio or video file a feed entry carries, such
as a podcast episode's enclosure (architecture §7.2), which the reader plays."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

# Longer addresses are not kept: no real file needs one.
MAX_URL = 2048

# The types taken from a file name's extension, when the feed declares none or
# a generic one.
_EXTENSIONS = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "oga": "audio/ogg",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
}
# feedparser gives an Atom enclosure link without a type `text/html`.
_GENERIC = {"", "application/octet-stream", "binary/octet-stream", "text/html"}
# A MIME type, lowercased, without its parameters.
_TYPE = re.compile(r"(audio|video)/[a-z0-9.+-]+")
# Playlists of a stream (HLS), which no browser but Safari plays.
_PLAYLIST = re.compile(r".*mpegurl")
# Seconds may carry a fraction, which is dropped.
_CLOCK = re.compile(r"(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})(?:\.\d+)?")
_SECONDS = re.compile(r"\d{1,12}(?:\.\d+)?")


@dataclass(frozen=True)
class Media:
    url: str
    type: str
    # Its length, when the feed says.
    seconds: int | None = None


def media_type(declared: str | None, url: str) -> str | None:
    """The file's audio or video type: the declared one, else the one of its
    name's extension when the feed declares none or a generic one; None when
    it is neither audio nor video."""
    declared = (declared or "").split(";")[0].strip().lower()
    if declared not in _GENERIC:
        playable = _TYPE.fullmatch(declared) and not _PLAYLIST.fullmatch(declared)
        return declared if playable else None
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _EXTENSIONS.get(extension)


def duration(value: object) -> int | None:
    """A length in seconds from a number of seconds or a clock time (M:SS,
    H:MM:SS), as `itunes:duration` gives it; None when it reads as neither."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return int(value) if 0 < value < 10**7 else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if _SECONDS.fullmatch(text):
        whole = int(float(text))
        return whole if 0 < whole < 10**7 else None
    match = _CLOCK.fullmatch(text)
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    if (hours and minutes > 59) or seconds > 59:
        return None
    return hours * 3600 + minutes * 60 + seconds or None


def media(url: object, declared: object, seconds: int | None = None) -> Media | None:
    """The media file at `url`, when it is a web address of an audio or video
    file."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:  # such as an unclosed `[` in the host
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if len(url) > MAX_URL:
        return None
    kind = media_type(declared if isinstance(declared, str) else None, url)
    return Media(url, kind, seconds) if kind else None
