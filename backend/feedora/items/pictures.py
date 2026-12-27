# SPDX-License-Identifier: AGPL-3.0-only

"""Article pictures (architecture §7.4): the small picture a list row shows
with the Article pictures setting on: where it comes from, and its shrinking.

Each article's `picture_url` comes from its feed (§7.2), else from the page the
extract loop read (`og:image`, `twitter:image`), else from the first large
image of its text. The picture loop (`picture_loop.py`) downloads it once and
shrinks it to a small WebP here; Feedora serves it, so the browser never asks
the original site.
"""

import io
import json
import re
import sqlite3
import warnings
from urllib.parse import urldefrag, urljoin, urlsplit

from lxml.html import HtmlElement
from PIL import Image, ImageOps

# Longer addresses are not kept: no real picture needs one.
MAX_URL = 2048
# The stored picture: twice the 96 x 64 a row shows, for sharp screens.
WIDTH, HEIGHT = 192, 128
QUALITY = 75
# Smaller pictures are icons, spacers or tracking pixels, not an article's.
MIN_WIDTH, MIN_HEIGHT = 160, 90
# Larger ones are refused before decoding: a small file can declare a huge
# picture that would take gigabytes to decode.
MAX_PIXELS = 20_000_000
# An image of the text counts when its declared width is at least this, or
# when it declares none.
MIN_TEXT_WIDTH = 300

# The <meta> that name a page's preview picture, in order of preference.
_PAGE_META = ("og:image", "og:image:url", "og:image:secure_url", "twitter:image")
# A Markdown image, `![alt](address)` or `![alt](<address> "title")`, whose
# alt text holds no other `![`: a text of many is read once, not once from each.
_IMAGE = re.compile(r"!\[(?:(?!!\[)[^\]\\]|\\.)*\]\(\s*<?([^\s)>]+)")
_SIZE = re.compile(r"feedora-size=(\d{1,9})x(\d{1,9})")
_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")


def picture_address(url: str | None, base: str | None = None) -> str | None:
    """`url` resolved against `base`, without its fragment, when it is an
    http(s) address of at most MAX_URL characters; else None."""
    if not url or not url.strip():
        return None
    try:
        address = urldefrag(urljoin(base, url.strip()) if base else url.strip()).url
        parts = urlsplit(address)
    except ValueError:  # such as a broken IPv6 address
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return address if len(address) <= MAX_URL else None


def page_picture(tree: HtmlElement, url: str) -> str | None:
    """The preview picture a page declares: its first `og:image`, else its
    first `twitter:image`. Read before extraction, which changes the tree."""
    found: dict[str, str] = {}
    for element in tree.iter("meta"):
        name = (element.get("property") or element.get("name") or "").strip().lower()
        if (
            name in _PAGE_META
            and name not in found
            and (address := picture_address(element.get("content"), url))
        ):
            found[name] = address
    return next((found[name] for name in _PAGE_META if name in found), None)


def text_picture(markdown: str | None) -> str | None:
    """The first image of an article's text that is large enough to stand for
    it: one whose declared width (`#feedora-size`) is MIN_TEXT_WIDTH or more,
    or that declares none."""
    for match in _IMAGE.finditer(markdown or ""):
        size = _SIZE.search(match[1])
        if size and int(size[1]) < MIN_TEXT_WIDTH:
            continue
        if address := picture_address(match[1]):
            return address
    return None


def shrink(body: bytes) -> bytes | None:
    """The picture as a WIDTH x HEIGHT WebP, cropped around its center; None
    when the body is no picture Feedora opens, is too small or too large."""
    try:
        with warnings.catch_warnings():
            # Pillow warns about large images; MAX_PIXELS decides here.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(body), formats=_FORMATS)
            width, height = image.size
            if width * height > MAX_PIXELS:
                return None
            if width < MIN_WIDTH or height < MIN_HEIGHT:
                return None
            # A JPEG decodes at a fraction of its size when that's enough.
            image.draft("RGB", (WIDTH * 2, HEIGHT * 2))
            image = ImageOps.exif_transpose(image)
            clear = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            image = image.convert("RGBA" if clear else "RGB")
            # Halved in whole steps first, cheaply, while still twice as large as
            # the picture: other formats than JPEG decode at their full size.
            width, height = image.size
            factor = min(width // (WIDTH * 2), height // (HEIGHT * 2))
            if factor > 1:
                image = image.reduce(factor)
            if clear:
                white = Image.new("RGBA", image.size, "white")
                image = Image.alpha_composite(white, image).convert("RGB")
            picture = ImageOps.fit(image, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            picture.save(out, "WEBP", quality=QUALITY)
            return out.getvalue()
    except Exception:
        # A malformed file can raise anything from deep in a decoder: it is
        # no picture, and nothing to report.
        return None


def pictures_of(db: sqlite3.Connection, item_ids: list[int]) -> dict[int, str]:
    """The served address of each stored picture among `item_ids`. It carries
    the picture's fetch time, so that an id SQLite gives again to a later
    article, whose picture is another, gets another address: the browser
    keeps a picture for good."""
    rows = db.execute(
        "SELECT item_id, fetched_at FROM item_pictures WHERE picture IS NOT NULL"
        " AND item_id IN (SELECT value FROM json_each(?))",
        (json.dumps(item_ids),),
    )
    return {
        item_id: f"/api/items/{item_id}/picture?v={re.sub(r'\D', '', fetched)}"
        for item_id, fetched in rows
    }
