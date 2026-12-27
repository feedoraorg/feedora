# SPDX-License-Identifier: AGPL-3.0-only

"""The pre-pass for audio and video (architecture §7.4): audio platforms' and
more video platforms' cards, and `<audio>`/`<video>` elements as file links."""

import pytest

from feedora.items.markdown import fragment_text, page_text

BASE = "https://blog.example.com/posts/1"
PARAGRAPH = (
    "An episode of the show, with its player in the middle of the post, and"
    " enough words around it for the extractor to see an article here."
)


def page(body: str) -> str:
    html = (
        "<!doctype html><html><head><title>A post</title></head><body>"
        "<nav><a href='/'>Home</a></nav><main><article><h1>A post</h1>"
        f"<p>{PARAGRAPH}</p><p>{PARAGRAPH}</p>{body}<p>{PARAGRAPH}</p>"
        "</article></main><footer>Copyright the blog</footer></body></html>"
    )
    markdown = page_text(html.encode(), BASE).markdown
    assert markdown is not None
    return markdown


def fragment(html: str) -> str:
    markdown = fragment_text(f"<p>Before.</p>{html}<p>After.</p>", BASE)
    assert markdown is not None
    return markdown


@pytest.mark.parametrize(
    ("src", "card"),
    [
        (
            "https://open.spotify.com/embed/episode/4rOoJ6Egrf8K2IrywzwOMk?utm_source=x",
            "[▶ Audio · spotify.com]"
            "(https://open.spotify.com/episode/4rOoJ6Egrf8K2IrywzwOMk)",
        ),
        (
            "https://open.spotify.com/embed-podcast/show/5CfCWKI5pZ28U0uOzXkDHe",
            "[▶ Audio · spotify.com]"
            "(https://open.spotify.com/show/5CfCWKI5pZ28U0uOzXkDHe)",
        ),
        (
            "https://w.soundcloud.com/player/?url=https%3A//soundcloud.com/artist/a-track"
            "&color=%23ff5500&auto_play=false",
            "[▶ Audio · soundcloud.com](https://soundcloud.com/artist/a-track)",
        ),
        (
            "https://w.soundcloud.com/player/?url=https%3A//api.soundcloud.com/tracks/293"
            "&visual=true",
            "[▶ Audio · soundcloud.com]"
            "(https://w.soundcloud.com/player/?url=https%3A%2F%2Fapi.soundcloud.com"
            "%2Ftracks%2F293)",
        ),
        (
            "https://embed.podcasts.apple.com/us/podcast/the-daily/id1200361736"
            "?i=1000612345678&theme=dark",
            "[▶ Audio · podcasts.apple.com]"
            "(https://podcasts.apple.com/us/podcast/the-daily/id1200361736"
            "?i=1000612345678)",
        ),
        (
            "https://w.soundcloud.com/player/?url=http%3A//api.soundcloud.com/playlists/8",
            "[▶ Audio · soundcloud.com]"
            "(https://w.soundcloud.com/player/?url=https%3A%2F%2Fapi.soundcloud.com"
            "%2Fplaylists%2F8)",
        ),
        (
            "https://embed.podcasts.apple.com/fr/podcast/id1200361736",
            "[▶ Audio · podcasts.apple.com]"
            "(https://podcasts.apple.com/fr/podcast/id1200361736)",
        ),
        (
            "https://player.twitch.tv/?video=v1234567&parent=blog.example.com",
            "[▶ Video · twitch.tv](https://www.twitch.tv/videos/1234567)",
        ),
        (
            "https://player.twitch.tv/?channel=somestreamer&parent=blog.example.com",
            "[▶ Video · twitch.tv](https://www.twitch.tv/somestreamer)",
        ),
        (
            "https://clips.twitch.tv/embed?clip=FunnyClip-abc_12&parent=x",
            "[▶ Video · twitch.tv](https://clips.twitch.tv/FunnyClip-abc_12)",
        ),
        (
            "https://streamable.com/e/ab12cd",
            "[▶ Video · streamable.com](https://streamable.com/ab12cd)",
        ),
    ],
)
def test_a_platform_player_becomes_a_card_to_its_page(src, card):
    iframe = f'<iframe src="{src}" width="100%" height="152"></iframe>'
    assert card in fragment(iframe).splitlines()
    assert card in page(iframe).splitlines()


@pytest.mark.parametrize(
    "src",
    [
        "https://open.spotify.com/embed/artist/0OdUWJ0sBjDrqHygGUXeCF",
        "https://w.soundcloud.com/player/?url=javascript:alert(1)",
        "https://w.soundcloud.com/player/?url=https%3A//evil.example.com/x",
        "https://player.twitch.tv/?video=abc",
        "https://player.twitch.tv/?video=\u0661\u0662\u0663",
        "https://w.soundcloud.com/player/?url=https%3A//soundcloud.com",
        "https://w.soundcloud.com/player/?url=https%3A//soundcloud.com//evil.com/x",
        # A nested address that doesn't parse leaves the article whole.
        "https://w.soundcloud.com/player/?url=https%3A%2F%2F%5Bx",
        "https://embed.podcasts.apple.com/us/album/x/id1",
    ],
)
def test_a_platform_address_no_pattern_reads_stays_a_plain_link(src):
    markdown = fragment(f'<iframe src="{src}"></iframe>')
    assert "▶" not in markdown
    assert "](https://" in markdown


