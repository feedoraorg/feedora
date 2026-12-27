# SPDX-License-Identifier: AGPL-3.0-only

"""`feedora check-sites`: each site Feedora reads in its own way, asked once
on the real site (architecture §7.7, Live check).

A probe is a public address the site always serves: the source kind's
Preview runs on it through the real fetcher, with Feedora's identity only,
so that a site refusing it says so, or the discussion site's fetch of a
public thread. Its outcome says whether the site still gives what Feedora
reads. It is for the maintainer, on demand: CI has no network. Reddit's
threads need the signed-in browser, so its probe is always skipped. A page
that comes empty (X) is read through the browser when one answers.
"""

import asyncio
import re
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx2

from feedora.ai.thread_sites import thread_at
from feedora.ai.threads import Reach
from feedora.browser.webdriver import Availability, Browser, BrowserError
from feedora.core.config import Config
from feedora.core.db import start_database
from feedora.core.http import Fetched, Fetcher, FetchError, Purpose
from feedora.core.problems import Problem
from feedora.sources import layouts
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    NeedsBrowser,
    NoFeedFound,
    NotAFeed,
    PageChanged,
    SourceError,
    SourceKind,
    SourceRefused,
    SourceUnreachable,
)
from feedora.sources.layouts import parse_layouts
from feedora.sources.registry import BY_NAME, kind_for
from feedora.sources.site_fixes import download
from feedora.sources.supported import SITES
from feedora.sources.youtube import YOUTUBE
from feedora.sources.youtube_transcripts import transcript

REFUSED_STATUSES = frozenset({401, 403, 429})
Outcome = Literal["ok", "changed", "refused", "unreachable", "failed", "skipped", "off"]
FAILED: frozenset[Outcome] = frozenset({"changed", "refused", "unreachable", "failed"})


@dataclass(frozen=True)
class Probe:
    name: str
    """The site, as the report names it."""
    address: str
    """A public address the site always serves."""
    kind: str | None = None
    """The source kind it is read by; None for a discussion site."""
    transcript: bool = False
    """A YouTube video whose transcript is read, as the extract loop reads it."""


PROBES: tuple[Probe, ...] = (
    *(
        Probe(site.name, site.probe, site.kind)
        for site in SITES
        if site.probe is not None
    ),
    # YouTube's first video, with captions for years.
    Probe(
        "YouTube transcripts",
        "https://www.youtube.com/watch?v=jNQXAC9IVRw",
        transcript=True,
    ),
    # HN's first story: its thread is there for good.
    Probe("Hacker News discussions", "https://news.ycombinator.com/item?id=1"),
    Probe("Reddit discussions", "https://www.reddit.com/comments/1"),
)


@dataclass(frozen=True)
class Checked:
    probe: Probe
    outcome: Outcome
    detail: str

    def line(self) -> str:
        return f"{self.outcome:<11} {self.probe.name}: {self.detail}"


