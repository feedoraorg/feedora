# SPDX-License-Identifier: AGPL-3.0-only

"""A YouTube video's transcript, from its caption tracks (architecture §7.2,
Transcripts), best effort: YouTube offers no official way to read them.

The player API is asked as the Android app asks it, which still answers with
caption tracks whose addresses need no proof-of-origin token; the chosen
track, srv3 XML, becomes paragraphs that each start with a link to their
moment in the video. Nothing is installed or run on a phone: the request
only names that client.
"""

import json
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from feedora.core.http import (
    Fetched,
    Fetcher,
    FetchError,
    HostPaused,
    Purpose,
    Unreachable,
    retry_after,
)
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import primary_subtag, text_language
from feedora.sources.sites import json_at, string
from feedora.sources.youtube import linked_video

PLAYER = "https://www.youtube.com/youtubei/v1/player"
# The client whose caption tracks need no token; youtube-transcript-api names
# the same one.
CLIENT = {"clientName": "ANDROID", "clientVersion": "20.10.38"}
# The answer "Reject all" to YouTube's cookie question, as for a channel page.
HEADERS = {"Cookie": "SOCS=CAI"}
# A paragraph ends at the first cue that ends a sentence this long after it
# began, in milliseconds, or at the first cue this long after, whatever it is.
SENTENCE_AFTER_MS = 30_000
PARAGRAPH_MS = 60_000
# A player answer that may change: captions not made yet, a live stream not
# started. A bot check (`LOGIN_REQUIRED`) is a refusal.
_LATER = frozenset({"OK", "LIVE_STREAM_OFFLINE"})
_REFUSED = "LOGIN_REQUIRED"
# A sentence's end, Chinese and Japanese (full-width) too, before any closing
# quote or bracket.
_SENTENCE_END = re.compile("[.?!\u2026\u3002\uff1f\uff01][\"')\\]\u201d\u2019]*$")
# A transcript this short says too little to tell the article's language by.
LANG_WORDS = 100
# "Transcript" in the interface's 20 languages, for the heading in the
# transcript's language; English for any other.
TRANSCRIPT = {
    "ar": "النص",
    "cs": "Přepis",
    "de": "Transkript",
    "en": "Transcript",
    "es": "Transcripción",
    "fr": "Transcription",
    "hi": "ट्रांसक्रिप्ट",
    "id": "Transkrip",
    "it": "Trascrizione",
    "ja": "文字起こし",
    "ko": "스크립트",
    "nl": "Transcript",
    "pl": "Transkrypcja",
    "pt": "Transcrição",
    "ru": "Расшифровка",
    "sv": "Transkription",
    "tr": "Transkript",
    "vi": "Bản ghi lời",
    "zh-Hans": "文字稿",
    "zh-Hant": "文字稿",
}
_TRADITIONAL = {"Hant", "TW", "HK", "MO"}
# A Chinese, Japanese or Korean character counts as a word.
_CJK = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
# The answers worth another try, with any server error: a refusal, a timeout,
# a rate limit.
_AGAIN = frozenset({403, 408, 429})

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Transcript:
    """The transcript as Markdown, or None; `again` when it may come at a
    later try, `wait` and `asked` as a page's (`Page`)."""

    markdown: str | None = None
    lang: str | None = None
    again: bool = False
    wait: timedelta | None = None
    asked: bool = True


async def transcript(fetcher: Fetcher, url: str) -> Transcript:
    """The transcript of the video at `url`, its watch address. A refusal
    counts toward leaving YouTube alone for a while, as a page's does."""
    video = linked_video(url)
    if video is None:
        return Transcript()
    fields: dict[str, object] = {"video": video}
    try:
        answer = await fetcher.post_json(
            PLAYER,
            {"context": {"client": CLIENT}, "videoId": video},
            HEADERS,
            in_bulk=True,
        )
        if not answer.ok:
            return _refused(answer, fields)
        player = _json(answer.body)
        status = string(json_at(player, "playabilityStatus", "status"))
        if status == _REFUSED:
            fetcher.refused(PLAYER)
            log.warning(
                "YouTube asked for a bot check: transcripts wait",
                extra={"fields": fields},
            )
            return Transcript(again=True)
        if not status:
            log.warning(
                "YouTube's player answer can't be read: YouTube changed it",
                extra={"fields": fields},
            )
            return Transcript()
        if status not in _LATER:
            # Private, removed or age restricted: no later try changes that.
            return Transcript()
        track = choose_track(player)
        if track is None:
            # Automatic captions come minutes or hours after the upload.
            return Transcript(again=True)
        url, lang, name = track
        captions = await fetcher.fetch(url, Purpose.FEED, HEADERS, in_bulk=True)
    except FetchError as error:
        log.info("Transcript not fetched", extra={"fields": {**fields, "error": error}})
        if isinstance(error, HostPaused):
            return Transcript(again=True, wait=error.delay, asked=False)
        return Transcript(again=isinstance(error, Unreachable))
    if not captions.ok:
        return _refused(captions, fields)
    try:
        cues = await on_parsing_thread(srv3_cues, captions.body)
    except ET.ParseError as error:
        log.warning(
            "YouTube's captions can't be read: YouTube changed them",
            extra={"fields": {**fields, "error": error}},
        )
        return Transcript()
    if not cues:
        log.warning(
            "YouTube's captions hold no cues Feedora reads: YouTube changed them",
            extra={"fields": fields},
        )
        return Transcript()
    text = paragraphs(cues, video)
    heading = f"## {transcript_word(lang)}\n\n"
    if name:
        heading += f"*{_escaped(name)}*\n\n"
    said = " ".join(cue for _, cue in cues)
    long_enough = len(said.split()) + len(_CJK.findall(said)) >= LANG_WORDS
    return Transcript(heading + text, text_language(lang) if long_enough else None)