def test_a_click_to_load_audio_player_becomes_a_card():
    markdown = fragment(
        '<div class="consent" data-src="https://open.spotify.com/embed/episode/abc">'
        "<img src='/thumb.jpg'><button>Load Spotify</button></div>"
    )
    assert "[▶ Audio · spotify.com](https://open.spotify.com/episode/abc)" in (markdown)
    assert "Load Spotify" not in markdown


@pytest.mark.parametrize(
    "wrapped",
    [
        "<figure>{}<figcaption>The full interview</figcaption></figure>",
        "<div class='player'>{}</div>",
        "<p>{}</p>",
        "{}",
    ],
)
def test_an_audio_element_becomes_a_link_to_its_file(wrapped):
    audio = (
        '<audio controls src="/media/episode.mp3">Your browser plays no audio.</audio>'
    )
    link = "[♪ Audio file](https://blog.example.com/media/episode.mp3)"
    for markdown in (page(wrapped.format(audio)), fragment(wrapped.format(audio))):
        assert link in markdown.splitlines()
        assert "Your browser" not in markdown
    if "figcaption" in wrapped:
        assert "The full interview" in page(wrapped.format(audio))


def test_a_video_keeps_its_size_and_poster_on_its_file_address():
    video = (
        '<video controls width="1280" height="720" poster="/img/still.jpg">'
        '<source src="/v/talk.m3u8" type="application/x-mpegURL">'
        '<source src="/v/talk.webm" type="video/webm">'
        '<source src="/v/talk.mp4" type="video/mp4"></video>'
    )
    link = (
        "[▶ Video file](https://blog.example.com/v/talk.webm#feedora-media&width=1280"
        "&height=720&poster=https%3A%2F%2Fblog.example.com%2Fimg%2Fstill.jpg)"
    )
    assert link in page(video).splitlines()
    assert link in fragment(video).splitlines()


@pytest.mark.parametrize(
    ("video", "link"),
    [
        # A source named by its extension alone; no usable size; a fragment
        # of its own goes.
        (
            '<video width="100%" height="auto"><source src="https://cdn.example.com/a.mp4#t=5">'
            "</video>",
            "[▶ Video file](https://cdn.example.com/a.mp4#feedora-media)",
        ),
        # A poster that is no web address is left out.
        (
            '<video src="https://cdn.example.com/a.mp4" poster="javascript:x"></video>',
            "[▶ Video file](https://cdn.example.com/a.mp4#feedora-media)",
        ),
    ],
)
def test_a_video_link_carries_only_what_the_reader_can_use(video, link):
    assert link in fragment(video).splitlines()


@pytest.mark.parametrize(
    "element",
    [
        "<audio controls>No source</audio>",
        '<audio src="javascript:alert(1)"></audio>',
        '<video><source src="blob:https://x/1" type="video/mp4"></video>',
        '<video><source src="/v/a.m3u8" type="application/vnd.apple.mpegurl"></video>',
        '<audio><source src="data:audio/mp3;base64,AAAA" type="audio/mpeg"></audio>',
    ],
)
def test_an_element_with_no_file_to_play_is_left_out(element):
    assert fragment(element) == "Before.\n\nAfter."


def test_a_media_element_in_a_sentence_stays_in_it():
    markdown = fragment(
        '<p>Listen <audio src="https://cdn.example.com/a.ogg"></audio> now.</p>'
    )
    assert "Listen [♪ Audio file](https://cdn.example.com/a.ogg) now." in markdown


def test_a_crafted_nested_address_in_a_placeholder_leaves_the_article_whole():
    markdown = fragment(
        '<div data-src="https://w.soundcloud.com/player/?url=https%3A%2F%2F%5Bx"></div>'
    )
    assert markdown == "Before.\n\nAfter."


def test_a_marker_or_fragment_on_the_page_is_never_carried_over():
    video = (
        '<video src="/v/a.mp4#feedora-media&width=1&height=1" width="6\u0664\u0660"'
        ' height="360" poster="/p.jpg#feedora-media&x=1"></video>'
    )
    link = (
        "[▶ Video file](https://blog.example.com/v/a.mp4#feedora-media"
        "&poster=https%3A%2F%2Fblog.example.com%2Fp.jpg)"
    )
    assert link in fragment(video).splitlines()


def test_a_media_element_in_a_link_comes_right_after_it():
    markdown = fragment(
        '<p><a href="/episode">The episode <audio src="/e.mp3"></audio></a> here.</p>'
    )
    assert (
        "[The episode](https://blog.example.com/episode)"
        " [♪ Audio file](https://blog.example.com/e.mp3) here."
    ) in " ".join(markdown.split())
    assert "](https://blog.example.com/e.mp3) here." in markdown


def test_a_caption_stays_for_media_deeper_in_its_figure():
    markdown = page(
        "<figure><div class='player'><video src='/v.mp4'></video></div>"
        "<figcaption>The demo, in full</figcaption></figure>"
    )
    assert "[▶ Video file](https://blog.example.com/v.mp4#feedora-media)" in markdown
    assert "The demo, in full" in markdown
