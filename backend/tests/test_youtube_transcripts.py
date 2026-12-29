# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json
import logging
from pathlib import Path

import httpx2
import pytest

from feedora.core.http import Fetcher
from feedora.sources.youtube_transcripts import (
    PLAYER,
    Transcript,
    choose_track,
    paragraphs,
    srv3_cues,
    transcript,
    transcript_word,
)

FIXTURES = Path(__file__).parent / "fixtures" / "youtube"
VIDEO = "aaaaaaaaaaa"
WATCH = f"https://www.youtube.com/watch?v={VIDEO}"
JSON = {"Content-Type": "application/json; charset=UTF-8"}
XML = {"Content-Type": "text/xml; charset=UTF-8"}


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def player() -> dict:
    return json.loads(fixture("player.json"))


def track_url(player: dict, n: int) -> str:
    return player["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"][n][
        "baseUrl"
    ]


class YouTube:
    """Answers the player API with `answer`, and each caption track with
    `captions`; records each request's method and URL."""

    def __init__(self, answer=None, captions=None, status=200) -> None:
        self.answer = player() if answer is None else answer
        self.captions = captions or fixture("captions-written.xml")
        self.status = status
        self.requests: list[tuple[str, str]] = []
        self.payloads: list[dict] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.requests.append((request.method, url))
        if url == PLAYER:
            self.payloads.append(json.loads(request.content))
            if self.status != 200:
                return httpx2.Response(self.status)
            return httpx2.Response(200, headers=JSON, json=self.answer)
        if url.startswith("https://www.youtube.com/api/timedtext"):
            return httpx2.Response(200, headers=XML, content=self.captions)
        return httpx2.Response(404)


def read(site, url: str = WATCH, fetcher: Fetcher | None = None) -> Transcript:
    async def run():
        own = fetcher or Fetcher(transport=httpx2.MockTransport(site))
        try:
            return await transcript(own, url)
        finally:
            if fetcher is None:
                await own.aclose()

    return asyncio.run(run())


# Which track


def chosen(answer: dict) -> tuple[str, str, str]:
    track = choose_track(answer)
    assert track is not None
    return track


def test_a_track_a_person_wrote_in_the_spoken_language_comes_first():
    answer = player()

    assert choose_track(answer) == (track_url(answer, 0), "en", "English")


def test_without_a_written_track_in_the_spoken_language_the_automatic_one():
    answer = player()
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    del tracks[0]

    assert choose_track(answer) == (
        track_url(answer, 0),
        "en",
        "English (auto-generated)",
    )


def test_a_written_track_matches_the_spoken_language_by_its_primary_subtag():
    answer = player()
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    del tracks[0]
    tracks[0]["languageCode"] = "de"

    assert chosen(answer)[1:] == ("de-DE", "German (Germany)")


def dubbed(answer: dict) -> dict:
    """`answer` as for a French video YouTube dubbed in English: an automatic
    track in each language, the dub's first, and the audio tracks saying
    which is the original."""
    renderer = answer["captions"]["playerCaptionsTracklistRenderer"]
    english = renderer["captionTracks"][1]
    french = {
        **english,
        "baseUrl": english["baseUrl"].replace("lang=en", "lang=fr"),
        "languageCode": "fr",
        "name": {"runs": [{"text": "French (auto-generated)"}]},
    }
    renderer["captionTracks"] = [english, french]
    answer["streamingData"] = {
        "adaptiveFormats": [
            {"itag": 137, "mimeType": "video/mp4"},
            {
                "itag": 140,
                "audioTrack": {
                    "id": "en-US.10",
                    "displayName": "English (United States)",
                    "isAutoDubbed": True,
                },
            },
            {
                "itag": 140,
                "audioTrack": {
                    "id": "fr-FR.4",
                    "displayName": "French (France) original",
                    "audioIsDefault": True,
                },
            },
        ]
    }
    return answer


def test_a_dubbed_videos_automatic_track_is_the_speakers_not_the_dubs():
    answer = dubbed(player())

    assert chosen(answer)[1:] == ("fr", "French (auto-generated)")


def test_a_dub_in_the_original_language_passes_nothing_over():
    answer = dubbed(player())
    audio = answer["streamingData"]["adaptiveFormats"][2]["audioTrack"]
    audio["id"] = "en-GB.4"

    assert chosen(answer)[1:] == ("en", "English (auto-generated)")


def test_with_only_the_dubs_automatic_track_it_is_read():
    answer = dubbed(player())
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    del tracks[1]

    assert chosen(answer)[1:] == ("en", "English (auto-generated)")


def test_without_an_automatic_track_the_one_the_player_shows_first():
    answer = player()
    renderer = answer["captions"]["playerCaptionsTracklistRenderer"]
    del renderer["captionTracks"][1]
    renderer["audioTracks"][0]["defaultCaptionTrackIndex"] = 2

    assert chosen(answer)[1:] == ("ja", "Japanese")


