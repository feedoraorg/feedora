# SPDX-License-Identifier: AGPL-3.0-only

"""The one description of what a source can be (architecture §7.7, Supported
sites) agrees with the kinds, the documentation and what refused addresses
say."""

import json
import re
from pathlib import Path

import pytest

from feedora.sources import google_news
from feedora.sources.kinds import with_scheme
from feedora.sources.known_feeds import known_feeds
from feedora.sources.registry import BY_NAME, KINDS, kind_for
from feedora.sources.supported import SITES, SupportedSite, site_of_kind
from feedora.sources.youtube import YOUTUBE

DOCS = Path(__file__).resolve().parents[2] / "docs"
IDS = [site.id for site in SITES]


def test_every_kind_has_a_site_and_every_site_one_row():
    # X and Facebook come under Other sites, without a row of their own.
    assert {site.kind for site in SITES} | {"x", "facebook"} == set(BY_NAME)
    assert len(set(IDS)) == len(IDS)


def test_a_kind_of_one_site_names_it():
    named = {kind.name: site_of_kind(kind.name) for kind in KINDS}

    assert named == {
        "hn": "hn",
        "youtube": "youtube",
        "x": "x",
        "facebook": "facebook",
        "mail": "mail",
        "rss": None,
    }


@pytest.mark.parametrize("site", SITES, ids=IDS)
def test_an_example_is_read_by_the_sites_kind(site: SupportedSite):
    # A page read with rules is pasted as any page is.
    expected = "rss" if site.kind == "web" else site.kind

    assert kind_for(with_scheme(site.example)).name == expected


def test_an_example_leads_to_the_feed_its_site_keeps():
    examples = {site.id: with_scheme(site.example) for site in SITES}

    assert known_feeds(examples["github"]).urls
    assert known_feeds(examples["known_feeds"]).urls
    assert google_news.feed_url(examples["google_news"]) is not None


@pytest.mark.parametrize("site", SITES, ids=IDS)
def test_a_site_has_its_place_in_the_documentation(site: SupportedSite):
    page, _, section = site.docs.partition("/")
    text = (DOCS / f"{page}.md").read_text()
    headings = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    slugs = {re.sub(r"[^a-z0-9]+", "-", h.lower()).strip("-") for h in headings}

    assert section == "" or section.removeprefix("#") in slugs


def test_the_dialog_lists_every_site_and_the_ones_turned_off(
    app, run, asgi_get, monkeypatch
):
    monkeypatch.setattr(YOUTUBE, "enabled", False)

    async def body(db, headers):
        return await asgi_get(app, "/api/sources/supported", headers)

    reply = run(body)

    rows = json.loads(reply.body)
    assert reply.status == 200
    assert [row["id"] for row in rows] == IDS
    assert [row["id"] for row in rows if row["turned_off"]] == ["youtube"]
