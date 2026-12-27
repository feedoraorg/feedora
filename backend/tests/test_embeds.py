# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from feedora.items.markdown import fragment_text, page_text

BASE = "https://blog.example.com/posts/1"
PARAGRAPH = (
    "The extraction pre-pass turns embedded videos into link cards before"
    " trafilatura reads the page, and keeps the declared size of each image."
)


def page(body: str) -> str:
    """An article page's Markdown, with `body` between two paragraphs."""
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
            "https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0",
            "[▶ Video · youtube.com](https://www.youtube.com/watch?v=dQw4w9WgXcQ)",
        ),
        (
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?start=90",
            "[▶ Video · youtube.com](https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=90s)",
        ),
        (
            "https://www.youtube.com/embed/videoseries?list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG",
            "[▶ Video · youtube.com]"
            "(https://www.youtube.com/playlist?list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG)",
        ),
        (
            "https://player.vimeo.com/video/76979871?title=0",
            "[▶ Video · vimeo.com](https://vimeo.com/76979871)",
        ),
        (
            "https://player.vimeo.com/video/76979871?h=8f2a91c3d0",
            "[▶ Video · vimeo.com](https://vimeo.com/76979871/8f2a91c3d0)",
        ),
        (
            "https://www.dailymotion.com/embed/video/x8abc12",
            "[▶ Video · dailymotion.com](https://www.dailymotion.com/video/x8abc12)",
        ),
        (
            "https://geo.dailymotion.com/player/xk2k.html?video=x8abc12",
            "[▶ Video · dailymotion.com](https://www.dailymotion.com/video/x8abc12)",
        ),
        (
            "https://framatube.org/videos/embed/9c9de5e8-0a1e-484a-b099-e80766180a6d",
            "[▶ Video · framatube.org]"
            "(https://framatube.org/videos/watch/9c9de5e8-0a1e-484a-b099-e80766180a6d)",
        ),
    ],
)
def test_a_video_iframe_becomes_a_link_card_to_its_page(src, card):
    iframe = f'<iframe src="{src}" width="560" height="315" allowfullscreen></iframe>'
    assert card in fragment(iframe).splitlines()
    assert card in page(iframe).splitlines()


@pytest.mark.parametrize(
    "wrapped",
    [
        "<div class='video'><div class='ratio'>{}</div></div>",
        "<figure>{}<figcaption>The talk</figcaption></figure>",
        "<p>{}</p>",
        "{}",
    ],
)
def test_a_card_survives_the_wrappers_pages_put_around_videos(wrapped):
    iframe = '<iframe src="https://www.youtube.com/embed/abc"></iframe>'
    card = "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)"
    assert card in page(wrapped.format(iframe)).splitlines()
    assert card in fragment(wrapped.format(iframe)).splitlines()


def test_a_video_in_a_sentence_stays_in_the_sentence():
    markdown = fragment(
        '<p>Watch <iframe src="https://vimeo.com/x"></iframe>'
        '<iframe src="https://player.vimeo.com/video/1"></iframe> first.</p>'
    )
    assert "Watch [https://vimeo.com/x](https://vimeo.com/x)" in markdown
    assert "[▶ Video · vimeo.com](https://vimeo.com/1) first." in markdown


def test_youtube_live_embeds_have_no_watch_page_and_stay_plain_links():
    markdown = fragment(
        '<iframe src="https://www.youtube.com/embed/live_stream?channel=UCx"></iframe>'
        '<iframe src="https://www.youtube.com/embed/abc?start=%D9%A9"></iframe>'
    )
    assert "watch?v=live_stream" not in markdown
    assert "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)" in markdown


def test_a_peertube_card_keeps_the_instance_port_and_needs_a_real_host_name():
    markdown = fragment(
        '<iframe src="https://tube.example:8443/videos/embed/abc"></iframe>'
        '<iframe src="https://a)x(b/videos/embed/abc"></iframe>'
    )
    lines = markdown.splitlines()
    card = "[▶ Video · tube.example](https://tube.example:8443/videos/watch/abc)"
    assert card in lines
    link = "[https://a)x(b/videos/embed/abc](https://a%29x%28b/videos/embed/abc)"
    assert link in lines


# A click-to-load player as a French blog has it: the address is in a data
# attribute, and the iframe only comes on click.
CLICK_TO_LOAD = (
    '<div class="youtube-container youtube-privacy" data-youtube-embed=""'
    ' data-youtube-id="XOnk7eNtB04"'
    ' data-youtube-source="https://www.youtube-nocookie.com/embed/XOnk7eNtB04">'
    '<button class="yt-thumb" type="button" aria-label="Charger la vidéo">'
    '<img class="yt-thumb-image" src="/maxresdefault.webp" alt="" width="1280"'
    ' height="720" loading="lazy"><span class="yt-overlay" aria-hidden="true">'
    '<span class="yt-msg">Charger la vidéo depuis YouTube</span></span></button>'
    '<span class="yt-privacy-note">Ce clic autorise une connexion à Google.'
    ' <a href="/cgu/#videos-integrees">En savoir plus</a></span></div>'
)


def test_a_click_to_load_player_becomes_a_card_without_its_chrome():
    card = "[▶ Video · youtube.com](https://www.youtube.com/watch?v=XOnk7eNtB04)"
    for markdown in (page(CLICK_TO_LOAD), fragment(CLICK_TO_LOAD)):
        assert card in markdown.splitlines()
        for chrome in ("maxresdefault", "Charger", "Google", "En savoir plus"):
            assert chrome not in markdown


def test_a_placeholder_holding_its_iframe_gives_one_card():
    html = (
        '<div data-embed="https://player.vimeo.com/video/1">'
        '<iframe src="https://player.vimeo.com/video/1"></iframe></div>'
    )
    assert fragment(html).count("▶ Video") == 1


