# SPDX-License-Identifier: AGPL-3.0-only

"""URL normalization: the key that makes one article out of the same link seen in
several feeds, or several times.

Source keys are built from it and stored (`sources.source_key`): a change to
what it keeps or drops needs a migration that sets the keys back to NULL, so
startup computes them again (architecture §7.2)."""

import re
import string
from urllib.parse import unquote

import httpx2

# Query parameters that only say where a click came from. Names are compared in
# lowercase, and any name starting with `utm_` is dropped too.
TRACKING_PARAMETERS = frozenset(
    {
        "_ga",
        "_gl",
        "_hsenc",
        "_hsmi",
        "dclid",
        "fbclid",
        "gclid",
        "gclsrc",
        "igshid",
        "mc_cid",
        "mc_eid",
        "mkt_tok",
        "msclkid",
        "oly_anon_id",
        "oly_enc_id",
        "ref",
        "ref_src",
        "ref_url",
        "twclid",
        "vero_id",
        "wickedid",
        "yclid",
    }
)


_ESCAPE = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED = frozenset(string.ascii_letters + string.digits + "-._~")
_QUERY_SEPARATOR = re.compile(r"[&;]")


# A mail folder's message (architecture §7.2, Mail folders), RFC 2392.
MAIL_SCHEME = "mid:"


def url_key(url: str) -> str:
    """The normalized form of an http(s) URL, which identifies an article.
    A `mid:` URL, a mail folder's message, is its own key, as written.

    The host is lowercased and loses `www.`, http counts as https, and the
    fragment, a trailing slash, the user info and tracking parameters are dropped.
    Query parameters split on `&` or `;` are joined with `&`. Non-ASCII characters
    are percent-encoded as UTF-8, and the host IDNA-encoded, as the fetcher
    requests them; escapes get one spelling. Raises ValueError for anything else
    than an absolute http(s) URL.
    """
    if url.startswith(MAIL_SCHEME):
        if len(url) == len(MAIL_SCHEME) or any(c.isspace() for c in url):
            raise ValueError(f"Not a valid message address: {url!r}")
        return url
    try:
        parsed = httpx2.URL(url.strip())
    except (httpx2.InvalidURL, TypeError) as e:
        raise ValueError(f"Not a valid URL: {url!r}") from e
    if parsed.scheme not in ("http", "https") or not parsed.raw_host:
        raise ValueError(f"Not an http(s) URL: {url!r}")
    host = parsed.raw_host.decode("ascii").lower().removesuffix(".")
    host = f"[{host}]" if ":" in host else host.removeprefix("www.")
    port = f":{parsed.port}" if parsed.port not in (None, 80, 443) else ""
    path = _escapes(parsed.raw_path.decode("ascii").partition("?")[0].rstrip("/"))
    query = "&".join(
        part
        for part in _QUERY_SEPARATOR.split(_escapes(parsed.query.decode("ascii")))
        if part and not _is_tracking(part)
    )
    return f"https://{host}{port}{path}" + (f"?{query}" if query else "")


def try_url_key(url: str) -> str | None:
    """`url_key`, or None for a link that has none."""
    try:
        return url_key(url)
    except ValueError:
        return None


def _escapes(text: str) -> str:
    """One spelling per character: escaped unreserved characters are decoded and
    the other escapes uppercased, as RFC 3986 §6.2.2 allows."""

    def normalize(match: re.Match[str]) -> str:
        char = chr(int(match[1], 16))
        return char if char in _UNRESERVED else f"%{match[1].upper()}"

    return _ESCAPE.sub(normalize, text)


def _is_tracking(part: str) -> bool:
    name = unquote(part.partition("=")[0]).lower()
    return name in TRACKING_PARAMETERS or name.startswith("utm_")
