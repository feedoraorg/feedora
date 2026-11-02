"""Cross-site request refusal: a request that can change something must come
from Feedora's own pages, which browsers tell by the Origin header. With the
SameSite=Strict cookie, this replaces CSRF tokens."""

from fastapi import Request

from feedora.core.config import origin_of
from feedora.core.problems import Problem

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


async def check_origin(request: Request) -> None:
    """The dependency of every route: refuses an unsafe method unless `Origin`,
    else the origin of `Referer`, is `FEEDORA_PUBLIC_URL`'s."""
    if request.method not in UNSAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None:
        referer = request.headers.get("referer")
        origin = origin_of(referer) if referer else None
    if origin != request.app.state.config.public_url:
        raise Problem(
            403, "origin_refused", "This request didn't come from Feedora's pages."
        )