def test_a_data_address_that_is_no_known_player_changes_nothing():
    html = (
        '<p>See <span data-src="https://cdn.example.com/clip.mp4"'
        ' data-page="https://www.youtube.com/watch?v=abc">a caption</span>.</p>'
    )
    markdown = fragment(html)
    assert "See a caption." in markdown
    assert "▶ Video" not in markdown


def test_a_wrapper_with_the_article_text_is_never_a_placeholder():
    html = (
        '<div data-video="https://www.youtube.com/embed/abc">'
        "<h2>The talk</h2><p>What was said.</p></div>"
    )
    markdown = fragment(html)
    assert "The talk" in markdown
    assert "What was said." in markdown
    assert "▶ Video" not in markdown


@pytest.mark.parametrize(
    "src",
    ["https://[oops/", "https://e.example.com:http/", "https://e.example.com:99999/"],
)
def test_an_iframe_address_that_does_not_parse_leaves_the_article_whole(src):
    assert fragment(f'<iframe src="{src}"></iframe>') == "Before.\n\nAfter."


CARD = "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)"
IFRAME = '<iframe src="https://www.youtube.com/embed/abc"></iframe>'


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            f'<p><a href="https://o.example/">Click {IFRAME}here</a> now.</p>',
            f"[Click here](https://o.example/) {CARD} now.",
        ),
        (
            f"<p>Run <code>make {IFRAME}all</code> now.</p>",
            f"Run `make all` {CARD} now.",
        ),
    ],
)
def test_an_iframe_in_a_link_or_code_becomes_a_card_right_after_it(html, expected):
    assert expected in fragment(html).splitlines()


def test_lazy_and_scheme_relative_video_iframes_are_cards():
    markdown = fragment(
        '<iframe src="about:blank" data-src="//www.youtube.com/embed/abc"></iframe>'
    )
    assert "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)" in markdown


def test_other_iframes_become_plain_links_named_by_their_title():
    markdown = fragment(
        '<iframe src="/widgets/map?zoom=3" title="  A map\n of  Lyon "></iframe>'
        '<iframe src="https://www.youtube.com/watch"></iframe>'
    )
    lines = markdown.splitlines()
    assert "[A map of Lyon](https://blog.example.com/widgets/map?zoom=3)" in lines
    # A host it knows, but no embed it can read.
    assert "[https://www.youtube.com/watch](https://www.youtube.com/watch)" in lines


def test_a_plain_link_keeps_its_markdown_whole():
    markdown = fragment(
        '<p><iframe src="https://e.example.com/a (1)/<b>\\" title="[x] \\ `y">'
        '</iframe> and <iframe src="https://e.example.com/`" title="*z* `w">'
        "</iframe></p>"
    )
    assert (
        r"[\[x\] \\ \`y](https://e.example.com/a%20%281%29/%3Cb%3E%5C) and"
        r" [\*z\* \`w](https://e.example.com/%60)"
    ) in markdown


@pytest.mark.parametrize(
    "src",
    ["javascript:alert(1)", "data:text/html,hi", "about:blank", "", "https://", "#"],
)
def test_an_iframe_with_nothing_to_link_to_is_left_out(src):
    markdown = fragment(f'<iframe src="{src}"></iframe>')
    assert markdown == "Before.\n\nAfter."


def test_no_placeholder_is_left_when_trafilatura_drops_an_iframe():
    # The navigation is no article text: its iframe goes with it.
    html = (
        "<!doctype html><html><body><nav><a href='/'>Home</a>"
        "<iframe src='https://www.youtube.com/embed/nav'></iframe></nav>"
        f"<main><article><p>{PARAGRAPH}</p><p>{PARAGRAPH}</p></article></main>"
        "</body></html>"
    )
    markdown = page_text(html.encode(), BASE).markdown
    assert markdown is not None
    assert "feedora" not in markdown
    assert "nav" not in markdown


@pytest.mark.parametrize("text", [page, fragment])
def test_an_image_keeps_its_declared_size_on_its_url(text):
    markdown = text(
        "<figure><img src='/img/chart.png?v=2#top' width='640' height=' 480 '"
        " alt='A chart'></figure>"
    )
    assert (
        "![A chart](https://blog.example.com/img/chart.png?v=2#feedora-size=640x480)"
        in markdown
    )


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (None, None),
        ("640", None),
        (None, "480"),
        ("100%", "480"),
        ("0", "480"),
        ("640px", "480"),
        ("123456", "480"),
    ],
)
def test_an_image_without_a_usable_size_keeps_its_url(width, height):
    attributes = "".join(
        f" {name}='{value}'"
        for name, value in (("width", width), ("height", height))
        if value is not None
    )
    markdown = fragment(
        f"<figure><img src='/img/chart.png'{attributes} alt='A'></figure>"
    )
    assert "![A](https://blog.example.com/img/chart.png)" in markdown


def test_an_image_address_is_trimmed_before_its_size_is_added():
    markdown = fragment(
        "<figure><img src=' /img/a.png ' width='10' height='20' alt='A'></figure>"
    )
    assert "![A](https://blog.example.com/img/a.png#feedora-size=10x20)" in markdown


def test_a_lazy_image_keeps_its_size_on_the_url_it_is_read_from():
    markdown = fragment(
        "<figure><img src='data:image/gif;base64,R0lGOD' data-src='/img/a.jpg'"
        " width='800' height='600' alt='Lazy'></figure>"
    )
    assert (
        "![Lazy](https://blog.example.com/img/a.jpg#feedora-size=800x600)" in markdown
    )