class Recorder(Fetcher):
    """A fetcher that keeps every answer it gets, for `--save`."""

    def __init__(
        self,
        fallback_user_agent: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(transport, fallback_user_agent)
        self.answers: list[Fetched] = []

    async def fetch(
        self,
        url: str,
        purpose: Purpose,
        headers: Mapping[str, str] | None = None,
        *,
        as_browser: bool = False,
        or_browser: frozenset[int] = frozenset(),
        in_bulk: bool = False,
        retry: bool = False,
    ) -> Fetched:
        fetched = await super().fetch(
            url,
            purpose,
            headers,
            as_browser=as_browser,
            or_browser=or_browser,
            in_bulk=in_bulk,
            retry=retry,
        )
        self.answers.append(fetched)
        return fetched

    async def post_json(
        self,
        url: str,
        payload: object,
        headers: Mapping[str, str] | None = None,
        *,
        in_bulk: bool = False,
    ) -> Fetched:
        fetched = await super().post_json(url, payload, headers, in_bulk=in_bulk)
        self.answers.append(fetched)
        return fetched


async def check(probe: Probe, reach: Reach) -> Checked:
    """The probe's outcome; never raises for what the site answers."""
    try:
        if probe.transcript:
            return await _transcript(probe, reach)
        if probe.kind is not None:
            if not BY_NAME[probe.kind].enabled:
                return Checked(probe, "off", "turned off in this version")
            kind = kind_for(probe.address)
            if kind.name != probe.kind:
                return Checked(probe, "failed", f"read as {kind.name} now")
            found, how = await _discover(kind, reach, probe.address)
            if isinstance(found, list):
                return Checked(probe, "ok", f"{len(found)} feeds to pick from")
            if not found.entries:
                return Checked(probe, "changed", "a feed with no entries")
            return Checked(probe, "ok", f"{len(found.entries)} entries{how}")
        return await _discussion(probe, reach)
    except NeedsBrowser as error:
        return Checked(probe, "skipped", str(error))
    # The probe's address always gives a source: one it no longer finds there
    # is the site's change too.
    except (NotAFeed, NoFeedFound) as error:
        return Checked(probe, "changed", str(error))
    except SourceRefused as error:
        return Checked(probe, "refused", str(error))
    except SourceUnreachable as error:
        return Checked(probe, "unreachable", str(error))
    except SourceError as error:
        return Checked(probe, "failed", str(error))
    # What the command is for: a site that changed may break a parser in a
    # way no test foresaw.
    except Exception as error:
        return Checked(probe, "failed", f"{type(error).__name__}: {error}")


async def _discover(
    kind: SourceKind, reach: Reach, address: str
) -> tuple[Feed | list[FeedLink], str]:
    """The kind's Preview, through the browser for a page that comes empty,
    once more with the layouts feedora.org has when the shipped ones don't
    read the page, and a word for the report then."""
    fetcher = reach.fetcher
    try:
        return await _preview(kind, reach, address)
    except PageChanged:
        try:
            layouts.use_downloaded(parse_layouts(await download(fetcher)))
        except (FetchError, ValueError):
            pass
        else:
            try:
                found, how = await _preview(kind, reach, address)
                return found, f"{how}, with a site fix"
            finally:
                # The next site is read by what this version has first.
                layouts.use_downloaded(None)
        raise


async def _preview(
    kind: SourceKind, reach: Reach, address: str
) -> tuple[Feed | list[FeedLink], str]:
    try:
        return await kind.discover(reach.fetcher, address), ""
    except NeedsBrowser as error:
        if await reach.browser.check() is not Availability.READY:
            raise
        try:
            feed = await error.browse(reach.browser, reach.writer, None)
        except (BrowserError, FetchError) as failure:
            raise SourceUnreachable(str(failure)) from failure
        return feed, ", through the browser"


async def _transcript(probe: Probe, reach: Reach) -> Checked:
    if not YOUTUBE.enabled:
        return Checked(probe, "off", "turned off in this version")
    fetcher = reach.fetcher
    start = len(fetcher.answers) if isinstance(fetcher, Recorder) else 0
    found = await transcript(fetcher, probe.address)
    if found.markdown is not None:
        return Checked(probe, "ok", f"{len(found.markdown.split())} words")
    answers = fetcher.answers[start:] if isinstance(fetcher, Recorder) else []
    status = answers[-1].status if answers else 0
    if status in REFUSED_STATUSES or (
        answers and b'"LOGIN_REQUIRED"' in answers[-1].body
    ):
        return Checked(probe, "refused", "YouTube refused the transcript")
    if not answers or status >= 500:
        return Checked(probe, "unreachable", f"no transcript (answered {status})")
    return Checked(probe, "changed", "no transcript in YouTube's answers")


async def _discussion(probe: Probe, reach: Reach) -> Checked:
    off = thread_at(probe.address, turned_off_too=True)
    if off is not None and not off[0].enabled:
        return Checked(probe, "off", "turned off in this version")
    found = thread_at(probe.address)
    if found is None:
        return Checked(probe, "failed", "no discussion thread at this address")
    site, key = found
    if site.name == "Reddit":
        # Its threads need the signed-in browser, signed in to Reddit.
        return Checked(
            probe, "skipped", "needs the browser signed in: summarize one in the app"
        )
    fetcher = reach.fetcher
    start = len(fetcher.answers) if isinstance(fetcher, Recorder) else 0
    try:
        comments = await site.fetch(reach, site, key)
    except Problem as error:
        answers = fetcher.answers[start:] if isinstance(fetcher, Recorder) else []
        status = answers[-1].status if answers else 0
        if 200 <= status < 300:
            return Checked(
                probe, "changed", f"its answer can't be read: {error.detail}"
            )
        if status in REFUSED_STATUSES:
            return Checked(probe, "refused", f"answered {status}")
        return Checked(probe, "unreachable", error.detail)
    if comments is None:
        return Checked(probe, "changed", "the thread is gone")
    if not comments:
        return Checked(probe, "changed", "the thread has no comments")
    return Checked(probe, "ok", f"{len(comments)} comments")


async def check_sites(
    config: Config,
    save: Path | None = None,
    probes: tuple[Probe, ...] = PROBES,
    transport: httpx2.AsyncBaseTransport | None = None,
    out: Callable[[str], object] = lambda line: None,
) -> list[Checked]:
    """Every probe, one after the other, each line given to `out` as it is
    known; with `save`, each answer's body written there for new fixtures.
    `transport` is for the tests."""
    if save is not None:
        save.mkdir(parents=True, exist_ok=True)
    results = []
    # Feedora's identity only: a site that refuses it is `refused`, never `ok`
    # through the browser identity the fetcher would try next.
    fetcher = Recorder(None, transport)
    try:
        browser = Browser(config.browser_url, transport)
        # The browser's session is recorded on a database of the command's
        # own: Feedora's stays unused.
        folder = tempfile.TemporaryDirectory()
        db = start_database(Path(folder.name))
        reach = Reach(fetcher, browser, db.writer)
        try:
            for probe in probes:
                start = len(fetcher.answers)
                result = await check(probe, reach)
                results.append(result)
                out(result.line())
                if save is not None:
                    _save(save, probe, fetcher.answers[start:])
        finally:
            await browser.aclose()
            db.close()
            folder.cleanup()
    finally:
        await fetcher.aclose()
    return results


def file_name(probe: Probe) -> str:
    return re.sub(r"[^a-z0-9]+", "-", probe.name.lower()).strip("-")


def _save(folder: Path, probe: Probe, answers: list[Fetched]) -> None:
    """Each answer as received; a non-2xx answer's body isn't kept, so its
    file is empty."""
    for n, answer in enumerate(answers, start=1):
        kind = answer.headers.get("content-type", "")
        extension = "json" if "json" in kind else "xml" if "xml" in kind else "html"
        path = folder / f"{file_name(probe)}-{n}.{answer.status}.{extension}"
        path.write_bytes(answer.body)


def run(
    config: Config,
    save: Path | None,
    out: Callable[[str], object],
    probes: tuple[Probe, ...] = PROBES,
) -> int:
    """The command: one line per site as it is checked, then 1 when any
    failed."""
    results = asyncio.run(check_sites(config, save, probes, out=out))
    return 1 if any(r.outcome in FAILED for r in results) else 0