def transcript_word(tag: str) -> str:
    """ "Transcript" in the language `tag` names, by its primary language (and
    script, for Chinese: `zh-TW` is Traditional), else in English."""
    language, *rest = tag.split("-")
    language = language.lower()
    if language == "zh":
        language = "zh-Hant" if _TRADITIONAL.intersection(rest) else "zh-Hans"
    return TRANSCRIPT.get(language, TRANSCRIPT["en"])


def _refused(answer: Fetched, fields: dict[str, object]) -> Transcript:
    status = answer.status
    log.warning(
        "YouTube gave no transcript", extra={"fields": {**fields, "status": status}}
    )
    return Transcript(
        again=status in _AGAIN or status >= 500,
        wait=retry_after(answer.headers, datetime.now(UTC)),
    )


def choose_track(player: Any) -> tuple[str, str, str] | None:
    """The address, language and name of the track to read: one a person
    wrote in the spoken language, which the automatic track is in, else the
    automatic one; without an automatic track, the one the player shows
    first, else the first. Only tracks on YouTube's own site. On a video
    YouTube dubbed, an automatic track in a dub's language is the dub's: it
    is passed over while another is left."""
    renderer = json_at(player, "captions", "playerCaptionsTracklistRenderer")
    found = json_at(renderer, "captionTracks")
    tracks = [
        track if isinstance(track, dict) and _on_youtube(_address(track)) else None
        for track in (found if isinstance(found, list) else [])
    ]
    automatics = [t for t in tracks if t and t.get("kind") == "asr"]
    dubbed = dubbed_languages(player)
    automatic = next(
        (t for t in automatics if _lang(t) not in dubbed), next(iter(automatics), None)
    )
    written = [t for t in tracks if t and t.get("kind") != "asr"]
    if automatic is not None:
        spoken = _lang(automatic)
        chosen = next((t for t in written if spoken and _lang(t) == spoken), automatic)
    else:
        audio = json_at(renderer, "audioTracks")
        shown = json_at(
            audio[0] if isinstance(audio, list) and audio else None,
            "defaultCaptionTrackIndex",
        )
        first = (
            tracks[shown]
            if isinstance(shown, int) and 0 <= shown < len(tracks)
            else None
        )
        chosen = first or next(iter(written), None)
    if chosen is None:
        return None
    return (
        _address(chosen),
        string(chosen.get("languageCode")),
        _name(chosen.get("name")),
    )


def dubbed_languages(player: Any) -> set[str]:
    """The languages of the audio tracks YouTube dubbed, but not of the
    original one: the primary subtag of a track's `id`, such as `en` in
    `en-US.10`."""
    formats = json_at(player, "streamingData", "adaptiveFormats")
    dubbed, original = set(), set()
    for found in formats if isinstance(formats, list) else []:
        audio = json_at(found, "audioTrack")
        lang = primary_subtag(string(json_at(audio, "id")).split(".")[0])
        if not isinstance(audio, dict) or lang is None:
            continue
        name = string(audio.get("displayName")).lower()
        if audio.get("isAutoDubbed") is True and "original" not in name:
            dubbed.add(lang)
        else:
            original.add(lang)
    return dubbed - original


def _address(track: dict) -> str:
    return string(track.get("baseUrl"))


def _lang(track: dict) -> str | None:
    return primary_subtag(string(track.get("languageCode")))


def srv3_cues(body: bytes) -> list[tuple[int, str]]:
    """Each cue's start, in milliseconds, and its text on one line."""
    root = ET.fromstring(body)
    cues = []
    for cue in root.iter("p"):
        start = cue.get("t", "")
        text = " ".join("".join(cue.itertext()).split())
        if start.isascii() and start.isdigit() and len(start) <= 10 and text:
            cues.append((int(start), text))
    return cues


def paragraphs(cues: list[tuple[int, str]], video: str) -> str:
    """The cues joined into paragraphs, each led by a link to its moment."""
    found: list[str] = []
    start, words = 0, []
    for at, text in cues:
        if not words:
            start = at
        words.append(text)
        since = at - start
        if since >= PARAGRAPH_MS or (
            since >= SENTENCE_AFTER_MS and _SENTENCE_END.search(text)
        ):
            found.append(_paragraph(start, words, video))
            words = []
    if words:
        found.append(_paragraph(start, words, video))
    return "\n\n".join(found)


def _paragraph(start: int, words: list[str], video: str) -> str:
    seconds = start // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    shown = f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
    link = f"https://www.youtube.com/watch?v={video}&t={seconds}s"
    return f"[{shown}]({link}) {_escaped(' '.join(words))}"


def _escaped(text: str) -> str:
    """Plain text as Markdown that shows it as it is."""
    return re.sub(r"([\\`*_\[\]<>#|~&])", r"\\\1", text)


def _name(value: Any) -> str:
    """A track's name as the player answer gives it, in either of its forms,
    on one line."""
    name = string(json_at(value, "simpleText"))
    runs = json_at(value, "runs")
    if not name and isinstance(runs, list):
        name = "".join(string(json_at(run, "text")) for run in runs)
    return " ".join(name.split())


def _on_youtube(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:  # such as a broken IPv6 address
        return False
    return parts.scheme == "https" and parts.hostname == "www.youtube.com"


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return None