@pytest.mark.parametrize("shown", [None, 99, -1, "0"])
def test_without_a_track_the_player_shows_the_first_written_one(shown):
    answer = player()
    renderer = answer["captions"]["playerCaptionsTracklistRenderer"]
    del renderer["captionTracks"][1]
    renderer["captionTracks"][0]["baseUrl"] = "https://elsewhere.example.com/t"
    renderer["audioTracks"][0]["defaultCaptionTrackIndex"] = shown

    assert chosen(answer)[1:] == ("de-DE", "German (Germany)")


def test_a_written_track_without_a_language_never_matches_one_without_either():
    answer = player()
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    del tracks[0]["languageCode"]
    del tracks[1]["languageCode"]

    assert chosen(answer)[2] == "English (auto-generated)"


@pytest.mark.parametrize(
    "address",
    ["https://youtube.com.example.com/api/timedtext?v=a", "https://[www.youtube.com"],
)
def test_a_track_off_youtube_is_never_chosen(address):
    answer = player()
    for track in answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]:
        track["baseUrl"] = track["baseUrl"].replace("https://www.", "http://www.")
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    tracks[0]["baseUrl"] = address

    assert choose_track(answer) is None


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"captions": []},
        {"captions": {"x": 1}},
        json.loads(fixture("player-unavailable.json")),
    ],
)
def test_an_answer_without_tracks_has_none(answer):
    assert choose_track(answer) is None


def test_a_name_in_simple_text_is_read_too():
    answer = player()
    track = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"][0]
    track["name"] = {"simpleText": "English"}

    assert chosen(answer)[2] == "English"


# The text


def test_written_cues_are_read_with_their_start_on_one_line():
    cues = srv3_cues(fixture("captions-written.xml"))

    assert cues[:3] == [
        (1360, "[♪♪♪]"),
        (18640, "Welcome back to the channel."),
        (22640, "Today we're looking at how a feed reader works"),
    ]


def test_automatic_cues_join_their_words_and_skip_the_empty_ones():
    cues = srv3_cues(fixture("captions-automatic.xml"))

    assert cues[:3] == [
        (320, "[Music]"),
        (18800, "Welcome back to the"),
        (21800, "channel. Today we're looking at how a feed"),
    ]
    assert all(text.strip() for _, text in cues)


def test_a_paragraph_ends_at_a_sentence_30_seconds_on_or_at_60():
    cues = [
        (0, "One."),
        (10_000, "Two."),
        (31_000, "three"),
        (35_000, "four."),
        (40_000, "five"),
        (70_000, "six"),
        (100_000, "seven"),
        (101_000, "eight"),
    ]

    assert paragraphs(cues, VIDEO) == (
        f"[0:00]({WATCH}&t=0s) One. Two. three four.\n\n"
        f"[0:40]({WATCH}&t=40s) five six seven\n\n"
        f"[1:41]({WATCH}&t=101s) eight"
    )


def test_an_hour_on_the_moment_shows_its_hours():
    assert paragraphs([(3_725_000, "late")], VIDEO) == (
        f"[1:02:05]({WATCH}&t=3725s) late"
    )


def test_markdown_in_a_cue_shows_as_written():
    assert paragraphs([(0, "*not* [a link](x) # or `code` &amp;")], VIDEO) == (
        f"[0:00]({WATCH}&t=0s) \\*not\\* \\[a link\\](x) \\# or \\`code\\` \\&amp;"
    )


# From YouTube


def test_a_transcript_is_the_heading_the_track_and_its_paragraphs():
    site = YouTube()

    found = read(site)

    # About 80 words: too few to tell the article's language by.
    assert found.lang is None
    assert not found.again
    assert (found.markdown or "").startswith(
        "## Transcript\n\n*English*\n\n"
        f"[0:01]({WATCH}&t=1s) \\[♪♪♪\\] Welcome back to the channel."
    )
    assert site.requests == [("POST", PLAYER), ("GET", track_url(player(), 0))]
    assert site.payloads == [
        {
            "context": {
                "client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}
            },
            "videoId": VIDEO,
        }
    ]


def test_a_transcript_of_100_words_or_more_gives_the_articles_language():
    words = " ".join(["mot"] * 50)
    captions = (
        '<?xml version="1.0" encoding="utf-8" ?><timedtext format="3"><body>'
        f'<p t="1000">{words}</p><p t="5000">{words}</p></body></timedtext>'
    ).encode()

    found = read(YouTube(captions=captions))

    assert found.lang == "en"


def test_a_chinese_or_japanese_character_counts_as_a_word():
    captions = (
        '<?xml version="1.0" encoding="utf-8" ?><timedtext format="3"><body>'
        f'<p t="1000">{"字" * 100}</p></body></timedtext>'
    ).encode()

    assert read(YouTube(captions=captions)).lang == "en"


