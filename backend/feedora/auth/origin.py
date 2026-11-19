"""Cross-site request refusal: a request that can change something must come
from Feedora's own pages, which browsers tell by the Sec-Fetch-Site header, else
by Origin. With the SameSite=Strict cookie, this replaces CSRF tokens."""

import logging
from urllib.parse import urlsplit

from fastapi import Request

from feedora.core.config import origin_of
from feedora.core.problems import Problem

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# `same-origin`: from a page of this origin; `none`: the person's own action,
# such as a bookmark. `same-site` is refused: a sibling site of the same domain.
TRUSTED_FETCH_SITES = frozenset({"same-origin", "none"})

log = logging.getLogger(__name__)


async def check_origin(request: Request) -> None:
    """The dependency of every route: refuses an unsafe method unless it comes
    from Feedora's pages (`same_origin`)."""
    if request.method not in UNSAFE_METHODS:
        return
    public_url = request.app.state.config.public_url
    if same_origin(request, public_url):
        return
    if public_url is None:
        # What to compare when a reverse proxy doesn't pass on the Host.
        log.warning(
            "Refused a request that didn't come from Feedora's pages",
            extra={
                "fields": {
                    "host": request.headers.get("host"),
                    "origin": request.headers.get("origin"),
                    "sec_fetch_site": request.headers.get("sec-fetch-site"),
                }
            },
        )
    raise Problem(
        403, "origin_refused", "This request didn't come from Feedora's pages."
    )


def same_origin(request: Request, public_url: str | None) -> bool:
    """Whether the browser says the request comes from a page of this origin.

    `Origin`, else the origin of `Referer`, must equal `public_url` when set,
    whatever else the request says, so that a rebound domain name is refused.
    Then browsers that send `Sec-Fetch-Site` (all current ones, over https)
    decide. Without it, the origin must name the request's `Host`. The scheme
    isn't compared, as TLS ends at the reverse proxy: an old browser could let
    a plain-http page of the same host through, which HSTS prevents. A request
    with neither header is refused."""
    header = request.headers.get("origin") or request.headers.get("referer")
    origin = origin_of(header) if header else None
    if public_url is not None and origin is not None and origin != public_url:
        return False
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site in TRUSTED_FETCH_SITES
    if origin is None:
        return False
    if public_url is not None:
        return True
    host = request.headers.get("host")
    return host is not None and urlsplit(origin).netloc in _netlocs(host)


def _netlocs(host: str) -> set[str]:
    """`host[:port]` as `origin_of` writes it, for either scheme: without the
    default port of http or of https. Empty if it isn't a host."""
    if any(c in host for c in "/?#@\\"):
        return set()
    return {
        urlsplit(origin).netloc
        for scheme in ("http", "https")
        if (origin := origin_of(f"{scheme}://{host}")) is not None
    }
