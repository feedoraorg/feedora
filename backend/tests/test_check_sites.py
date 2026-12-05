import asyncio
import json

import httpx2
import pytest

from feedora.ai.thread_sites import SITES, thread_at
from feedora.core import http
from feedora.core.config import load_config
from feedora.sources import check_sites
from feedora.sources.check_sites import FAILED, PROBES, Probe, file_name
from feedora.sources.registry import kind_for
from tests.test_rss import Site

X_PAGE = "https://x.com/NASA"
HN_ITEM = "https://hn.algolia.com/api/v1/items/1"


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def config(tmp_path):
    return load_config({"FEEDORA_DATA_DIR": str(tmp_path)})


def checked(tmp_path, answers, probes, save=None):
    return asyncio.run(
        check_sites.check_sites(
            config(tmp_path), save, probes, httpx2.MockTransport(Site(answers))
        )
    )


def test_every_source_kind_but_the_page_lists_has_a_probe():
    from feedora.sources.registry import KINDS

    # A mail folder is a mailbox of the reader's own: no public one to probe.
    probed = {kind.name for kind in KINDS} - {"mail"}
    assert probed <= {p.kind for p in PROBES if p.kind}


def test_a_site_whose_data_changed_says_so(tmp_path):
    answers = {X_PAGE: httpx2.Response(200, text="<html><body>new</body></html>")}

    [result] = checked(tmp_path, answers, (Probe("X", X_PAGE, "x"),))

    assert result.outcome == "changed"
    assert result.outcome in FAILED
    assert "X changed its page" in result.line()


def test_a_refusal_and_an_error_status_are_told_apart(tmp_path):
    answers = {X_PAGE: httpx2.Response(403), "https://x.com/a": httpx2.Response(500)}
    probes = (Probe("X", X_PAGE, "x"), Probe("A", "https://x.com/a", "x"))

    results = checked(tmp_path, answers, probes)

    assert [r.outcome for r in results] == ["refused", "unreachable"]


def test_a_discussion_reads_its_comments(tmp_path):
    story = {
        "id": 1,
        "title": "Y Combinator",
        "created_at_i": 1160418111,
        "children": [{"author": "a", "text": "First", "children": []}],
    }
    answers = {HN_ITEM: httpx2.Response(200, text=json.dumps(story))}
    probe = Probe("HN", "https://news.ycombinator.com/item?id=1")

    [result] = checked(tmp_path, answers, (probe,))

    assert (result.outcome, result.detail) == ("ok", "1 comments")


def test_reddit_is_skipped_without_failing(tmp_path):
    probe = Probe("Reddit", "https://www.reddit.com/comments/1")

    [result] = checked(tmp_path, {}, (probe,))

    assert result.outcome == "skipped"
    assert result.outcome not in FAILED


def test_save_writes_each_page_received(tmp_path):
    answers = {X_PAGE: httpx2.Response(200, text="<p>page</p>")}

    checked(tmp_path, answers, (Probe("X", X_PAGE, "x"),), save=tmp_path / "pages")

    assert (tmp_path / "pages" / "x-1.200.html").read_text() == "<p>page</p>"


def test_each_probe_leads_to_its_kind_or_thread_and_names_its_own_files():
    threads = set()
    for probe in PROBES:
        if probe.kind is not None:
            assert kind_for(probe.address).name == probe.kind, probe
        else:
            found = thread_at(probe.address)
            assert found is not None, probe
            threads.add(found[0].name)
    assert threads == {site.name for site in SITES}
    assert len({file_name(p) for p in PROBES}) == len(PROBES)


def test_a_site_refusing_feedora_is_refused_not_read_as_a_browser(tmp_path):
    def answer(request):
        browser = "Feedora" not in request.headers["user-agent"]
        return httpx2.Response(200 if browser else 403, text="<p>page</p>")

    [result] = asyncio.run(
        check_sites.check_sites(
            config(tmp_path),
            None,
            (Probe("X", X_PAGE, "x"),),
            httpx2.MockTransport(answer),
        )
    )

    assert result.outcome == "refused"


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (httpx2.Response(200, text="[]"), "changed"),
        (httpx2.Response(503), "unreachable"),
        (httpx2.Response(404), "changed"),
    ],
)
def test_a_discussion_that_fails_says_how(tmp_path, answer, outcome):
    probe = Probe("HN", "https://news.ycombinator.com/item?id=1")

    [result] = checked(tmp_path, {HN_ITEM: answer}, (probe,))

    assert result.outcome == outcome


def test_the_command_prints_each_line_and_fails_only_on_a_failure(tmp_path):
    lines = []
    reddit = Probe("Reddit", "https://www.reddit.com/comments/1")
    # An address another kind reads now fails before any fetch.
    moved = Probe("X", "https://news.ycombinator.com/", "x")

    assert check_sites.run(config(tmp_path), None, lines.append, (reddit,)) == 0
    assert lines == [
        "skipped     Reddit: needs the browser signed in: summarize one in the app"
    ]
    assert check_sites.run(config(tmp_path), None, lines.append, (moved,)) == 1
    assert lines[-1] == "failed      X: read as hn now"


def test_a_site_turned_off_is_not_asked(tmp_path, monkeypatch):
    from dataclasses import replace

    from feedora.ai import thread_sites
    from feedora.sources.x import X_KIND

    monkeypatch.setattr(X_KIND, "enabled", False)
    monkeypatch.setattr(
        thread_sites,
        "SITES",
        tuple(replace(site, enabled=False) for site in thread_sites.SITES),
    )
    probes = (
        Probe("X", X_PAGE, "x"),
        Probe("HN", "https://news.ycombinator.com/item?id=1"),
    )

    results = checked(tmp_path, {}, probes)

    assert [r.outcome for r in results] == ["off", "off"]
    assert not any(r.outcome in FAILED for r in results)
