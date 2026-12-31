# SPDX-License-Identifier: AGPL-3.0-only

"""The readable text of a page or of a feed's own content, as Markdown, with what
the page declares: its address, date and description."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice
from urllib.parse import urljoin, urlsplit

import trafilatura
from lxml.html import HtmlElement
from trafilatura.metadata import METANAME_DESCRIPTION
from trafilatura.settings import use_config
from trafilatura.utils import load_html

from feedora.items.access import (
    Blocked,
    challenge_page,
    declared_article,
    declared_paywall,
    loads_inline_challenge,
)
from feedora.items.embeds import MAX_PAGE_ELEMENTS, prepare
from feedora.items.feed_links import keep_links
from feedora.items.fences import code_fences
from feedora.items.paragraphs import shown_paragraphs
from feedora.items.pictures import page_picture
from feedora.items.spaces import blank_lines, shown_spaces
from feedora.items.storage import primary_subtag
from feedora.items.urls import MAIL_SCHEME, url_key

# Without <article>, trafilatura drops images in <figure> or <div> and leading
# headings; the opening <p> keeps text that comes before the first block.
# Its class makes trafilatura read the whole text: without one, it reads only the
# first block that a class such as `quote__text-content` names as an article.
FRAGMENT_WRAPPER = '<html><body><article class="post"><p>{}</article></body></html>'


# A page that loads a bot check's script and gives less text than this is the
# check: Cloudflare adds its script to ordinary pages too, short of links.
MIN_ARTICLE_CHARS = 250


def _config(fragment: bool):
    config = use_config()
    # trafilatura's timeout uses signals, which work on the main thread only.
    config.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")
    if fragment:
        # A feed fragment is the whole text, however short.
        for key in (
            "MIN_EXTRACTED_SIZE",
            "MIN_OUTPUT_SIZE",
            "MIN_EXTRACTED_COMM_SIZE",
            "MIN_OUTPUT_COMM_SIZE",
        ):
            config.set("DEFAULT", key, "1")
    return config


_PAGE_CONFIG = _config(fragment=False)
_FRAGMENT_CONFIG = _config(fragment=True)


def _markdown(
    tree: HtmlElement, url: str, fragment: bool, discussions: Iterable[str] = ()
) -> str | None:
    shown_spaces(tree)
    embeds = prepare(tree, url)
    # A mail's lone links are mostly its list's: "View in browser",
    # "Unsubscribe".
    is_feed = fragment and not url.startswith(MAIL_SCHEME)
    shown_paragraphs(tree, fragment, lone_links=is_feed)
    links = keep_links(tree, url, discussions) if is_feed else None
    text = trafilatura.extract(
        tree,
        url=url,
        output_format="markdown",
        include_images=True,
        include_tables=True,
        include_links=True,
        include_comments=False,
        favor_recall=fragment,
        config=_FRAGMENT_CONFIG if fragment else _PAGE_CONFIG,
    )
    if not text:
        return None
    text = embeds.restore(code_fences(blank_lines(text)))
    return (links.restore(text) if links else text).strip() or None


@dataclass(frozen=True)
class Page:
    """What a fetched page gave."""

    markdown: str | None
    # The page's declared language, as a primary subtag.
    lang: str | None = None
    # The page's declared canonical URL, when it may stand for it.
    canonical: str | None = None
    # Whether the page could not be had for a reason that may not last.
    again: bool = False
    # How long the site asked to wait before that, or the pause its host is in.
    wait: timedelta | None = None
    # Whether the page was asked for: not while its host is left alone.
    asked: bool = True
    # The page's declared description, which its text should share words with.
    description: str | None = None
    # Why the page gave no text, or only a part.
    blocked: Blocked | None = None
    # When the page says it was published.
    published_at: datetime | None = None
    # The page's preview picture (`og:image`), for the list's rows.
    picture: str | None = None


def page_text(body: str | bytes, url: str) -> Page:
    """The main text of an article page at `url`, after its redirects, its
    `<html lang>` and its canonical URL."""
    tree = load_html(body)
    if tree is None:
        return Page(None)
    return tree_text(tree, url)


def tree_text(tree: HtmlElement, url: str) -> Page:
    """`page_text` of a page already parsed. Extraction changes the tree, so
    nothing reads it afterwards."""
    # Read first: extraction changes the tree.
    lang = primary_subtag(tree.get("lang"))
    canonical = canonical_url(tree, url)
    if _is_huge(tree):
        return Page(None, lang, canonical)
    blocked: Blocked | None = "paywall" if declared_paywall(tree) else None
    description = declared_description(tree)
    published_at = declared_date(tree)
    picture = page_picture(tree, url)
    may_be_check = challenge_page(tree) and not declared_article(tree)
    is_check = may_be_check and loads_inline_challenge(tree)
    _drop_page_marks(tree)
    markdown = _markdown(tree, url, fragment=False)
    if is_check or (
        may_be_check and len(plain_text(markdown or "")) < MIN_ARTICLE_CHARS
    ):
        # The check's own words are no text of the article. It may pass at
        # another try, as one told by its answer (`access.answer_blocked`).
        return Page(None, lang, again=True, blocked="challenge")
    return Page(
        markdown,
        lang,
        canonical,
        description=description,
        blocked=blocked,
        published_at=published_at,
        picture=picture,
    )


# The parts of a host that serves accounts' pictures, such as
# `avatars.example.com` or `cdn-avatars.example.com`.
_AVATAR_HOST = re.compile(r"(?:^|[.-])(?:avatars?|gravatar)\.")
_AVATAR_NAME = re.compile(r"['\u2019]s avatar$", re.IGNORECASE)
_SIGN_IN_PATH = re.compile(r"/(?:log|sign)[-_]?in/?$", re.IGNORECASE)


def _letters(element: HtmlElement) -> int:
    return sum(map(str.isalpha, element.text_content()))


def _drop_page_marks(tree: HtmlElement) -> None:
    """Drops, in place, what a page sets around its text for its accounts:
    their pictures, and buttons that lead a visitor to sign in ("Upvote 102").
    A link to sign in within a sentence stays."""
    for image in list(tree.iter("img")):
        try:
            host = urlsplit(image.get("src", "")).hostname or ""
        except ValueError:
            host = ""
        if (
            "avatar" in image.get("class", "").split()
            or _AVATAR_NAME.search(image.get("alt", "").strip())
            or _AVATAR_HOST.search(host)
        ):
            image.drop_tree()
    for link in list(tree.iter("a")):
        parent = link.getparent()
        try:
            path = urlsplit(link.get("href", "")).path
        except ValueError:
            continue
        if (
            parent is not None
            and _SIGN_IN_PATH.search(path)
            # A button's block, of 10 elements at most: reading, or even
            # counting, a long one for each of its links is slow.
            and next(islice(parent, 10, None), None) is None
            and _letters(parent) == _letters(link)
        ):
            link.drop_tree()


def _is_huge(tree: HtmlElement) -> bool:
    return sum(1 for _ in tree.iter()) > MAX_PAGE_ELEMENTS


# The <meta> names and properties that declare when an article was published,
# lowercase. Only a declared date counts: a date guessed from the page's text,
# such as a copyright year or another article's date, would misplace the page.
DATE_META = frozenset(
    {
        "article:published_time",
        "og:article:published_time",
        "datepublished",
        "date",
        "pubdate",
        "publish-date",
        "dc.date",
        "dc.date.issued",
        "dcterms.created",
        "dcterms.issued",
        "parsely-pub-date",
        "sailthru.date",
    }
)
_JSON_LD_DATE = re.compile(r'"datePublished"\s*:\s*"([^"]+)"')


def declared_date(tree: HtmlElement) -> datetime | None:
    """The publication date the page declares: a <meta> of DATE_META, an
    element with `itemprop="datePublished"`, or JSON-LD's `datePublished`; the
    first that is a valid date."""
    for value in _declared_dates(tree):
        if moment := _date(value):
            return moment
    return None


def _declared_dates(tree: HtmlElement) -> Iterator[str]:
    for element in tree.iter("meta"):
        name = element.get("property") or element.get("name") or ""
        if name.strip().lower() in DATE_META:
            yield element.get("content") or ""
    for element in tree.xpath("//*[@itemprop='datePublished']"):
        yield element.get("content") or element.get("datetime") or ""
    for script in tree.iter("script"):
        if (script.get("type") or "").strip().lower() == "application/ld+json":
            yield from _JSON_LD_DATE.findall(script.text or "")


def _date(value: str | None) -> datetime | None:
    """An ISO 8601 date or time, in UTC; a day such as 2026-10-30 or a time
    without offset as UTC. None for one that UTC can't hold, at either end of
    the calendar."""
    try:
        moment = datetime.fromisoformat(value.strip()) if value else None
        if moment and moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(UTC) if moment else None
    except (ValueError, OverflowError):
        return None


def declared_description(tree: HtmlElement) -> str | None:
    """The page's description: the first `<meta>` among `og:description` and
    the names trafilatura's metadata reads it from. Read here rather than with
    trafilatura's whole metadata, which copies the tree twice for its author
    and date."""
    for element in tree.iter("meta"):
        name = (element.get("property") or element.get("name") or "").strip()
        if name.lower() in _DESCRIPTION_META and (element.get("content") or "").strip():
            return element.get("content").strip()
    return None


_DESCRIPTION_META = METANAME_DESCRIPTION | {"og:description"}


def canonical_url(tree: HtmlElement, url: str) -> str | None:
    """The first `<link rel="canonical">` of the page at `url`, resolved.

    It counts only on the page's own host, `www.` aside, so that a page can't
    take the place of another site's article, nor of another user's on a shared
    host such as `user.medium.com`. It never counts when it is the site's root:
    some sites declare their home page as the canonical URL of every post.
    """
    for link in tree.iter("link"):
        if "canonical" not in (link.get("rel") or "").lower().split():
            continue
        try:  # a broken IPv6 address, such as an unfilled `https://[site]/`
            canonical = urljoin(url, (link.get("href") or "").strip())
            parts = urlsplit(url_key(canonical))
            page_host = urlsplit(url_key(url)).netloc
        except ValueError:
            return None
        if not parts.path and not parts.query:
            return None
        return canonical if parts.netloc == page_host else None
    return None


def fragment_text(html: str, url: str, discussions: Iterable[str] = ()) -> str | None:
    """A feed's content as Markdown; `url`, the article's, resolves its relative
    links, and `discussions` are its comments' addresses. None, as for a page,
    when it has more than MAX_PAGE_ELEMENTS."""
    tree = load_html(FRAGMENT_WRAPPER.format(html))
    if tree is None or _is_huge(tree):
        return None
    return _markdown(tree, url, True, discussions) or _images(html, url)


def _images(html: str, url: str) -> str | None:
    """The images of a feed content that has no text, which trafilatura drops,
    such as a comic: each as a Markdown image, its `title` (a comic's caption)
    under it when it differs from its `alt`."""
    tree = load_html(FRAGMENT_WRAPPER.format(html))
    if tree is None:
        return None
    # Kept sizes and video links, as for any text.
    prepare(tree, url)
    parts = []
    for image in tree.iter("img"):
        src = (image.get("src") or "").strip()
        if not src:
            continue
        alt = " ".join((image.get("alt") or "").split())
        title = " ".join((image.get("title") or "").split())
        try:
            target = urljoin(url, src)
        except ValueError:  # such as a broken IPv6 address
            continue
        if re.search(r"[\s()<>]", target):
            target = f"<{target.replace('<', '%3C').replace('>', '%3E')}>"
        parts.append(f"![{_escaped(alt)}]({target})")
        if title and title != alt:
            parts.append(_escaped(title))
    return "\n\n".join(parts) or None


def _escaped(text: str) -> str:
    """Text with Markdown's marks escaped, for an image's alt or caption."""
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", text)


# The target of a Markdown link or image, which is no text of the article:
# `](url)` or `](<url>)`, the form trafilatura writes for URLs with parentheses.
# It holds no other `](`: a text of many, such as a code sample, is read once,
# not once from each.
LINK_TARGET = r"\]\((?:<(?:(?!\]\()[^>])*>|(?:(?!\]\()[^)\s])*)\)"
_LINK_TARGET = re.compile(rf"(?<!\\){LINK_TARGET}")


# The same with an address in it: one with a scheme, or from the page's root.
# `calls[0](event)` in a code sample is no link.
_ADDRESS = re.compile(rf"(?<!\\)(?=\]\(<?(?:[A-Za-z][A-Za-z0-9+.-]*:|/)){LINK_TARGET}")


def without_targets(markdown: str) -> str:
    """The Markdown with its links and images as their `[text]` alone."""
    return _ADDRESS.sub("]", markdown)


def plain_text(markdown: str) -> str:
    """The text that search indexes: the Markdown without link and image targets.
    The search tokenizer already ignores Markdown's marks."""
    return _LINK_TARGET.sub("] ", markdown)