@pytest.mark.parametrize(
    ("lang", "word"),
    [
        ("en", "Transcript"),
        ("fr-FR", "Transcription"),
        ("de", "Transkript"),
        ("ja", "文字起こし"),
        ("zh-TW", "文字稿"),
        ("zh-Hans", "文字稿"),
        ("xx", "Transcript"),
        ("", "Transcript"),
    ],
)
def test_the_heading_is_in_the_transcripts_language(lang, word):
    assert transcript_word(lang) == word


def test_a_french_transcript_has_a_french_heading():
    answer = player()
    tracks = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"]
    for track in tracks[:2]:
        track["languageCode"] = "fr"
    tracks[0]["name"] = {"runs": [{"text": "Français"}]}

    found = read(YouTube(answer))

    assert (found.markdown or "").startswith("## Transcription\n\n*Français*\n\n")


def test_a_short_is_read_by_its_id_too():
    site = YouTube()

    read(site, f"https://www.youtube.com/shorts/{VIDEO}")

    assert site.payloads[0]["videoId"] == VIDEO


def test_an_address_without_a_video_asks_nothing():
    site = YouTube()

    assert read(site, "https://www.youtube.com/feed") == Transcript()
    assert site.requests == []


def test_no_track_yet_is_asked_again():
    answer = player()
    del answer["captions"]

    assert read(YouTube(answer)) == Transcript(again=True)


def test_a_live_stream_not_started_is_asked_again():
    answer = {"playabilityStatus": {"status": "LIVE_STREAM_OFFLINE"}}

    assert read(YouTube(answer)) == Transcript(again=True)


def test_an_unavailable_video_is_not_asked_again():
    site = YouTube(json.loads(fixture("player-unavailable.json")))

    assert read(site) == Transcript()
    assert len(site.requests) == 1


def test_an_answer_that_cant_be_read_is_youtubes_change(caplog):
    site = YouTube()
    site.answer = None

    def handler(request):
        site.requests.append((request.method, str(request.url)))
        return httpx2.Response(200, headers=JSON, content=b"<html>")

    with caplog.at_level(logging.WARNING):
        assert read(handler) == Transcript()
    assert "YouTube changed it" in caplog.text


def test_captions_that_cant_be_read_are_youtubes_change(caplog):
    with caplog.at_level(logging.WARNING):
        assert read(YouTube(captions=b'{"events": []}')) == Transcript()
    assert "YouTube changed them" in caplog.text


@pytest.mark.parametrize(
    "captions",
    [
        b'<?xml version="1.0" ?><timedtext format="3"><body></body></timedtext>',
        # The older format, which Feedora doesn't ask for.
        b'<transcript><text start="0.5" dur="2">Hello</text></transcript>',
        # A start no video has.
        b'<timedtext format="3"><body><p t="' + b"9" * 5000 + b'">Hi</p></body>'
        b"</timedtext>",
    ],
)
def test_captions_without_cues_give_no_transcript_and_say_so(captions, caplog):
    with caplog.at_level(logging.WARNING):
        assert read(YouTube(captions=captions)) == Transcript()
    assert "YouTube changed them" in caplog.text


def test_a_track_name_is_one_line_and_none_without_words():
    answer = player()
    track = answer["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"][0]
    track["name"] = {"runs": [{"text": "English\n\n- "}, {"text": "  list"}]}
    assert chosen(answer)[2] == "English - list"

    track["name"] = {"simpleText": " \n "}
    found = read(YouTube(answer))
    assert (found.markdown or "").startswith("## Transcript\n\n[0:01]")


@pytest.mark.parametrize(
    ("status", "again"), [(429, True), (403, True), (503, True), (404, False)]
)
def test_an_error_answer_is_a_warning_asked_again_when_it_may_pass(
    status, again, caplog
):
    with caplog.at_level(logging.WARNING):
        assert read(YouTube(status=status)) == Transcript(again=again)
    assert "YouTube gave no transcript" in caplog.text


def test_no_answer_is_asked_again():
    def handler(request):
        raise httpx2.ConnectError("refused")

    assert read(handler) == Transcript(again=True)


def test_a_bot_check_counts_as_a_refusal_and_youtube_is_left_alone(caplog):
    site = YouTube({"playabilityStatus": {"status": "LOGIN_REQUIRED"}})

    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(site))
        try:
            return [await transcript(fetcher, WATCH) for _ in range(4)]
        finally:
            await fetcher.aclose()

    with caplog.at_level(logging.WARNING):
        outcomes = asyncio.run(run())

    # Three refusals, then YouTube is left alone, which costs no try.
    *refused, paused = outcomes
    assert refused == [Transcript(again=True)] * 3
    assert paused.again and not paused.asked and paused.wait
    assert len(site.requests) == 3
    assert "bot check" in caplog.text
